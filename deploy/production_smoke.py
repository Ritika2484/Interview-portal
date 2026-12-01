"""Exercise an isolated production Compose stack on loopback with synthetic settings."""

import argparse
import http.cookiejar
import json
import os
import secrets
import socket
import ssl
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener

from smoke_recovery import (
    encrypted_archive,
    storage_override,
    verify_parser,
    verify_prometheus,
    verify_replay,
    verify_storage,
)

ROOT = Path(__file__).resolve().parents[1]


def available_ports():
    with socket.socket() as http, socket.socket() as https:
        http.bind(("127.0.0.1", 0))
        https.bind(("127.0.0.1", 0))
        return http.getsockname()[1], https.getsockname()[1]


def config(path, frontend, backend, recovery):
    def write(name, **values):
        target = path / name
        target.write_text(
            "".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8"
        )
        return target.as_posix()

    http, https = available_ports()
    origin = f"https://localhost:{https}"
    redis, db, app, migrator, metrics = (secrets.token_hex(32) for _ in range(5))
    ca = path / "tls"
    state = path / "state"
    state.mkdir()
    (path / "metrics-token").write_text(metrics, encoding="ascii")
    bash = "bash"
    shell_env = os.environ.copy()
    if os.name == "nt":
        bash = str(Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe")
        shell_env["MSYS2_ARG_CONV_EXCL"] = "*"
    command = [bash, (ROOT / "deploy/internal-tls.sh").as_posix(), ca.as_posix()]
    if recovery:
        command.append("--local-storage-drill")
    subprocess.run(command, env=shell_env, check=True)
    storage_settings = (
        {
            "PRIVATE_S3_ENDPOINT": "https://storage:5000",
            "PRIVATE_S3_REGION": "us-east-1",
            "AWS_CA_BUNDLE": "/run/internal-ca/ca.crt",
            "AWS_ACCESS_KEY_ID": "synthetic-storage-key",
            "AWS_SECRET_ACCESS_KEY": secrets.token_hex(32),
        }
        if recovery
        else {"PRIVATE_S3_ENDPOINT": "https://storage.example.test"}
    )

    options = "?ssl_cert_reqs=required&ssl_ca_certs=/run/internal-ca/ca.crt"
    env = write(
        "release.env",
        BACKEND_IMAGE=backend,
        FRONTEND_IMAGE=frontend,
        SITE_ADDRESS="localhost",
        LISTEN_IP="127.0.0.1",
        HTTP_PORT=http,
        HTTPS_PORT=https,
        APP_ENV=write(
            "app.env",
            DJANGO_SECRET_KEY=secrets.token_hex(48),
            DJANGO_ALLOWED_HOSTS="localhost,api",
            APP_HEALTH_HOST="localhost",
            AUTH_PUBLIC_BASE_URL=origin,
            DJANGO_TRUST_PROXY_SSL_HEADER="true",
            DJANGO_TRUSTED_INGRESS_IPS="172.29.54.10",
            DATABASE_URL=f"postgresql://interview_app:{app}@db:5432/interview",
            DATABASE_SSL_ROOT_CERT="/run/internal-ca/ca.crt",
            REDIS_URL=f"rediss://:{redis}@redis:6379/0{options}&ssl_check_hostname=true",
            CELERY_BROKER_URL=f"rediss://:{redis}@redis:6379/1{options}",
            CELERY_RESULT_BACKEND=f"rediss://:{redis}@redis:6379/2{options}",
            PRIVATE_S3_BUCKET="mock-private-storage",
            ERASURE_JOURNAL_BUCKET="mock-erasure-journal",
            EMAIL_HOST="smtp.example.test",
            DEFAULT_FROM_EMAIL="studio@example.test",
            OPS_METRICS_TOKEN=metrics,
            BACKUP_STATUS_FILE="/ops-state/db_backup_timestamp",
            **storage_settings,
        ),
        MIGRATION_ENV=write(
            "migration.env",
            DATABASE_URL=f"postgresql://interview_migrate:{migrator}@db:5432/interview",
        ),
        DATABASE_ENV=write(
            "database.env",
            POSTGRES_PASSWORD=db,
            POSTGRES_APP_PASSWORD=app,
            POSTGRES_MIGRATE_PASSWORD=migrator,
        ),
        REDIS_ENV=write("redis.env", REDIS_PASSWORD=redis),
        CA_DIR=(ca / "ca").as_posix(),
        DB_TLS_DIR=(ca / "db").as_posix(),
        REDIS_TLS_DIR=(ca / "redis").as_posix(),
        OPS_STATE_DIR=state.as_posix(),
        METRICS_SECRET_FILE=(path / "metrics-token").as_posix(),
    )
    database_url = f"postgresql://interview_bootstrap:{db}@db:5432/drill_restore"
    return env, origin, database_url


def verify_https(run, origin, directory):
    certificate = directory / "web-ca.crt"
    run("cp", "frontend:/data/caddy/pki/authorities/local/root.crt", str(certificate))
    client = build_opener(
        HTTPCookieProcessor(http.cookiejar.CookieJar()),
        HTTPSHandler(context=ssl.create_default_context(cafile=str(certificate))),
    )
    with client.open(origin + "/interviews/new", timeout=10) as response:
        assert "<title>Interview Studio</title>" in response.read().decode()
        assert "script-src 'self'" in response.headers["Content-Security-Policy"]
    with client.open(origin + "/health/ready/", timeout=10) as response:
        assert json.load(response) == {"status": "ready"}
    with client.open(origin + "/api/v1/auth/csrf/", timeout=10) as response:
        csrf = json.load(response)["csrf_token"]
        assert "Secure" in response.headers["Set-Cookie"]
    for route in ("/ops/metrics/", "/api/v1/docs/"):
        try:
            client.open(origin + route, timeout=10)
        except HTTPError as error:
            assert error.code == 404
        else:
            raise AssertionError("A private or disabled route was reachable.")
    email = "phase12-smoke@example.test"
    password = secrets.token_urlsafe(32)
    # Pass credentials through stdin and deliberately omit them from command arguments and output.
    script = (
        "import json,sys\n"
        "from django.contrib.auth import get_user_model\n"
        "from django.utils import timezone\n"
        "get_user_model().objects.create_user(**json.loads(sys.stdin.readline()), "
        "email_verified_at=timezone.now())\n"
    )
    run(
        "exec",
        "-T",
        "api",
        "python",
        "manage.py",
        "shell",
        "-c",
        script,
        input=json.dumps({"email": email, "password": password}),
        text=True,
    )
    request = Request(
        origin + "/api/v1/auth/login/",
        data=json.dumps({"email": email, "password": password}).encode(),
        headers={"Content-Type": "application/json", "X-CSRFToken": csrf, "Origin": origin},
    )
    with client.open(request, timeout=10) as response:
        assert json.load(response)["user"]["email"] == email
        assert any(
            "HttpOnly" in cookie and "Secure" in cookie
            for cookie in response.headers.get_all("Set-Cookie", [])
        )
    with client.open(origin + "/api/v1/me/", timeout=10) as response:
        assert json.load(response)["email"] == email
    return client, password


def delete_candidate(client, origin, password):
    with client.open(origin + "/api/v1/auth/csrf/", timeout=10) as response:
        csrf = json.load(response)["csrf_token"]
    headers = {"Content-Type": "application/json", "X-CSRFToken": csrf, "Origin": origin}
    request = Request(
        origin + "/api/v1/auth/reauthenticate/",
        data=json.dumps({"password": password}).encode(),
        headers=headers,
    )
    with client.open(request, timeout=10) as response:
        assert response.status == 204
    request = Request(
        origin + "/api/v1/me/",
        data=json.dumps({"confirmation": "delete-account"}).encode(),
        headers=headers,
        method="DELETE",
    )
    with client.open(request, timeout=10) as response:
        assert response.status == 202


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", default="interview-ui:phase12-local")
    parser.add_argument("--backend", default="interview-api:phase12-local")
    parser.add_argument("--data-only", action="store_true")
    parser.add_argument(
        "--recovery", action="store_true", help="Exercise a local encrypted restore and replay."
    )
    args = parser.parse_args()
    work = ROOT / ".runtime"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="phase12-smoke-", dir=work) as temporary:
        path = Path(temporary)
        env, origin, database_url = config(path, args.frontend, args.backend, args.recovery)
        project = f"interview-smoke-{secrets.token_hex(5)}"
        compose = [
            "docker",
            "compose",
            "--project-name",
            project,
            "--env-file",
            env,
            "-f",
            str(ROOT / "deploy/compose.production.yaml"),
        ]
        if args.recovery:
            compose += ["-f", str(storage_override(path)), "--profile", "monitoring"]

        def run(*arguments, **options):
            options.setdefault("check", True)
            return subprocess.run([*compose, *arguments], **options)

        try:
            run("config", "--quiet")
            run("up", "-d", "--wait", "--wait-timeout", "120", "db", "redis")
            if args.data_only:
                run(
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-U",
                    "interview_bootstrap",
                    "-d",
                    "interview",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector') "
                    "OR has_schema_privilege('interview_app','public','CREATE') THEN "
                    "RAISE EXCEPTION 'Database bootstrap verification failed'; END IF; END $$;",
                )
                print("PASS pgvector bootstrap, restricted runtime role, and Redis readiness.")
                return
            run("run", "--rm", "--no-deps", "migrate")
            run("up", "-d", "--wait", "--wait-timeout", "240", "api", "worker", "beat", "frontend")
            client, password = verify_https(run, origin, path)
            verify_parser(run)
            run(
                "exec",
                "-T",
                "api",
                "python",
                "-c",
                (
                    "import os, urllib.request; "
                    "request = urllib.request.Request('http://127.0.0.1:8000/ops/metrics/', "
                    "headers={'Host': 'localhost', 'Authorization': 'Bearer ' "
                    "+ os.environ['OPS_METRICS_TOKEN']}); "
                    "text = urllib.request.urlopen(request, timeout=5).read().decode(); "
                    "assert 'interview_http_request_duration_seconds_count' in text; "
                    "assert 'interview_monthly_budget_usd' in text"
                ),
            )
            run(
                "exec",
                "-T",
                "api",
                "python",
                "manage.py",
                "shell",
                "-c",
                "from apps.common.tasks import infrastructure_probe; "
                "assert infrastructure_probe.delay().get(timeout=25) == {'status': 'ok'}",
            )
            if args.recovery:
                run("up", "-d", "--wait", "--wait-timeout", "60", "storage")
                verify_storage(run)
                activation = (datetime.now(UTC) - timedelta(seconds=1)).strftime("%Y%m%dT%H%M%SZ")
                stamp, archive = encrypted_archive(
                    run, path, env, project, ROOT / "deploy/backup.sh"
                )
                delete_candidate(client, origin, password)
                verify_prometheus(run)
            else:
                archive = run(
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
            run("exec", "-T", "db", "createdb", "-U", "interview_bootstrap", "drill_restore")
            run(
                "exec",
                "-T",
                "db",
                "pg_restore",
                "-U",
                "interview_bootstrap",
                "--no-owner",
                "--no-acl",
                "--exit-on-error",
                "-d",
                "drill_restore",
                input=archive,
            )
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
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM accounts_user "
                "WHERE email='phase12-smoke@example.test') "
                "OR NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector') THEN "
                "RAISE EXCEPTION 'Restore verification failed'; END IF; END $$;",
            )
            if args.recovery:
                verify_replay(run, stamp, activation, database_url)
            print("PASS HTTPS, SPA routing, CSRF/login, Celery, and PostgreSQL dump/restore.")
        except (AssertionError, OSError, subprocess.CalledProcessError):
            run("ps", "--all", check=False)
            for service in ("api", "worker", "parser", "frontend"):
                instance = run("ps", "--all", "-q", service, check=False, capture_output=True)
                if identifier := instance.stdout.decode().strip():
                    subprocess.run(
                        ["docker", "inspect", "--format", "{{json .State.Health}}", identifier],
                        check=False,
                    )
            subprocess.run([*compose, "logs", "--tail", "50"], check=False)
            raise
        finally:
            run("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
