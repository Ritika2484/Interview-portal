"""Helpers for the disposable production recovery drill."""

import json
import os
import shlex
import subprocess
import time
from datetime import UTC, datetime

STORAGE_IMAGE = (
    "motoserver/moto@sha256:91fd602a21f49cf9eb82fdf474015a3c131d40104c8297ea6a2ca920708ae32c"
)


def storage_override(path):
    overlay = path / "storage.yaml"
    certificate = (path / "tls/storage").as_posix()
    overlay.write_text(
        f"""services:
  storage:
    image: {STORAGE_IMAGE}
    command: ["-H", "0.0.0.0", "-p", "5000",
              "-c", "/mnt/tls/storage.crt", "-k", "/mnt/tls/storage.key"]
    environment:
      MOTO_DISABLE_GLOBAL_CORS: "true"
    volumes:
      - {json.dumps(certificate + ":/mnt/tls:ro")}
    networks: [data]
    healthcheck:
      test: ["CMD", "python", "-c",
             "import socket; socket.create_connection(('127.0.0.1', 5000), 2).close()"]
      interval: 3s
      timeout: 3s
      retries: 15
""",
        encoding="utf-8",
    )
    return overlay


def verify_storage(run):
    run(
        "exec",
        "-T",
        "api",
        "python",
        "manage.py",
        "shell",
        "-c",
        """
from django.conf import settings
from apps.common.private_storage import fetch_blob, remove_blob, storage, write_blob
from botocore.exceptions import ClientError

for bucket in (settings.PRIVATE_S3_BUCKET, settings.ERASURE_JOURNAL_BUCKET):
    storage().create_bucket(Bucket=bucket)
inline, key = write_blob("resume", b"synthetic candidate bytes")
assert inline is None and fetch_blob(key, inline) == b"synthetic candidate bytes"
remove_blob(key)
try:
    storage().head_object(Bucket=settings.PRIVATE_S3_BUCKET, Key=key)
except ClientError as error:
    assert error.response["ResponseMetadata"]["HTTPStatusCode"] == 404
else:
    raise AssertionError("Deleted object is still readable.")
""",
    )
    print("PASS private S3 put/get/delete over certificate-verified local TLS.")


def verify_prometheus(run):
    run("up", "-d", "prometheus")
    run(
        "exec",
        "-T",
        "prometheus",
        "/bin/promtool",
        "check",
        "config",
        "/etc/prometheus/prometheus.yml",
    )
    for _ in range(25):
        response = run(
            "exec",
            "-T",
            "prometheus",
            "/bin/busybox",
            "wget",
            "-qO-",
            "http://127.0.0.1:9090/api/v1/targets",
            check=False,
            capture_output=True,
        )
        if response.returncode == 0:
            targets = json.loads(response.stdout)["data"]["activeTargets"]
            if any(target["health"] == "up" for target in targets):
                break
        time.sleep(2)
    else:
        raise AssertionError("Prometheus could not scrape authenticated API metrics.")
    # Rule evaluation runs on a separate schedule and can begin after the first scrape.
    rule_health = {}
    for _ in range(40):
        response = run(
            "exec",
            "-T",
            "prometheus",
            "/bin/busybox",
            "wget",
            "-qO-",
            "http://127.0.0.1:9090/api/v1/rules",
            capture_output=True,
        )
        groups = json.loads(response.stdout)["data"]["groups"]
        rule_health = {
            rule["name"]: rule["health"]
            for group in groups
            if group["name"] == "interview_pilot"
            for rule in group["rules"]
        }
        if len(rule_health) == 5 and all(health == "ok" for health in rule_health.values()):
            break
        time.sleep(2)
    else:
        raise AssertionError(f"Prometheus did not evaluate all five rules: {rule_health}")
    print("PASS Prometheus authenticated scrape and five alert rules.")


