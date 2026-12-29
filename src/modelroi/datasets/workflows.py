"""Versioned multi-turn workflow fixtures for replay evaluation.

Every workflow is three to five user turns, each with deterministic checks. ``load_workflows``
validates the file strictly and returns it with its SHA-256, so every replay report names the exact
fixture set, workflow versions and turn IDs it ran.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modelroi.graders.turn_checks import RULES

FILE = Path(__file__).resolve().parents[3] / "datasets" / "workflows" / "v1" / "workflows.json"
ID = r"^[a-z0-9][a-z0-9-]{1,62}$"


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_id: str = Field(pattern=ID)
    rule: Literal[RULES]
    path: str = Field(min_length=1, max_length=120)
    value: Any
    tolerance: float = Field(default=0.0, ge=0)
    required: bool = True

    @model_validator(mode="after")
    def one_of_needs_options(self):
        if self.rule == "one_of" and not (isinstance(self.value, list) and self.value):
            raise ValueError("one_of needs a non-empty list of allowed values")
        return self


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn_id: str
    user: str = Field(min_length=1, max_length=4000)
    checks: list[Check] = Field(min_length=1, max_length=12)


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow_id: str = Field(pattern=ID)
    version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)
    domain: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=400)
    turns: list[Turn] = Field(min_length=3, max_length=5)

    @model_validator(mode="after")
    def turn_ids_follow_order(self):
        for n, turn in enumerate(self.turns, 1):
            if turn.turn_id != f"{self.workflow_id}/t{n}":
                raise ValueError(f"{self.workflow_id}: turn {n} must be named {self.workflow_id}/t{n}")
            ids = [c.check_id for c in turn.checks]
            if len(ids) != len(set(ids)):
                raise ValueError(f"{turn.turn_id}: check IDs must be unique")
        return self


class WorkflowSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_id: str = Field(pattern=ID)
    set_version: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,40}$")
    frozen_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    evidence_label: str
    system: str = Field(min_length=1, max_length=2000)
    workflows: list[Workflow] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_workflows(self):
        ids = [w.workflow_id for w in self.workflows]
        if len(ids) != len(set(ids)):
            raise ValueError("Workflow IDs must be unique")
        return self


def load_workflows(path: Path = FILE) -> tuple[WorkflowSet, str]:
    """The validated fixture set and the SHA-256 of its file."""
    raw = Path(path).read_bytes()
    return WorkflowSet.model_validate(json.loads(raw)), hashlib.sha256(raw).hexdigest()


def select(fixtures: WorkflowSet, workflow_ids: list[str] | None) -> list[Workflow]:
    """The chosen workflows in fixture order; all of them when none are named."""
    if not workflow_ids:
        return list(fixtures.workflows)
    known = {w.workflow_id for w in fixtures.workflows}
    unknown = [w for w in workflow_ids if w not in known]
    if unknown:
        raise ValueError("Unknown workflow: " + ", ".join(unknown))
    if len(set(workflow_ids)) != len(workflow_ids):
        raise ValueError("Each workflow can be selected once.")
    wanted = set(workflow_ids)
    return [w for w in fixtures.workflows if w.workflow_id in wanted]


def catalogue(fixtures: WorkflowSet, sha256: str) -> dict:
    """What the studio shows when choosing workflows."""
    return {
        "set_id": fixtures.set_id,
        "set_version": fixtures.set_version,
        "set_sha256": sha256,
        "frozen_on": fixtures.frozen_on,
        "evidence_label": fixtures.evidence_label,
        "workflows": [
            {
                "workflow_id": w.workflow_id,
                "version": w.version,
                "title": w.title,
                "domain": w.domain,
                "description": w.description,
                "turns": len(w.turns),
                "checks": sum(len(t.checks) for t in w.turns),
            }
            for w in fixtures.workflows
        ],
    }
