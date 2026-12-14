# Sentinel interview guide

## 30-second explanation

“Sentinel is a Dockerized Python background-task system. A FastAPI service validates and queues bounded tasks in Redis, while scalable worker containers atomically take the highest-priority task and save its result. I implemented deterministic priority/FIFO ordering, visible retry states, Redis AOF persistence, and a simple dashboard so I could demonstrate the flow end to end.”

## Two-minute explanation

“I built Sentinel to understand the boundary between a web API and long-running work. The API is a producer: it validates one of four safe task types and stores a task record in Redis. Workers are consumers. They use Redis `ZPOPMIN`, which atomically removes one queue item, so multiple workers do not take the same pending item.

For scheduling, I did not combine a timestamp and priority into one score. Every task gets a Redis `INCR` sequence. The sorted-set member contains inverted priority, then that zero-padded sequence. Because all scores are equal, Redis lexicographically picks high priority first and FIFO within equal priority.

The worker records attempts separately from retries. A first failure creates `RETRYING`, saves the error and next retry time, waits 2, 4, or 8 seconds, then requeues. After three retries, the fourth failed execution is terminal. Redis uses AOF and a named Docker volume for normal restart durability, but I clearly document that this is not worker-crash recovery or guaranteed delivery.”

## Why build it

- Practise API validation, background execution, persistence, Docker networking, and concurrent consumers.
- Learn to state distributed-system limitations honestly instead of claiming reliability that is not implemented.
- Have a project where every component can be explained from source in 2–3 hours.

## Chronological development story

1. Create FastAPI producer, Redis queue, and one Python consumer.
2. Add safe handlers and Pydantic input bounds.
3. Persist task records/results and show them in a dashboard.
4. Add atomic submission and worker scaling.
5. Replace timestamp-priority math with sequence-based strict ordering.
6. Correct retry semantics and add explicit retry state.
7. Add AOF/volume/health checks, tests, and honest documentation.

## Components and responsibilities

| Component | Responsibility |
| --- | --- |
| `main.py` | HTTP routes, validation, response models, dashboard/static serving |
| `common/models.py` | Serializable task state shared by API and workers |
| `common/redis_queue.py` | Redis keys, ordering, atomic persistence, state transitions |
| `common/task_handlers.py` | Four bounded functions; no arbitrary code execution |
| `worker/worker.py` | Poll loop, handler invocation, backoff and failure decisions |
| `web/` | Polling dashboard and demo presets |
| Compose | Container network, Redis persistence, health dependencies, scaling |

## Important functions

- `enqueue_task`: assigns a sequence for new work and atomically saves task state plus queue entry.
- `_queue_member`: builds the priority/FIFO sort key.
- `dequeue_task`: atomic `ZPOPMIN` plus task-record lookup.
- `process_task`: one execution attempt and retry/terminal-failure decision.
- `mark_task_retrying`: saves error/status before the worker blocks.
- `execute_handler`: dispatches a known handler by name.

## Redis commands used

| Command | Use |
| --- | --- |
| `INCR` | Generate a unique increasing FIFO sequence. |
| `ZADD` | Add pending queue member and recent-task ID. |
| `ZPOPMIN` | Atomically take the next priority/FIFO member. |
| `ZCARD` | Count pending queue members. |
| `ZREVRANGE` | Read newest task IDs. |
| `SET` / `GET` | Store/read complete task JSON. |
| `HSET` / `HVALS` | Maintain and count task statuses. |
| `MULTI` / `EXEC` via pipeline | Atomically save task state and queue insertion. |

## Concurrency and atomicity

- `ZPOPMIN` means two workers cannot pop the same queue member.
- The creation transaction prevents a queued task from lacking its state record.
- `INCR` sequences are globally increasing. A failed submission can leave a harmless missing number.
- This is not a claim/ack system: a crash after pop can lose a task. Do not say the system guarantees at-least-once delivery.

## Docker and networking

Compose gives services DNS names such as `redis`. API/worker use `REDIS_HOST=redis`, not `localhost`. `depends_on: service_healthy` delays startup until Redis answers `PING`. The named volume stores `/data`; `--scale worker=3` creates three consumers without a fixed worker container name.

## Fundamentals to prepare

- Backend: HTTP status codes, request validation, background work, idempotency.
- Database/cache: key design, sorted sets, persistence vs availability, transactions.
- Operating systems: process/container lifecycle, blocking sleeps, logs, environment variables.
- Distributed systems: races, atomic operations, delivery guarantees, single points of failure, starvation.

## Common questions and concise answers

**Why Redis sorted sets?** They give an ordered shared queue and atomic pop with very little code.

**Why sequence instead of a timestamp?** Clock precision and a fixed multiplier do not give a robust strict ordering. `INCR` gives a unique order from Redis itself.

**What is the retry policy?** Initial attempt, then at most three retries with 2, 4, and 8 seconds of blocking backoff.

**Why separate attempts and retries?** Four total failures contain three retry decisions; keeping both fields avoids off-by-one reporting.

**Why is RETRYING needed?** During a delay the task is not queued or executing; the state makes that visible.

**Does AOF guarantee no loss?** No. It improves normal restart durability, but `everysec` can lose recent writes on abrupt failure and Redis remains one node.

**How would you improve worker-crash recovery?** Add a processing/lease or visibility-timeout design and idempotency. I left it out because it changes complexity and semantics.

## Scenario questions

**Two workers dequeue simultaneously:** Redis serializes `ZPOPMIN`; each gets a distinct member.

**High priority work never stops:** low priority work can starve; a fair scheduler or aging policy would be a future change.

**Worker crashes after pop:** task may be lost because it is no longer queued; Sentinel documents this limitation.

**A task fails four times:** it is `FAILED` with `attempts=4`, `retries=3`, and the final error.

## Final revision cheat sheet

- Producer = API; consumers = workers; broker/state = Redis.
- Ordering = inverted priority + Redis sequence + `ZPOPMIN`.
- Atomic submit = Redis transaction; atomic dequeue = `ZPOPMIN`.
- States = QUEUED → RUNNING → COMPLETED, or RUNNING → RETRYING → QUEUED, or FAILED.
- Retry delays = 2, 4, 8 seconds; 4 maximum attempts.
- AOF + volume = restart durability, not availability/recovery.
- Main limitation = no recovery after worker crash post-dequeue.
