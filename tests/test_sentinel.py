import asyncio
import unittest
from unittest.mock import patch

from pydantic import ValidationError

import main
from common.models import Task
from common import redis_queue
from common.task_handlers import TaskExecutionError, execute_handler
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
    def __init__(self): self.values, self.hashes, self.sorted_sets = {}, {}, {}
    def pipeline(self, transaction=True): return FakePipeline(self)
    def set(self, key, value): self.values[key] = value
    def get(self, key): return self.values.get(key)
    def hset(self, key, field, value): self.hashes.setdefault(key, {})[field] = value
    def hvals(self, key): return list(self.hashes.get(key, {}).values())
    def zadd(self, key, values): self.sorted_sets.setdefault(key, {}).update(values)
    def zpopmin(self, key, count=1):
        entries = self.sorted_sets.get(key, {})
        picked = sorted(entries.items(), key=lambda item: item[1])[:count]
        for member, _ in picked: del entries[member]
        return picked
    def zcard(self, key): return len(self.sorted_sets.get(key, {}))
    def zrevrange(self, key, start, end):
        items = sorted(self.sorted_sets.get(key, {}).items(), key=lambda item: item[1], reverse=True)
        return [member for member, _ in items[start:end + 1]]


def task(task_id="one", task_type="simulate", payload=None, priority=0):
    return Task(task_id, task_type, payload or {"duration_seconds": 0}, priority, 0,
                "QUEUED", 100.0, 100.0)


class SentinelTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRedis()
        self.client_patch = patch.object(redis_queue, "client", self.fake)
        self.client_patch.start()

    def tearDown(self): self.client_patch.stop()

    def test_task_validation_rejects_unbounded_prime_range(self):
        with self.assertRaises(ValidationError):
            main.SubmitTaskRequest(task_type="prime_numbers", payload={"start": 0, "end": 100_001})

    def test_priority_ordering_pops_higher_priority_first(self):
        redis_queue.enqueue_task(task("low", priority=1), is_new=True)
        redis_queue.enqueue_task(task("high", priority=9), is_new=True)
        self.assertEqual(redis_queue.dequeue_task().id, "high")
        self.assertEqual(redis_queue.dequeue_task().id, "low")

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
        self.assertEqual(stored.status, "COMPLETED")
        self.assertEqual(stored.result, {"sha256": "value"})

    def test_retry_requeues_a_failed_task(self):
        submitted = task("retry", "simulate", {"duration_seconds": 0, "failures_before_success": 1})
        events = []
        with patch.object(worker, "mark_task_running", lambda value: events.append("running")), \
             patch.object(worker, "enqueue_task", lambda value: events.append(("queued", value.retries))), \
             patch.object(worker.time, "sleep", lambda _: None):
            worker.process_task(submitted)
        self.assertEqual(events, ["running", ("queued", 1)])

    def test_individual_task_endpoint_returns_result(self):
        completed = task("api-result", "sha256", {"text": "hello"})
        completed.status, completed.result = "COMPLETED", {"sha256": "value"}
        with patch.object(main, "get_task", return_value=completed):
            response = asyncio.run(main.read_task("api-result"))
        self.assertEqual(response.result, {"sha256": "value"})


if __name__ == "__main__":
    unittest.main()
