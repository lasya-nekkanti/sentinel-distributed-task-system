# Sentinel — Distributed Task System

Sentinel is a small, inspectable background-task system. Clients submit a safe, bounded task to FastAPI; Redis stores queue state; Python workers execute it later; and a vanilla-JavaScript dashboard shows the real state. It favours readable trade-offs over production-grade complexity.

## Problem and use cases

HTTP handlers should return quickly instead of doing slow work inline. Sentinel demonstrates this producer/consumer split for text analysis, bounded prime calculations, hashing, and simulated work—the same shape used by report generation, notifications, and data processing.

## Technology stack

- Python 3.10, FastAPI, Pydantic, Uvicorn
- Redis 7: sorted set, strings, hashes, transactions, AOF persistence
- Docker Compose and scalable worker containers
- Plain HTML, CSS, and JavaScript with HTTP polling

## Architecture

```mermaid
flowchart LR
    C[Browser / API client] -->|HTTP| A[FastAPI API + dashboard]
    A -->|transaction: task + queue entry| R[(Redis)]
    R -->|ZPOPMIN| W1[Worker 1]
    R -->|ZPOPMIN| W2[Worker N]
    W1 -->|state/result| R
    W2 -->|state/result| R
    R --- V[(Named Docker volume + AOF)]
```

## Task lifecycle and execution flow

```mermaid
stateDiagram-v2
    [*] --> QUEUED: API validates and enqueues
    QUEUED --> RUNNING: worker atomically pops task
    RUNNING --> COMPLETED: handler returns result
    RUNNING --> RETRYING: handler fails, retries remain
    RETRYING --> QUEUED: blocking delay completes
    RUNNING --> FAILED: final attempt fails
```

1. `POST /submit-task` validates task type, payload, and priority.
2. Redis assigns a sequence. A transaction stores the task record, status index, queue member, and recent index.
3. A worker calls atomic `ZPOPMIN`, marks it `RUNNING`, and invokes a known handler.
4. It stores `COMPLETED` plus a result, or stores `RETRYING`, waits 2/4/8 seconds, and requeues it.
5. The initial attempt plus three failed retries results in `FAILED`, `retries: 3`, and `attempts: 4`.

## Redis data structures

| Key | Type | Purpose |
| --- | --- | --- |
| `sentinel:task_queue` | Sorted set | Pending members; all use score `0`, with ordering encoded in member text. |
| `sentinel:task_sequence` | String integer | `INCR` counter used as the FIFO sequence. |
| `sentinel:task:<id>` | String JSON | Full task input, state, result, error, and timestamps. |
| `sentinel:task_status` | Hash | Task ID → current status for dashboard counts. |
| `sentinel:recent_tasks` | Sorted set | Task ID by creation timestamp for the recent list. |

## Priority scheduling

Priorities range from 0 to 10. Each new task gets a Redis `INCR` sequence and a queue member:

```text
{10 - priority, two digits}:{sequence, 19 digits}:{task_id}
```

Priority 10 starts with `00`, which sorts before priority 5 (`05`). For equal priority, the older zero-padded sequence sorts first. Redis `ZPOPMIN` atomically removes the smallest member, so workers cannot remove the same entry. Strict priority can starve low-priority tasks if high-priority work keeps arriving.

## Supported tasks

| Type | Payload | Result |
| --- | --- | --- |
| `text_analysis` | `{"text": "..."}` | Word count, character count, word frequency |
| `prime_numbers` | `{"start": 2, "end": 50}` | Bounded prime list and count |
| `sha256` | `{"text": "..."}` | SHA-256 digest |
| `simulate` | `{"duration_seconds": 1, "failures_before_success": 0}` | Deterministic retry demo |

Text is limited to 10,000 characters. Prime ranges are within 0–100,000 and at most 20,000 values. Simulation duration is 0–5 seconds; `failures_before_success: 4` deliberately exhausts all retries.

## API

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/submit-task` | Validate and queue a task (`201 Created`) |
| `GET` | `/tasks/{task_id}` | Read one task, including timestamps, result, and error (`404` if absent) |
| `GET` | `/tasks/recent?limit=20` | Read 1–100 newest tasks |
| `GET` | `/stats` | Total, queued, running, retrying, completed, and failed counts |

```bash
curl -X POST http://localhost:8000/submit-task \
  -H 'content-type: application/json' \
  -d '{"task_type":"text_analysis","payload":{"text":"Hello Sentinel hello"},"priority":7}'
```

## Run and scale

Prerequisites: Docker Desktop and Docker Compose.

```bash
cd /Users/lasya/Downloads/sentinel
docker compose up --build
```

Open [http://localhost:8000](http://localhost:8000) and [http://localhost:8000/docs](http://localhost:8000/docs). If 8000 is occupied:

```bash
API_PORT=8001 docker compose up --build
```

Scale to three workers:

```bash
docker compose up --build --scale worker=3
docker compose ps
```

Stop with `Ctrl+C`, then `docker compose down`.

## Dashboard demonstrations

Preset buttons provide a **Success**, **Retry then succeed**, **Exhaust retries**, and **High priority** scenario. For the priority demo, submit a low-priority task first, then submit the high-priority preset before workers take work; the high-priority item is selected first.

## Persistence and startup

Redis uses AOF (`appendonly yes`, `appendfsync everysec`) and named volume `sentinel_redis_data`. Task records and queue data survive normal Redis container stop/recreation while the volume remains. API and workers wait for Redis health checks.

Manual persistence demonstration:

```bash
docker compose stop redis
docker compose up -d redis
curl http://localhost:8000/tasks/<task-id>
```

## Testing

The standard-library suite has fake-Redis unit tests plus opt-in real Redis tests. The latter use DB 15 and clear only that database.

```bash
docker compose up -d redis
docker compose run --rm -e SENTINEL_RUN_REDIS_TESTS=1 api python3 -m unittest discover -s tests -v
```

The integration tests cover concurrent unique dequeue and data after Redis client reconnection. The manual Compose check above verifies the named-volume/AOF recreation behaviour.

## Folder structure

```text
main.py                 FastAPI routes, Pydantic models, dashboard serving
common/models.py        Serializable Task record
common/redis_queue.py   Redis keys, queue ordering, state persistence
common/task_handlers.py Four safe task handlers
worker/worker.py        Polling loop and retry policy
web/                    Dashboard HTML, CSS, JavaScript
tests/                  unittest unit and Redis integration checks
docker-compose.yml      Services, AOF volume, health checks, scaling
```

## Known limitations

- A worker crash after `ZPOPMIN` can lose a task; there is no worker-crash recovery.
- Sentinel does not guarantee at-least-once or exactly-once delivery.
- Blocking retries reduce individual worker throughput.
- Redis is a single point of failure. AOF/local volume improve durability, not high availability.
- `appendfsync everysec` can lose roughly the latest second of writes during abrupt host failure.
- Strict priority can starve low-priority tasks.
- There is no production-grade authentication, rate limiting, cleanup policy, or result expiry.

Future improvements, only if requirements justify their complexity: processing leases, delayed retries, idempotency keys, TTLs, and Redis replication.
