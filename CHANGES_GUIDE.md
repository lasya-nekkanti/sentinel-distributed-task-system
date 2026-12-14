# Sentinel changes guide

This guide explains the upgrade in interview-friendly terms.

## Files changed or added

| File | Change and reason |
| --- | --- |
| `main.py` | Reworked the FastAPI API: validates supported tasks, serves the dashboard, and exposes task and recent-task queries. |
| `api/main.py` | Added a compatibility import so the API location is no longer an empty, confusing file. |
| `common/models.py` | Expanded `Task` from a queue message into a persisted task record with type, timestamps, retries, result, and error. |
| `common/redis_queue.py` | Stores task records in Redis, atomically creates new tasks, and provides queue/status/result helpers. |
| `common/task_handlers.py` | Added a small registry of safe task functions. |
| `worker/worker.py` | Replaced random simulation with real handler execution and deterministic retries. |
| `docker-compose.yml` | Removed the worker `container_name`, allowing `--scale worker=N`. |
| `web/` | Added the FastAPI-served dashboard markup, styles, and browser code. |
| `tests/test_sentinel.py` | Added understandable tests using a tiny in-memory Redis double. |
| `README.md` | Corrected claims and documented setup, API, examples, scaling, and limitations. |
| `CHANGES_GUIDE.md` | This change-by-change learning guide. |

## New concepts in plain language

- **Task handler registry:** a dictionary from a safe name such as `sha256` to a Python function. This is safer and easier to explain than accepting code from clients.
- **Redis sorted set:** stores each task ID with a numeric score. Sentinel makes higher priorities have lower scores so `ZPOPMIN` selects them first.
- **Redis transaction:** `pipeline(transaction=True)` groups initial queue and state writes. Redis runs that group together, so a visible new queue item has its state record.
- **Pydantic validation:** FastAPI converts JSON into `SubmitTaskRequest`; the model rejects unsupported names, unsafe payload shapes, and expensive ranges before a worker sees them.
- **Polling:** the browser calls `/stats` and `/tasks/recent` every three seconds. It is simple to follow and avoids a WebSocket dependency.

## Important functions and flow

1. `submit_task` in `main.py` creates a `Task` and calls `enqueue_task(..., is_new=True)`.
2. `enqueue_task` in `common/redis_queue.py` runs a Redis transaction that writes the queue entry, task JSON, status index, and recent index.
3. `worker_loop` pulls the next priority task with `dequeue_task`.
4. `process_task` marks it `RUNNING`, calls `execute_handler`, then saves `COMPLETED` plus the result—or applies a retry/failure transition.
5. The dashboard reads `/stats`, `/tasks/recent`, and `/tasks/{id}`; it never invents its own statistics.

## Before and after

| Before | After |
| --- | --- |
| Queue member contained whole task JSON | Queue contains ID; Redis has one current task record per ID |
| Random success/failure simulation only | Four named, safe task types with real results |
| Status string only | Status, result, error, retries, and timings are retained |
| Submission could write queue then status separately | Initial writes use one Redis transaction |
| No task lookup or UI | Lookup, bounded recent list, and dashboard |
| Fixed worker container name blocked scaling | Worker replicas can be created by Compose |
| README claimed delivery/crash safety | README explicitly describes what is and is not guaranteed |

## Interview questions to practise

1. Why does a Redis sorted set fit a priority queue, and what determines FIFO order here?
2. What does the Redis transaction make atomic, and what failure window remains?
3. Why is `ZPOPMIN` alone insufficient for worker-crash recovery?
4. Why does the handler registry improve safety compared with accepting a command or Python expression?
5. What does a retry count mean? Why does this implementation block a worker during backoff?
6. How would you add stronger recovery without over-engineering the first version?
7. Why poll the API instead of using WebSockets for this dashboard?
8. How does removing `container_name` enable `docker compose --scale`?
