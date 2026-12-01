import json
import re
from typing import Any, Literal
from zoneinfo import ZoneInfo

from croniter import croniter
from pydantic import BaseModel, Field, field_validator, model_validator

_STEP_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_CONDITION_OPERATORS = {"equals", "not_equals", "contains", "not_contains", "in"}
RUNNABLE_TRIGGERS = {"manual", "schedule", "webhook"}


class TriggerConfig(BaseModel):
    type: Literal["manual", "schedule", "webhook", "email"]
    config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.type != "schedule":
            return self
        cron = self.config.get("cron")
        if not isinstance(cron, str) or not croniter.is_valid(cron):
            raise ValueError("Schedule trigger requires a valid config.cron expression")
        timezone = self.config.get("timezone", "UTC")
        if not isinstance(timezone, str):
            raise ValueError("Schedule timezone must be text")
        try:
            ZoneInfo(timezone)
        except Exception as exc:
            raise ValueError("Schedule timezone is invalid") from exc
        self.config["timezone"] = timezone
        return self


class StepConfig(BaseModel):
    key: str
    type: Literal["condition", "action", "approval"]
    action: str = Field(min_length=1, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=60, ge=1, le=600)
    on_failure: Literal["retry", "fail", "skip"] = "fail"
    max_attempts: int = Field(default=3, ge=1, le=5)

    @field_validator("key")
    @classmethod
    def key_shape(cls, value: str) -> str:
        if not _STEP_KEY.fullmatch(value):
            raise ValueError("Step key must be lowercase letters, numbers, and underscores")
        return value

    @model_validator(mode="after")
    def validate_known_actions(self):
        if self.type == "condition" and self.action != "condition.match":
            raise ValueError("Condition steps must use the condition.match action")
        if self.type == "approval" and self.action != "approval.request":
            raise ValueError("Approval steps must use the approval.request action")
        if self.action == "condition.match":
            operator = self.config.get("operator")
            if operator not in _CONDITION_OPERATORS:
                raise ValueError("condition.match operator is invalid")
            if not isinstance(self.config.get("field"), str) or not self.config["field"].strip():
                raise ValueError("condition.match requires config.field")
            if operator == "in" and not isinstance(self.config.get("value"), list):
                raise ValueError("condition.match operator 'in' requires a list value")
            self.config["on_false"] = self.config.get("on_false", "skip_remaining")
            if self.config["on_false"] not in {"skip_remaining", "continue"}:
                raise ValueError("condition.match on_false must be skip_remaining or continue")
        elif self.action == "log.record":
            message = self.config.get("message")
            if not isinstance(message, str) or not message.strip():
                raise ValueError("log.record requires config.message")
        elif self.action == "approval.request":
            title = self.config.get("title", "Approval required")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("approval.request title must be text")
            self.config["title"] = title[:200]
            details = self.config.get("details")
            if details is not None and not isinstance(details, str):
                raise ValueError("approval.request details must be text")
        return self


class WorkflowDefinition(BaseModel):
    trigger: TriggerConfig
    steps: list[StepConfig] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_keys_and_size(self):
        keys = [step.key for step in self.steps]
        if len(keys) != len(set(keys)):
            raise ValueError("Step keys must be unique")
        if len(self.model_dump_json().encode("utf-8")) > 100_000:
            raise ValueError("Workflow definition is too large")
        return self

    def dump(self) -> dict:
        return self.model_dump(mode="json")


def parse_definition(payload: dict) -> WorkflowDefinition:
    return WorkflowDefinition.model_validate(payload)


def sanitize_context(payload: dict) -> dict:
    from app.core.errors import AppError
    from app.core.redact import redact

    if not isinstance(payload, dict):
        raise AppError(400, "Run payload must be an object")
    try:
        encoded = json.dumps(payload)
    except TypeError as exc:
        raise AppError(400, "Run payload must be JSON data") from exc
    if len(encoded.encode("utf-8")) > 8192:
        raise AppError(400, "Run payload is too large")
    loaded = json.loads(encoded)
    return redact(loaded)
