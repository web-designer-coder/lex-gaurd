import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, get_db, password_hasher, throttle_login
from app.db import LoginSession, Tenant, User, WorkspaceInvitation
from app.knowledge.jobs import cancel_pending
from app.knowledge.models import KnowledgeChunk, KnowledgeDocument
from app.knowledge.service import lock_document
from app.refund_policies import (
    BASELINE_REFUND_RULE,
    MAX_REFUND_PAISE,
    RefundPolicyVersion,
    RefundRule,
    active_refund_rule,
    to_rule,
)
from app.tools.approval_models import ApprovalTask
from app.tools.approvals import REVIEWERS
from app.tools.models import AuditLog
from app.tools.service import digest

router = APIRouter(prefix="/api/workspace", tags=["Workspace administration"])
Role = Literal["support_agent", "billing_lead", "knowledge_admin", "admin"]
AccessName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
MemberEmail = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
)]
Offset = Annotated[int, Query(ge=0, le=10_000)]
PAGE_SIZE = 25
KNOWLEDGE_ADMINS = frozenset({"admin", "knowledge_admin"})


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class MemberAccess(Input):
    roles: list[Role] = Field(max_length=4)
    groups: list[AccessName] = Field(default_factory=list, max_length=50)


class MemberUpdate(MemberAccess):
    active: bool


class InvitationInput(MemberAccess):
    email: MemberEmail


class AcceptInvitation(Input):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: str = Field(min_length=12, max_length=1024, repr=False)


class DocumentAccess(Input):
    tenant_wide: bool
    allowed_roles: list[AccessName] = Field(max_length=50)
    allowed_groups: list[AccessName] = Field(max_length=50)


class PublishRefundPolicy(Input):
    expected_version: int = Field(ge=1)
    automatic_limit_paise: int = Field(ge=0, le=MAX_REFUND_PAISE)
    change_note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=280)]


async def admin(user: User = Depends(current_user)):
    if "admin" not in user.roles:
        raise HTTPException(403, "Workspace administrator access required")
    return user


async def knowledge_admin(user: User = Depends(current_user)):
    if not KNOWLEDGE_ADMINS.intersection(user.roles):
        raise HTTPException(403, "Knowledge administrator access required")
    return user


async def lock_workspace(db: AsyncSession, tenant_id: UUID):
    return await db.scalar(select(Tenant).where(Tenant.id == tenant_id).with_for_update())


async def authorize_change(db: AsyncSession, user: User, roles: frozenset[str]):
    # Serialize access changes and recheck the actor after waiting for the lock.
    await lock_workspace(db, user.tenant_id)
    actor = await db.get(User, user.id, populate_existing=True)
    if not actor or not actor.active or not roles.intersection(actor.roles):
        raise HTTPException(403, "Workspace permissions have changed")


def audit(db: AsyncSession, request: Request, user: User, action: str, details: dict, *, policy_version=None):
    db.add(AuditLog(
        request_id=uuid4(), tenant_id=user.tenant_id, actor_id=user.id, tool_name=action,
        outcome="succeeded", args_hash=digest(request.app.state.settings.jwt_secret, details),
        latency_ms=0, policy_version=policy_version,
    ))


def member_view(user: User):
    return {key: getattr(user, key) for key in ("id", "email", "display_name", "roles", "groups", "active")}


def invitation_view(invitation: WorkspaceInvitation):
    return {key: getattr(invitation, key) for key in (
        "id", "email", "roles", "groups", "expires_at",
    )}


def pending_invitations(now: datetime):
    return (
        WorkspaceInvitation.accepted_at.is_(None),
        WorkspaceInvitation.revoked_at.is_(None),
        WorkspaceInvitation.expires_at > now,
    )


def token_hash(token: str):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def rule_view(rule: RefundRule):
    return {"version": rule.version, "automatic_limit_paise": rule.automatic_limit_paise, "currency": "INR"}


def history_entry(rule: RefundRule):
    return {**rule_view(rule), "change_note": rule.change_note, "published_at": rule.published_at}


