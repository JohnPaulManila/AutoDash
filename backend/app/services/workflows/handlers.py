import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import PermanentError
from app.models import Approval, StepRun, WorkflowRun

_TEMPLATE = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")


@dataclass
class StepResult:
    output: dict
    halt: bool = False
    pause: bool = False


@dataclass
class StepContext:
    session: Session
    run: WorkflowRun
    step: dict
    step_run: StepRun


def lookup(context: dict, field: str):
    current = context
    for part in field.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def render_template(template: str, context: dict) -> str:
    def replace(match: re.Match) -> str:
        value = lookup(context, match.group(1))
        if isinstance(value, (str, int, float, bool)):
            return str(value)
        return ""

    return _TEMPLATE.sub(replace, template)[:2000]


def _compare(operator: str, actual, expected) -> bool:
    actual_text = "" if actual is None else str(actual)
    expected_text = "" if expected is None else str(expected)
    if operator == "equals":
        return actual_text == expected_text
    if operator == "not_equals":
        return actual_text != expected_text
    if operator == "contains":
        return expected_text.lower() in actual_text.lower()
    if operator == "not_contains":
        return expected_text.lower() not in actual_text.lower()
    if operator == "in":
        if not isinstance(expected, list):
            raise PermanentError("The 'in' condition requires a list")
        return actual in expected or actual_text in {str(item) for item in expected}
    raise PermanentError("Unsupported condition operator")


def log_record(ctx: StepContext) -> StepResult:
    message = render_template(str(ctx.step["config"].get("message", "")), ctx.run.context or {})
    return StepResult({"message": message})


def condition_match(ctx: StepContext) -> StepResult:
    config = ctx.step["config"]
    matched = _compare(config["operator"], lookup(ctx.run.context or {}, config["field"]), config.get("value"))
    halt = (not matched) and config.get("on_false", "skip_remaining") == "skip_remaining"
    return StepResult({"matched": matched, "field": config["field"]}, halt=halt)


def approval_request(ctx: StepContext) -> StepResult:
    existing = ctx.session.scalar(select(Approval).where(Approval.step_run_id == ctx.step_run.id))
    title = str(ctx.step["config"].get("title") or "Approval required")[:200]
    details = ctx.step["config"].get("details")
    if existing is None:
        ctx.session.add(
            Approval(
                organization_id=ctx.run.organization_id,
                workflow_run_id=ctx.run.id,
                step_run_id=ctx.step_run.id,
                status="pending",
                title=title,
                details=details if isinstance(details, str) else None,
            )
        )
        ctx.session.flush()
    return StepResult({"status": "pending", "title": title}, pause=True)


HANDLERS = {
    "log.record": log_record,
    "condition.match": condition_match,
    "approval.request": approval_request,
}
