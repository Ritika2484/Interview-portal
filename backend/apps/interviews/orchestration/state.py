from typing import Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.interviews.models import Difficulty
from apps.knowledge.models import Topic

from .policy import MAX_TRANSITIONS

Node = Literal[
    "profile",
    "plan",
    "supervisor",
    "followup",
    "retrieval",
    "question",
    "evaluation",
    "report",
    "learning",
    "done",
]


class Slot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    topic: Topic | None = None
    focus: str = Field(min_length=1, max_length=96)


class ProfileSignals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topics: list[Topic] = Field(default_factory=list, max_length=9)
    scopes: list[Slot] = Field(default_factory=list, max_length=20)
    has_resume: bool = False
    has_job: bool = False
    behavioral_first: bool = False


class GraphState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    stage: Literal["question", "assessment", "report"]
    cursor: Node
    transitions: int = Field(default=0, ge=0, le=MAX_TRANSITIONS)
    position: int = Field(default=1, ge=1, le=21)
    profile: ProfileSignals = Field(default_factory=ProfileSignals)
    plan: list[Slot] = Field(default_factory=list, max_length=20)
    slot: Slot | None = None
    difficulty: Difficulty | None = None
    follow_up: bool = False
    target_dimension: str = Field(default="", max_length=40)
    target_concept: str = Field(default="", max_length=75)
    source_ids: list[UUID] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def check_route(self):
        allowed = {
            "question": {
                "profile",
                "plan",
                "supervisor",
                "followup",
                "retrieval",
                "question",
                "done",
            },
            "assessment": {"supervisor", "retrieval", "evaluation", "done"},
            "report": {"report", "learning", "done"},
        }
        if self.cursor not in allowed[self.stage] or (self.follow_up and self.stage != "question"):
            raise ValueError("Graph cursor is invalid for the current operation.")
        return self

    def change(self, **changes):
        return type(self).model_validate({**self.model_dump(), **changes})


class GraphInput(TypedDict):
    state: dict
