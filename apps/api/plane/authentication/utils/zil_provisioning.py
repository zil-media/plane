# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Zil Workspace → Plane provisioning.

Zil Workspace is the source of truth for identity, Business Units and access.
This module materializes that state in Plane:

  * a Zil Business Unit  ->  a Plane Workspace (slug == BU slug, immutable)
  * a user's BU list     ->  that user's WorkspaceMember rows (with mapped role)
  * a director of a BU   ->  owner of the corresponding Workspace

Two entry points use the same core:
  * JIT at login (ZilSSOEndpoint) — the desired workspace list rides in the
    signed SSO token, so no callback to Zil is needed.
  * event-driven / reconcile sync API (zil_sync views) — Zil pushes changes.

All operations are idempotent so they are safe to run on every login and on
every sync call.
"""

# Python imports
import os
import uuid
import logging

# Django imports
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

# Third party imports
import requests

# Module imports
from plane.db.models import (
    APIToken,
    BotTypeEnum,
    Profile,
    Session,
    User,
    UserNotificationPreference,
    Workspace,
    WorkspaceMember,
)
from plane.utils.color import get_random_color
from plane.utils.constants import RESTRICTED_WORKSPACE_SLUGS
from plane.utils.exception_logger import log_exception
from plane.utils.zil_agents import sync_zil_agent_project_memberships

logger = logging.getLogger("plane.authentication")

# Service identity that owns workspaces created by sync before their real
# director has logged in. Ownership is transferred to the director on their
# first login (see _sync_membership). is_bot=True keeps it out of member
# counts and blocks interactive login of this account.
ZIL_SERVICE_EMAIL = "zil-service@zil.internal"

# Zil role -> Plane WorkspaceMember role int. Admin(20) / Member(15) / Guest(5).
# Locked decisions: admin & director => Admin(20); hr & operativo => Member(15);
# guest => Guest(5). Admins additionally receive a membership in EVERY workspace,
# but that breadth is decided on the Zil side (it sends the full workspace list);
# Plane just materializes whatever list it is handed.
_ROLE_MAP = {"admin": 20, "director": 20, "hr": 15, "operativo": 15, "guest": 5}
_DEFAULT_ROLE = 15

# Default UI language for provisioned users (the company works in Spanish).
ZIL_DEFAULT_LANGUAGE = "es"


def map_role(zil_role):
    """Map a Zil role string to a Plane WorkspaceMember role int.

    Defensive: coerces non-strings so an unexpected type never raises.
    """
    return _ROLE_MAP.get(str(zil_role or "").strip().lower(), _DEFAULT_ROLE)


def normalize_slug(slug):
    """Plane workspace slugs are max 48 chars, slugified, unique.

    Also guards against a Business Unit name (e.g. "Billing", "Settings",
    "Admin") slugifying into a reserved app route — that would let a
    workspace shadow e.g. /billing or /settings. Mirrors the
    RESTRICTED_WORKSPACE_SLUGS check in app/serializers/workspace.py, but
    since this path has no form to surface a validation error to, it
    disambiguates instead of rejecting.
    """
    normalized = slugify(str(slug or ""))[:48]
    attempts = 0
    while normalized and normalized in RESTRICTED_WORKSPACE_SLUGS and attempts < 5:
        normalized = f"{normalized}-ws"[:48]
        attempts += 1
    return normalized


def get_service_user():
    """Return (creating if needed) the Zil service/bot user used as the
    fallback owner for freshly-synced workspaces.

    Concurrency-safe: two simultaneous first-logins would otherwise both pass
    the existence check and race to INSERT the same unique email. We let one
    win and re-fetch on the resulting IntegrityError instead of surfacing a 500.
    """
    user = User.objects.filter(email=ZIL_SERVICE_EMAIL).first()
    if user:
        return user
    try:
        return User.objects.create(
            email=ZIL_SERVICE_EMAIL,
            username=uuid.uuid4().hex,
            display_name="Zil Service",
            is_bot=True,
            is_password_autoset=True,
            is_email_verified=True,
            is_active=True,
        )
    except IntegrityError:
        # Lost the race — the row now exists; return it.
        return User.objects.filter(email=ZIL_SERVICE_EMAIL).first()


def ensure_workspace(slug, name=None, color=None, logo_url=None, owner=None):
    """Idempotently create-or-update a Workspace for a Business Unit.

    The slug is immutable once created (it is the workspace URL). name / color /
    logo are synced on every call. Returns (workspace, created).
    """
    slug = normalize_slug(slug)
    if not slug:
        raise ValueError("empty workspace slug")

    ws = Workspace.objects.filter(slug=slug).first()
    if ws:
        update_fields = []
        if name and ws.name != name[:80]:
            ws.name = name[:80]
            update_fields.append("name")
        if color and ws.background_color != color:
            ws.background_color = color
            update_fields.append("background_color")
        if logo_url and ws.logo != logo_url:
            ws.logo = logo_url
            update_fields.append("logo")
        if update_fields:
            ws.save(update_fields=update_fields)
        return ws, False

    owner = owner or get_service_user()
    try:
        ws = Workspace.objects.create(
            name=(name or slug)[:80],
            slug=slug,
            owner=owner,
            background_color=color or get_random_color(),
            logo=logo_url or None,
        )
    except IntegrityError:
        # Concurrent sync/login created the same slug first. Return the existing
        # workspace (same inputs → equivalent state) instead of 500ing.
        existing = Workspace.objects.filter(slug=slug).first()
        if existing:
            return existing, False
        raise
    # Seed default issue states / labels / etc. so the workspace is usable.
    # Imported lazily to avoid a hard dependency on the celery app at import time.
    try:
        from plane.bgtasks.workspace_seed_task import workspace_seed

        workspace_seed.delay(str(ws.id))
    except Exception as e:
        log_exception(e)
    return ws, True


def _upsert_membership(workspace, user, role, authoritative=False):
    """Ensure `user` is an active WorkspaceMember of `workspace` with `role`.

    Concurrency-safe: a lost create race (two provisions of the same user, e.g.
    a double-click SSO) re-fetches and updates instead of raising IntegrityError.

    Reactivation guard: Plane has no persisted Workspace.is_active /
    deactivated_at field, so a BU deactivated via deactivate_workspace() is
    only durably reflected by *every* WorkspaceMember row on that workspace
    being is_active=False. We use "zero active members" as the proxy for
    "this workspace was deactivated" and only lift it when `authoritative`
    is True — i.e. the incoming sync is Zil's confirmed current state and
    explicitly re-includes this workspace/user (see provision_user_workspaces'
    docstring). A non-authoritative call (JIT SSO token, best-effort sync)
    must not silently undo a revocation.
    """
    wm = WorkspaceMember.objects.filter(workspace=workspace, member=user).first()
    if not wm:
        try:
            # its own savepoint: a lost race would leave the caller's transaction unusable
            with transaction.atomic():
                return WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
        except IntegrityError:
            wm = WorkspaceMember.objects.filter(workspace=workspace, member=user).first()
            if not wm:
                raise
    update_fields = []
    if wm.role != role:
        wm.role = role
        update_fields.append("role")
    if not wm.is_active:
        workspace_deactivated = not WorkspaceMember.objects.filter(workspace=workspace, is_active=True).exists()
        if workspace_deactivated and not authoritative:
            logger.warning(
                "Zil provisioning: refusing to reactivate membership for %s in "
                "workspace %s — workspace appears deactivated (no active "
                "members) and this sync is not authoritative",
                getattr(user, "email", user.pk),
                workspace.slug,
            )
        else:
            wm.is_active = True
            update_fields.append("is_active")
    if update_fields:
        wm.save(update_fields=update_fields)
    return wm


def _make_stand_in_user(email, onboarded=False):
    """The account someone's first sign-in would make: no local password, email verified upstream, Spanish."""
    user = User(email=email, username=uuid.uuid4().hex, is_password_autoset=True, is_email_verified=True)
    user.set_password(uuid.uuid4().hex)
    user.save()
    Profile.objects.create(user=user, language=ZIL_DEFAULT_LANGUAGE, is_onboarded=onboarded)
    return user


