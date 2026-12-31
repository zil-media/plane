# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The brand client portal's API (the `space` app's /portal screens).

Every endpoint goes through `portal_for` (plane.utils.zil_client_portal): a client of the brand or a
member of its project, a portal that is on, a brand that is not paused. Anything else is a 404 that
never says the portal exists; a paused brand answers 403 `{"paused": true}` so the client reads
"Acceso en pausa". What leaves here is a whitelist: no assignees, priority, estimates, cycles,
modules, sub-items, relations, activity or internal comments.
"""

# Python imports
import json
import logging
import re
from datetime import date
from uuid import NAMESPACE_URL, uuid5

# Django imports
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponseRedirect, StreamingHttpResponse
from django.utils import timezone
from django.utils.html import escape

# Third party imports
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

# Module imports
from plane.authentication.utils.login import user_login
from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import (
    FileAsset,
    IssueComment,
    IssueLabel,
    IssueLink,
    ProjectMember,
    ZilChangeDraft,
    ZilCommentMoment,
    ZilPageComment,
    ZilPostReview,
)
from plane.authentication.utils.password import is_password_strong
from plane.settings.storage import S3Storage
from plane.utils.zil_client_changes import tell_changes
from plane.utils.zil_client_portal import (
    VISIBLE_LABEL,
    NETWORKS,
    PortalDenied,
    client_brands,
    client_for_token,
    folder_pages,
    folder_tree,
    needs_password,
    notify_page_comment,
    portal_for,
    portal_unit,
    STATUS_APPROVED,
    STATUS_REVIEW,
    STATUS_SCHEDULED,
    can_undo_approval,
    review_for,
    post_review_status,
    publication_state,
    simple_status,
    state_after_review,
    use_invite,
    visible_issues,
)

from plane.utils.zil_portal_activity import MAX_DURATION, clean_ranges, record_post_view, record_visit, record_watch
from plane.utils.zil_drive import check_link, drive_id, drive_ids_in, drive_media, open_stream, streamable
from plane.utils.zil_scripts import approved_script_of
from plane.utils.zil_publication_guard import STATE, held
from plane.utils.zil_publication_media import of_metricool
from plane.utils.zil_publication_sheet import client_copy, client_files, drop_approval, dropped, record_approval
from plane.utils.zil_publication_watch import flag

from .base import BaseAPIView

logger = logging.getLogger("plane.api")

MAX_POSTS = 500
MAX_COMMENTS = 500
MAX_DOCUMENTS = 300
MAX_COMMENT = 5000
MEDIA_TYPES = ("image/", "video/")
MAX_MOMENT = 24 * 60 * 60
MAX_DRAFTS = 100
STREAM_PIECE = 8 * 1024 * 1024


def _denied(exc, project=None):
    if exc.paused:
        body = {"paused": True}
        if project is not None:
            body["name"] = project.name
        return Response(body, status=status.HTTP_403_FORBIDDEN)
    return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)


def _brand(mapping, paused=False):
    project = mapping.project
    image = (project.logo_props or {}).get("image") or {}
    return {
        "id": str(project.id),
        "name": project.name,
        "logo_url": mapping.logo_url or image.get("url") or None,
        "color": mapping.color or None,
        "paused": paused,
        # Zil's or Meraki's look, by the business unit that works the brand
        "unit": portal_unit(mapping.workspace.slug),
    }


def _asset_url(project_id, asset_id):
    return f"/api/public/portal/{project_id}/assets/{asset_id}/"


def _media(project_id, assets):
    return [
        {
            "id": str(asset.id),
            "name": (asset.attributes or {}).get("name") or "",
            "type": (asset.attributes or {}).get("type") or "",
            "url": _asset_url(project_id, asset.id),
            "kind": "file",
        }
        for asset in assets
    ]


def _link_rows(issue):
    """The post's web links, each with who pasted it (kept here: the client never sees emails)."""
    return [
        {
            "title": link.title or link.url,
            "url": link.url,
            "by": (link.created_by.email if link.created_by else "") or "",
            "link": link,
        }
        for link in IssueLink.objects.filter(issue_id=issue.id).select_related("created_by").order_by("created_at")
        if str(link.url or "").startswith(("https://", "http://"))
    ]


def _drive_sources(issue, rows):
    """{drive id: {title, by: [emails], link}} of the Drive files and folders of the post: those
    linked on it (read as whoever pasted the link), then those written in its copy (read as whoever
    edited the item last, else whoever made it), the first time each."""
    out = {}
    for row in rows:
        source_id = drive_id(row["url"])
        if source_id and source_id not in out:
            out[source_id] = {"title": row["title"], "by": [row["by"]], "link": row["link"]}
    writers = []
    for person in (issue.updated_by, issue.created_by):
        email = (person.email if person else "") or ""
        if email and email not in writers:
            writers.append(email)
    for source_id in drive_ids_in(issue.description_html):
        if source_id not in out:
            out[source_id] = {"title": "", "by": writers, "link": None}
    return out


def _drive_url(project_id, issue_id):
    return lambda file_id: f"/api/public/portal/{project_id}/posts/{issue_id}/drive/{file_id}/"


