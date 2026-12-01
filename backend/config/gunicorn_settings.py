from prometheus_client import multiprocess

bind = "0.0.0.0:8000"
workers = 2
threads = 2
timeout = 65
graceful_timeout = 30
accesslog = None
errorlog = "-"
capture_output = True


def child_exit(server, worker):
    multiprocess.mark_process_dead(worker.pid)