def _name_client(user, name):
    """Give a client's account the name of their contact in Zil, unless the account already has one."""
    name = " ".join(str(name or "").split())[:255]
    custom_display = user.display_name and user.display_name != User.get_display_name(user.email)
    if not name or user.first_name or user.last_name or custom_display:
        return
    first, _, last = name.partition(" ")
    user.first_name, user.last_name = first[:255], last[:255]
    user.display_name = User.build_display_name(user.first_name, user.last_name, user.email)
    user.save(update_fields=["first_name", "last_name", "display_name"])


def provision_brand_client_user(email, name=""):
    """The Ops account of a brand's client contact: made when they have none, never touched otherwise.

    A client joins no workspace (their way in is the brand's portal), so an existing account,
    signed in or not, is only looked up. A deactivated account or a bot is never given access.
    `name` (the contact's name in Zil) names an account that has no name yet; a name someone set is
    never changed.

    Returns (user_id, created) or None.
    """
    email = (email or "").strip().lower()
    if "@" not in email:
        return None
    user = User.objects.filter(email=email).first()
    if user is not None:
        if user.is_bot or not user.is_active:
            return None
        _name_client(user, name)
        return user.id, False
    try:
        with transaction.atomic():
            # onboarded: a client never sees the team's onboarding, only their portal
            user = _make_stand_in_user(email, onboarded=True)
            _name_client(user, name)
    except IntegrityError:
        # made at the same time by their own sign-in: that one wins
        user = User.objects.filter(email=email).first()
        return None if user is None or user.is_bot or not user.is_active else (user.id, False)
    return user.id, True