def _going_out(files, media):
    """The media of the files a post goes out with, in their order; `media` is everything the item has."""
    have = {entry["id"] if entry["kind"] != "file" else f"asset:{entry['id']}": entry for entry in media}
    out = []
    for file in files:
        origin, _, address = file["key"].partition(":")
        entry = {"id": file["key"], "name": file.get("name") or "", "type": file.get("type") or "", "url": ""}
        if file["key"] in have:
            out.append(have[file["key"]])
        elif origin == "metricool" and of_metricool(address):
            # loaded there and tied to this post: it is only in that address
            out.append({**entry, "id": f"file:{uuid5(NAMESPACE_URL, address)}", "kind": "file", "url": address})
        else:
            out.append({**entry, "type": "", "kind": "unavailable"})
    return out


def _post_media(project_id, issue, rows):
    """A post's media: the files it goes out with once the team chose them; until then its uploaded images
    and videos, then the Drive files and folders linked on it or written in its copy, a folder's images
    and videos one after the other (a carousel)."""
    media = _item_media(project_id, issue, rows)
    files = client_files([issue.id]).get(issue.id)
    return media if files is None else _going_out(files, media)


def _item_media(project_id, issue, rows):
    media = _media(project_id, _attachments([issue.id]).get(issue.id, []))
    seen = {m["id"] for m in media}
    stream_url = _drive_url(project_id, issue.id)
    for source_id, source in _drive_sources(issue, rows).items():
        if source["link"] is not None:
            found = drive_media(source_id, source["title"], source["by"][0], stream_url)
            # what the client just got, for the team's warning in Ops
            check_link(source["link"])
        else:
            # a link in the copy may be a doc or anything else: only what is media shows
            found = next(
                (f for f in (drive_media(source_id, "", by, stream_url, only_media=True) for by in source["by"]) if f),
                [],
            )
        for entry in found:
            if entry["id"] not in seen:
                seen.add(entry["id"])
                media.append(entry)
    return media


def _drive_file(issue, file_id):
    """(email, {name, mimeType}) to stream one of the post's Drive media as, or None: a file linked
    on it or written in its copy, or an image or video of such a folder."""
    for source_id, source in _drive_sources(issue, _link_rows(issue)).items():
        for by in source["by"]:
            meta = streamable(source_id, file_id, by)
            if meta:
                return by, meta
    return None


def clock(seconds):
    """0:42, 12:05, 1:02:03."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _attachments(issue_ids):
    """{issue_id: [assets]} of uploaded image/video attachments, oldest first."""
    out = {}
    assets = FileAsset.objects.filter(
        issue_id__in=issue_ids,
        entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        is_uploaded=True,
        is_deleted=False,
    ).order_by("created_at")
    for asset in assets:
        if asset.external_source == "zil_cover":
            # the cover of the video, not another file of the post
            continue
        kind = str((asset.attributes or {}).get("type") or "").lower()
        if kind.startswith(MEDIA_TYPES):
            out.setdefault(asset.issue_id, []).append(asset)
    return out


def _covers(project_id, issue_ids):
    """{issue_id: [media]} for the lists: what can be shown of each post without asking Drive."""
    assets, chosen = _attachments(issue_ids), client_files(issue_ids)
    out = {issue_id: _media(project_id, rows) for issue_id, rows in assets.items()}
    for issue_id, files in chosen.items():
        shown = _going_out(files[:1], out.get(issue_id, []))
        out[issue_id] = [entry for entry in shown if entry["url"]]
    return out


def _labels(issue_ids):
    """{issue_id: [{name, color}]}, without the "Visible al cliente" marker."""
    out = {}
    rows = (
        IssueLabel.objects.filter(issue_id__in=issue_ids, label__deleted_at__isnull=True)
        .exclude(label__name__iexact=VISIBLE_LABEL)
        .values_list("issue_id", "label__name", "label__color")
        .order_by("label__name")
    )
    for issue_id, name, color in rows:
        out.setdefault(issue_id, []).append({"name": name, "color": color})
    return out


def _shown_state(issue, gone):
    """The item's state, or "Aprobado" for one in "Programado" that isn't going out any more: the client
    never reads as scheduled what somebody deleted in Metricool."""
    if issue.id in gone and simple_status(issue.state) == STATUS_SCHEDULED:
        return publication_state(issue.project_id, "approved", issue.state)
    return issue.state


def _post(issue, labels, media, gone, review=None):
    state = _shown_state(issue, gone)
    network = next((label["name"] for label in labels if label["name"].lower() in NETWORKS), None)
    return {
        "id": str(issue.id),
        "name": issue.name,
        "publish_date": issue.target_date.isoformat() if issue.target_date else None,
        # the hour it goes out (Ops' due time), "HH:MM"; None when the team set none
        "publish_time": issue.target_time.strftime("%H:%M") if issue.target_time else None,
        "status": simple_status(state),
        # the phase it is in, as the team named it
        "phase": state.name if state else None,
        "phase_group": state.group if state else None,
        "status_color": state.color if state else None,
        "network": network,
        "labels": labels,
        "thumbnail": media[0] if media else None,
        # rounds of changes left and until when (None where it isn't worked out: the calendar's dated posts)
        "review": review,
    }


def _parse_date(raw):
    try:
        return date.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None


class PortalBaseEndpoint(BaseAPIView):
    """Signed-in only (BaseAPIView: IsAuthenticated + session)."""

    def guard(self, request, project_id):
        return portal_for(request.user, project_id)


class PortalBrandsEndpoint(PortalBaseEndpoint):
    """GET: the brands whose portal the signed-in person is a client of ("Mis marcas"), and whether
    they are a production collaborator too (their "Mis tandas")."""

    def get(self, request):
        from plane.utils.zil_shoots import is_collaborator

        return Response(
            {
                "brands": [_brand(mapping, paused) for mapping, paused in client_brands(request.user)],
                "collaborator": is_collaborator(request.user),
            }
        )


class PortalBrandEndpoint(PortalBaseEndpoint):
    """GET: the brand's header (name, logo, color); `preview` when a team member is looking."""

    def get(self, request, project_id):
        try:
            _, project, mapping, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        return Response({**_brand(mapping), "preview": not is_client})


