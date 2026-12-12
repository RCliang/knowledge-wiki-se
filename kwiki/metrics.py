"""Per-run metrics: tokens, tool calls and wall time per agent task, written to runs/<run>/metrics.json."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .storage import write_json


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    requests: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    seconds: float = 0.0

    def add_completion(self, usage) -> None:
        self.requests += 1
        if usage is None:
            return
        self.prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
        self.completion_tokens += getattr(usage, "completion_tokens", 0) or 0
        details = getattr(usage, "prompt_tokens_details", None)
        self.cached_tokens += (getattr(details, "cached_tokens", 0) or 0) if details else 0

    def merge(self, other: "Usage") -> None:
        for k, v in asdict(other).items():
            setattr(self, k, getattr(self, k) + v)


@dataclass
class TaskRecord:
    stage: str
    task: str  # e.g. "batch-03"
    model: str
    status: str  # ok | failed | max_steps
    attempt: int
    usage: Usage
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    stop_reason: str | None = None  # "budget" or "idle" when a task with status max_steps ended early


class Metrics:
    """Thread/async-safe accumulator; flushed to JSON after every task so a crash keeps what ran."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: list[TaskRecord] = []
        self._lock = threading.Lock()
        if self.path.exists():
            for r in json.loads(self.path.read_text(encoding="utf-8")).get("tasks", []):
                r["usage"] = Usage(**r["usage"])
                self.records.append(TaskRecord(**r))

    def add(self, record: TaskRecord) -> None:
        with self._lock:
            self.records.append(record)
            self.flush()

    def by_stage(self) -> dict[str, Usage]:
        out: dict[str, Usage] = {}
        for r in self.records:
            out.setdefault(r.stage, Usage()).merge(r.usage)
        return out

    def flush(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "stages": {k: asdict(v) for k, v in self.by_stage().items()},
            "tasks": [{**asdict(r), "usage": asdict(r.usage)} for r in self.records],
        }
        write_json(self.path, payload)
