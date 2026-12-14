from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional


@dataclass
class Task:
    """Represents a unit of work to be processed by Sentinel workers."""

    id: str  # Unique identifier for this task
    task_type: str
    payload: Dict[str, Any]
    priority: int  # Higher value can represent higher priority
    retries: int  # How many times this task has been retried
    status: str  # Current status: QUEUED, IN_PROGRESS, COMPLETED, or FAILED
    created_at: float
    updated_at: float
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    started_at: Optional[float] = None
    completed_at: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert this Task instance to a plain dictionary."""
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "Task":
        """Create a Task instance from a dictionary of fields."""
        return Task(
            id=data["id"],
            task_type=data.get("task_type", "simulate"),
            payload=data.get("payload", {}),
            priority=data.get("priority", 0),
            retries=data.get("retries", 0),
            status=data.get("status", "QUEUED"),
            created_at=data["created_at"],
            updated_at=data.get("updated_at", data["created_at"]),
            result=data.get("result"),
            error=data.get("error"),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
        )