class PortalPostsEndpoint(PortalBaseEndpoint):
    """GET ?start=YYYY-MM-DD&end=YYYY-MM-DD: the calendar's posts in that range and those to review."""

    def get(self, request, project_id):
        try:
            portal, project, _, _ = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        issues = visible_issues(project).select_related("state")
        start = _parse_date(request.query_params.get("start"))
        end = _parse_date(request.query_params.get("end"))
        dated = issues.filter(target_date__isnull=False)
        if start:
            dated = dated.filter(target_date__gte=start)
        if end:
            dated = dated.filter(target_date__lte=end)
        # by day, then by hour (the ones without an hour last), as they go out
        by_time = ("target_date", F("target_time").asc(nulls_last=True), "sequence_id")
        dated = list(dated.order_by(*by_time)[:MAX_POSTS])
        # waiting for the client: for their yes, or shared with them with its window for changes still open;
        # not once approved or scheduled (they can still ask for changes on one of those, from the calendar)
        waiting = []
        live = issues.exclude(state__group="cancelled").select_related("zil_review")
        for issue in live.order_by(*by_time)[:MAX_POSTS]:
            state = post_review_status(portal, issue, getattr(issue, "zil_review", None))
            now = simple_status(issue.state)
            if now == STATUS_REVIEW or (state["open"] and now not in (STATUS_APPROVED, STATUS_SCHEDULED)):
                waiting.append((issue, state))
        waiting = waiting[:50]
        ids = {issue.id for issue in dated} | {issue.id for issue, _ in waiting}
        labels = _labels(ids)
        media = _covers(project.id, ids)
        gone = dropped(ids)
        return Response(
            {
                "posts": [_post(i, labels.get(i.id, []), media.get(i.id, []), gone) for i in dated],
                "to_review": [_post(i, labels.get(i.id, []), media.get(i.id, []), gone, state) for i, state in waiting],
            }
        )


class PortalPostEndpoint(PortalBaseEndpoint):
    """GET: one post as the client sees it: copy, media, links, date and simple status."""

    def get(self, request, project_id, issue_id):
        try:
            portal, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        issue = visible_issues(project).select_related("state", "created_by", "updated_by").filter(pk=issue_id).first()
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        labels = _labels([issue.id]).get(issue.id, [])
        rows = _link_rows(issue)
        media = _post_media(project.id, issue, rows)
        review = review_for(issue)
        return Response(
            {
                **_post(
                    issue,
                    labels,
                    [entry for entry in media if entry["kind"] == "file"],
                    dropped([issue.id]),
                    post_review_status(portal, issue, review),
                ),
                **_approval(issue, review, request.user, is_client),
                "description_html": issue.description_html or "<p></p>",
                # the text exactly as it goes out: the ficha's, or the script's copy (null: the description)
                "copy": client_copy(issue),
                # the script the client approved for this post, as they read it (null when there is none)
                "script": approved_script_of(issue),
                "media": media,
                # a Drive file or folder is shown as the post's media, not as a link (it may not open for them)
                "links": [{"title": row["title"], "url": row["url"]} for row in rows if not drive_id(row["url"])],
            }
        )


def _moment(comment):
    try:
        return comment.zil_moment
    except ZilCommentMoment.DoesNotExist:
        return None


def _comment(comment, team_ids, user):
    actor = comment.actor
    html = comment.comment_html or ""
    moment = _moment(comment)
    if moment and html.startswith(moment.label_html):
        # the portal shows the moment as its own button; Ops reads it from the text
        html = html[len(moment.label_html) :] or "<p></p>"
    return {
        "id": str(comment.id),
        "html": html,
        "moment": ({"media": moment.media, "at": moment.seconds, "label": clock(moment.seconds)} if moment else None),
        "created_at": comment.created_at.isoformat(),
        "author": (actor.display_name or actor.first_name or actor.email.split("@")[0]) if actor else "",
        "avatar_url": actor.avatar_url if actor else None,
        "is_team": bool(actor and actor.id in team_ids),
        "is_mine": bool(actor and actor.id == user.id),
    }


def _text_to_html(text):
    paragraphs = [escape(line) for line in text.replace("\r\n", "\n").split("\n")]
    return "".join(f"<p>{line}</p>" if line else "<p></p>" for line in paragraphs)


