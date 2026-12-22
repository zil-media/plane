# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Preparing, reviewing and scheduling a brand's posts from Ops, and everything done to them after.

What a post is lives in its ficha (plane.utils.zil_publication_sheet) and what happens in Metricool in
plane.utils.zil_publication_send; here they are only asked for and shown.
"""

# Python imports
import re
from collections.abc import Mapping
from datetime import date, time, timedelta

# Django imports
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.http import StreamingHttpResponse
from django.utils import timezone

# Third party imports
import requests
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.bgtasks.zil_publication_task import restart_brand, stop_brand
from plane.db.models import (
    FileAsset,
    Issue,
    ProjectMember,
    ZilBrandOps,
    ZilBrandProject,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPublication,
    ZilPublicationAlert,
    ZilPublicationTarget as Target,
)
from plane.settings.storage import S3Storage
from plane.utils import zil_drive
from plane.utils import zil_publication_media as media
from plane.utils import zil_publication_send as send
from plane.utils import zil_publication_sheet as sheets
from plane.utils import zil_publication_watch as watch
from plane.utils.zil_cm_board import month_bounds
from plane.utils.zil_metricool import MetricoolError, metricool_enabled, sending_enabled
from plane.utils.zil_publication_rules import KINDS, NETWORKS, STORY_SERIES, TITLE_LIMIT, needs_cover
from ..base import BaseAPIView
from .zil_brand import brand_mapping
from .zil_publications import _iso, _person

MAX_ITEMS = 60
MAX_TEXT = 20000
MAX_PREVIEW = 80 * 1024
STREAM_PIECE = 8 * 1024 * 1024
USERNAME = re.compile(r"^[A-Za-z0-9._]{1,30}$")
PREVIEW = re.compile(r"^data:image/jpeg;base64,[A-Za-z0-9+/=]+$")


class Refused(Exception):
    """An answer the person has to read: its code, and what they need to understand it."""

    def __init__(self, code, http=status.HTTP_409_CONFLICT, **data):
        super().__init__(code)
        self.http = http
        self.data = {"error": code, "code": code, **data}


def _bad(field):
    return Refused("invalid", status.HTTP_400_BAD_REQUEST, field=field)


# ---------------------------------------------------------------------------
# What the web shows
# ---------------------------------------------------------------------------


def _file(file):
    """A file without whose eyes it was read with."""
    return {name: value for name, value in file.items() if name != "by"}


# someone deleted it in Metricool: Ops still has it as scheduled, and it isn't going out
GONE = Exists(
    ZilMetricoolPost.objects.filter(
        account=OuterRef("account"), post_uuid=OuterRef("post_uuid"), removed_at__isnull=False
    )
)


def _removed(target):
    return target.gone and target.state in (Target.SCHEDULED, Target.PAUSED)


def serialize_target(target):
    return {
        "id": str(target.id),
        "network": target.network,
        "handle": target.handle,
        "state": target.state,
        "publish_at": _iso(target.publish_at),
        "cause": "" if target.state == Target.SENDING else target.cause,
        "detail": target.detail,
        "url": target.url or None,
        "removed": _removed(target),
        # a send nobody answered about, once Ops stopped looking by itself
        "undecided": target.state == Target.UNCONFIRMED and target.searches >= send.LOOKS,
        "scheduled_by": _person(target.scheduled_by),
    }


def overall(targets):
    """One state for a post's networks: the one that needs someone first."""
    states = {target.state for target in targets}
    order = (
        Target.UNCONFIRMED,
        Target.FAILED,
        Target.SENDING,
        Target.PAUSED,
        Target.BY_HAND,
        Target.SCHEDULED,
        Target.PUBLISHED,
    )
    return next((state for state in order if state in states), None)


def _targets(publication):
    return [
        target
        for target in publication.targets.annotate(gone=GONE).select_related("scheduled_by").order_by("created_at")
        if target.state != Target.CANCELLED
    ]


def group_of(problems, targets, networks, reviewed):
    """Where the post is in the way out: "done" (in every network), "client" (only their yes is
    missing), "fix", "review" (nothing wrong, nobody looked) or "ready"."""
    missing = set(networks) - {target.network for target in targets if target.state != Target.FAILED}
    if targets and not missing:
        return "done"
    stops = sheets.blocked(problems)
    if stops:
        return "client" if all(row["code"] == "not_approved" for row in stops) else "fix"
    return "ready" if reviewed else "review"


def _serialize_event(event):
    return {
        "id": str(event.id),
        "kind": event.kind,
        "network": event.network,
        "at": _iso(event.created_at),
        "actor": _person(event.actor),
        "data": event.data,
    }


