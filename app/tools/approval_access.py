"""Shared tenant and requester visibility rules for approval tasks."""

from app.tools.approval_models import ApprovalTask

REVIEWERS = frozenset({"billing_lead", "admin"})


def visible_approvals(query, user):
    query = query.where(ApprovalTask.tenant_id == user.tenant_id)
    if not REVIEWERS.intersection(user.roles):
        query = query.where(ApprovalTask.requester_id == user.id)
    return query