class PortalCommentsEndpoint(PortalBaseEndpoint):
    """GET: the post's conversation (external comments only). POST {text}: the client's comment."""

    def _issue(self, request, project_id, issue_id):
        _, project, _, is_client = self.guard(request, project_id)
        issue = visible_issues(project).filter(pk=issue_id).first()
        return project, issue, is_client

    def get(self, request, project_id, issue_id):
        try:
            project, issue, _ = self._issue(request, project_id, issue_id)
        except PortalDenied as exc:
            return _denied(exc)
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        team_ids = set(
            ProjectMember.objects.filter(project=project, is_active=True).values_list("member_id", flat=True)
        )
        # the latest ones past the cap, shown oldest first
        latest = (
            IssueComment.objects.filter(issue_id=issue.id, project_id=project.id, access="EXTERNAL")
            .select_related("actor", "zil_moment")
            .order_by("-created_at")[:MAX_COMMENTS]
        )
        return Response({"comments": [_comment(c, team_ids, request.user) for c in reversed(list(latest))]})

    def post(self, request, project_id, issue_id):
        # the team answers from Ops (an external comment); a client's changes go as a round
        # (drafts + "Enviar cambios", PortalSendChangesEndpoint), never one by one
        return Response({"error": "Send your changes as a round"}, status=status.HTTP_403_FORBIDDEN)


def _playable_video(project, issue, media_id):
    """One of the post's videos the portal plays itself (an unavailable Drive file has no seconds)."""
    return next(
        (
            m
            for m in _post_media(project.id, issue, _link_rows(issue))
            if m["id"] == media_id and m["kind"] in ("file", "drive") and m["type"].startswith("video/")
        ),
        None,
    )


def _clean_change(request):
    """(text, media_id, seconds) of a change, or a 400 Response."""
    text = str(request.data.get("text") or "").strip()
    if not text:
        return Response({"error": "Write the change"}, status=status.HTTP_400_BAD_REQUEST)
    if len(text) > MAX_COMMENT:
        return Response({"error": "Comment too long"}, status=status.HTTP_400_BAD_REQUEST)
    media_id = str(request.data.get("media") or "")
    seconds = None
    if media_id:
        try:
            seconds = int(request.data.get("at"))
        except (TypeError, ValueError):
            seconds = -1
        if not 0 <= seconds <= MAX_MOMENT:
            return Response({"error": "Unknown moment"}, status=status.HTTP_400_BAD_REQUEST)
    return text, media_id, seconds


def _draft(draft):
    return {
        "id": str(draft.id),
        "text": draft.text,
        "moment": (
            {"media": draft.media, "at": draft.seconds, "label": clock(draft.seconds)}
            if draft.media and draft.seconds is not None
            else None
        ),
        "created_at": draft.created_at.isoformat(),
    }


class PortalRoundBaseEndpoint(PortalBaseEndpoint):
    """A client's changes on a post they see, while its window is open."""

    def _context(self, request, project_id, issue_id):
        """(portal, project, issue, review) or a Response (404 / 403 for the team / 409 closed)."""
        try:
            portal, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        issue = visible_issues(project).select_related("state").filter(pk=issue_id).first()
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if not is_client:
            return Response({"error": "Answer from Zil Ops"}, status=status.HTTP_403_FORBIDDEN)
        review = review_for(issue)
        return portal, project, issue, review

    @staticmethod
    def _closed(portal, issue, review):
        state = post_review_status(portal, issue, review)
        if state["open"]:
            return None
        return Response({"error": "Changes are closed", "review": state}, status=status.HTTP_409_CONFLICT)


class PortalDraftsEndpoint(PortalRoundBaseEndpoint):
    """GET: the changes the client is writing on a post (theirs only). POST {text, media?, at?}: one more."""

    def get(self, request, project_id, issue_id):
        context = self._context(request, project_id, issue_id)
        if isinstance(context, Response):
            return context
        _, _, issue, _ = context
        drafts = ZilChangeDraft.objects.filter(issue_id=issue.id, actor=request.user)
        return Response({"drafts": [_draft(d) for d in drafts]})

    def post(self, request, project_id, issue_id):
        context = self._context(request, project_id, issue_id)
        if isinstance(context, Response):
            return context
        portal, project, issue, review = context
        closed = self._closed(portal, issue, review)
        if closed:
            return closed
        cleaned = _clean_change(request)
        if isinstance(cleaned, Response):
            return cleaned
        text, media_id, seconds = cleaned
        if media_id and _playable_video(project, issue, media_id) is None:
            return Response({"error": "Unknown moment"}, status=status.HTTP_400_BAD_REQUEST)
        if ZilChangeDraft.objects.filter(issue_id=issue.id, actor=request.user).count() >= MAX_DRAFTS:
            return Response({"error": "Too many changes"}, status=status.HTTP_400_BAD_REQUEST)
        draft = ZilChangeDraft.objects.create(
            issue_id=issue.id,
            project_id=project.id,
            actor=request.user,
            text=text,
            media=media_id,
            seconds=seconds if media_id else None,
            created_by_id=request.user.id,
        )
        return Response(_draft(draft), status=status.HTTP_201_CREATED)