def serialize_sheet(publication, issue, context, now, full=True):
    sheet = sheets.as_sheet(publication, issue)
    approval = sheets.approval_of(publication, sheet, context.portal, context.review(issue))
    targets = _targets(publication)
    live = [target for target in targets if target.state in (*Target.LIVE, Target.PUBLISHED)]
    # what is wrong with something already in is told by its alerts, not as a check to pass
    pending = set(sheet["networks"]) - {target.network for target in live}
    if pending or not live:
        found = sheets.problems(publication, sheet, context, issue, now, approval)
    else:
        found = sheets.item_warnings(publication)
    changed = sheets.item_changes(publication)
    prints = sheets.full_print(sheet)
    reviewed = publication.reviewed_print == prints
    out = {
        "issue": {
            "id": str(issue.id),
            "name": issue.name,
            "sequence_id": issue.sequence_id,
            "date": issue.target_date.isoformat() if issue.target_date else None,
            "time": issue.target_time.strftime("%H:%M") if issue.target_time else None,
            "state": {"name": issue.state.name, "color": issue.state.color, "group": issue.state.group}
            if issue.state
            else None,
        },
        **{
            name: getattr(publication, name)
            for name in (
                "kind",
                "networks",
                "text",
                "texts",
                "cover_preview",
                "first_comment",
                "collaborators",
                "video_title",
                "by_hand",
                "by_hand_note",
            )
        },
        "files": [_file(file) for file in publication.files],
        "cover": {
            "ms": publication.cover.get("ms"),
            "file": _file(publication.cover["file"]) if publication.cover.get("file") else None,
        },
        "needs_cover": needs_cover(publication.kind, publication.files),
        "problems": found,
        "group": group_of(found, targets, sheet["networks"], reviewed),
        "print": prints,
        "reviewed": {"at": _iso(publication.reviewed_at), "by": _person(publication.reviewed_by)} if reviewed else None,
        "approval": approval,
        "targets": [serialize_target(target) for target in targets],
        "state": overall(targets),
        "pending": publication.pending_at is not None,
        "item_changes": changed,
    }
    if not full:
        return out
    item = [] if set(publication.source.get("own") or []).isdisjoint({"files"}) else media.item_files(issue)
    return {
        **out,
        "source": {
            "from": publication.source.get("from") or "description",
            "before": publication.source.get("before") or "",
            "own": publication.source.get("own") or [],
            "item_text": (publication.source.get("item") or {}).get("text") or "",
        },
        # everything the item has, to put back what was taken out
        "item_files": [_file(file) for file in item or publication.files],
        "flags": publication.flags,
        "repeat_accepted": publication.repeat_print == prints,
        "events": [
            _serialize_event(event) for event in publication.events.select_related("actor").order_by("-created_at")[:50]
        ],
        "deviations": _deviations(publication, issue, now),
    }


def _deviations(publication, issue, now):
    """What each scheduled network has otherwise than Ops, to choose which one stays."""
    out = []
    rows = {
        post.post_uuid: post
        for post in ZilMetricoolPost.objects.filter(
            post_uuid__in=[t.post_uuid for t in publication.targets.all() if t.post_uuid]
        )
    }
    active = {target.network for target in publication.targets.all() if target.state != Target.CANCELLED}
    for target in publication.targets.all():
        kind, changed = watch.deviation(target, rows.get(target.post_uuid), issue, now)
        if kind is None:
            continue
        post = rows.get(target.post_uuid)
        out.append(
            {
                "target": str(target.id),
                "network": target.network,
                "kind": kind,
                "changed": changed,
                "there": {
                    "text": post.shape.get("text", post.text),
                    "date": post.shape.get("date") or _iso(post.publish_at)[:16],
                    "files": post.files,
                    "thumbnail": post.thumbnail,
                }
                if post
                else None,
                # restored while another one of that network is in: only one can stay
                "twice": kind == "restored" and target.network in active,
            }
        )
    return out


# ---------------------------------------------------------------------------
# What a person saves
# ---------------------------------------------------------------------------


def _clean_date(value):
    if value in (None, ""):
        return None
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        raise _bad("date") from None
    if not 2000 <= day.year < 2100:
        raise _bad("date")
    return day


def _clean_time(value):
    if value in (None, ""):
        return None
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
        raise _bad("time")
    return time.fromisoformat(str(value))


def _clean_text(value, field, limit=MAX_TEXT):
    if not isinstance(value, str) or len(value) > limit:
        raise _bad(field)
    return _plain(value.replace("\r\n", "\n"))


def _plain(value):
    """Without the null character nor half a character: the database takes neither, and nobody writes them
    on purpose."""
    return str(value).replace("\x00", "").encode("utf-8", "ignore").decode()


def _names(value, known, field):
    """A list of names out of the known ones."""
    if not isinstance(value, list) or any(not isinstance(name, str) or name not in known for name in value):
        raise _bad(field)
    return value


def _clean_files(value, publication, issue):
    """The files by key, in the order they go out: only the item's, or the ficha's own."""
    if not isinstance(value, list) or len(value) > MAX_ITEMS or any(not isinstance(key, str) for key in value):
        raise _bad("files")
    if len(set(value)) != len(value):
        raise _bad("files")
    # the ficha's own first: one that is scheduled keeps the file that was reviewed
    known = {file["key"]: file for file in [*media.item_files(issue), *publication.files]}
    if any(key not in known for key in value):
        raise _bad("files")
    return [known[key] for key in value]


def _clean_cover(value, publication, issue):
    if not isinstance(value, dict):
        raise _bad("cover")
    out, ms, key = {}, value.get("ms"), value.get("file")
    if ms is not None:
        if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not 0 <= ms <= 24 * 3600 * 1000:
            raise _bad("cover")
        out["ms"] = int(ms)
    if key and not isinstance(key, str):
        raise _bad("cover")
    if key:
        have = publication.cover.get("file") or {}
        if have.get("key") == key:
            out["file"] = have
        else:
            match = re.fullmatch(r"asset:([0-9a-f-]{36})", str(key))
            asset = (
                match
                and FileAsset.objects.filter(
                    pk=match.group(1), issue_id=issue.id, is_uploaded=True, is_deleted=False
                ).first()
            )
            if asset:
                # it is the cover, not another file of the post
                asset.external_source = "zil_cover"
                asset.save(update_fields=["external_source", "updated_at"])
                out["file"] = media.look_again(issue, {"key": key})
            else:
                found = {file["key"]: file for file in media.item_files(issue)}.get(key)
                if found is None:
                    raise _bad("cover")
                out["file"] = found
    return out


