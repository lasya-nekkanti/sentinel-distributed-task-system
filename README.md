# Sentinel — Redis-backed task queue

Sentinel is a small interview-ready example of asynchronous background work. A client submits one of a few safe tasks to a FastAPI API. Redis holds a priority queue and task records, and one or more Python workers execute the tasks.

It intentionally favours readable code over production-grade distributed-systems machinery.

## Problem statement

Web requests should return quickly even when work takes time. Sentinel separates submission from execution: the API stores work in Redis and workers process it later. It demonstrates validation, priorities, state transitions, retries, Docker Compose, and a small dashboard.

## Architecture

```text
Browser / API client
        | HTTP
        v
FastAPI API + dashboard
        | atomic Redis transaction on submission
        v
Redis: sorted-set queue + task records + status index
        | pop next priority task
        v
Worker 1 / Worker 2 / ... Worker N
        | execute a known handler, save result/status
        +------------------------------> Redis
```

## Technology stack

- Python 3.10, FastAPI, Pydantic
- Redis 7 sorted set and simple Redis transactions
- Python background worker loop
- Docker Compose
- Plain HTML, CSS, and JavaScript dashboard (no frontend build system)

## Features actually implemented

- Priority scheduling: priorities 0–10; a higher number is popped first, with creation time as the tie-breaker.
- Atomic initial storage: one Redis transaction stores the queue member, full task record, status index, and recent-task index.
- Safe task registry: `text_analysis`, `prime_numbers`, `sha256`, and `simulate`.
- Bounded payloads: text is limited to 10,000 characters; prime ranges are limited to 20,000 values within 0–100,000; simulated duration is at most five seconds.
- Task state, retries, timestamps, result, and errors persisted in Redis.
- Dashboard at `http://localhost:8000` with polling every three seconds.
- Simple retry policy: failures are retried up to three times with blocking exponential delays of 2, 4, and 8 seconds.

## Run it

Prerequisites: Docker and Docker Compose.

```bash
docker compose up --build
```

Open the dashboard at `http://localhost:8000`, or OpenAPI at `http://localhost:8000/docs`.

To run checks without Docker (after installing `requirements.txt`):

```bash
python3 -m unittest discover -s tests -v
```

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/submit-task` | Validate and queue a task (returns `201`) |
| `GET` | `/tasks/{task_id}` | Get one task, including status and result (`404` if absent) |
| `GET` | `/tasks/recent?limit=20` | Get 1–100 most recently submitted tasks |
| `GET` | `/stats` | Counts for submitted, queued, running, completed, and failed tasks |

Example text analysis:

```bash
curl -X POST http://localhost:8000/submit-task \
  -H 'content-type: application/json' \
  -d '{"task_type":"text_analysis","payload":{"text":"Hello Sentinel hello"},"priority":7}'
```

Example primes:

```bash
curl -X POST http://localhost:8000/submit-task \
  -H 'content-type: application/json' \
  -d '{"task_type":"prime_numbers","payload":{"start":2,"end":50},"priority":4}'
```

Example deterministic retry demonstration (fails twice, then succeeds):

```json
{"task_type":"simulate","payload":{"duration_seconds":1,"failures_before_success":2},"priority":5}
```

## Scale workers

The worker service has no fixed container name, so Compose can create multiple workers:

```bash
docker compose up --build --scale worker=3
docker compose ps
```

All workers share Redis and compete for the next queue item. One worker processes one task at a time.

## Important limitations

- This project does **not** guarantee at-least-once delivery or worker-crash recovery. `ZPOPMIN` removes a task before the worker records `RUNNING`; a crash after that pop can leave a task stuck or lost.
- A retry waits inside its worker. That worker does no other work during the 2/4/8-second delay, and a crash during that delay can lose the retry.
- Tasks and results stay in Redis forever; there is no expiration, cleanup, persistence configuration, dead-letter queue, authentication, or rate limiting.
- Status counting scans the Redis status hash, which is appropriate for this small demo but not for a very large workload.
- Same-priority FIFO uses timestamps and is practical here, but equal timestamps are not a strict global ordering guarantee.

Possible next steps, after discussing reliability requirements, are an explicit processing list/lease, delayed retry queue, result expiry, and idempotency keys.

## Project structure

```text
common/           shared Task model, Redis operations, and handlers
worker/           polling worker loop and Dockerfile
web/              FastAPI-served dashboard assets
tests/            focused standard-library test suite
main.py           FastAPI routes and validation
docker-compose.yml services and worker scaling configuration
```