class PortalDraftEndpoint(PortalRoundBaseEndpoint):
    """PATCH {text}: change a draft's text. DELETE: drop it. Only the client's own, while open."""

    def _mine(self, request, project_id, issue_id, draft_id):
        context = self._context(request, project_id, issue_id)
        if isinstance(context, Response):
            return context
        portal, _, issue, review = context
        draft = ZilChangeDraft.objects.filter(pk=draft_id, issue_id=issue.id, actor=request.user).first()
        if draft is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        return self._closed(portal, issue, review) or draft

    def patch(self, request, project_id, issue_id, draft_id):
        draft = self._mine(request, project_id, issue_id, draft_id)
        if isinstance(draft, Response):
            return draft
        text = str(request.data.get("text") or "").strip()
        if not text:
            return Response({"error": "Write the change"}, status=status.HTTP_400_BAD_REQUEST)
        if len(text) > MAX_COMMENT:
            return Response({"error": "Comment too long"}, status=status.HTTP_400_BAD_REQUEST)
        draft.text = text
        draft.save(update_fields=["text", "updated_at"])
        return Response(_draft(draft))

    def delete(self, request, project_id, issue_id, draft_id):
        draft = self._mine(request, project_id, issue_id, draft_id)
        if isinstance(draft, Response):
            return draft
        draft.delete(soft=False)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PortalSendChangesEndpoint(PortalRoundBaseEndpoint):
    """POST {confirm: true}: send the client's drafts to the team as one round of changes.

    Each draft becomes an external comment (with its second of the video, when it has one), the round
    is counted, and the team hears it once. `confirm` is the client's yes to "you'll have N rounds
    left" (or, on the last, "you won't be able to ask for more changes").
    """

    def post(self, request, project_id, issue_id):
        context = self._context(request, project_id, issue_id)
        if isinstance(context, Response):
            return context
        portal, project, issue, _ = context
        if request.data.get("confirm") is not True:
            return Response({"error": "Confirm the round"}, status=status.HTTP_400_BAD_REQUEST)
        videos = {}
        with transaction.atomic():
            # one round at a time, even from two tabs
            review = ZilPostReview.objects.select_for_update().filter(issue_id=issue.id).first()
            closed = self._closed(portal, issue, review)
            if closed:
                return closed
            drafts = list(ZilChangeDraft.objects.filter(issue_id=issue.id, actor=request.user))
            if not drafts:
                return Response({"error": "Nothing to send"}, status=status.HTTP_400_BAD_REQUEST)
            review.rounds_used += 1
            review.save(update_fields=["rounds_used", "updated_at"])
            comments = []
            for draft in drafts:
                label = ""
                if draft.media and draft.seconds is not None:
                    if draft.media not in videos:
                        videos[draft.media] = _playable_video(project, issue, draft.media)
                    video = videos[draft.media]
                    if video is not None:
                        label = (
                            f"<p><strong>{clock(draft.seconds)}</strong> · {escape(video['name'] or draft.media)}</p>"
                        )
                comment = IssueComment(
                    issue_id=issue.id,
                    project_id=project.id,
                    workspace_id=project.workspace_id,
                    actor=request.user,
                    access="EXTERNAL",
                    comment_html=label + _text_to_html(draft.text),
                    created_by_id=request.user.id,
                )
                comment.save(created_by_id=request.user.id)
                if label:
                    ZilCommentMoment.objects.create(
                        comment=comment,
                        media=draft.media,
                        seconds=draft.seconds,
                        label_html=label,
                        created_by_id=request.user.id,
                    )
                comments.append(comment)
            ZilChangeDraft.objects.filter(pk__in=[d.pk for d in drafts]).delete(soft=False)
        # one already scheduled is still going out as it was: the team hears it as urgent
        flag(issue.id, "client_changes")
        ids = [str(c.id) for c in comments]
        for index, comment in enumerate(comments):
            issue_activity.delay(
                type="comment.activity.created",
                requested_data=json.dumps(
                    {
                        "id": str(comment.id),
                        "comment_html": comment.comment_html,
                        # the team hears the whole round once, with the first comment's activity
                        "zil_round": {"round": review.rounds_used, "first": index == 0, "comments": ids},
                    },
                    cls=DjangoJSONEncoder,
                ),
                actor_id=str(request.user.id),
                issue_id=str(issue.id),
                project_id=str(project.id),
                current_instance=None,
                epoch=int(timezone.now().timestamp()),
            )
        return Response(
            {
                "comments": [_comment(c, set(), request.user) for c in comments],
                "review": post_review_status(portal, issue, review),
            },
            status=status.HTTP_201_CREATED,
        )


def _approval(issue, review, user, is_client):
    """What the client can do about approving: approve it (it's waiting for them) or take back the
    approval they just gave. The team previewing can do neither."""
    waiting = simple_status(issue.state) == STATUS_REVIEW
    return {
        "can_approve": bool(is_client and review and waiting),
        "can_undo_approval": bool(
            is_client and review and not waiting and review.approved_from_id and can_undo_approval(review, user)
        ),
    }