def _named_files(data):
    """The files a request says where to put. One just uploaded is already in the item, and taking it as
    a change of someone else's would refuse the very request that places it."""
    files, cover = data.get("files"), data.get("cover")
    return {
        *(str(key) for key in (files if isinstance(files, list) else [])),
        *([str(cover["file"])] if isinstance(cover, dict) and cover.get("file") else []),
    }


def _clean(data, publication, issue):
    """The fields of the request, checked. Only what came."""
    out = {}
    if "text" in data:
        out["text"] = _clean_text(data["text"], "text")
    if "texts" in data:
        texts = data["texts"]
        if not isinstance(texts, dict) or not set(texts) <= set(NETWORKS):
            raise _bad("texts")
        out["texts"] = {name: _clean_text(text, "texts") for name, text in texts.items() if text is not None}
    if "networks" in data:
        chosen = _names(data["networks"], NETWORKS, "networks")
        out["networks"] = [network for network in NETWORKS if network in chosen]
    if "kind" in data:
        if data["kind"] not in (*KINDS, ""):
            raise _bad("kind")
        out["kind"] = data["kind"]
    if "files" in data:
        out["files"] = _clean_files(data["files"], publication, issue)
    if "cover" in data:
        out["cover"] = _clean_cover(data["cover"], publication, issue)
        cover_file = (out["cover"].get("file") or {}).get("key")
        chosen = out.get("files", publication.files)
        if cover_file and len(chosen) > 1 and any(file["key"] == cover_file for file in chosen):
            # an image of the item chosen as the cover stops being one of the files that go out
            out["files"] = [file for file in chosen if file["key"] != cover_file]
    if "cover_preview" in data:
        preview = data["cover_preview"] or ""
        if not isinstance(preview, str) or (preview and (len(preview) > MAX_PREVIEW or not PREVIEW.fullmatch(preview))):
            raise _bad("cover_preview")
        out["cover_preview"] = preview
    if "first_comment" in data:
        out["first_comment"] = _clean_text(data["first_comment"], "first_comment")
    if "collaborators" in data:
        if not isinstance(data["collaborators"] or [], list):
            raise _bad("collaborators")
        names = [str(name).strip().lstrip("@").lower() for name in data["collaborators"] or []]
        if any(not USERNAME.fullmatch(name) for name in names) or len(names) > 10:
            raise _bad("collaborators")
        out["collaborators"] = list(dict.fromkeys(names))
    if "video_title" in data:
        out["video_title"] = _clean_text(data["video_title"], "video_title", TITLE_LIMIT)
    if "by_hand" in data:
        out["by_hand"] = data["by_hand"] is True
    if "date" in data:
        out["date"] = _clean_date(data["date"])
    if "time" in data:
        out["time"] = _clean_time(data["time"])
    return out


def _clean_outside(value, sheet, user, now):
    """Who said yes and how, for a post approved outside the portal or changed after it."""
    if not isinstance(value, dict):
        raise _bad("outside")
    who, reason = (_plain(value.get(name) or "").strip()[:255] for name in ("who", "reason"))
    if not who or not reason:
        raise _bad("outside")
    return {
        "who": who,
        "reason": reason,
        "when": _iso(now),
        "by": str(user.id),
        "print": sheets.client_print(sheet),
    }


OWN = ("text", "texts", "files", "networks", "kind")


def save_sheet(publication, issue, context, data, user, now):
    """Save what a person changed. What is already scheduled is changed in Metricool first; anything
    else is only the ficha and the item. Returns what became of each network, or None."""
    if "seen" in data and data["seen"] != sheets.full_print(sheets.as_sheet(publication, issue)):
        raise Refused("changed_meanwhile")
    fields = _clean(data, publication, issue)
    sheet = {**sheets.as_sheet(publication, issue), **fields}
    sheet.pop("cover_preview", None)
    if "files" in fields and not needs_cover(sheet["kind"], sheet["files"]):
        sheet["cover"] = fields["cover"] = {}
    elif "files" in fields and "cover" not in fields and publication.files and sheet["files"]:
        if sheet["files"][0]["key"] != publication.files[0]["key"]:
            # the frame was of another video
            sheet["cover"], fields["cover"], fields["cover_preview"] = {}, {}, ""
    if data.get("repeat") is True:
        publication.repeat_print = sheets.full_print(sheet)
        publication.save(update_fields=["repeat_print", "updated_at"])
        send.note(publication, "repeat", user)
    if "outside" in data:
        publication.outside = _clean_outside(data["outside"], sheet, user, now) if data["outside"] else {}
        publication.save(update_fields=["outside", "updated_at"])
        if publication.outside:
            send.note(
                publication, "outside", user, who=publication.outside["who"], reason=publication.outside["reason"]
            )
            # someone answers for it as it is now, whatever was asked before
            watch.unflag(publication, *watch.FLAGS)
    if "by_hand_note" in data:
        publication.by_hand_note = _clean_text(data["by_hand_note"], "by_hand_note", 255)
        publication.save(update_fields=["by_hand_note", "updated_at"])
    if not fields:
        return None
    if publication.targets.filter(state__in=Target.LIVE).exists():
        return _save_live(publication, issue, context, sheet, fields, data, user, now)
    with transaction.atomic():
        for name, value in fields.items():
            if name not in ("date", "time"):
                setattr(publication, name, value)
        own = {
            *(publication.source.get("own") or []),
            *(("text" if name == "texts" else name) for name in fields if name in OWN),
        }
        publication.source = {**publication.source, "own": sorted(own)}
        if "text" in fields:
            publication.source["sure"] = True
        publication.save()
        dates = {f"target_{name}": fields[name] for name in ("date", "time") if name in fields}
        if dates:
            send.move_item(issue, user, **dates)
        if "networks" in fields or "kind" in fields:
            sheets.sync_labels(issue, publication.networks, publication.kind, user)
    return None


