"""Redis persistence for Sentinel tasks."""
import json
import os
import time
from typing import Optional

import redis

from common.models import Task

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_DB = int(os.getenv("REDIS_DB", 0))
QUEUE_KEY = "sentinel:task_queue"
STATUS_KEY = "sentinel:task_status"
RECENT_KEY = "sentinel:recent_tasks"
TASK_KEY_PREFIX = "sentinel:task:"
client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB, decode_responses=True)


def _task_key(task_id: str) -> str:
    return f"{TASK_KEY_PREFIX}{task_id}"


def _priority_score(priority: int, created_at: float) -> float:
    """Lower scores are popped first: high priority, then earlier creation."""
    return -(priority * 1_000_000) + created_at


def _save_task(pipe, task: Task) -> None:
    pipe.set(_task_key(task.id), json.dumps(task.to_dict()))
    pipe.hset(STATUS_KEY, task.id, task.status)


def enqueue_task(task: Task, *, is_new: bool = False) -> None:
    """Store queue entry and initial/latest state in one Redis transaction."""
    task.status = "QUEUED"
    task.updated_at = time.time()
    task.error = None
    with client.pipeline(transaction=True) as pipe:
        pipe.zadd(QUEUE_KEY, {task.id: _priority_score(task.priority, task.created_at)})
        _save_task(pipe, task)
        if is_new:
            pipe.zadd(RECENT_KEY, {task.id: task.created_at})
        pipe.execute()


def dequeue_task() -> Optional[Task]:
    """Pop one queued ID atomically, then load its record.

    This is not a claim/ack protocol: a crash after the pop can lose a task.
    """
    result = client.zpopmin(QUEUE_KEY, count=1)
    if not result:
        return None
    task_id, _ = result[0]
    return get_task(task_id)


def get_task(task_id: str) -> Optional[Task]:
    raw_task = client.get(_task_key(task_id))
    return Task.from_dict(json.loads(raw_task)) if raw_task else None


def save_task(task: Task) -> None:
    task.updated_at = time.time()
    with client.pipeline(transaction=True) as pipe:
        _save_task(pipe, task)
        pipe.execute()


def mark_task_running(task: Task) -> None:
    task.status, task.started_at = "RUNNING", time.time()
    save_task(task)


def mark_task_completed(task: Task, result: dict) -> None:
    task.status, task.result, task.error, task.completed_at = "COMPLETED", result, None, time.time()
    save_task(task)


def mark_task_failed(task: Task, error: str) -> None:
    task.status, task.error, task.completed_at = "FAILED", error, time.time()
    save_task(task)


def get_queue_size() -> int:
    return client.zcard(QUEUE_KEY)


def get_all_status_counts() -> dict:
    counts = {"QUEUED": 0, "RUNNING": 0, "COMPLETED": 0, "FAILED": 0}
    for status in client.hvals(STATUS_KEY):
        if status in counts:
            counts[status] += 1
    return counts


def get_recent_tasks(limit: int) -> list[Task]:
    task_ids = client.zrevrange(RECENT_KEY, 0, limit - 1)
    return [task for task_id in task_ids if (task := get_task(task_id)) is not None]


def get_stats() -> dict:
    return {"queue_size": get_queue_size(), "status_counts": get_all_status_counts()}