class PortalApproveEndpoint(PortalRoundBaseEndpoint):
    """POST: the client approves a post waiting for them: it moves on to "Programado" (or the state after
    "Aprobación cliente"), even once the window for changes is over. DELETE: take it back, for a few
    minutes, while nobody moved the post since. The team hears the move like any state change."""

    def _move(self, request, project, issue, to_state):
        before = json.dumps({"state_id": str(issue.state_id)}, cls=DjangoJSONEncoder)
        issue.state = to_state
        issue.updated_by = request.user
        issue.save(update_fields=["state", "updated_by", "updated_at"])
        issue_activity.delay(
            type="issue.activity.updated",
            requested_data=json.dumps({"state_id": str(to_state.id)}, cls=DjangoJSONEncoder),
            actor_id=str(request.user.id),
            issue_id=str(issue.id),
            project_id=str(project.id),
            current_instance=before,
            epoch=int(timezone.now().timestamp()),
            notification=True,
        )

    def _answer(self, issue, review, user):
        return Response(
            {
                "status": simple_status(issue.state),
                "phase": issue.state.name if issue.state else None,
                "phase_group": issue.state.group if issue.state else None,
                "status_color": issue.state.color if issue.state else None,
                **_approval(issue, review, user, True),
            }
        )

    def post(self, request, project_id, issue_id):
        context = self._context(request, project_id, issue_id)
        if isinstance(context, Response):
            return context
        _, project, issue, _ = context
        with transaction.atomic():
            review = ZilPostReview.objects.select_for_update().filter(issue_id=issue.id).first()
            if review is None or simple_status(issue.state) != STATUS_REVIEW:
                return Response(
                    {"error": "Not waiting for approval", "code": "not_in_review"}, status=status.HTTP_409_CONFLICT
                )
            if ZilChangeDraft.objects.filter(issue_id=issue.id, actor=request.user).exists():
                return Response(
                    {"error": "Send or drop your changes first", "code": "unsent_changes"},
                    status=status.HTTP_409_CONFLICT,
                )
            to_state = state_after_review(project)
            if to_state is None:
                return Response({"error": "No state to move to", "code": "no_state"}, status=status.HTTP_409_CONFLICT)
            review.approved_at = timezone.now()
            review.approved_by = request.user
            review.approved_from_id = issue.state_id
            review.save(update_fields=["approved_at", "approved_by", "approved_from", "updated_at"])
            self._move(request, project, issue, to_state)
        try:
            record_approval(issue)
        except Exception:
            # the approval stands; without a copy of what was approved, the team is asked to check it
            logger.exception("approved post not recorded", extra={"issue": str(issue.id)})
        return self._answer(issue, review, request.user)

    def delete(self, request, project_id, issue_id):
        context = self._context(request, project_id, issue_id)
        if isinstance(context, Response):
            return context
        _, project, issue, _ = context
        with transaction.atomic():
            review = (
                ZilPostReview.objects.select_for_update(of=("self",))
                .select_related("approved_from")
                .filter(issue_id=issue.id)
                .first()
            )
            if (
                review is None
                or review.approved_from is None
                or not can_undo_approval(review, request.user)
                or simple_status(issue.state) == STATUS_REVIEW
            ):
                return Response({"error": "Can't undo", "code": "cannot_undo"}, status=status.HTTP_409_CONFLICT)
            if held([issue.id], STATE):
                # it is on its way: the team hears that the client wants it back
                flag(issue.id, "client_undo")
                tell_changes(issue, request.user, undo=True)
                return Response({"error": "Already scheduled", "code": "scheduled"}, status=status.HTTP_409_CONFLICT)
            if issue.state_id != getattr(state_after_review(project), "id", None):
                # the team moved it on since
                return Response({"error": "Can't undo", "code": "cannot_undo"}, status=status.HTTP_409_CONFLICT)
            back = review.approved_from
            review.approved_at = None
            review.approved_by = None
            review.approved_from = None
            review.save(update_fields=["approved_at", "approved_by", "approved_from", "updated_at"])
            self._move(request, project, issue, back)
            drop_approval(issue.id)
        return self._answer(issue, review, request.user)