def provision_staff_stand_in(email, name=""):
    """Make the Ops account of someone on Zil's staff who never signed in to Ops.

    Without an account they are a member of no workspace, so nobody can assign them work until
    their first sign-in. The account is the one that sign-in would make (no local password, email
    verified upstream, Spanish), named as in Zil; the caller then gives it the workspaces of the
    person's BUs, and the sign-in later only logs them in. Anyone who already has an account
    (signed in, a stand-in, deactivated or a bot) is left to the caller.

    Returns the new user or None.
    """
    email = (email or "").strip().lower()
    if "@" not in email or User.objects.filter(email=email).exists():
        return None
    try:
        with transaction.atomic():
            user = _make_stand_in_user(email)
            _name_client(user, name)
    except IntegrityError:
        return None  # made at the same time by their own sign-in: that one wins
    return user


def reopen_stand_in(user):
    """Someone suspended and back in Zil before they ever signed in: only Zil can have turned off an
    account nobody used, so their first sign-in works again."""
    if user.is_active or user.is_bot or user.last_login_time is not None:
        return
    user.is_active, user.last_logout_time = True, None
    user.save(update_fields=["is_active", "last_logout_time"])


def provision_brand_team_user(email, workspace_id, role):
    """Give an Ops account to someone Zil put on a brand team who never signed in to Ops.

    Without an account they cannot be a member of the brand's project, so they are missing from
    the brand's team and can't be picked as its CM or Responsable. The account is the one their
    first sign-in would make (no local password, email verified upstream, Spanish) plus a
    membership of the brand's workspace; that sign-in then fills in their name and photo and
    reconciles their workspaces and roles. A new account is told by email to sign in. Until then
    the account is only a stand-in made here: it joins each brand's workspace as it comes, with the
    highest brand role it was given there.
    An account that ever signed in, or was deactivated, is never touched.

    Returns (user_id, workspace role, created) or None.
    """
    email = (email or "").strip().lower()
    if "@" not in email:
        return None
    user = User.objects.filter(email=email).first()
    created = user is None
    try:
        with transaction.atomic():
            if created:
                user = _make_stand_in_user(email)
            elif user.is_bot or not user.is_active or user.last_login_time or user.last_logout_time:
                return None
            membership = WorkspaceMember.objects.filter(workspace_id=workspace_id, member=user).first()
            if membership is None:
                membership = WorkspaceMember.objects.create(workspace_id=workspace_id, member=user, role=role)
            elif not membership.is_active:
                return None  # taken off that workspace (or the workspace was turned off): left so
            elif membership.role < role:
                membership.role = role
                membership.save(update_fields=["role", "updated_at"])
    except IntegrityError:
        return None  # made at the same time by their own sign-in: that one wins
    if created:
        # once, when the account is made, and only if what made it is kept (a dry run sends nothing)
        transaction.on_commit(lambda: send_sign_in_invitation(email, workspace_id))
    return user.id, membership.role, created


def send_sign_in_invitation(email, workspace_id):
    """Tell someone whose Ops account the brand sync just made that they have to sign in to Ops."""
    from django.conf import settings

    from plane.utils.agent_pipeline import notify

    workspace = Workspace.objects.filter(pk=workspace_id).first()
    base = (settings.WEB_URL or "").rstrip("/")
    notify.send(
        email,
        "Ya tenés acceso a Zil Ops",
        "Ya tenés acceso a Zil Ops",
        [
            "Hola,",
            f"Te sumaron al equipo de marcas de {workspace.name if workspace else 'tu unidad'} en Zil Ops.",
            "Entrá con tu cuenta de Zil para ver tus marcas y tus tareas.",
        ],
        "Entrar a Zil Ops",
        f"{base}/{workspace.slug}/" if workspace else base,
    )


