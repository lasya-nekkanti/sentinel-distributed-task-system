from __future__ import annotations

import time

import redis

from common.models import Task
from common.redis_queue import (REDIS_DB, REDIS_HOST, dequeue_task, enqueue_task,
                                mark_task_completed, mark_task_failed, mark_task_retrying,
                                mark_task_running)
from common.task_handlers import execute_handler

IDLE_SLEEP_SECONDS = 0.5
MAX_RETRIES = 3


def _log(message: str) -> None:
    print(message, flush=True)


def process_task(task: Task) -> None:
    """Run one attempt; `retries` excludes the initial attempt."""
    mark_task_running(task)
    _log(f"[worker] Running {task.task_type} task {task.id}: attempt {task.attempts}")
    try:
        result = execute_handler(task.task_type, task.payload, task.retries)
        mark_task_completed(task, result)
        _log(f"[worker] Completed task {task.id}")
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if task.retries >= MAX_RETRIES:
            mark_task_failed(task, error)
            _log(f"[worker] Failed task {task.id} after {task.attempts} attempts and {task.retries} retries")
            return
        task.retries += 1
        delay = 2 ** task.retries
        mark_task_retrying(task, error, delay)
        _log(f"[worker] Task {task.id} retry {task.retries}/{MAX_RETRIES} in {delay}s ({error})")
        time.sleep(delay)
        enqueue_task(task)
        _log(f"[worker] Requeued task {task.id} for attempt {task.attempts + 1}")


def worker_loop() -> None:
    _log("[worker] Worker started")
    _log(f"[worker] Redis connection host={REDIS_HOST} db={REDIS_DB}")
    try:
        while True:
            try:
                task = dequeue_task()
                if task is not None:
                    process_task(task)
                else:
                    time.sleep(IDLE_SLEEP_SECONDS)
            except redis.RedisError as exc:
                _log(f"[worker] Redis error: {exc}. Retrying poll in {IDLE_SLEEP_SECONDS}s.")
                time.sleep(IDLE_SLEEP_SECONDS)
    except KeyboardInterrupt:
        _log("[worker] Received shutdown signal. Exiting worker loop.")


if __name__ == "__main__":
    worker_loop()
