import asyncio
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import redis
from pydantic import ValidationError

import main
from common import redis_queue
from common.models import Task
from common.task_handlers import execute_handler
import worker.worker as worker


class FakePipeline:
    def __init__(self, client):
        self.client, self.commands = client, []

    def __enter__(self): return self
    def __exit__(self, *args): return False
    def set(self, *args): self.commands.append(("set", args)); return self
    def hset(self, *args): self.commands.append(("hset", args)); return self
    def zadd(self, *args): self.commands.append(("zadd", args)); return self
    def execute(self):
        for name, args in self.commands:
            getattr(self.client, name)(*args)


class FakeRedis:
    def __init__(self): self.values, self.hashes, self.sorted_sets, self.counter = {}, {}, {}, 0
    def pipeline(self, transaction=True): return FakePipeline(self)
    def incr(self, key): self.counter += 1; return self.counter
    def set(self, key, value): self.values[key] = value
    def get(self, key): return self.values.get(key)
    def hset(self, key, field, value): self.hashes.setdefault(key, {})[field] = value
    def hvals(self, key): return list(self.hashes.get(key, {}).values())
    def zadd(self, key, values): self.sorted_sets.setdefault(key, {}).update(values)
    def zpopmin(self, key, count=1):
        entries = self.sorted_sets.get(key, {})
        picked = sorted(entries.items(), key=lambda item: (item[1], item[0]))[:count]
        for member, _ in picked: del entries[member]
        return picked
    def zcard(self, key): return len(self.sorted_sets.get(key, {}))
    def zrevrange(self, key, start, end):
        items = sorted(self.sorted_sets.get(key, {}).items(), key=lambda item: item[1], reverse=True)
        return [member for member, _ in items[start:end + 1]]


def task(task_id="one", task_type="simulate", payload=None, priority=0):
    return Task(id=task_id, task_type=task_type, payload=payload or {"duration_seconds": 0},
                priority=priority, sequence=0, retries=0, attempts=0, status="QUEUED",
                created_at=100.0, updated_at=100.0)


class SentinelTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRedis()
        self.client_patch = patch.object(redis_queue, "client", self.fake)
        self.client_patch.start()

    def tearDown(self): self.client_patch.stop()

    def test_task_validation_rejects_unbounded_prime_range(self):
        with self.assertRaises(ValidationError):
            main.SubmitTaskRequest(task_type="prime_numbers", payload={"start": 0, "end": 100_001})

    def test_strict_priority_ordering(self):
        redis_queue.enqueue_task(task("low", priority=1), is_new=True)
        redis_queue.enqueue_task(task("high", priority=9), is_new=True)
        self.assertEqual(redis_queue.dequeue_task().id, "high")
        self.assertEqual(redis_queue.dequeue_task().id, "low")

    def test_equal_priority_is_fifo_by_redis_sequence(self):
        redis_queue.enqueue_task(task("first", priority=5), is_new=True)
        redis_queue.enqueue_task(task("second", priority=5), is_new=True)
        self.assertEqual(redis_queue.dequeue_task().id, "first")
        self.assertEqual(redis_queue.dequeue_task().id, "second")

    def test_task_handlers_return_expected_results(self):
        analysis = execute_handler("text_analysis", {"text": "Hello hello world"}, 0)
        self.assertEqual(analysis["word_frequency"]["hello"], 2)
        self.assertEqual(execute_handler("prime_numbers", {"start": 2, "end": 10}, 0)["primes"], [2, 3, 5, 7])
        self.assertEqual(execute_handler("sha256", {"text": "hello"}, 0)["sha256"],
                         "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824")

    def test_status_transition_and_result_retrieval(self):
        submitted = task("result", "sha256", {"text": "hello"})
        redis_queue.enqueue_task(submitted, is_new=True)
        claimed = redis_queue.dequeue_task()
        redis_queue.mark_task_running(claimed)
        redis_queue.mark_task_completed(claimed, {"sha256": "value"})
        stored = redis_queue.get_task("result")
        self.assertEqual((stored.status, stored.attempts, stored.result), ("COMPLETED", 1, {"sha256": "value"}))

    def test_temporary_failure_retries_then_completes(self):
        submitted = task("retry", "simulate", {"duration_seconds": 0, "failures_before_success": 1})
        redis_queue.enqueue_task(submitted, is_new=True)
        retry_states = []

        def observe_retry_delay(_):
            stored = redis_queue.get_task("retry")
            retry_states.append((stored.status, stored.retries, stored.error, stored.next_attempt_at))

        with patch.object(worker.time, "sleep", observe_retry_delay):
            worker.process_task(redis_queue.dequeue_task())
            waiting = redis_queue.get_task("retry")
            self.assertEqual((waiting.status, waiting.retries, waiting.attempts), ("QUEUED", 1, 1))
            self.assertIn("Simulated workload", waiting.error)
            worker.process_task(redis_queue.dequeue_task())
        self.assertEqual(retry_states[0][:2], ("RETRYING", 1))
        self.assertIsNotNone(retry_states[0][3])
        completed = redis_queue.get_task("retry")
        self.assertEqual((completed.status, completed.retries, completed.attempts), ("COMPLETED", 1, 2))

    def test_permanent_failure_has_three_retries_and_four_attempts(self):
        submitted = task("permanent", "simulate", {"duration_seconds": 0, "failures_before_success": 4})
        redis_queue.enqueue_task(submitted, is_new=True)
        with patch.object(worker.time, "sleep", lambda _: None):
            for _ in range(4):
                worker.process_task(redis_queue.dequeue_task())
        failed = redis_queue.get_task("permanent")
        self.assertEqual((failed.status, failed.retries, failed.attempts), ("FAILED", 3, 4))
        self.assertIsNotNone(failed.completed_at)

    def test_individual_task_endpoint_returns_result(self):
        completed = task("api-result", "sha256", {"text": "hello"})
        completed.status, completed.result = "COMPLETED", {"sha256": "value"}
        with patch.object(main, "get_task", return_value=completed):
            response = asyncio.run(main.read_task("api-result"))
        self.assertEqual(response.result, {"sha256": "value"})


@unittest.skipUnless(os.getenv("SENTINEL_RUN_REDIS_TESTS") == "1", "Set SENTINEL_RUN_REDIS_TESTS=1 with Redis available")
class RealRedisQueueTests(unittest.TestCase):
    """Integration checks run against Redis DB 15, never the application's DB 0."""
    def setUp(self):
        self.real = redis.Redis(host=os.getenv("REDIS_HOST", "localhost"), port=int(os.getenv("REDIS_PORT", 6379)),
                                db=15, decode_responses=True)
        self.real.ping()
        self.real.flushdb()
        self.client_patch = patch.object(redis_queue, "client", self.real)
        self.client_patch.start()

    def tearDown(self):
        self.client_patch.stop()
        self.real.flushdb()

    def test_concurrent_dequeues_are_unique(self):
        task_ids = [f"task-{number}" for number in range(12)]
        for task_id in task_ids:
            redis_queue.enqueue_task(task(task_id, priority=5), is_new=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            claimed = list(pool.map(lambda _: redis_queue.dequeue_task(), task_ids))
        self.assertEqual({item.id for item in claimed}, set(task_ids))
        self.assertEqual(redis_queue.get_queue_size(), 0)

    def test_task_record_survives_a_redis_client_reconnection(self):
        redis_queue.enqueue_task(task("durable", priority=6), is_new=True)
        reconnected = redis.Redis(host=os.getenv("REDIS_HOST", "localhost"), port=int(os.getenv("REDIS_PORT", 6379)),
                                  db=15, decode_responses=True)
        self.assertIsNotNone(reconnected.get("sentinel:task:durable"))
        self.assertEqual(reconnected.zcard(redis_queue.QUEUE_KEY), 1)


if __name__ == "__main__":
    unittest.main()
