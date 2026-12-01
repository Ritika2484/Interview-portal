"""Check readiness of the container API or its named Celery worker."""

import json
import os
import socket
import sys
from urllib.request import Request, urlopen


def api_ready():
    request = Request(
        "http://127.0.0.1:8000/health/ready/", headers={"Host": os.environ["APP_HEALTH_HOST"]}
    )
    with urlopen(request, timeout=7) as response:
        return json.load(response) == {"status": "ready"}


def worker_ready():
    from config import celery_app

    name = f"worker@{socket.gethostname()}"
    replies = celery_app.control.ping(destination=[name], timeout=8)
    return any(reply.get(name) == {"ok": "pong"} for reply in replies)


if __name__ == "__main__":
    check = worker_ready if sys.argv[1:] == ["worker"] else api_ready
    raise SystemExit(0 if check() else 1)
