from __future__ import annotations

import time
from typing import Optional

from common.models import Task
from common.redis_queue import (REDIS_DB, REDIS_HOST, dequeue_task, enqueue_task, get_queue_size,
                                mark_task_completed, mark_task_failed, mark_task_running)
from common.task_handlers import execute_handler

IDLE_SLEEP_SECONDS = 0.5
MAX_RETRIES = 3


def _log(message: str) -> None:
    print(message, flush=True)


def process_task(task: Task) -> None:
    """Execute one safe handler and apply Sentinel's simple retry policy."""
    mark_task_running(task)
    _log(f"[worker] Running {task.task_type} task {task.id} (retry {task.retries})")
    try:
        result = execute_handler(task.task_type, task.payload, task.retries)
        mark_task_completed(task, result)
        _log(f"[worker] Completed task {task.id}")
    except Exception as exc:
        task.retries += 1
        error = f"{type(exc).__name__}: {exc}"
        if task.retries > MAX_RETRIES:
            mark_task_failed(task, error)
            _log(f"[worker] Failed task {task.id} after {MAX_RETRIES} retries")
            return
        delay = 2 ** task.retries
        _log(f"[worker] Retrying task {task.id} in {delay}s ({error})")
        time.sleep(delay)
        enqueue_task(task)


def worker_loop() -> None:
    _log("[worker] Worker started")
    _log(f"[worker] Redis connection host={REDIS_HOST} db={REDIS_DB}")
    try:
        while True:
            if get_queue_size() == 0:
                time.sleep(IDLE_SLEEP_SECONDS)
                continue
            task: Optional[Task] = dequeue_task()
            if task is not None:
                process_task(task)
    except KeyboardInterrupt:
        _log("[worker] Received shutdown signal. Exiting worker loop.")


if __name__ == "__main__":
    worker_loop()