@router.get("/refund-policy")
async def refund_policy(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return rule_view(await active_refund_rule(db, user.tenant_id))


@router.get("/refund-policy/history")
async def refund_policy_history(
    before: Annotated[int | None, Query(ge=2)] = None,
    user: User = Depends(admin), db: AsyncSession = Depends(get_db),
):
    query = select(RefundPolicyVersion).where(RefundPolicyVersion.tenant_id == user.tenant_id)
    if before is not None:
        query = query.where(RefundPolicyVersion.version < before)
    rows = (await db.scalars(query.order_by(RefundPolicyVersion.version.desc()).limit(PAGE_SIZE + 1))).all()
    versions = [history_entry(to_rule(row)) for row in rows]
    if len(versions) <= PAGE_SIZE:
        versions.append(history_entry(BASELINE_REFUND_RULE))
    return {"versions": versions[:PAGE_SIZE], "has_more": len(versions) > PAGE_SIZE,
            "maximum_automatic_limit_paise": MAX_REFUND_PAISE}


@router.post("/refund-policy", status_code=201)
async def publish_refund_policy(
    body: PublishRefundPolicy, request: Request,
    user: User = Depends(admin), db: AsyncSession = Depends(get_db),
):
    await authorize_change(db, user, frozenset({"admin"}))
    active = await active_refund_rule(db, user.tenant_id)
    if active.version != body.expected_version:
        raise HTTPException(409, "The active policy changed. Reload it before publishing.")
    if active.automatic_limit_paise == body.automatic_limit_paise:
        raise HTTPException(422, "Change the approval rule before publishing a new version")
    version = RefundPolicyVersion(
        tenant_id=user.tenant_id, version=active.version + 1,
        automatic_limit_paise=body.automatic_limit_paise, change_note=body.change_note,
        published_by=user.id,
    )
    db.add(version)
    await db.flush()
    await db.refresh(version)
    audit(db, request, user, "refund_policy_publish", {
        "previous_version": active.version, "automatic_limit_paise": version.automatic_limit_paise,
    }, policy_version=version.version)
    await db.commit()
    return history_entry(to_rule(version))


@router.get("/members")
async def members(offset: Offset = 0, user: User = Depends(admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(
        select(User).where(User.tenant_id == user.tenant_id)
        .order_by(User.email, User.id).offset(offset).limit(PAGE_SIZE + 1)
    )).all()
    return {"members": [member_view(row) for row in rows[:PAGE_SIZE]],
            "has_more": len(rows) > PAGE_SIZE, "roles": get_args(Role)}


async def ensure_reviewers_for_pending(db: AsyncSession, member: User):
    users = (await db.execute(select(User.id, User.roles).where(
        User.tenant_id == member.tenant_id, User.active.is_(True), User.id != member.id,
    ))).all()
    reviewers = [row.id for row in users if REVIEWERS.intersection(row.roles)]
    if len(reviewers) > 1:
        return
    query = select(ApprovalTask.id).where(
        ApprovalTask.tenant_id == member.tenant_id, ApprovalTask.status == "pending",
        ApprovalTask.requester_id != member.id,
    )
    if reviewers:
        query = query.where(ApprovalTask.requester_id == reviewers[0])
    if await db.scalar(query.limit(1)) is not None:
        raise HTTPException(409, "Assign another reviewer before removing access for this member")


@router.post("/members/{member_id}")
async def update_member(
    member_id: UUID, body: MemberUpdate, request: Request,
    user: User = Depends(admin), db: AsyncSession = Depends(get_db),
):
    await authorize_change(db, user, frozenset({"admin"}))
    member = await db.scalar(select(User).where(
        User.id == member_id, User.tenant_id == user.tenant_id,
    ).with_for_update())
    if member is None:
        raise HTTPException(404, "Member not found")
    if member.id == user.id and (not body.active or "admin" not in body.roles):
        raise HTTPException(409, "Another administrator must remove your administrator access")
    if member.active and REVIEWERS.intersection(member.roles) and (
        not body.active or not REVIEWERS.intersection(body.roles)
    ):
        await ensure_reviewers_for_pending(db, member)
    if not body.active:
        await db.execute(update(LoginSession).where(LoginSession.user_id == member.id).values(revoked=True))
    if not body.active or "admin" not in body.roles:
        now = datetime.now(UTC)
        await db.execute(update(WorkspaceInvitation).where(
            WorkspaceInvitation.tenant_id == user.tenant_id, WorkspaceInvitation.invited_by == member.id,
            *pending_invitations(now),
        ).values(revoked_at=now))
    member.roles, member.groups = sorted(set(body.roles)), sorted(set(body.groups))
    member.active = body.active
    audit(db, request, user, "workspace_member_update", {"id": str(member.id), **body.model_dump()})
    await db.commit()
    return member_view(member)


@router.get("/invitations")
async def invitations(offset: Offset = 0, user: User = Depends(admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(WorkspaceInvitation).where(
        WorkspaceInvitation.tenant_id == user.tenant_id, *pending_invitations(datetime.now(UTC)),
    ).order_by(WorkspaceInvitation.created_at.desc(), WorkspaceInvitation.id).offset(offset).limit(PAGE_SIZE + 1))).all()
    return {"invitations": [invitation_view(row) for row in rows[:PAGE_SIZE]], "has_more": len(rows) > PAGE_SIZE}


@router.post("/invitations", status_code=201)
async def invite(
    body: InvitationInput, request: Request, response: Response,
    user: User = Depends(admin), db: AsyncSession = Depends(get_db),
):
    await authorize_change(db, user, frozenset({"admin"}))
    if await db.scalar(select(User.id).where(User.tenant_id == user.tenant_id, User.email == body.email)):
        raise HTTPException(409, "This email already belongs to a workspace member")
    now = datetime.now(UTC)
    await db.execute(update(WorkspaceInvitation).where(
        WorkspaceInvitation.tenant_id == user.tenant_id, WorkspaceInvitation.email == body.email,
        *pending_invitations(now),
    ).values(revoked_at=now))
    token = secrets.token_urlsafe(32)
    invitation = WorkspaceInvitation(
        tenant_id=user.tenant_id, invited_by=user.id, email=body.email,
        roles=sorted(set(body.roles)), groups=sorted(set(body.groups)),
        token_hash=token_hash(token), expires_at=now + timedelta(hours=24),
    )
    db.add(invitation)
    await db.flush()
    audit(db, request, user, "workspace_invite", {"id": str(invitation.id)})
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {**invitation_view(invitation), "token": token}


@router.post("/invitations/{invitation_id}/revoke", status_code=204)
async def revoke(
    invitation_id: UUID, request: Request, user: User = Depends(admin), db: AsyncSession = Depends(get_db),
):
    await authorize_change(db, user, frozenset({"admin"}))
    now = datetime.now(UTC)
    invitation = await db.scalar(select(WorkspaceInvitation).where(
        WorkspaceInvitation.id == invitation_id, WorkspaceInvitation.tenant_id == user.tenant_id,
        *pending_invitations(now),
    ))
    if invitation is None:
        raise HTTPException(404, "Pending invitation not found")
    invitation.revoked_at = now
    audit(db, request, user, "workspace_invite_revoke", {"id": str(invitation_id)})
    await db.commit()


@router.post("/accept-invitation", status_code=201)
async def accept(body: AcceptInvitation, request: Request, db: AsyncSession = Depends(get_db)):
    hashed = token_hash(body.token)
    await throttle_login(request, "workspace-invite", hashed)
    lookup = select(WorkspaceInvitation).where(WorkspaceInvitation.token_hash == hashed)
    tenant_id = await db.scalar(
        lookup.with_only_columns(WorkspaceInvitation.tenant_id).where(*pending_invitations(datetime.now(UTC)))
    )
    if not tenant_id:
        raise HTTPException(404, "Invitation expired, revoked, or already used")
    await db.rollback()
    encoded = await asyncio.to_thread(password_hasher.hash, body.password)
    tenant = await lock_workspace(db, tenant_id)
    now = datetime.now(UTC)
    invitation = await db.scalar(lookup.where(*pending_invitations(now)))
    if invitation is None or tenant is None:
        raise HTTPException(404, "Invitation expired, revoked, or already used")
    inviter = await db.get(User, invitation.invited_by)
    if not inviter or not inviter.active or inviter.tenant_id != tenant_id or "admin" not in inviter.roles:
        raise HTTPException(404, "Invitation expired, revoked, or already used")
    if await db.scalar(select(User.id).where(User.tenant_id == tenant_id, User.email == invitation.email)):
        raise HTTPException(409, "This account already exists. Sign in to the workspace.")
    member = User(tenant_id=tenant_id, email=invitation.email, display_name=body.display_name,
                  password_hash=encoded, roles=invitation.roles, groups=invitation.groups, active=True)
    db.add(member)
    await db.flush()
    invitation.accepted_at = now
    audit(db, request, member, "workspace_invite_accept", {"id": str(invitation.id)})
    await db.commit()
    return {"tenant": tenant.slug, "email": member.email}


def current_documents(tenant_id: UUID):
    return select(KnowledgeDocument, KnowledgeChunk).join(KnowledgeChunk, (
        (KnowledgeChunk.document_id == KnowledgeDocument.id)
        & (KnowledgeChunk.tenant_id == KnowledgeDocument.tenant_id)
        & (KnowledgeChunk.position == 0)
    )).where(KnowledgeDocument.tenant_id == tenant_id, KnowledgeDocument.is_current.is_(True))


def document_view(doc, chunk):
    return {
        "id": doc.id, "title": doc.title, "external_key": doc.external_key,
        "version": doc.version, "sensitivity_label": doc.sensitivity_label,
        "tenant_wide": chunk.tenant_wide, "allowed_roles": chunk.allowed_roles,
        "allowed_groups": chunk.allowed_groups,
    }


@router.get("/documents")
async def documents(
    offset: Offset = 0, user: User = Depends(knowledge_admin), db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(current_documents(user.tenant_id)
                            .order_by(KnowledgeDocument.title, KnowledgeDocument.id)
                            .offset(offset).limit(PAGE_SIZE + 1))).all()
    return {"documents": [document_view(doc, chunk) for doc, chunk in rows[:PAGE_SIZE]],
            "has_more": len(rows) > PAGE_SIZE}


@router.post("/documents/{document_id}/access")
async def change_document_access(
    document_id: UUID, body: DocumentAccess, request: Request,
    user: User = Depends(knowledge_admin), db: AsyncSession = Depends(get_db),
):
    await authorize_change(db, user, KNOWLEDGE_ADMINS)
    query = current_documents(user.tenant_id).where(KnowledgeDocument.id == document_id)
    row = (await db.execute(query)).one_or_none()
    if row:
        await lock_document(db, user.tenant_id, row[0].external_key)
        row = (await db.execute(query.execution_options(populate_existing=True))).one_or_none()
    if not row:
        raise HTTPException(404, "Current document not found")
    doc, chunk = row
    selected = bool(body.allowed_roles or body.allowed_groups)
    if body.tenant_wide and (doc.sensitivity_label == "restricted" or selected):
        raise HTTPException(422, "Workspace-wide access is for internal documents without selected roles or groups")
    if not body.tenant_wide and not selected:
        raise HTTPException(422, "Choose at least one role or group")
    await db.execute(update(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == user.tenant_id, KnowledgeChunk.document_id == doc.id,
    ).values(tenant_wide=body.tenant_wide, allowed_roles=sorted(set(body.allowed_roles)),
             allowed_groups=sorted(set(body.allowed_groups))))
    await cancel_pending(db, user.tenant_id, doc.external_key, "Document access changed. Submit the document again.")
    await db.refresh(chunk)
    audit(db, request, user, "workspace_document_access", {"id": str(doc.id), **body.model_dump()})
    await db.commit()
    return document_view(doc, chunk)


@router.post("/documents/{document_id}/remove", status_code=204)
async def remove_document(
    document_id: UUID, request: Request,
    user: User = Depends(knowledge_admin), db: AsyncSession = Depends(get_db),
):
    await authorize_change(db, user, KNOWLEDGE_ADMINS)
    query = select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id, KnowledgeDocument.tenant_id == user.tenant_id,
        KnowledgeDocument.is_current.is_(True),
    )
    doc = await db.scalar(query)
    if doc:
        await lock_document(db, user.tenant_id, doc.external_key)
        doc = await db.scalar(query.execution_options(populate_existing=True))
    if not doc:
        raise HTTPException(404, "Current document not found")
    external_key = doc.external_key
    ids = select(KnowledgeDocument.id).where(
        KnowledgeDocument.tenant_id == user.tenant_id, KnowledgeDocument.external_key == external_key,
    )
    await db.execute(delete(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == user.tenant_id, KnowledgeChunk.document_id.in_(ids),
    ))
    await db.execute(delete(KnowledgeDocument).where(
        KnowledgeDocument.tenant_id == user.tenant_id, KnowledgeDocument.external_key == external_key,
    ))
    await cancel_pending(db, user.tenant_id, external_key, "Document was removed.")
    audit(db, request, user, "workspace_document_remove", {"id": str(doc.id)})
    await db.commit()
