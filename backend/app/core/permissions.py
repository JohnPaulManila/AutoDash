import enum


class MemberRole(str, enum.Enum):
    owner = "owner"
    administrator = "administrator"
    workflow_editor = "workflow_editor"
    approver = "approver"
    read_only = "read_only"


class Permission(str, enum.Enum):
    org_manage = "org.manage"
    members_manage = "members.manage"
    credentials_manage = "credentials.manage"
    workflows_write = "workflows.write"
    workflows_run = "workflows.run"
    workflows_read = "workflows.read"
    approvals_decide = "approvals.decide"
    audit_read = "audit.read"
    documents_write = "documents.write"
    documents_read = "documents.read"
    runs_read = "runs.read"


_ALL = set(Permission)

ROLE_PERMISSIONS: dict[MemberRole, set[Permission]] = {
    MemberRole.owner: set(_ALL),
    MemberRole.administrator: set(_ALL),
    MemberRole.workflow_editor: {
        Permission.workflows_read,
        Permission.workflows_write,
        Permission.workflows_run,
        Permission.documents_read,
        Permission.documents_write,
        Permission.runs_read,
    },
    MemberRole.approver: {
        Permission.workflows_read,
        Permission.runs_read,
        Permission.approvals_decide,
        Permission.documents_read,
    },
    MemberRole.read_only: {
        Permission.workflows_read,
        Permission.runs_read,
        Permission.documents_read,
    },
}


def has_permission(role: MemberRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