def _save_live(publication, issue, context, sheet, fields, data, user, now):
    if sheet["by_hand"] != publication.by_hand:
        raise Refused("cancel_first")
    if not sheet["networks"]:
        # taking the last network out is cancelling, and that asks first
        raise Refused("cancel_first")
    found = sheets.problems(publication, sheet, context, issue, now)
    # the client's yes doesn't stop a correction to something already going out: it is asked for after
    stops = [row for row in sheets.blocked(found) if row["field"] != "approval"]
    if stops:
        raise Refused("blocked", problems=stops)
    if "cover_preview" in fields:
        # it goes with the cover: what no network took isn't shown as the one it has
        sheet["cover_preview"] = fields["cover_preview"]
    return send.edit(publication, sheet, user, over=data.get("over") is True)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


class PublicationBase(BaseAPIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not isinstance(request.data, Mapping):
            raise _bad("body")

    def mapping(self, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None or not metricool_enabled():
            raise Refused("not_a_brand", status.HTTP_404_NOT_FOUND)
        return mapping

    def issue(self, project_id, issue_id):
        issue = (
            Issue.issue_objects.filter(pk=issue_id, project_id=project_id)
            .select_related("state", "created_by", "updated_by")
            .first()
        )
        if issue is None:
            raise Refused("not_found", status.HTTP_404_NOT_FOUND)
        return issue

    def issues(self, project_id, ids):
        """The items asked for, in order. One that isn't there any more stops the request."""
        if not isinstance(ids, list) or not 0 < len(ids) <= MAX_ITEMS:
            raise _bad("issues")
        try:
            found = {
                str(issue.id): issue
                for issue in Issue.issue_objects.filter(pk__in=ids, project_id=project_id).select_related(
                    "state", "created_by", "updated_by"
                )
            }
        except (ValueError, TypeError):
            raise _bad("issues") from None
        if any(str(issue_id) not in found for issue_id in ids):
            raise Refused("not_found", status.HTTP_404_NOT_FOUND)
        return [found[str(issue_id)] for issue_id in dict.fromkeys(ids)]

    def handle_exception(self, exc):
        if isinstance(exc, Refused):
            return Response(exc.data, status=exc.http)
        if isinstance(exc, send.SendError):
            return Response(
                {"error": exc.code, "code": exc.code, "detail": exc.detail, **exc.data}, status=status.HTTP_409_CONFLICT
            )
        if isinstance(exc, MetricoolError):
            code = f"metricool_{exc.code}"
            return Response({"error": code, "code": code, "detail": exc.detail}, status=status.HTTP_502_BAD_GATEWAY)
        return super().handle_exception(exc)


class ZilPublicationPlanEndpoint(PublicationBase):
    """GET ?month=2026-12 → every post of the month with its ficha, what stops it and where it is."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        mapping = self.mapping(slug, project_id)
        bounds = month_bounds(request.query_params.get("month"))
        if bounds is None:
            raise _bad("month")
        now, context = timezone.now(), sheets.Context(mapping)
        issues = sheets.month_items(mapping.project, *bounds)
        fichas = sheets.sheets_of(issues, mapping)
        ops = ZilBrandOps.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
        return Response(
            {
                "sending": sending_enabled(),
                "note": ops.note if ops else "",
                "from_ops": bool(context.account and context.account.from_ops),
                "paused": bool(context.account and context.account.paused_at),
                "linked": context.account is not None,
                "handles": context.account.handles if context.account else {},
                "posts": [serialize_sheet(fichas[issue.id], issue, context, now, full=False) for issue in issues],
            },
            status=status.HTTP_200_OK,
        )


class ZilPublicationSheetEndpoint(PublicationBase):
    """GET → the ficha of a post, whole. PUT {seen, …fields, repeat, outside, over} saves what changed:
    in Metricool first when it is already scheduled there."""

    def _answer(self, publication, issue, context, result=None):
        publication.refresh_from_db()
        issue.refresh_from_db()
        data = serialize_sheet(publication, issue, context, timezone.now())
        ops = ZilBrandOps.objects.filter(zil_brand_id=publication.zil_brand_id).first()
        account = context.account
        return Response(
            {
                **data,
                "note": ops.note if ops else "",
                "sending": sending_enabled(),
                "account": {
                    "name": account.name,
                    "handles": account.handles,
                    "from_ops": account.from_ops,
                    "paused": account.paused_at is not None,
                }
                if account
                else None,
                "result": result,
            },
            status=status.HTTP_200_OK,
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, issue_id):
        mapping, issue = self.mapping(slug, project_id), self.issue(project_id, issue_id)
        return self._answer(sheets.sheet_of(issue, mapping), issue, sheets.Context(mapping))

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def put(self, request, slug, project_id, issue_id):
        mapping, issue = self.mapping(slug, project_id), self.issue(project_id, issue_id)
        publication = sheets.sheet_of(issue, mapping, arriving=_named_files(request.data))
        context, result = sheets.Context(mapping), None
        with send.alone(publication.pk):
            # as whoever was before left it: what this person had in front is compared with that
            publication.refresh_from_db()
            issue.refresh_from_db()
            if request.data.get("follow") is not None:
                self._follow(publication, issue, request.data["follow"])
            else:
                result = save_sheet(publication, issue, context, request.data, request.user, timezone.now())
        return self._answer(publication, issue, context, result)

    @staticmethod
    def _follow(publication, issue, names):
        """Take the item's text or files again, dropping what was changed here."""
        _names(names, ("text", "files", "networks", "kind"), "follow")
        if publication.targets.filter(state__in=Target.LIVE).exists():
            raise Refused("cancel_first")
        own = [name for name in publication.source.get("own") or [] if name not in names]
        publication.source = {**publication.source, "own": own}
        if "text" in names:
            publication.texts = {}
        publication.save(update_fields=["source", "texts", "updated_at"])
        sheets.sheet_of(issue)


class ZilPublicationReviewEndpoint(PublicationBase):
    """POST {print}: "Está bien", for exactly what the person had in front. Refused while anything
    stops the post. DELETE takes it back."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, issue_id):
        mapping, issue = self.mapping(slug, project_id), self.issue(project_id, issue_id)
        publication, context = sheets.sheet_of(issue, mapping, fresh=True), sheets.Context(mapping)
        sheet = sheets.as_sheet(publication, issue)
        prints = sheets.full_print(sheet)
        if request.data.get("print") != prints:
            raise Refused("changed_meanwhile")
        stops = sheets.blocked(sheets.problems(publication, sheet, context, issue, timezone.now()))
        if stops:
            raise Refused("blocked", problems=stops)
        publication.reviewed_print, publication.reviewed_at = prints, timezone.now()
        publication.reviewed_by = request.user
        publication.save(update_fields=["reviewed_print", "reviewed_at", "reviewed_by", "updated_at"])
        send.note(publication, "reviewed", request.user)
        return Response({"reviewed": True}, status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, issue_id):
        self.mapping(slug, project_id)
        ZilPublication.objects.filter(issue_id=issue_id, project_id=project_id).update(
            reviewed_print="", reviewed_at=None, reviewed_by=None
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class ZilPublicationSendEndpoint(PublicationBase):
    """POST {issues: [id], looked: [id]}: schedule what was reviewed. Each one is checked again, and one
    the network refused before goes again only with `looked`: a person saw it isn't in the account."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        mapping = self.mapping(slug, project_id)
        issues = self.issues(project_id, request.data.get("issues"))
        looked = request.data.get("looked") or []
        if not isinstance(looked, list):
            raise _bad("looked")
        looked = {str(issue_id) for issue_id in looked}
        doubtful = set(
            Target.objects.filter(
                publication__issue_id__in=[issue.id for issue in issues],
                state=Target.FAILED,
                cause=watch.OF_THE_NETWORK,
            ).values_list("publication__issue_id", flat=True)
        )
        go = [issue for issue in issues if issue.id not in doubtful or str(issue.id) in looked]
        results = send.schedule(go, mapping, request.user)
        for issue in issues:
            results.setdefault(issue.id, {"error": "look_first"})
        return Response(
            {"results": {str(issue_id): result for issue_id, result in results.items()}}, status=status.HTTP_200_OK
        )


class ZilPublicationActionEndpoint(PublicationBase):
    """POST {action, target}: what can be done to a post on its way; `target` is one of its networks,
    or all of them without it. Answers {"results": {network: {"ok"} | {"error", "detail"}}}."""

    ACTIONS = ("cancel", "pause", "resume", "look", "resend", "done", "bring", "push", "keep", "unflag", "ask_client")

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, issue_id):
        mapping = self.mapping(slug, project_id)
        action = request.data.get("action")
        if action not in self.ACTIONS:
            raise _bad("action")
        # by the publication: its item may be deleted already, and that is one of the reasons to cancel
        publication = ZilPublication.objects.filter(issue_id=issue_id, project_id=project_id).first()
        if publication is None:
            raise Refused("not_found", status.HTTP_404_NOT_FOUND)
        if action == "unflag":
            if request.data.get("flag") not in sheets.CLIENT_FLAGS:
                raise _bad("flag")
            watch.unflag(publication, request.data["flag"])
            return Response({"results": {}}, status=status.HTTP_200_OK)
        if action == "ask_client":
            return self._ask_client(publication, project_id, issue_id, request.user)
        with send.alone(publication.pk):
            return Response({"results": self._act(action, publication, mapping, request)}, status=status.HTTP_200_OK)

    def _act(self, action, publication, mapping, request):
        targets = publication.targets.select_related("account", "publication").order_by("created_at")
        if request.data.get("target"):
            targets = targets.filter(pk=request.data["target"])
        else:
            targets = targets.filter(state__in=(*Target.LIVE, Target.FAILED) if action == "cancel" else Target.LIVE)
        results = {}
        for target in targets:
            try:
                getattr(self, f"_{action}")(target, mapping, request)
                results[target.network] = {"ok": True}
            except send.SendError as exc:
                results[target.network] = {"error": exc.code, "detail": exc.detail, **exc.data}
            except MetricoolError as exc:
                results[target.network] = {"error": f"metricool_{exc.code}", "detail": exc.detail}
        if action == "cancel":
            self._stay_cancelled(publication, [name for name, result in results.items() if "ok" in result], request)
        self._refresh_alerts(publication)
        return results

    @staticmethod
    def _stay_cancelled(publication, cancelled, request):
        """What someone cancelled doesn't go out again by itself: one network leaves the post, and with
        nothing of it left, someone has to look at it before it is scheduled again."""
        if not cancelled:
            return
        publication.refresh_from_db()
        issue = Issue.objects.filter(pk=publication.issue_id).first()
        # one put back meanwhile is still in, and stays in the post
        cancelled = set(cancelled) - {target.network for target in _targets(publication)}
        left = [network for network in publication.networks if network not in cancelled]
        if not request.data.get("target") or not left or issue is None or not _targets(publication):
            publication.reviewed_print, publication.reviewed_at, publication.reviewed_by = "", None, None
            publication.save(update_fields=["reviewed_print", "reviewed_at", "reviewed_by", "updated_at"])
            return
        reviewed = publication.reviewed_print == sheets.full_print(sheets.as_sheet(publication, issue))
        publication.networks = left
        publication.source = {
            **publication.source,
            "own": sorted({*(publication.source.get("own") or []), "networks"}),
        }
        if reviewed:
            publication.reviewed_print = sheets.full_print(sheets.as_sheet(publication, issue))
        publication.save(update_fields=["networks", "source", "reviewed_print", "updated_at"])
        sheets.sync_labels(issue, left, publication.kind, request.user)

    @staticmethod
    def _refresh_alerts(publication):
        """The alerts of what was just solved close now, not at the next round of the watch."""
        from plane.db.models import ZilPublicationAlert as Alert

        account = ZilMetricoolAccount.objects.filter(zil_brand_id=publication.zil_brand_id).first()
        if account is None:
            return
        now = timezone.now()
        still = watch.problems(account, now)
        done = [
            alert.pk
            for alert in Alert.objects.filter(publication=publication, resolved_at__isnull=True)
            if alert.key not in still
        ]
        Alert.objects.filter(pk__in=done).update(resolved_at=now, updated_at=now)

    def _ask_client(self, publication, project_id, issue_id, user):
        from plane.db.models import ZilClientPortal
        from plane.utils.zil_client_portal import ask_again

        issue = self.issue(project_id, issue_id)
        portal = ZilClientPortal.objects.filter(project_id=project_id).select_related("project").first()
        if portal is None or not portal.enabled:
            raise Refused("portal_off")
        if publication.targets.filter(state__in=Target.LIVE).exists():
            raise Refused("cancel_first")
        if not ask_again(portal, issue, user):
            raise Refused("no_state")
        send.note(publication, "asked_client", user)
        return Response({"results": {}}, status=status.HTTP_200_OK)

    @staticmethod
    def _cancel(target, mapping, request):
        if target.state == Target.CANCELLED:
            again = target.publication.targets.filter(network=target.network, state__in=Target.LIVE).exists()
            if again and not (target.post_uuid and send.is_there(target)):
                # an old screen: this one was cancelled already, and the network was put back since
                raise send.SendError("changed_meanwhile")
        send.cancel(target, request.user)

    @staticmethod
    def _pause(target, mapping, request):
        if target.state != Target.PAUSED:
            if target.state != Target.SCHEDULED:
                raise send.SendError("sending")
            send.pause(target, request.user)

    @staticmethod
    def _resume(target, mapping, request):
        if target.account and target.account.paused_at is not None:
            raise send.SendError("brand_paused")
        if target.state == Target.PAUSED:
            send.resume(target, request.user)

    @staticmethod
    def _look(target, mapping, request):
        if target.state == Target.UNCONFIRMED and send.look_for(target).state == Target.UNCONFIRMED:
            raise send.SendError("not_found_yet")

    def _resend(self, target, mapping, request):
        """Nobody answered, Ops looked twice and a person looked too: it isn't there."""
        if target.state != Target.UNCONFIRMED or request.data.get("looked") is not True:
            raise send.SendError("look_first")
        send.cancel(target, request.user)
        if target.publication.targets.filter(network=target.network, state=Target.SCHEDULED).exists():
            return
        issue = self.issue(target.publication.project_id, target.publication.issue_id)
        publication = sheets.sheet_of(issue, mapping, fresh=True)
        result = send.schedule_one(issue, publication, sheets.Context(mapping), request.user, timezone.now())
        if "error" in result:
            raise send.SendError(result["error"], data={"problems": result.get("problems", [])})

    @staticmethod
    def _done(target, mapping, request):
        """Someone published it from their phone."""
        url = _plain(request.data.get("url") or "").strip()
        if url and not re.match(r"^https://[^\s]+$", url):
            raise _bad("url")
        if target.state != Target.BY_HAND:
            raise send.SendError("not_by_hand")
        now = timezone.now()
        Target.objects.filter(pk=target.pk).update(
            state=Target.PUBLISHED, url=url[:1000], published_at=now, updated_at=now
        )
        send.note(target.publication, "published", request.user, target.network, url=url)
        send.settle_item(target.publication)

    @staticmethod
    def _bring(target, mapping, request):
        send.bring(target, request.user)

    @staticmethod
    def _push(target, mapping, request):
        """What Ops says goes over what was changed in Metricool."""
        issue = Issue.objects.filter(pk=target.publication.issue_id).first()
        if issue is None or issue.target_date is None or issue.target_time is None:
            raise send.SendError("no_date")
        sheet = sheets.as_sheet(target.publication, issue)
        send.push(target, sheet, sheets.publish_at(sheet), over=True)
        send.note(target.publication, "pushed", request.user, target.network)

    @staticmethod
    def _keep(target, mapping, request):
        """It was cancelled and someone restored it in Metricool: it stays, and Ops looks after it."""
        send.keep(target, request.user)


class ZilPublicationMediaEndpoint(PublicationBase):
    """GET ?key=drive:… → a file of the post, in pieces, from Ops' own address: the browser can only
    take a frame out of a video that comes from there."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, issue_id):
        self.mapping(slug, project_id)
        issue = self.issue(project_id, issue_id)
        publication = ZilPublication.objects.filter(issue_id=issue.id).first()
        key = str(request.query_params.get("key") or "")
        cover = (publication.cover.get("file") if publication else None) or {}
        known = {file["key"]: file for file in [*(publication.files if publication else []), cover] if file}
        file = known.get(key) or {file["key"]: file for file in media.item_files(issue)}.get(key)
        if file is None or file.get("broken"):
            raise Refused("not_found", status.HTTP_404_NOT_FOUND)
        piece = self._piece(request.headers.get("Range"))
        if file["type"].startswith("image/"):
            # a picture is asked for whole, and part of one doesn't draw
            piece = None
        upstream = self._open(file, piece)
        if upstream is None:
            raise Refused("not_found", status.HTTP_404_NOT_FOUND)

        def chunks():
            try:
                yield from upstream.iter_content(chunk_size=64 * 1024)
            finally:
                upstream.close()

        kind = file["type"] if file["type"].startswith(media.MEDIA_TYPES) else "application/octet-stream"
        response = StreamingHttpResponse(chunks(), status=upstream.status_code, content_type=kind)
        for header in ("Content-Length", "Content-Range"):
            if upstream.headers.get(header):
                response[header] = upstream.headers[header]
        response["Accept-Ranges"] = "bytes"
        response["Cache-Control"] = "private, max-age=300"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        return response

    @staticmethod
    def _piece(raw):
        """A piece at a time: a request never holds a worker for a whole video."""
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", str(raw or "").strip())
        start = int(match.group(1)) if match else 0
        end = start + STREAM_PIECE - 1
        if match and match.group(2):
            end = min(end, int(match.group(2)))
        return f"bytes={start}-{end}"

    @staticmethod
    def _open(file, piece):
        origin, _, value = file["key"].partition(":")
        if origin == "drive":
            return zil_drive.open_stream(value, file.get("by"), piece)
        if origin == "asset":
            asset = FileAsset.objects.filter(pk=value).first()
            address = asset and S3Storage().generate_presigned_url(object_name=asset.asset.name, expiration=600)
        else:
            address = value if media.of_metricool(value) else None
        if not address:
            return None
        try:
            headers = {"Range": piece} if piece else {}
            response = requests.get(address, headers=headers, stream=True, timeout=(4, 30))
        except requests.RequestException:
            return None
        return response if response.status_code in (200, 206) else None


class ZilPublicationStoriesEndpoint(PublicationBase):
    """POST {date, networks, stories: [{name, time}]}: make a day's stories at once, one item each, ready
    for their files. Answers their ids in order."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        from plane.db.models import State

        mapping = self.mapping(slug, project_id)
        day = _clean_date(request.data.get("date"))
        networks, stories = request.data.get("networks"), request.data.get("stories")
        if day is None:
            raise _bad("date")
        if not _names(networks, ("instagram", "facebook"), "networks"):
            raise _bad("networks")
        if not isinstance(stories, list) or not 0 < len(stories) <= STORY_SERIES * 2:
            raise _bad("stories")
        rows = []
        for story in stories:
            if not isinstance(story, dict):
                raise _bad("stories")
            hour = _clean_time(story.get("time"))
            name = _plain(story.get("name") or "").strip()[:255]
            if hour is None or not name:
                raise _bad("stories")
            rows.append((name, hour))
        state = State.objects.filter(project_id=project_id, default=True).first()
        made = []
        with transaction.atomic():
            for name, hour in rows:
                issue = Issue.objects.create(
                    name=name,
                    project_id=project_id,
                    workspace_id=mapping.workspace_id,
                    target_date=day,
                    target_time=hour,
                    state=state,
                    created_by=request.user,
                    updated_by=request.user,
                )
                sheets.sync_labels(issue, networks, "STORY", request.user)
                made.append(str(issue.id))
        return Response({"issues": made}, status=status.HTTP_201_CREATED)


class ZilPublicationStatesEndpoint(PublicationBase):
    """GET → {issue id: {"state", "networks", "alert", "publish_at"}} of what is, or was, in Metricool: what the
    calendar marks and what asks before it is moved or deleted."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id):
        by_issue, alerts = {}, {}
        for alert in ZilPublicationAlert.objects.filter(
            publication__project_id=project_id, resolved_at__isnull=True
        ).order_by("-created_at"):
            alerts[alert.publication_id] = {"kind": alert.kind, "network": alert.network}
        for target in (
            Target.objects.filter(publication__project_id=project_id)
            .exclude(state=Target.CANCELLED)
            .annotate(gone=GONE)
            .select_related("publication")
            .order_by("created_at")
        ):
            by_issue.setdefault(str(target.publication.issue_id), []).append(target)
        return Response(
            {
                issue_id: {
                    "state": overall(targets),
                    "live": any(target.state in Target.LIVE for target in targets),
                    "networks": [target.network for target in targets],
                    "removed": [target.network for target in targets if _removed(target)],
                    # what needs someone, so it doesn't pass for one that is all right
                    "alert": alerts.get(targets[0].publication_id),
                    "publish_at": _iso(targets[0].publish_at),
                }
                for issue_id, targets in by_issue.items()
            },
            status=status.HTTP_200_OK,
        )


class ZilPublicationMoveEndpoint(PublicationBase):
    """POST {issues, days}: move several posts the same number of days, each at its hour. What is
    scheduled moves in Metricool, in the background; the rest, right away."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        mapping, days = self.mapping(slug, project_id), request.data.get("days")
        if isinstance(days, bool) or not isinstance(days, int) or not 0 < abs(days) <= 366:
            raise _bad("days")
        issues = self.issues(project_id, request.data.get("issues"))
        context, now, results = sheets.Context(mapping), timezone.now(), {}
        for issue in issues:
            publication = sheets.sheet_of(issue, mapping)
            try:
                with send.alone(publication.pk):
                    publication.refresh_from_db()
                    issue.refresh_from_db()
                    results[str(issue.id)] = self._move(publication, issue, days, context, request.user, now)
            except send.SendError as exc:
                results[str(issue.id)] = {"error": exc.code}
        return Response({"results": results}, status=status.HTTP_200_OK)

    @staticmethod
    def _move(publication, issue, days, context, user, now):
        sheet = sheets.as_sheet(publication, issue)
        if sheet["date"] is None:
            return {"error": "no_date"}
        sheet["date"] = sheet["date"] + timedelta(days=days)
        if not publication.targets.filter(state__in=Target.LIVE).exists():
            if publication.targets.filter(state=Target.PUBLISHED).exists():
                return {"error": "already_out"}
            send.move_item(issue, user, target_date=sheet["date"])
            return {"ok": True}
        found = sheets.problems(publication, sheet, context, issue, now)
        stops = [row for row in sheets.blocked(found) if row["field"] != "approval"]
        if stops:
            return {"error": "blocked", "problems": stops}
        send.edit(publication, sheet, user, later=True)
        return {"pending": True}


class ZilPublicationLinkEndpoint(PublicationBase):
    """POST {post, issue}: a post loaded straight in Metricool is this item of the calendar."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        mapping = self.mapping(slug, project_id)
        issue = self.issue(project_id, request.data.get("issue"))
        post = (
            ZilMetricoolPost.objects.filter(
                pk=request.data.get("post"), account__zil_brand_id=mapping.zil_brand_id, removed_at__isnull=True
            )
            .select_related("account")
            .first()
        )
        if post is None:
            raise Refused("not_found", status.HTTP_404_NOT_FOUND)
        if post.publish_at <= timezone.now():
            raise Refused("past")
        send.adopt(post, issue, mapping, request.user)
        return Response({"ok": True}, status=status.HTTP_200_OK)


class ZilPublicationSettingsEndpoint(PublicationBase):
    """PUT {note} (anyone of the team), {paused} (stop or restart everything of the brand) and
    {from_ops} (where the brand is scheduled: the project's admins)."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def put(self, request, slug, project_id):
        mapping = self.mapping(slug, project_id)
        if "note" in request.data:
            note = _clean_text(request.data["note"], "note", 4000)
            ZilBrandOps.objects.get_or_create(zil_brand_id=mapping.zil_brand_id)
            ZilBrandOps.objects.filter(zil_brand_id=mapping.zil_brand_id).update(note=note)
        account = ZilMetricoolAccount.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
        if account is None and {"from_ops", "paused"} & set(request.data):
            raise Refused("no_account")
        if "from_ops" in request.data:
            if not ProjectMember.objects.filter(
                project_id=project_id, member=request.user, role=ROLE.ADMIN.value, is_active=True
            ).exists():
                raise Refused("admins_only", status.HTTP_403_FORBIDDEN)
            account.from_ops = request.data["from_ops"] is True
            account.save(update_fields=["from_ops", "updated_at"])
        if "paused" in request.data:
            set_paused(account, request.data["paused"] is True, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


def set_paused(account, paused, user):
    """The mark first, so nothing new goes in; the posts already there are stopped in the background."""
    if paused == (account.paused_at is not None):
        return
    account.paused_at = timezone.now() if paused else None
    account.paused_by = user if paused else None
    account.save(update_fields=["paused_at", "paused_by", "updated_at"])
    (stop_brand if paused else restart_brand).delay(str(account.pk), str(user.id))


class ZilPublicationPauseAllEndpoint(PublicationBase):
    """POST {paused}: stop, or restart, every brand of the workspace at once. Its admins only."""

    @allow_permission([ROLE.ADMIN], level="WORKSPACE")
    def post(self, request, slug):
        brands = ZilBrandProject.objects.filter(
            workspace__slug=slug, kind=ZilBrandProject.BRAND_KIND, project__deleted_at__isnull=True
        ).values_list("zil_brand_id", flat=True)
        accounts = list(ZilMetricoolAccount.objects.filter(zil_brand_id__in=list(brands)))
        for account in accounts:
            set_paused(account, request.data.get("paused") is True, request.user)
        return Response({"brands": len(accounts)}, status=status.HTTP_200_OK)