class PortalVisitEndpoint(PortalBaseEndpoint):
    """POST: the client is in the portal (it says so when it loads), for the team's "Último ingreso".
    The team previewing it isn't recorded."""

    def post(self, request, project_id):
        try:
            _, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        if is_client:
            record_visit(project, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PortalPostActivityEndpoint(PortalBaseEndpoint):
    """A client's activity on a post they see, for the team (the team previewing isn't recorded)."""

    def _issue(self, request, project_id, issue_id):
        """(project, issue) for a client, None for the team, or a Response (denied / 404)."""
        try:
            _, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        issue = visible_issues(project).filter(pk=issue_id).first()
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        return (project, issue) if is_client else None


class PortalPostViewEndpoint(PortalPostActivityEndpoint):
    """POST: the client opened the post."""

    def post(self, request, project_id, issue_id):
        found = self._issue(request, project_id, issue_id)
        if isinstance(found, Response):
            return found
        if found:
            record_post_view(*found, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


VIDEO_ID = re.compile(r"^(drive:[A-Za-z0-9_-]{10,100}|[0-9a-f-]{36})$")


class PortalVideoWatchEndpoint(PortalPostActivityEndpoint):
    """POST {media, name, duration, ranges: [[start, end]]}: seconds of one of the post's videos the
    client just played (the portal reports them every few seconds while it plays and when it stops)."""

    def post(self, request, project_id, issue_id):
        found = self._issue(request, project_id, issue_id)
        if isinstance(found, Response):
            return found
        media = str(request.data.get("media") or "")
        duration = request.data.get("duration")
        if (
            not VIDEO_ID.match(media)
            or isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not 0 < duration <= MAX_DURATION
        ):
            return Response({"error": "Invalid video"}, status=status.HTTP_400_BAD_REQUEST)
        duration = int(round(duration))
        ranges = clean_ranges(request.data.get("ranges"), duration)
        if ranges is None:
            return Response({"error": "Invalid ranges"}, status=status.HTTP_400_BAD_REQUEST)
        if not found:
            return Response(status=status.HTTP_204_NO_CONTENT)
        project, issue = found
        name = str(request.data.get("name") or "")
        if not media.startswith("drive:"):
            # an attachment: one of this post's own videos, under its own name
            asset = next((a for a in _attachments([issue.id]).get(issue.id, []) if str(a.id) == media), None)
            if asset is None or not _is_video_asset(asset):
                return Response({"error": "Invalid video"}, status=status.HTTP_400_BAD_REQUEST)
            name = (asset.attributes or {}).get("name") or name
        record_watch(project, issue, request.user, media, name, ranges, duration)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _is_video_asset(asset):
    return str((asset.attributes or {}).get("type") or "").lower().startswith("video/")


class PortalDocumentsEndpoint(PortalBaseEndpoint):
    """GET: what the team put in the brand's "Cliente" folder: its sub-folders and pages, each with its
    parent (the folder itself is the root), so the portal shows the same tree."""

    def get(self, request, project_id):
        try:
            portal, _, _, _ = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        folders, pages = folder_tree(portal)
        root = str(portal.pages_folder_id)

        def parent_of(page):
            return None if str(page.parent_id) == root else str(page.parent_id)

        return Response(
            {
                "folders": [
                    {"id": str(f.id), "name": f.name or "", "parent_id": parent_of(f)}
                    for f in folders.order_by("sort_order", "name")[:MAX_DOCUMENTS]
                ],
                "documents": [
                    {
                        "id": str(page.id),
                        "name": page.name or "",
                        "updated_at": page.updated_at.isoformat(),
                        "parent_id": parent_of(page),
                    }
                    for page in pages.order_by("-updated_at")[:MAX_DOCUMENTS]
                ],
            }
        )


class PortalDocumentEndpoint(PortalBaseEndpoint):
    """GET: one page of the "Cliente" folder, read-only."""

    def get(self, request, project_id, page_id):
        try:
            portal, _, _, _ = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        page = folder_pages(portal).filter(pk=page_id).first()
        if page is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "id": str(page.id),
                "name": page.name or "",
                "updated_at": page.updated_at.isoformat(),
                "description_html": page.description_html or "<p></p>",
            }
        )


def _page_comment(comment, team_ids, user):
    actor = comment.actor
    return {
        "id": str(comment.id),
        "html": comment.comment_html or "",
        "created_at": comment.created_at.isoformat(),
        "author": (actor.display_name or actor.first_name or actor.email.split("@")[0]) if actor else "",
        "avatar_url": actor.avatar_url if actor else None,
        "is_team": bool(actor and actor.id in team_ids),
        "is_mine": bool(actor and actor.id == user.id),
    }


class PortalDocumentCommentsEndpoint(PortalBaseEndpoint):
    """GET: the conversation on a document of the "Cliente" folder. POST {text}: the client's comment."""

    def _page(self, request, project_id, page_id):
        portal, project, _, is_client = self.guard(request, project_id)
        return project, folder_pages(portal).filter(pk=page_id).first(), is_client

    def get(self, request, project_id, page_id):
        try:
            project, page, _ = self._page(request, project_id, page_id)
        except PortalDenied as exc:
            return _denied(exc)
        if page is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        team_ids = set(
            ProjectMember.objects.filter(project=project, is_active=True).values_list("member_id", flat=True)
        )
        latest = ZilPageComment.objects.filter(page=page).select_related("actor").order_by("-created_at")[:MAX_COMMENTS]
        return Response({"comments": [_page_comment(c, team_ids, request.user) for c in reversed(list(latest))]})

    def post(self, request, project_id, page_id):
        try:
            project, page, is_client = self._page(request, project_id, page_id)
        except PortalDenied as exc:
            return _denied(exc)
        if page is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if not is_client:
            return Response({"error": "Answer from Zil Ops"}, status=status.HTTP_403_FORBIDDEN)
        text = str(request.data.get("text") or "").strip()
        if not text:
            return Response({"error": "Write a comment"}, status=status.HTTP_400_BAD_REQUEST)
        if len(text) > MAX_COMMENT:
            return Response({"error": "Comment too long"}, status=status.HTTP_400_BAD_REQUEST)
        comment = ZilPageComment(
            page=page,
            project_id=project.id,
            workspace_id=project.workspace_id,
            actor=request.user,
            comment_html=_text_to_html(text),
        )
        comment.save(created_by_id=request.user.id)
        notify_page_comment(page, comment, request.user)
        return Response(_page_comment(comment, set(), request.user), status=status.HTTP_201_CREATED)