def provision_user_workspaces(user, workspaces, authoritative=False):
    """Reconcile a user's workspace memberships against the desired list.

    `workspaces` is a list of dicts:
        {slug, name, color, logo_url, role, is_owner}
    where `role` is either a Plane int (5/15/20) or a Zil role string.

    `authoritative` says whether the list is Zil's *confirmed* full desired
    state. When True, memberships NOT in the list are deactivated. When False
    (the default — e.g. Zil's workspace computation failed and we only have an
    empty/partial list), existing access is left untouched so a transient error
    can never silently wipe a user's workspaces.

    Safety guard: an authoritative-but-EMPTY list never revokes anything. An
    empty desired list is almost always a truncated/partial payload (a Zil
    compute glitch or a dropped list), not a genuine "removed from every BU".
    Revoking on it wipes a live user's access mid-session, so we refuse it —
    real full-deprovision is explicit elsewhere (suspended → deactivate_user,
    BU deactivated → deactivate_workspace).

    - creates/updates the Workspace for each BU
    - adds/updates the user's membership with the mapped role
    - transfers ownership to the user when they are the BU director and the
      workspace is still owned by the service account
    - deactivates memberships not in the desired list (only if authoritative)
    - marks the profile onboarded and points last_workspace at the primary one
      so the user skips onboarding and lands inside a workspace

    Returns the primary Workspace (first in the list) or None.
    """
    workspaces = workspaces or []
    service = get_service_user()
    primary = None
    desired_ws_ids = set()

    for entry in workspaces:
        try:
            slug = normalize_slug(entry.get("slug"))
            if not slug:
                logger.warning(
                    "Zil provisioning: BU slug %r normalized to empty (non-ASCII?); workspace skipped",
                    entry.get("slug"),
                )
                continue
            # Validate the role. Trust a Plane int only if it's a real role
            # (5/15/20); an unknown int (e.g. 999) falls back to the default,
            # and a Zil role string is mapped.
            raw_role = entry.get("role")
            if isinstance(raw_role, int):
                role = raw_role if raw_role in _ROLE_MAP.values() else _DEFAULT_ROLE
            else:
                role = map_role(raw_role)
            is_owner = bool(entry.get("is_owner"))

            # Create the workspace directly owned by the user when they are the
            # director (avoids the bot-owner + transfer dance on first touch).
            create_owner = user if is_owner else service
            # Atomic per entry: if membership creation fails we must not leave a
            # workspace created-but-memberless (orphan owned by the bot/user).
            with transaction.atomic():
                ws, _created = ensure_workspace(
                    slug=slug,
                    name=entry.get("name"),
                    color=entry.get("color"),
                    logo_url=entry.get("logo_url"),
                    owner=create_owner,
                )
                _upsert_membership(ws, user, role, authoritative=authoritative)

                # Transfer ownership to the director if the workspace is still
                # owned by the service account.
                if is_owner and ws.owner_id == service.id:
                    ws.owner = user
                    ws.save(update_fields=["owner"])

            desired_ws_ids.add(ws.id)
            if primary is None:
                primary = ws
        except Exception as e:
            log_exception(e)
            continue

    # Deactivate memberships for workspaces the user should no longer be in
    # (BU removed on the Zil side). Only when the list is authoritative — a
    # non-authoritative (or empty) list means "unknown/partial" and must NOT
    # wipe access.
    if authoritative and not desired_ws_ids:
        # Authoritative but empty ⇒ almost certainly a truncated/partial payload.
        # Refuse to revoke-all; leave existing access intact. (See docstring.)
        logger.warning(
            "Zil provisioning: authoritative but EMPTY desired workspace list "
            "for user %s — refusing to revoke memberships (treated as partial payload)",
            getattr(user, "email", user.pk),
        )
    if authoritative and desired_ws_ids:
        WorkspaceMember.objects.filter(member=user, is_active=True).exclude(workspace_id__in=desired_ws_ids).update(
            is_active=False
        )

        # Hand off ownership of any workspace this user owns but no longer has an
        # active membership in (a director who left the BU). Give it to another
        # active human member (highest role first), else back to the service bot,
        # so no workspace is left owned by an inactive member.
        active_ws_ids = WorkspaceMember.objects.filter(member=user, is_active=True).values("workspace_id")
        orphaned = Workspace.objects.filter(owner=user).exclude(id__in=active_ws_ids)
        for ws in orphaned:
            replacement = (
                WorkspaceMember.objects.filter(workspace=ws, is_active=True, member__is_bot=False)
                .exclude(member=user)
                .order_by("-role")
                .select_related("member")
                .first()
            )
            ws.owner = replacement.member if replacement else service
            ws.save(update_fields=["owner"])

    # Skip onboarding, default to Spanish, and land the user inside their
    # primary workspace. Only mark onboarded if we actually provisioned a
    # workspace — otherwise leave the user in Plane's onboarding rather than
    # stranding them "onboarded" with no workspace.
    profile, _ = Profile.objects.get_or_create(user=user)
    update_fields = []
    if primary and not profile.is_onboarded:
        profile.is_onboarded = True
        update_fields.append("is_onboarded")
    if profile.language != ZIL_DEFAULT_LANGUAGE:
        profile.language = ZIL_DEFAULT_LANGUAGE
        update_fields.append("language")
    if primary and profile.last_workspace_id != primary.id:
        profile.last_workspace_id = primary.id
        update_fields.append("last_workspace_id")
    if update_fields:
        profile.save(update_fields=update_fields)

    # the brands Zil put this person on before they ever signed in to Ops
    try:
        from plane.utils.zil_brand_projects import apply_pending_brand_memberships

        apply_pending_brand_memberships(user)
    except Exception as e:
        log_exception(e)

    return primary


