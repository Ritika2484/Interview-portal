"""Check readiness of the container API or its named Celery worker."""

import json
import os
import socket
import sys
from http.client import HTTPConnection


def api_ready():
    connection = HTTPConnection("127.0.0.1", 8000, timeout=7)
    try:
        connection.request("GET", "/health/ready/", headers={"Host": os.environ["APP_HEALTH_HOST"]})
        with connection.getresponse() as response:
            return response.status == 200 and json.load(response) == {"status": "ready"}
    finally:
        connection.close()


def worker_ready():
    from config import celery_app

    name = f"worker@{socket.gethostname()}"
    replies = celery_app.control.ping(destination=[name], timeout=8)
    return any(reply.get(name) == {"ok": "pong"} for reply in replies)


if __name__ == "__main__":
    check = worker_ready if sys.argv[1:] == ["worker"] else api_ready
    raise SystemExit(0 if check() else 1)
