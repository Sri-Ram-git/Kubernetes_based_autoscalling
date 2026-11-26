"""Gunicorn hooks for prometheus_client multiprocess mode."""
from prometheus_client import multiprocess


def child_exit(server, worker):
    # Drop live gauges of exited workers so they are not aggregated any more.
    multiprocess.mark_process_dead(worker.pid)
