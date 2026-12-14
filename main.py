from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from common.models import Task
from common.redis_queue import REDIS_DB, REDIS_HOST, REDIS_PORT, enqueue_task, get_recent_tasks, get_stats, get_task

app = FastAPI(title="Sentinel Task API", version="1.0.0")
WEB_DIR = Path(__file__).parent / "web"
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.on_event("startup")
async def log_redis_config() -> None:
    print(f"[api] Redis connection host={REDIS_HOST} port={REDIS_PORT} db={REDIS_DB}", flush=True)


class SubmitTaskRequest(BaseModel):
    """Only known, deliberately bounded task inputs are accepted."""
    task_type: Literal["text_analysis", "prime_numbers", "sha256", "simulate"]
    payload: Dict[str, Any]
    priority: int = Field(default=0, ge=0, le=10)

    @model_validator(mode="after")
    def validate_payload(self) -> "SubmitTaskRequest":
        payload = self.payload
        if self.task_type in {"text_analysis", "sha256"}:
            text = payload.get("text")
            if not isinstance(text, str) or not text:
                raise ValueError("payload.text must be a non-empty string")
            if len(text) > 10_000:
                raise ValueError("payload.text must be at most 10,000 characters")
        elif self.task_type == "prime_numbers":
            start, end = payload.get("start"), payload.get("end")
            if type(start) is not int or type(end) is not int:
                raise ValueError("payload.start and payload.end must be integers")
            if start < 0 or end < start or end > 100_000 or end - start > 20_000:
                raise ValueError("prime range must be ordered, 0..100,000, and at most 20,000 numbers")
        else:
            duration = payload.get("duration_seconds", 1)
            failures = payload.get("failures_before_success", 0)
            if type(duration) not in {int, float} or not 0 <= duration <= 5:
                raise ValueError("duration_seconds must be a number from 0 to 5")
            if type(failures) is not int or not 0 <= failures <= 4:
                raise ValueError("failures_before_success must be an integer from 0 to 4")
            if "message" in payload and (not isinstance(payload["message"], str) or len(payload["message"]) > 200):
                raise ValueError("message must be a string of at most 200 characters")
        return self


class SubmitTaskResponse(BaseModel):
    task_id: str
    status: str


class TaskResponse(BaseModel):
    id: str
    task_type: str
    payload: Dict[str, Any]
    priority: int
    sequence: int
    retries: int
    attempts: int
    status: str
    created_at: float
    updated_at: float
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    next_attempt_at: Optional[float] = None


class StatsResponse(BaseModel):
    total_submitted: int
    queued: int
    running: int
    retrying: int
    completed: int
    failed: int
    tasks_in_queue: int
    total_tasks_submitted: int
    completed_tasks: int
    failed_tasks: int


def task_response(task: Task) -> TaskResponse:
    return TaskResponse(**task.to_dict())


@app.get("/", include_in_schema=False)
async def dashboard() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.post("/submit-task", response_model=SubmitTaskResponse, status_code=201)
async def submit_task(request: SubmitTaskRequest) -> SubmitTaskResponse:
    now = time.time()
    task = Task(id=str(uuid.uuid4()), task_type=request.task_type, payload=request.payload,
                priority=request.priority, sequence=0, retries=0, attempts=0, status="QUEUED",
                created_at=now, updated_at=now)
    await asyncio.to_thread(enqueue_task, task, is_new=True)
    return SubmitTaskResponse(task_id=task.id, status=task.status)


@app.get("/tasks/recent", response_model=list[TaskResponse])
async def recent_tasks(limit: int = Query(default=20, ge=1, le=100)) -> list[TaskResponse]:
    return [task_response(task) for task in await asyncio.to_thread(get_recent_tasks, limit)]


@app.get("/tasks/{task_id}", response_model=TaskResponse)
async def read_task(task_id: str) -> TaskResponse:
    task = await asyncio.to_thread(get_task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task_response(task)


@app.get("/stats", response_model=StatsResponse)
async def get_system_stats() -> StatsResponse:
    raw_stats = await asyncio.to_thread(get_stats)
    counts = raw_stats["status_counts"]
    total = sum(counts.values())
    return StatsResponse(total_submitted=total, queued=counts["QUEUED"], running=counts["RUNNING"], retrying=counts["RETRYING"],
                         completed=counts["COMPLETED"], failed=counts["FAILED"], tasks_in_queue=raw_stats["queue_size"],
                         total_tasks_submitted=total, completed_tasks=counts["COMPLETED"], failed_tasks=counts["FAILED"])
