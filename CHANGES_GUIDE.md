# Changes guide

This document explains the targeted reliability pass after the first Sentinel version.

## What changed and why

| File | Change | Why it matters |
| --- | --- | --- |
| `common/models.py` | Added sequence, attempts, and next retry time. | Separates total executions from scheduled retries and makes the dashboard truthful. |
| `common/redis_queue.py` | Replaced timestamp/multiplier score with a sequence-based sorted-set member; added `RETRYING`. | Gives strict priority and FIFO ties without depending on timestamp magnitude. |
| `worker/worker.py` | Fixed retry count, logs attempts, saves retry state before sleeping, removes redundant queue-size poll. | Terminal failure is now 3 retries/4 attempts; state is accurate during delay. |
| `main.py` | Exposes the new metadata and retrying stat; permits deliberate retry exhaustion. | API/dashboard clients see the actual lifecycle. |
| `docker-compose.yml` | Added AOF, a named Redis volume, health check, healthy dependencies, configurable ports. | Normal recreation retains Redis data and services start in a safer order. |
| `web/` | Shows retrying counts, attempts, timestamps, result/errors, and demo presets. | Makes interview demonstrations faster and clearer. |
| `tests/test_sentinel.py` | Added FIFO, retry lifecycle, terminal failure, real Redis concurrent dequeue/reconnect checks. | Tests the specific correctness claims the project makes. |
| `README.md` | Rewritten around the final behaviour and limitations. | Avoids claims the implementation cannot support. |
| `INTERVIEW_GUIDE.md` | Added concise speaking notes and question practice. | Keeps preparation within a few focused hours. |

## Important new concepts

- **Lexicographic sorted-set tie-break:** Redis sorts equal scores by member text. Sentinel gives every member score `0`, then puts inverted priority and a zero-padded Redis sequence in that text.
- **Monotonic sequence:** Redis `INCR` returns a unique increasing number. It provides FIFO order without trusting system-clock precision.
- **Retry versus attempt:** `retries` is the number of retries already scheduled (maximum 3). `attempts` counts all executions, including the initial one (maximum 4).
- **RETRYING state:** This task has failed an attempt and is waiting inside a worker's 2/4/8-second backoff. It is not currently in the queue.
- **AOF:** Redis appends write operations to disk. The named Docker volume makes that disk data survive normal container recreation.
- **Health check:** Compose waits until `redis-cli ping` works before launching the API and workers.

## Before and after

| Before | After |
| --- | --- |
| Numeric score mixed a fixed priority multiplier and timestamp | Same score plus deterministic priority/sequence member encoding |
| Equal priorities only approximately FIFO | Equal priorities strictly FIFO while sequence is within Redis's 64-bit range |
| Final failure reported four retries | Final failure correctly reports three retries and four attempts |
| Failed task appeared `RUNNING` during a retry delay | `RETRYING` records error and next-attempt time before sleeping |
| Redis data disappeared on normal container recreation | AOF + named volume retain data, subject to Redis durability limitations |
| Dashboard hid timestamps/attempts and lacked demos | Dashboard shows lifecycle details and loads preset scenarios |

## Execution flow to remember

1. API validates a request and creates a `Task` with zero retries/attempts.
2. Redis issues a sequence; a transaction saves task state and the queue member.
3. A worker uses atomic `ZPOPMIN`, then saves `RUNNING` and increments attempts.
4. Handler success stores result and `COMPLETED`.
5. Handler failure either saves `RETRYING`, sleeps, and requeues—or saves `FAILED` if all retries were used.

## Concepts worth revising

Redis sorted sets, `INCR`, `ZPOPMIN`, transactions/pipelines, AOF persistence, Docker volumes, health checks, producer/consumer queues, idempotency, at-least-once delivery, and priority starvation.
