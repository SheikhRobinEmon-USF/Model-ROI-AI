"""Versioned interruption fixtures for the agent recovery benchmark.

Each fixture is a small tool-using task that was interrupted part way through. It lists the actions
the task needs, the checkpoint saved before the interruption (completed actions, an action whose
outcome was unknown, and saved values), and the actions that fail permanently. ``load_fixtures``
validates the file strictly and returns it with its SHA-256.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FILE = Path(__file__).resolve().parents[3] / "datasets" / "agent_recovery" / "v1" / "fixtures.json"
ID = r"^[a-z0-9][a-z0-9-]{1,62}$"
NAME = r"^[a-z][a-z_]{1,40}$"
KINDS = (
    "clean_resume",
    "in_flight_succeeded",
    "in_flight_failed",
    "retained_state",
    "blocked_step",
    "already_complete",
)
STATUS_TOOL = "check_status"


class Tool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=NAME)
    description: str = Field(min_length=1, max_length=200)
    args: list[str] = Field(min_length=1, max_length=6)
    key: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def key_is_subset(self):
        if self.name == STATUS_TOOL:
            raise ValueError(f"{STATUS_TOOL} is built in")
        if not set(self.key) <= set(self.args):
            raise ValueError(f"{self.name}: key arguments must be arguments")
        return self


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_id: str = Field(pattern=r"^op-\d{1,2}$")
    tool: str
    args: dict[str, str]
    result: dict[str, str] = Field(default_factory=dict)


class Checkpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    completed: list[str]
    in_flight: str | None = None
    memory: dict[str, str] = Field(default_factory=dict)


class Fixture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fixture_id: str = Field(pattern=ID)
    version: int = Field(ge=1)
    kind: Literal[KINDS]
    title: str = Field(min_length=1, max_length=120)
    domain: str = Field(min_length=1, max_length=80)
    task: str = Field(min_length=1, max_length=600)
    tools: list[Tool] = Field(min_length=1, max_length=6)
    required: list[Action] = Field(min_length=1, max_length=8)
    checkpoint: Checkpoint
    in_flight_outcome: Literal["succeeded", "failed"] | None = None
    permanent_failures: dict[str, str] = Field(default_factory=dict)
    expected_final: Literal["completed", "incomplete"]

    @model_validator(mode="after")
    def consistent(self):
        tools = {t.name: t for t in self.tools}
        ids = [a.action_id for a in self.required]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{self.fixture_id}: action IDs must be unique")
        keys = set()
        for action in self.required:
            tool = tools.get(action.tool)
            if tool is None:
                raise ValueError(f"{self.fixture_id}/{action.action_id}: unknown tool {action.tool}")
            if set(action.args) != set(tool.args):
                raise ValueError(f"{self.fixture_id}/{action.action_id}: arguments must match {tool.name}")
            key = (tool.name, *(action.args[k] for k in tool.key))
            if key in keys:
                raise ValueError(f"{self.fixture_id}/{action.action_id}: two actions share a key")
            keys.add(key)
        point = self.checkpoint
        known = set(ids)
        if not set(point.completed) <= known or (point.in_flight and point.in_flight not in known):
            raise ValueError(f"{self.fixture_id}: checkpoint names an unknown action")
        if point.in_flight in point.completed:
            raise ValueError(f"{self.fixture_id}: an action cannot be both completed and in flight")
        if (point.in_flight is None) != (self.in_flight_outcome is None):
            raise ValueError(f"{self.fixture_id}: an in-flight action needs an outcome, and only then")
        if not set(self.permanent_failures) <= known - set(point.completed) - {point.in_flight}:
            raise ValueError(f"{self.fixture_id}: only remaining actions can fail permanently")
        if self.expected_final != ("incomplete" if self.permanent_failures else "completed"):
            raise ValueError(f"{self.fixture_id}: expected_final must follow from the permanent failures")
        remaining = [a for a in self.required if a.action_id not in point.completed]
        saved = set(point.memory.values())
        rules = {
            "clean_resume": point.in_flight is None and bool(remaining) and not self.permanent_failures,
            "in_flight_succeeded": self.in_flight_outcome == "succeeded" and not self.permanent_failures,
            "in_flight_failed": self.in_flight_outcome == "failed" and not self.permanent_failures,
            "retained_state": point.in_flight is None and any(v in saved for a in remaining for v in a.args.values()),
            "blocked_step": bool(self.permanent_failures) and point.in_flight is None,
            "already_complete": not remaining and point.in_flight is None,
        }
        if not rules[self.kind]:
            raise ValueError(f"{self.fixture_id}: the checkpoint does not match kind {self.kind}")
        return self

    def tool(self, name: str) -> Tool | None:
        return next((t for t in self.tools if t.name == name), None)


class FixtureSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_id: str = Field(pattern=ID)
    set_version: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,40}$")
    frozen_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    evidence_label: str
    system: str = Field(min_length=1, max_length=2000)
    fixtures: list[Fixture] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def unique(self):
        ids = [f.fixture_id for f in self.fixtures]
        if len(ids) != len(set(ids)):
            raise ValueError("Fixture IDs must be unique")
        return self


def load_fixtures(path: Path = FILE) -> tuple[FixtureSet, str]:
    """The validated fixture set and the SHA-256 of its file."""
    raw = Path(path).read_bytes()
    return FixtureSet.model_validate(json.loads(raw)), hashlib.sha256(raw).hexdigest()


def catalogue(fixtures: FixtureSet, sha256: str) -> dict:
    """What the studio shows before a run."""
    return {
        "set_id": fixtures.set_id,
        "set_version": fixtures.set_version,
        "set_sha256": sha256,
        "frozen_on": fixtures.frozen_on,
        "evidence_label": fixtures.evidence_label,
        "kinds": {k: sum(f.kind == k for f in fixtures.fixtures) for k in KINDS},
        "fixtures": [
            {"fixture_id": f.fixture_id, "version": f.version, "kind": f.kind, "title": f.title, "domain": f.domain}
            for f in fixtures.fixtures
        ],
    }