def provision_user_from_zil(user, request=None):
    """Fetch a user's desired workspaces from Zil and provision them.

    Used for login paths that carry no signed workspace list (Google OAuth,
    magic link, email/password) so those users also land in their BU
    workspaces. Requires ZIL_BASE_URL + ZIL_SERVICE_SECRET; a no-op otherwise.
    Best-effort: never raises to the caller.
    """
    base = os.environ.get("ZIL_BASE_URL")
    secret = os.environ.get("ZIL_SERVICE_SECRET")
    if not base or not secret or not getattr(user, "email", None):
        return None
    try:
        resp = requests.get(
            f"{base.rstrip('/')}/api/sso/provision-context",
            params={"email": user.email},
            headers={"X-Zil-Service-Key": secret},
            # Short timeout: this is a best-effort side-effect on the login hot
            # path (Google/magic/email). If Zil is slow/down the user must not
            # wait — provisioning falls back to their next login / a reconcile.
            timeout=3,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception as e:
        log_exception(e)
        return None

    if data.get("suspended"):
        return deactivate_user(user.email)
    # provision-context always reflects Zil's computed state (200 with the
    # user's current BUs), so it is authoritative.
    return provision_user_workspaces(user, data.get("workspaces") or [], authoritative=bool(data.get("authoritative")))


def deactivate_workspace(slug):
    """Revoke access to a workspace whose Business Unit was deactivated in Zil.

    The workspace itself is kept (its slug is a permanent URL) but every
    membership is deactivated, so no one can reach it until the BU is
    reactivated (which re-provisions members on their next login/sync).
    """
    slug = normalize_slug(slug)
    if not slug:
        return None
    ws = Workspace.objects.filter(slug=slug).first()
    if not ws:
        return None
    WorkspaceMember.objects.filter(workspace=ws, is_active=True).update(is_active=False)
    return ws


def revoke_user_sessions(user):
    """Delete every DB-backed Session row for `user` — true single sign-out.

    Session.user_id is a CharField (see db/models/session.py, populated from
    Django's "_auth_user_id" session data, itself str(user.pk)), so it must be
    matched against str(user.id) rather than the UUID object. Without this, a
    revoked/deactivated user's already-open browser tab stays authenticated
    until its session cookie naturally expires (SESSION_COOKIE_AGE, 7 days).
    """
    if not user:
        return 0
    deleted, _ = Session.objects.filter(user_id=str(user.id)).delete()
    return deleted


def deactivate_user(email):
    """Deprovision: deactivate all memberships, block future login, and kill
    every live session (true single sign-out).

    Setting last_logout_time makes complete_login_or_signup reject the account
    with USER_ACCOUNT_DEACTIVATED on any subsequent SSO attempt. Deleting the
    user's Session rows additionally invalidates any *already-open* browser
    tab immediately, instead of leaving it authenticated for up to
    SESSION_COOKIE_AGE.
    """
    user = User.objects.filter(email=str(email).strip().lower()).first()
    if not user:
        return None
    WorkspaceMember.objects.filter(member=user).update(is_active=False)
    user.is_active = False
    user.last_logout_time = timezone.now()
    user.save(update_fields=["is_active", "last_logout_time"])
    revoke_user_sessions(user)
    return user


# ---------------------------------------------------------------------------
# Zil AI agents (Ada, Iris, …): bot users with no interactive login that act
# on the public API with their own per-agent APIToken.
# ---------------------------------------------------------------------------

ZIL_AGENT_TOKEN_LABEL = "zil-agent"
ZIL_AGENT_RATE_LIMIT = "120/min"


class ZilAgentConflict(Exception):
    """The email belongs to a human (or a non-agent bot) — never convert it."""


def _active_agent_tokens(agent):
    return APIToken.objects.filter(user=agent, is_active=True).filter(
        Q(expired_at__isnull=True) | Q(expired_at__gt=timezone.now())
    )


def expire_agent_tokens(agent):
    """Revoke every still-usable API token of `agent`. Returns the count."""
    return _active_agent_tokens(agent).update(is_active=False, expired_at=timezone.now())


def sync_zil_agent(email, name, workspaces, rotate_token=False, suspended=False):
    """Upsert a Zil AI agent's bot account, memberships and API token.

    `workspaces` is the same list Zil sends for a human (`{slug, name, color,
    logo_url, role, is_owner}`) and is applied authoritatively (memberships
    not in it are deactivated, with provision_user_workspaces' empty-list
    guard). An agent never owns a workspace, so `is_owner` is ignored.

    Returns a dict: {user, created, token (plaintext or None), suspended}.
    Raises ZilAgentConflict if the email belongs to a non-agent account.
    """
    email = str(email or "").strip().lower()
    name = str(name or "").strip()[:255] or email.split("@")[0]

    agent = User.objects.filter(email=email).first()
    if agent and not (agent.is_bot and agent.bot_type == BotTypeEnum.ZIL_AGENT):
        raise ZilAgentConflict(email)

    created = False
    if not agent:
        if suspended:
            return {"user": None, "created": False, "token": None, "suspended": True}
        agent = User(
            email=email,
            username=uuid.uuid4().hex,
            display_name=name,
            first_name=name,
            is_bot=True,
            bot_type=BotTypeEnum.ZIL_AGENT,
            is_password_autoset=True,
            is_email_verified=True,
            is_active=True,
        )
        agent.set_unusable_password()
        try:
            agent.save()
            created = True
        except IntegrityError:
            # Concurrent first sync of the same agent — use the row that won.
            agent = User.objects.get(email=email)

    # Bots get no notification preferences from the post_save signal, but the
    # notification task does UserNotificationPreference.objects.get() for every
    # subscriber/mention, so an agent without a row would abort it for everyone.
    # An all-off row keeps the task working and never emails the agent.
    UserNotificationPreference.objects.get_or_create(
        user=agent,
        workspace=None,
        project=None,
        defaults={
            "property_change": False,
            "assigned": False,
            "state_change": False,
            "comment": False,
            "mention": False,
            "issue_completed": False,
        },
    )

    if suspended:
        if agent.is_active:
            agent.is_active = False
            agent.save(update_fields=["is_active"])
        expire_agent_tokens(agent)
        WorkspaceMember.objects.filter(member=agent, is_active=True).update(is_active=False)
        sync_zil_agent_project_memberships(agent)
        return {"user": agent, "created": created, "token": None, "suspended": True}

    update_fields = []
    if not agent.is_active:
        agent.is_active = True
        update_fields.append("is_active")
    if agent.display_name != name:
        agent.display_name = name
        update_fields.append("display_name")
    if agent.first_name != name:
        agent.first_name = name
        update_fields.append("first_name")
    if update_fields:
        agent.save(update_fields=update_fields)

    entries = [{**w, "is_owner": False} for w in (workspaces or []) if isinstance(w, dict)]
    provision_user_workspaces(agent, entries, authoritative=True)
    sync_zil_agent_project_memberships(agent)

    token = None
    if rotate_token or not _active_agent_tokens(agent).exists():
        with transaction.atomic():
            expire_agent_tokens(agent)
            token = APIToken.objects.create(
                user=agent,
                user_type=1,
                label=ZIL_AGENT_TOKEN_LABEL,
                workspace=None,
            ).token

    return {"user": agent, "created": created, "token": token, "suspended": False}
