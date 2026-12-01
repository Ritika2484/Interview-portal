"""Start the production web process with a fresh local metrics directory."""

import os
import tempfile

directory = tempfile.mkdtemp(prefix="interview-metrics-")
os.environ["PROMETHEUS_MULTIPROC_DIR"] = directory
os.environ["OPS_MULTIPROCESS_METRICS"] = "true"
os.execvp(
    "gunicorn", ["gunicorn", "--config", "config/gunicorn_settings.py", "config.wsgi:application"]
)
