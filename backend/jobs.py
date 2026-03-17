"""
In-memory job store for pipeline runs.
Thread-safe: the background pipeline thread writes events/status,
while FastAPI request threads read them.
"""

import threading
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class Job:
    def __init__(self, job_id: str, email: str, file_path: str):
        self.job_id = job_id
        self.email = email
        self.file_path = file_path
        self.status: JobStatus = JobStatus.PENDING
        self.progress: int = 0
        self.message: str = ""
        self.output_path: Optional[str] = None
        self.error: Optional[str] = None
        self.summary: Optional[Dict[str, Any]] = None
        self.created_at: str = datetime.now(timezone.utc).isoformat()
        self.completed_at: Optional[str] = None

        self._events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()

    def push_event(self, event: Dict[str, Any]) -> None:
        with self._lock:
            self._events.append(event)

    def get_events(self, from_idx: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            return self._events[from_idx:]

    def events_count(self) -> int:
        with self._lock:
            return len(self._events)

    def to_dict(self) -> Dict[str, Any]:
        from pathlib import Path
        return {
            "job_id": self.job_id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "output_ready": bool(self.output_path and Path(self.output_path).exists()),
            "error": self.error,
            "summary": self.summary,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
        }


class JobStore:
    def __init__(self) -> None:
        self._jobs: Dict[str, Job] = {}
        self._lock = threading.Lock()

    def add(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.job_id] = job

    def get(self, job_id: str) -> Optional[Job]:
        return self._jobs.get(job_id)

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [j.to_dict() for j in self._jobs.values()]