def verify_parser(run):
    container = run("ps", "-q", "parser", capture_output=True, text=True).stdout.strip()
    options = subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .HostConfig}}", container]
    )
    host = json.loads(options)
    assert host["NetworkMode"] == "none" and host["ReadonlyRootfs"]
    run(
        "exec",
        "-T",
        "worker",
        "python",
        "-c",
        """
import io
import struct
import wave
import pymupdf
from config.private_parser import SOCKET_PATH, DocumentError, parse_at

document = pymupdf.open()
document.new_page().insert_text((40, 40), "Synthetic candidate uses Python.")
assert "uses Python" in parse_at(SOCKET_PATH, document.tobytes(), kind="resume", format_name="pdf")
try:
    parse_at(SOCKET_PATH, b"malformed", kind="resume", format_name="pdf")
except DocumentError:
    pass
else:
    raise AssertionError("Malformed document was accepted.")
clip = io.BytesIO()
with wave.open(clip, "wb") as wav:
    wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
    wav.writeframes(struct.pack("<hh", 300, -300) * 8000)
audio, duration = parse_at(
    SOCKET_PATH, clip.getvalue(), kind="audio", format_name="audio/wav", max_seconds=10
)
assert audio.startswith(b"RIFF") and duration == 1000
""",
    )
    print("PASS isolated PDF and audio parsing, including malformed PDF rejection.")


def encrypted_archive(run, path, env, project, backup_script):
    state = path / "state"
    remote = path / "backup"
    remote.mkdir()
    identity = path / "restore-key.txt"
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    recipient = subprocess.check_output(["age-keygen", "-y", str(identity)], text=True).strip()
    if os.name != "nt":
        subprocess.run(
            ["bash", str(backup_script)],
            check=True,
            env={
                **os.environ,
                "COMPOSE_PROJECT_NAME": project,
                "RELEASE_ENV": env,
                "BACKUP_RECIPIENT": recipient,
                "BACKUP_REMOTE": str(remote),
                "BACKUP_STATUS_DIR": str(state),
                "RCLONE_CONFIG": "/dev/null",
            },
        )
        assert int((state / "db_backup_timestamp").read_text()) > 0
        (archive,) = (remote / "db").glob("*.dump.age")
    else:
        # Windows exercises the equivalent binary commands. CI also executes backup.sh.
        raw = run(
            "exec",
            "-T",
            "db",
            "pg_dump",
            "-U",
            "interview_backup",
            "-d",
            "interview",
            "--no-owner",
            "--no-acl",
            "-Fc",
            capture_output=True,
        ).stdout
        ciphertext = subprocess.check_output(["age", "-r", recipient], input=raw)
        artifact = path / "candidate.dump.age"
        artifact.write_bytes(ciphertext)
        archive = remote / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + ".dump.age")
        subprocess.run(["rclone", "copyto", "--immutable", str(artifact), str(archive)], check=True)
        assert subprocess.check_output(["rclone", "cat", str(archive)]) == ciphertext
    stored = subprocess.check_output(["rclone", "cat", str(archive)])
    assert stored.startswith(b"age-encryption.org/v1")
    plaintext = subprocess.check_output(["age", "--decrypt", "-i", str(identity)], input=stored)
    assert plaintext.startswith(b"PGDMP")
    return archive.name.removesuffix(".dump.age"), plaintext


def verify_replay(run, stamp, activation, database_url):
    options = [
        "--backup-stamp",
        stamp,
        "--journal-since",
        activation,
        "--confirm-database",
        "drill_restore",
    ]
    # Keep even the synthetic bootstrap credentials out of command arguments.
    command = (
        "IFS= read -r DATABASE_URL && export DATABASE_URL && "
        "ERASURE_RESTORE_DATABASE=drill_restore "
        "python manage.py replay_erasures " + shlex.join(options)
    )
    for flag in ("", " --apply", " --apply"):
        response = run(
            "exec",
            "-T",
            "api",
            "sh",
            "-c",
            command + flag,
            input=(database_url + "\n").encode(),
            capture_output=True,
        )
        assert b"1 erasure record(s)." in response.stdout
    run(
        "exec",
        "-T",
        "db",
        "psql",
        "-U",
        "interview_bootstrap",
        "-d",
        "drill_restore",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM accounts_user "
        "WHERE email='phase12-smoke@example.test') "
        "OR EXISTS (SELECT 1 FROM django_session) THEN "
        "RAISE EXCEPTION 'Erasure replay did not remove restored private data'; END IF; END $$;",
    )
    print("PASS age encryption, rclone read-back, offline restore, and idempotent erasure replay.")
