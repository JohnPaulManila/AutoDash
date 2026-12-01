MANUAL_LOG = {
    "key": "manual-log",
    "name": "Manual log",
    "ready": True,
    "summary": "Check a field on a manual run, then write the result to the execution log.",
    "definition": {
        "trigger": {"type": "manual", "config": {}},
        "steps": [
            {
                "key": "match_subject",
                "type": "condition",
                "action": "condition.match",
                "config": {"field": "subject", "operator": "contains", "value": "invoice", "on_false": "skip_remaining"},
                "timeout_seconds": 30,
                "on_failure": "fail",
                "max_attempts": 1,
            },
            {
                "key": "record",
                "type": "action",
                "action": "log.record",
                "config": {"message": "Matched {{subject}} from {{sender}}"},
                "timeout_seconds": 30,
                "on_failure": "retry",
                "max_attempts": 3,
            },
        ],
    },
}

MANUAL_APPROVAL = {
    "key": "manual-approval",
    "name": "Manual approval",
    "ready": True,
    "summary": "Record a request, pause for an approver, then record the decision.",
    "definition": {
        "trigger": {"type": "manual", "config": {}},
        "steps": [
            {
                "key": "record_request",
                "type": "action",
                "action": "log.record",
                "config": {"message": "Review requested for {{subject}}"},
                "timeout_seconds": 30,
                "on_failure": "fail",
                "max_attempts": 1,
            },
            {
                "key": "ask",
                "type": "approval",
                "action": "approval.request",
                "config": {"title": "Approve this request", "details": "An editor started this workflow manually."},
                "timeout_seconds": 30,
                "on_failure": "fail",
                "max_attempts": 1,
            },
            {
                "key": "record_decision",
                "type": "action",
                "action": "log.record",
                "config": {"message": "Approved: {{subject}}"},
                "timeout_seconds": 30,
                "on_failure": "fail",
                "max_attempts": 1,
            },
        ],
    },
}

OUTLOOK_DRAFT = {
    "key": "outlook-draft",
    "name": "Outlook classify and draft",
    "ready": False,
    "summary": "Read a new Outlook message, classify it, draft a reply, and wait for approval before saving the draft.",
    "definition": {
        "trigger": {"type": "email", "config": {}},
        "steps": [
            {
                "key": "match_sender",
                "type": "condition",
                "action": "condition.match",
                "config": {"field": "sender", "operator": "contains", "value": "@", "on_false": "skip_remaining"},
                "timeout_seconds": 60,
                "on_failure": "fail",
                "max_attempts": 1,
            },
            {
                "key": "classify",
                "type": "action",
                "action": "ai.classify",
                "config": {"labels": ["billing", "support", "other"]},
                "timeout_seconds": 120,
                "on_failure": "retry",
                "max_attempts": 3,
            },
            {
                "key": "draft_reply",
                "type": "action",
                "action": "ai.draft_reply",
                "config": {},
                "timeout_seconds": 120,
                "on_failure": "retry",
                "max_attempts": 3,
            },
            {
                "key": "approve_draft",
                "type": "approval",
                "action": "approval.request",
                "config": {"title": "Send this draft reply?"},
                "timeout_seconds": 60,
                "on_failure": "fail",
                "max_attempts": 1,
            },
            {
                "key": "save_draft",
                "type": "action",
                "action": "microsoft.mail.create_draft",
                "config": {},
                "timeout_seconds": 60,
                "on_failure": "retry",
                "max_attempts": 3,
            },
        ],
    },
}

TEMPLATES = {
    item["key"]: item
    for item in (MANUAL_LOG, MANUAL_APPROVAL, OUTLOOK_DRAFT)
}
