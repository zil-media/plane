# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Shoots ("tandas"): a brand's shooting day with all its pieces, shot and edited together.

A tanda is a work item of the brand's project with a `ZilShoot` (date, place, filmmaker) and its
pieces as sub-items. The team builds it in Ops; the filmmaker (a production collaborator of the
brand, `ZilBrandClient` with a collaborator kind) sees it in the portal ("Mis tandas") and presses
"Grabado" with the link to the raw footage; the editor is the tanda's assignee and works in Ops.

Moving the tanda moves its pieces with it, forward only and only up to "Revisión interna": the
team reviews the cuts and from there each piece moves on its own, because the client approves them
one by one. A piece the client sends back goes alone to "Edición" and the tanda shows how many have
changes. Nothing here is tied to state ids: a workspace whose client states come from a model
project works as long as the model has the states by name (else the pieces simply don't follow).
"""

# Python imports
import json
import logging

# Django imports
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

# Module imports
from plane.db.models import (
    Issue,
    IssueComment,
    IssueLabel,
    IssueLink,
    Label,
    State,
    ZilBrandClient,
    ZilBrandProject,
    ZilScript,
    ZilShoot,
)

logger = logging.getLogger("plane.zil.shoots")

PRODUCTION_STATE = "Producción"
EDIT_STATE = "Edición"
INTERNAL_REVIEW_STATE = "Revisión interna"
CLIENT_REVIEW_STATE = "Aprobación cliente"
# on the tanda's card while the client has sent pieces back, so the board shows it without opening it
CHANGES_LABEL = "Con cambios"
CHANGES_COLOR = "#F59E0B"
DONE_GROUPS = ("completed", "cancelled")
MAX_SHOOTS = 200
MAX_LINK = 2000


def _state(project_id, name):
    return State.objects.filter(project_id=project_id, name__iexact=name).first()


def follow_limit(project_id):
    """The last state a tanda's pieces follow it to (its sequence), or None when they never follow:
    "Revisión interna", else the states before "Aprobación cliente"."""
    review = _state(project_id, INTERNAL_REVIEW_STATE)
    if review is not None:
        return review.sequence
    client = _state(project_id, CLIENT_REVIEW_STATE)
    return client.sequence - 1 if client is not None else None


def pieces(tanda):
    """The tanda's pieces: its live sub-items, in the team's order."""
    return Issue.issue_objects.filter(parent_id=tanda.id).select_related("state").order_by("sequence_id")


def move_issue(issue, state, actor_id, notification=False):
    """Move `issue` to `state` like a change in Ops (its activity, and whoever follows it hears it)."""
    from plane.bgtasks.issue_activities_task import issue_activity
    from plane.utils.zil_publication_guard import STATE, held

    if held([issue.id], STATE):
        # it is in Metricool: its state follows its publication
        return
    before = json.dumps({"state_id": str(issue.state_id)}, cls=DjangoJSONEncoder)
    issue.state = state
    issue.updated_by_id = actor_id
    # by hand: in the activity task there is no request user, and the save would blank it
    issue.save(update_fields=["state", "updated_by", "updated_at"], disable_auto_set_user=True)
    issue_activity.delay(
        type="issue.activity.updated",
        requested_data=json.dumps({"state_id": str(state.id)}, cls=DjangoJSONEncoder),
        actor_id=str(actor_id),
        issue_id=str(issue.id),
        project_id=str(issue.project_id),
        current_instance=before,
        epoch=int(timezone.now().timestamp()),
        notification=notification,
    )


def follow_tanda(tanda, actor_id):
    """The tanda moved: its pieces behind it go where it is, when that is at most "Revisión interna".

    Forward only (a piece already further, sent back by the team or approved, stays), never a piece
    that is done or cancelled. Returns how many moved.
    """
    state = tanda.state
    if state is None or state.group in DONE_GROUPS:
        return 0
    limit = follow_limit(tanda.project_id)
    if limit is None or state.sequence > limit:
        return 0
    moved = 0
    for piece in pieces(tanda).exclude(state__group__in=DONE_GROUPS).filter(state__sequence__lt=state.sequence):
        move_issue(piece, state, actor_id)
        moved += 1
    return moved


def mark_changes(tanda):
    """The tanda carries "Con cambios" while any of its pieces was sent back by the client, and loses
    it when none is. Returns whether it carries it."""
    _, with_changes = piece_counts(tanda)
    current = IssueLabel.objects.filter(issue=tanda, label__name__iexact=CHANGES_LABEL, label__deleted_at__isnull=True)
    if with_changes and not current.exists():
        label = Label.objects.filter(project_id=tanda.project_id, name__iexact=CHANGES_LABEL).first()
        if label is None:
            label = Label(
                name=CHANGES_LABEL, color=CHANGES_COLOR, project_id=tanda.project_id, workspace_id=tanda.workspace_id
            )
            label.save(disable_auto_set_user=True)
        IssueLabel(issue=tanda, label=label, project_id=tanda.project_id, workspace_id=tanda.workspace_id).save(
            disable_auto_set_user=True
        )
    elif not with_changes and current.exists():
        current.delete(soft=False)
    return bool(with_changes)


def dispatch_shoot_events(type, issue_id, actor_id, requested_data=None):
    """Called by the issue activity task after each change: a tanda whose state changed takes its
    pieces with it, and a piece that changed state updates its tanda's "Con cambios", from any path
    (the board, the API, the MCP, "Grabado", the client's portal)."""
    if issue_id is None or type != "issue.activity.updated":
        return
    try:
        changed = json.loads(requested_data) if isinstance(requested_data, str) else (requested_data or {})
    except (TypeError, ValueError):
        return
    if not isinstance(changed, dict) or "state_id" not in changed:
        return
    issue = Issue.issue_objects.filter(pk=issue_id).select_related("state", "parent").first()
    if issue is None:
        return
    if ZilShoot.objects.filter(issue_id=issue.id).exists():
        follow_tanda(issue, actor_id)
        mark_changes(issue)
    elif issue.parent_id and ZilShoot.objects.filter(issue_id=issue.parent_id).exists():
        mark_changes(issue.parent)


# ---------------------------------------------------------------------------
# The team (Ops web): build the tanda
# ---------------------------------------------------------------------------


def brand_mapping_of(project_id):
    return (
        ZilBrandProject.objects.filter(
            project_id=project_id, kind=ZilBrandProject.BRAND_KIND, project__deleted_at__isnull=True
        )
        .select_related("project", "workspace")
        .first()
    )


def collaborators_of(mapping):
    """The brand's production collaborators with an account: who can be a tanda's filmmaker."""
    if mapping is None:
        return []
    return list(
        ZilBrandClient.objects.filter(brand_project=mapping, user__isnull=False, user__is_active=True)
        .exclude(kind=ZilBrandClient.CLIENT_KIND)
        .select_related("user")
        .order_by("email")
    )


def _person(row):
    if row is None:
        return None
    user = row.user
    name = (user.display_name or user.first_name or "").strip() if user else ""
    return {"id": str(row.id), "email": row.email, "name": name or row.email, "kind": row.kind}


def piece_counts(tanda):
    """{state name: count} of the tanda's pieces, and how many the client sent back (in "Edición"
    after the client saw them)."""
    counts = {}
    with_changes = 0
    for piece in pieces(tanda).select_related("zil_review"):
        name = piece.state.name if piece.state else ""
        counts[name] = counts.get(name, 0) + 1
        review = getattr(piece, "zil_review", None)
        if review is not None and review.rounds_used and name.lower() == EDIT_STATE.lower():
            with_changes += 1
    return counts, with_changes


def serialize_shoot(shoot, tanda=None):
    tanda = tanda or shoot.issue
    counts, with_changes = piece_counts(tanda)
    return {
        "id": str(shoot.id),
        "issue_id": str(shoot.issue_id),
        "shoot_date": shoot.shoot_date.isoformat() if shoot.shoot_date else None,
        "location": shoot.location,
        "filmmaker": _person(shoot.filmmaker),
        "recorded_at": shoot.recorded_at.isoformat() if shoot.recorded_at else None,
        "recorded_link": shoot.recorded_link or None,
        "drive_folder_url": shoot.drive_folder_url or None,
        "pieces": sum(counts.values()),
        "pieces_by_state": counts,
        "with_changes": with_changes,
    }


class ShootError(ValueError):
    pass


def save_shoot(tanda, data, user):
    """Make `tanda` a tanda, or change its date, place or filmmaker. A new filmmaker hears of it by
    email. Raises ShootError on a filmmaker who is not a collaborator of the brand."""
    from datetime import date

    mapping = brand_mapping_of(tanda.project_id)
    if mapping is None:
        raise ShootError("not_a_brand")
    shoot = ZilShoot.objects.filter(issue=tanda).select_related("filmmaker__user").first()
    previous_filmmaker = shoot.filmmaker_id if shoot else None
    if shoot is None:
        shoot = ZilShoot(issue=tanda, project_id=tanda.project_id, created_by=user)
    if "shoot_date" in data:
        raw = data.get("shoot_date")
        try:
            shoot.shoot_date = date.fromisoformat(str(raw)) if raw else None
        except ValueError:
            raise ShootError("bad_date")
    if "location" in data:
        shoot.location = str(data.get("location") or "").strip()[:255]
    if "filmmaker_id" in data:
        raw = data.get("filmmaker_id")
        if raw:
            row = next((c for c in collaborators_of(mapping) if str(c.id) == str(raw)), None)
            if row is None:
                raise ShootError("bad_filmmaker")
            shoot.filmmaker = row
        else:
            shoot.filmmaker = None
    shoot.updated_by = user
    shoot.save(disable_auto_set_user=True)
    if shoot.shoot_date and shoot.shoot_date != shoot.drive_folder_date:
        shoot_id, email = shoot.pk, user.email
        transaction.on_commit(lambda: request_shoot_folder(shoot_id, email))
    if shoot.filmmaker_id and shoot.filmmaker_id != previous_filmmaker:
        filmmaker_id = shoot.filmmaker_id
        transaction.on_commit(lambda: notify_filmmaker(shoot.pk, filmmaker_id))
    return shoot


def notify_filmmaker(shoot_id, filmmaker_id, reminder=False):
    """The filmmaker was put on a tanda (or it is shot tomorrow, `reminder`): one email with the date,
    the place and the way in. Returns whether it was sent."""
    from plane.utils.agent_pipeline import notify
    from plane.utils.zil_client_portal import portal_url

    shoot = ZilShoot.objects.filter(pk=shoot_id, filmmaker_id=filmmaker_id).select_related("issue__project").first()
    if shoot is None or shoot.filmmaker is None:
        return False
    project = shoot.issue.project
    when = shoot.shoot_date.strftime("%d/%m/%Y") if shoot.shoot_date else "fecha a confirmar"
    count = pieces(shoot.issue).count()
    what = f"{count} {'pieza' if count == 1 else 'piezas'}" + (f", en {shoot.location}" if shoot.location else "")
    if reminder:
        subject = f"Mañana grabás la tanda de {project.name}"
        lines = [
            "Hola,",
            f"Mañana es la tanda «{shoot.issue.name}» de {project.name}: {what}.",
            "Repasá los guiones y las referencias antes de salir.",
            "Cuando termines, tocá «Grabado» y pegá el link de los crudos.",
        ]
    else:
        subject = f"Tenés una tanda de {project.name} el {when}"
        lines = [
            "Hola,",
            f"Te sumaron a la tanda «{shoot.issue.name}» de {project.name}: {what}, el {when}.",
            "Ahí están los guiones y las referencias.",
            "Cuando termines, tocá «Grabado» y pegá el link de los crudos.",
            "Entrás con tu cuenta de Zil.",
        ]
    try:
        notify.send(
            shoot.filmmaker.email,
            subject,
            f"Tanda de {project.name}",
            lines,
            "Ver la tanda",
            portal_url(f"tandas/{shoot.id}"),
            signature=f"Equipo de {project.name}",
        )
    except Exception:
        logger.exception("could not tell the filmmaker of their tanda", extra={"shoot": str(shoot_id)})
        return False
    return True


def _to_shoot(batch):
    """The posts of the batch's approved scripts in no tanda yet. One already published was shot long ago."""
    return Issue.issue_objects.filter(
        zil_script__batch=batch, zil_script__status=ZilScript.APPROVED, parent__isnull=True
    ).exclude(state__group="completed")


def shoot_from_batch(batch, user):
    """ "Armar tanda" in the Guiones tab: the batch's tanda (made the first time, named like the batch,
    in "Producción") takes as pieces the posts of its approved scripts that are in no tanda yet.
    Pressing it again adds the scripts approved since. Returns (shoot, how many pieces it took)."""
    project = batch.project
    shoot = ZilShoot.objects.filter(script_batch=batch, issue__deleted_at__isnull=True).select_related("issue").first()
    posts = list(_to_shoot(batch).order_by("zil_script__position"))
    if shoot is None:
        if not posts:
            raise ShootError("no_approved")
        production = _state(project.id, PRODUCTION_STATE)
        tanda = Issue(
            name=batch.title[:255],
            project=project,
            workspace_id=project.workspace_id,
            state=production,
            created_by=user,
            updated_by=user,
        )
        tanda.save(disable_auto_set_user=True)
        shoot = save_shoot(tanda, {}, user)
        shoot.script_batch = batch
        shoot.save(update_fields=["script_batch", "updated_at"], disable_auto_set_user=True)
    tanda = shoot.issue
    for post in posts:
        if post.pk == tanda.pk:
            continue
        post.parent = tanda
        post.updated_by = user
        post.save(update_fields=["parent", "updated_by", "updated_at"], disable_auto_set_user=True)
    if posts and shoot.shoot_date:
        # the new pieces get their folder too
        shoot_id, email = shoot.pk, user.email
        transaction.on_commit(lambda: request_shoot_folder(shoot_id, email, force=True))
    return shoot, len(posts)


FOLDER_LINK_TITLE = "Carpeta de la jornada"


def request_shoot_folder(shoot_id, email, force=False):
    """Ask Zil Workspace for the shoot's folders in the brand's Drive (JORNADAS/<date>/<piece> and
    FINALES, acting as `email`) and keep the link on the tanda. Quiet when Workspace can't: a brand
    without its Drive folder linked, no access, or an older Workspace. Returns the url or None."""
    from plane.utils.zil_client import ZilUnavailable, _post, zil_enabled

    shoot = ZilShoot.objects.filter(pk=shoot_id).select_related("issue__project").first()
    if shoot is None or not shoot.shoot_date or not zil_enabled():
        return None
    if not force and shoot.drive_folder_date == shoot.shoot_date and shoot.drive_folder_url:
        return shoot.drive_folder_url
    mapping = brand_mapping_of(shoot.project_id)
    if mapping is None:
        return None
    project = shoot.issue.project
    body = {
        "brandId": mapping.zil_brand_id,
        "date": shoot.shoot_date.isoformat(),
        "email": email,
        "pieces": [
            {"key": f"{project.identifier}-{piece.sequence_id}", "title": (piece.name or "")[:200]}
            for piece in pieces(shoot.issue)[:60]
        ],
    }
    try:
        response = _post("/api/zil/shoot-folder", body)
    except ZilUnavailable:
        logger.warning("Workspace did not answer for the shoot folder", extra={"shoot": str(shoot_id)})
        return None
    if response.status_code != 200:
        logger.info("no shoot folder: %s %s", response.status_code, response.text[:200])
        return None
    url = str((response.json() or {}).get("url") or "")[:MAX_LINK]
    if not url.startswith("https://"):
        return None
    ZilShoot.objects.filter(pk=shoot_id).update(
        drive_folder_url=url, drive_folder_date=shoot.shoot_date, updated_at=timezone.now()
    )
    tanda = shoot.issue
    IssueLink.objects.filter(issue=tanda, title=FOLDER_LINK_TITLE).exclude(url=url).delete(soft=False)
    if not IssueLink.objects.filter(issue=tanda, url=url).exists():
        IssueLink(
            issue=tanda, project_id=tanda.project_id, workspace_id=tanda.workspace_id, url=url, title=FOLDER_LINK_TITLE
        ).save(disable_auto_set_user=True)
    return url


def batch_shoot(batch):
    """{issue_id, path, pieces} of the batch's tanda, or None; and how many approved scripts of the
    batch are in no tanda yet (what "Armar tanda" would take)."""
    pending = _to_shoot(batch).count()
    shoot = (
        ZilShoot.objects.filter(script_batch=batch, issue__deleted_at__isnull=True)
        .select_related("issue__project__workspace")
        .first()
    )
    if shoot is None:
        return None, pending
    tanda = shoot.issue
    project = tanda.project
    return {
        "issue_id": str(tanda.id),
        "path": f"/{project.workspace.slug}/browse/{project.identifier}-{tanda.sequence_id}/",
        "pieces": pieces(tanda).count(),
    }, pending


def remind_filmmakers(today=None):
    """The day before each shoot its filmmaker gets one email (once per date: a date moved later
    reminds again). Returns how many were sent."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    # the shoot's date is Argentina's
    today = today or timezone.now().astimezone(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    tomorrow = today + timedelta(days=1)
    sent = 0
    due = (
        ZilShoot.objects.filter(
            shoot_date=tomorrow,
            recorded_at__isnull=True,
            filmmaker__isnull=False,
            filmmaker__user__is_active=True,
            issue__deleted_at__isnull=True,
            issue__archived_at__isnull=True,
        )
        .exclude(reminded_for=tomorrow)
        .select_related("filmmaker", "issue__project")
    )
    for shoot in due:
        if notify_filmmaker(shoot.pk, shoot.filmmaker_id, reminder=True):
            ZilShoot.objects.filter(pk=shoot.pk).update(reminded_for=tomorrow)
            sent += 1
    return sent


# ---------------------------------------------------------------------------
# The filmmaker (portal): "Mis tandas"
# ---------------------------------------------------------------------------


def collaborator_rows(user):
    """The user's live collaborator accounts (brands not archived nor deleted)."""
    return (
        ZilBrandClient.objects.filter(
            user=user,
            brand_project__kind=ZilBrandProject.BRAND_KIND,
            brand_project__deleted_at__isnull=True,
            brand_project__project__deleted_at__isnull=True,
            brand_project__project__archived_at__isnull=True,
        )
        .exclude(kind=ZilBrandClient.CLIENT_KIND)
        .exclude(brand_project__status=ZilBrandProject.ARCHIVED)
    )


def is_collaborator(user):
    return user.is_authenticated and collaborator_rows(user).exists()


def shoots_of(user):
    """The tandas `user` is the filmmaker of, in brands they still collaborate with."""
    return (
        ZilShoot.objects.filter(
            filmmaker__in=collaborator_rows(user),
            issue__deleted_at__isnull=True,
            issue__archived_at__isnull=True,
        )
        .select_related("issue__state", "issue__project", "filmmaker__brand_project")
        .order_by("shoot_date", "created_at")
    )


def shoot_for(user, shoot_id):
    return shoots_of(user).filter(pk=shoot_id).first()


def internal_comment(tanda, user, html):
    """An internal comment on the tanda (the team's, never the client's), by `user`."""
    from plane.bgtasks.issue_activities_task import issue_activity

    comment = IssueComment(
        issue=tanda,
        project_id=tanda.project_id,
        workspace_id=tanda.workspace_id,
        comment_html=html,
        actor=user,
        access="INTERNAL",
    )
    comment.save(created_by_id=user.id)
    issue_activity.delay(
        type="comment.activity.created",
        requested_data=json.dumps({"comment_html": html, "id": str(comment.id)}, cls=DjangoJSONEncoder),
        actor_id=str(user.id),
        issue_id=str(tanda.id),
        project_id=str(tanda.project_id),
        current_instance=None,
        epoch=int(timezone.now().timestamp()),
        notification=True,
    )
    return comment


def record_shoot(shoot, link, user):
    """ "Grabado": the filmmaker's link to the raw footage goes on the tanda (a link and an internal
    comment) and the tanda moves to "Edición", taking its pieces. Returns the shoot."""
    link = str(link or "").strip()[:MAX_LINK]
    if not link.startswith(("https://", "http://")):
        raise ShootError("bad_link")
    tanda = shoot.issue
    with transaction.atomic():
        shoot.recorded_at = timezone.now()
        shoot.recorded_by = user
        shoot.recorded_link = link
        shoot.save(
            update_fields=["recorded_at", "recorded_by", "recorded_link", "updated_at"], disable_auto_set_user=True
        )
        if not IssueLink.objects.filter(issue=tanda, url=link).exists():
            IssueLink(
                issue=tanda,
                project_id=tanda.project_id,
                workspace_id=tanda.workspace_id,
                url=link,
                title="Crudos",
            ).save(created_by_id=user.id)
        internal_comment(tanda, user, f'<p>Grabado. Crudos: <a href="{escape(link)}">{escape(link)}</a></p>')
        edit = _state(tanda.project_id, EDIT_STATE)
        if edit is not None and (tanda.state is None or tanda.state.sequence < edit.sequence):
            # the board and whoever follows the tanda (its editor) hear it as any move
            transaction.on_commit(lambda: move_issue(tanda, edit, user.id, notification=True))
    return shoot


def drop_piece(shoot, piece_id, user):
    """A piece that wasn't shot leaves the tanda and stays where it is, for the next one."""
    from plane.bgtasks.issue_activities_task import issue_activity

    piece = pieces(shoot.issue).filter(pk=piece_id).first()
    if piece is None:
        return None
    before = json.dumps({"parent_id": str(piece.parent_id)}, cls=DjangoJSONEncoder)
    piece.parent = None
    piece.updated_by = user
    piece.save(update_fields=["parent", "updated_by", "updated_at"], disable_auto_set_user=True)
    issue_activity.delay(
        type="issue.activity.updated",
        requested_data=json.dumps({"parent_id": None}, cls=DjangoJSONEncoder),
        actor_id=str(user.id),
        issue_id=str(piece.id),
        project_id=str(piece.project_id),
        current_instance=before,
        epoch=int(timezone.now().timestamp()),
        notification=True,
    )
    return piece
