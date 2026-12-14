"""Small Redis persistence layer shared by the API and worker."""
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
SEQUENCE_KEY = "sentinel:task_sequence"
TASK_KEY_PREFIX = "sentinel:task:"
MAX_PRIORITY = 10
MAX_SEQUENCE_DIGITS = 19  # Fits Redis INCR's signed 64-bit integer range.

client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB, decode_responses=True)


def _task_key(task_id: str) -> str:
    return f"{TASK_KEY_PREFIX}{task_id}"


def _queue_member(task: Task) -> str:
    """Make lexicographic ordering mean priority first, then FIFO sequence.

    All queue members use score 0. Redis breaks score ties by member text, so
    `ZPOPMIN` selects the lowest inverted-priority prefix and then the oldest
    zero-padded sequence. This avoids mixing timestamps into a numeric score.
    """
    inverted_priority = MAX_PRIORITY - task.priority
    return f"{inverted_priority:02d}:{task.sequence:0{MAX_SEQUENCE_DIGITS}d}:{task.id}"


def _task_id_from_member(member: str) -> str:
    return member.split(":", 2)[2]


def _save_task(pipe, task: Task) -> None:
    pipe.set(_task_key(task.id), json.dumps(task.to_dict()))
    pipe.hset(STATUS_KEY, task.id, task.status)


def enqueue_task(task: Task, *, is_new: bool = False) -> None:
    """Queue a task and persist its state atomically.

    A new task receives one Redis sequence before the transaction. The sequence
    counter can have harmless gaps if a request fails, while the transaction
    keeps the visible queue entry and task record consistent.
    """
    if is_new:
        task.sequence = client.incr(SEQUENCE_KEY)
    task.status = "QUEUED"
    task.next_attempt_at = None
    task.updated_at = time.time()
    with client.pipeline(transaction=True) as pipe:
        pipe.zadd(QUEUE_KEY, {_queue_member(task): 0})
        _save_task(pipe, task)
        if is_new:
            pipe.zadd(RECENT_KEY, {task.id: task.created_at})
        pipe.execute()


def dequeue_task() -> Optional[Task]:
    """Atomically remove the next priority/FIFO member and load its record.

    `ZPOPMIN` means two workers cannot pop the same entry. It is not a durable
    claim/ack protocol: a worker crash after this pop can still lose the task.
    """
    result = client.zpopmin(QUEUE_KEY, count=1)
    if not result:
        return None
    member, _ = result[0]
    return get_task(_task_id_from_member(member))


def get_task(task_id: str) -> Optional[Task]:
    raw_task = client.get(_task_key(task_id))
    return Task.from_dict(json.loads(raw_task)) if raw_task else None


def save_task(task: Task) -> None:
    task.updated_at = time.time()
    with client.pipeline(transaction=True) as pipe:
        _save_task(pipe, task)
        pipe.execute()


def mark_task_running(task: Task) -> None:
    task.status = "RUNNING"
    task.attempts += 1
    task.started_at = task.started_at or time.time()
    save_task(task)


def mark_task_retrying(task: Task, error: str, delay: int) -> None:
    task.status = "RETRYING"
    task.error = error
    task.next_attempt_at = time.time() + delay
    save_task(task)


def mark_task_completed(task: Task, result: dict) -> None:
    task.status = "COMPLETED"
    task.result = result
    task.error = None
    task.next_attempt_at = None
    task.completed_at = time.time()
    save_task(task)


def mark_task_failed(task: Task, error: str) -> None:
    task.status = "FAILED"
    task.error = error
    task.next_attempt_at = None
    task.completed_at = time.time()
    save_task(task)


def get_queue_size() -> int:
    return client.zcard(QUEUE_KEY)


def get_all_status_counts() -> dict:
    counts = {"QUEUED": 0, "RUNNING": 0, "RETRYING": 0, "COMPLETED": 0, "FAILED": 0}
    for status in client.hvals(STATUS_KEY):
        if status in counts:
            counts[status] += 1
    return counts


def get_recent_tasks(limit: int) -> list[Task]:
    task_ids = client.zrevrange(RECENT_KEY, 0, limit - 1)
    return [task for task_id in task_ids if (task := get_task(task_id)) is not None]


def get_stats() -> dict:
    return {"queue_size": get_queue_size(), "status_counts": get_all_status_counts()}
