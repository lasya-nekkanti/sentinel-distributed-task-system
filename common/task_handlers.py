"""Safe, bounded task handlers used by workers."""
from collections import Counter
from hashlib import sha256
import re
import time
from typing import Any, Callable, Dict


class TaskExecutionError(Exception):
    """A predictable failure that should use Sentinel's retry path."""


def text_analysis(payload: Dict[str, Any], retries: int) -> Dict[str, Any]:
    text = payload["text"]
    words = re.findall(r"\b[\w'-]+\b", text.lower())
    return {"word_count": len(words), "character_count": len(text), "word_frequency": dict(Counter(words))}


def prime_numbers(payload: Dict[str, Any], retries: int) -> Dict[str, Any]:
    start, end = payload["start"], payload["end"]
    primes = [number for number in range(max(2, start), end + 1) if all(number % divisor for divisor in range(2, int(number**0.5) + 1))]
    return {"start": start, "end": end, "count": len(primes), "primes": primes}


def sha256_hash(payload: Dict[str, Any], retries: int) -> Dict[str, Any]:
    return {"sha256": sha256(payload["text"].encode("utf-8")).hexdigest()}


def simulate(payload: Dict[str, Any], retries: int) -> Dict[str, Any]:
    """A deterministic demo workload; failures_before_success=4 exhausts retries."""
    duration = payload.get("duration_seconds", 1)
    time.sleep(duration)
    if retries < payload.get("failures_before_success", 0):
        raise TaskExecutionError("Simulated workload requested a retry.")
    return {"message": payload.get("message", "Simulated workload completed."), "duration_seconds": duration}


HANDLERS: Dict[str, Callable[[Dict[str, Any], int], Dict[str, Any]]] = {"text_analysis": text_analysis, "prime_numbers": prime_numbers, "sha256": sha256_hash, "simulate": simulate}


def execute_handler(task_type: str, payload: Dict[str, Any], retries: int) -> Dict[str, Any]:
    return HANDLERS[task_type](payload, retries)