class PortalDriveStreamEndpoint(PortalBaseEndpoint):
    """GET: the bytes of a Drive video (or image) of a visible post (linked on it, written in its
    copy, or inside such a folder), read as whoever pasted the link, in pieces (HTTP Range) so the
    player can jump to any second. Nothing else of Drive goes through here: a file not of this post
    is a 404."""

    def get(self, request, project_id, issue_id, file_id):
        try:
            _, project, _, _ = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        issue = visible_issues(project).select_related("created_by", "updated_by").filter(pk=issue_id).first()
        found = _drive_file(issue, file_id) if issue else None
        if found is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        by, meta = found
        upstream = open_stream(file_id, by, _bounded_range(request.headers.get("Range")))
        if upstream is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)

        def chunks():
            try:
                yield from upstream.iter_content(chunk_size=64 * 1024)
            finally:
                upstream.close()

        response = StreamingHttpResponse(chunks(), status=upstream.status_code, content_type=meta["mimeType"])
        for header in ("Content-Length", "Content-Range"):
            if upstream.headers.get(header):
                response[header] = upstream.headers[header]
        response["Accept-Ranges"] = "bytes"
        response["Cache-Control"] = "private, max-age=300"
        response["X-Content-Type-Options"] = "nosniff"
        return response


def _bounded_range(raw):
    """The player's Range, at most STREAM_PIECE bytes at a time: a request never holds a worker for a
    whole video (the player asks for the next piece). The first request gets the first piece."""
    match = re.fullmatch(r"bytes=(\d+)-(\d*)", str(raw or "").strip())
    start = int(match.group(1)) if match else 0
    end = start + STREAM_PIECE - 1
    if match and match.group(2):
        end = min(end, int(match.group(2)))
    return f"bytes={start}-{end}"


class PortalAssetEndpoint(PortalBaseEndpoint):
    """GET: redirect to a file the client may see: a visible post's media or description image, an
    image in an external comment on one, or an image in a page of the "Cliente" folder."""

    def get(self, request, project_id, asset_id):
        try:
            portal, project, _, _ = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        asset = FileAsset.objects.filter(pk=asset_id, project_id=project.id, is_uploaded=True, is_deleted=False).first()
        if asset is None or not self._allowed(asset, portal, project):
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        # Inline only for an allow-listed image type, which S3Storage pins as the response
        # Content-Type; any other type downloads (upstream's INLINE_SAFE_MIME_TYPES).
        attributes = asset.attributes or {}
        url = S3Storage(request=request).generate_presigned_url(
            object_name=asset.asset.name,
            disposition="inline",
            filename=attributes.get("name"),
            content_type=attributes.get("type"),
        )
        return HttpResponseRedirect(url)

    def _allowed(self, asset, portal, project):
        types = FileAsset.EntityTypeContext
        if asset.entity_type in (types.ISSUE_ATTACHMENT, types.ISSUE_DESCRIPTION):
            return asset.issue_id is not None and visible_issues(project).filter(pk=asset.issue_id).exists()
        if asset.entity_type == types.COMMENT_DESCRIPTION:
            return (
                asset.comment_id is not None
                and IssueComment.objects.filter(
                    Q(pk=asset.comment_id), access="EXTERNAL", issue__in=visible_issues(project)
                ).exists()
            )
        if asset.entity_type == types.PAGE_DESCRIPTION:
            return asset.page_id is not None and folder_pages(portal).filter(pk=asset.page_id).exists()
        return False


class PortalInviteEndpoint(BaseAPIView):
    """The invitation link. GET: who it is for and whether they still have to choose a password.
    POST {password}: chooses it (when they have none yet), spends the link and signs them in."""

    permission_classes = [AllowAny]

    def get(self, request, token):
        client = client_for_token(token)
        if client is None:
            return Response({"error": "invalid"}, status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "email": client.email,
                "brand": client.brand_project.project.name,
                "project_id": str(client.brand_project.project_id),
                "needs_password": needs_password(client.user),
                "unit": portal_unit(client.brand_project.workspace.slug),
            }
        )

    def post(self, request, token):
        client = client_for_token(token)
        if client is None:
            return Response({"error": "invalid"}, status=status.HTTP_404_NOT_FOUND)
        user = client.user
        project_id = str(client.brand_project.project_id)
        if not needs_password(user):
            # an account with its own password signs in with it: the link only takes them there
            if not use_invite(client):
                return Response({"error": "invalid"}, status=status.HTTP_404_NOT_FOUND)
            return Response({"project_id": project_id, "sign_in": True})
        password = str(request.data.get("password") or "")
        if len(password) < 8 or not is_password_strong(password):
            return Response({"error": "weak_password"}, status=status.HTTP_400_BAD_REQUEST)
        if not use_invite(client):
            return Response({"error": "invalid"}, status=status.HTTP_404_NOT_FOUND)
        user.set_password(password)
        user.is_password_autoset = False
        fields = ["password", "is_password_autoset", "last_login_time", "last_active", "last_login_medium"]
        now = timezone.now()
        user.last_login_time = now
        user.last_active = now
        user.last_login_medium = "email"
        user.save(update_fields=fields)
        user_login(request=request, user=user, is_space=True)
        return Response({"project_id": project_id})
