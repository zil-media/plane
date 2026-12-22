# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""From a ficha to a post in Metricool, one per network, and back out of it.

Metricool has no key against duplicates and says nothing when it drops or changes something, so:
- the intention is saved first and each network is sent once (`schedule`, `send`);
- the address of every file is saved before the post is created, and is what a post is looked for by;
- a post counts as scheduled only once it was read back and is what was reviewed;
- a write without an answer is never repeated: it is looked for, and after two looks a person decides;
- an edit starts from the post as Metricool has it now, and stops if someone touched it there;
- Metricool goes first and Ops after, so Ops never shows as cancelled something that will go out.
"""

# Python imports
import copy
import logging
import mimetypes
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from time import monotonic, sleep
from uuid import uuid4

# Django imports
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

# Module imports
from plane.db.models import (
    Issue,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPublication,
    ZilPublicationEvent,
    ZilPublicationTarget as Target,
)
from plane.utils import zil_metricool, zil_publication_media as media
from plane.utils import zil_publication_sheet as sheets
from plane.utils.zil_metricool import MetricoolError, differences, shape
from plane.utils.zil_publication_rules import BLOCK, check_file, needs_cover, text_for

logger = logging.getLogger("plane.worker")

TZ = sheets.TZ
# Metricool may already be handling a post this close to its hour
TOO_LATE = timedelta(minutes=5)
# a send that gave no sign of life for this long stopped
SILENT = timedelta(minutes=5)
# one still in the queue: many go in one after the other
QUEUED = timedelta(hours=1)
# between one look and the next for a post nobody answered about
BETWEEN_LOOKS = timedelta(minutes=4)
LOOKS = 2
LOCK_SECONDS = 15 * 60
# how long a change waits for the one before it on the same post: Metricool takes a few seconds
ITS_TURN = 10
# what a post is looked for around: someone may have moved it meanwhile
AROUND = timedelta(days=2)
FAR = timedelta(days=400)

CONTENT = ("text", "texts", "files", "cover", "first_comment", "collaborators", "video_title", "kind", "networks")


class SendError(Exception):
    """`code` says why, for the person; `detail` is the other side's words."""

    def __init__(self, code, detail="", data=None):
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.data = data or {}


def note(publication, kind, actor=None, network="", **data):
    """Write down what happened. What needs attention is looked at again right away: a post that just
    went in can't keep saying it didn't until the next round of the watch."""
    from plane.utils.zil_publications import refresh_alerts

    ZilPublicationEvent.objects.create(publication=publication, actor=actor, network=network, kind=kind, data=data)
    transaction.on_commit(lambda: refresh_alerts(publication.zil_brand_id), robust=True)


def _local(moment):
    return moment.astimezone(TZ).strftime("%Y-%m-%dT%H:%M:%S")


def _enqueue(task, *args):
    transaction.on_commit(lambda: task.delay(*args))


# ---------------------------------------------------------------------------
# The post Metricool gets
# ---------------------------------------------------------------------------

INSTAGRAM_TYPES = {"REEL": "REEL", "POST": "POST", "CAROUSEL": "POST", "STORY": "STORY"}


def build(sheet, network, moment, addresses, cover_url):
    """The whole post of one network. `addresses` are its files' in Metricool, in order."""
    kind = INSTAGRAM_TYPES[sheet["kind"]]
    if network == "instagram" and needs_cover(sheet["kind"], sheet["files"]):
        # Instagram publishes a video on its own only as a reel
        kind = "REEL"
    body = {
        "publicationDate": {"dateTime": _local(moment), "timezone": zil_metricool.TIMEZONE},
        "text": "" if sheet["kind"] == "STORY" else text_for(sheet, network).strip(),
        "firstCommentText": sheet["first_comment"].strip(),
        "providers": [{"network": network}],
        "media": addresses,
        # one per file or it refuses the post
        "mediaAltText": [None] * len(addresses),
        "autoPublish": True,
        "saveExternalMediaFiles": False,
        "shortener": False,
        "draft": False,
    }
    if needs_cover(sheet["kind"], sheet["files"]):
        frame = sheet["cover"].get("ms")
        # TikTok takes an image only on some accounts; everywhere else the image goes over the frame
        if cover_url and network != "tiktok":
            body["videoThumbnailUrl"] = cover_url
        elif frame is not None:
            body["videoCoverMilliseconds"] = int(frame)
    if network == "instagram":
        body["instagramData"] = {"type": kind, "autoPublish": True}
        if kind == "REEL":
            body["instagramData"]["showReelOnFeed"] = True
        if sheet["collaborators"]:
            body["instagramData"]["collaborators"] = [{"username": name} for name in sheet["collaborators"]]
    elif network == "facebook":
        body["facebookData"] = {"type": kind}
    elif network == "tiktok":
        body["tiktokData"] = {"privacyOption": "PUBLIC_TO_EVERYONE", "photoCoverIndex": 0}
    elif network == "linkedin":
        body["linkedinData"] = {"type": "POST", "previewIncluded": True}
    elif network == "youtube":
        body["youtubeData"] = {
            "title": sheet["video_title"].strip(),
            "type": "SHORT",
            "privacy": "PUBLIC",
            "madeForKids": False,
        }
    return body


def as_read(sent):
    """What was read back, without Ops' own note of where the cover came from."""
    return {key: value for key, value in sent.items() if key != "cover_source"}


def _mismatch(expected, found):
    """What Metricool kept otherwise than it was sent. It may move a cover image to its own address, so
    of that only whether it is there counts."""
    expected, found = dict(expected), dict(found)
    expected["cover_url"], found["cover_url"] = bool(expected["cover_url"]), bool(found["cover_url"])
    return differences(expected, found)


# ---------------------------------------------------------------------------
# One at a time
# ---------------------------------------------------------------------------


@contextmanager
def alone(publication_id, wait=ITS_TURN):
    """Change a publication with nobody else changing it: two people saving, or one cancelling what the
    other is correcting, go one after the other. What the second one saw is checked once inside."""
    key, mine, until = f"zil-publication:{publication_id}", uuid4().hex, monotonic() + wait
    while not cache.add(key, mine, timeout=LOCK_SECONDS):
        if monotonic() >= until:
            raise SendError("being_edited")
        sleep(0.1)
    try:
        if ZilPublication.objects.filter(pk=publication_id, pending_at__isnull=False).exists():
            # the worker is taking a change to Metricool
            raise SendError("being_edited")
        yield
    finally:
        if cache.get(key) == mine:
            cache.delete(key)


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------


def schedule(issues, mapping, user, now=None):
    """Send what was reviewed. Returns {issue id: {"error": code, "problems": […]} | {"networks": […]}}."""
    now = now or timezone.now()
    context, out = sheets.Context(mapping), {}
    for issue in issues:
        publication = sheets.sheet_of(issue, mapping, fresh=True)
        try:
            with alone(publication.pk):
                out[issue.id] = schedule_one(issue, publication, context, user, now)
        except SendError as exc:
            out[issue.id] = {"error": exc.code}
        except MetricoolError as exc:
            out[issue.id] = {"error": f"metricool_{exc.code}"}
    return out


def schedule_one(issue, publication, context, user, now):
    """Each item is checked again here: only one whose "Está bien" is for exactly what it is now goes."""
    from plane.bgtasks.zil_publication_task import send_publication

    publication.refresh_from_db()
    issue.refresh_from_db()
    sheet = sheets.as_sheet(publication, issue)
    if not sheet["by_hand"] and not zil_metricool.sending_enabled():
        return {"error": "off"}
    if publication.reviewed_print != sheets.full_print(sheet):
        return {"error": "not_reviewed"}
    stops = sheets.blocked(sheets.problems(publication, sheet, context, issue, now))
    if stops:
        return {"error": "blocked", "problems": stops}
    moment = sheets.publish_at(sheet)
    # a failed one is tried again as a new send, once what it left in Metricool is gone
    for failed in publication.targets.filter(state=Target.FAILED, network__in=sheet["networks"]):
        cancel(failed, user, settle=False)
    if "reason" in publication.flags and not publication.targets.filter(state__in=Target.LIVE).exists():
        # of the time before: this one goes in with everything in order
        publication.flags = {name: since for name, since in publication.flags.items() if name != "reason"}
        publication.save(update_fields=["flags", "updated_at"])
    with transaction.atomic():
        locked = ZilPublication.objects.select_for_update().get(pk=publication.pk)
        taken = set(locked.targets.exclude(state=Target.CANCELLED).values_list("network", flat=True))
        fresh = [network for network in sheet["networks"] if network not in taken]
        for network in fresh:
            target = Target.objects.create(
                publication=locked,
                account=context.account,
                network=network,
                handle=context.account.handles.get(network) or "",
                state=Target.BY_HAND if sheet["by_hand"] else Target.SENDING,
                publish_at=moment,
                touched_at=now,
                scheduled_by=user,
            )
            note(locked, "by_hand" if sheet["by_hand"] else "sent", user, network, at=moment.isoformat())
            if not sheet["by_hand"]:
                _enqueue(send_publication, str(target.pk))
    settle_item(publication)
    return {"networks": fresh}


def _alive(target):
    Target.objects.filter(pk=target.pk).update(touched_at=timezone.now())


def _fail(target, code, detail=""):
    """The send stopped before anything could exist in Metricool, or what exists was stopped."""
    failed = (
        Target.objects.filter(pk=target.pk)
        .exclude(state=Target.CANCELLED)
        .update(state=Target.FAILED, cause=code, detail=str(detail)[:1000], updated_at=timezone.now())
    )
    target.refresh_from_db()
    if not failed:
        # someone cancelled it meanwhile, and cancelled it stays
        return target
    note(target.publication, "failed", network=target.network, cause=code, detail=str(detail)[:300])
    return target


def _upload(target, sheet, account):
    """The addresses of the target's files and cover image in Metricool, uploading what isn't there
    yet. Each is saved as soon as it is up."""
    wanted = list(sheet["files"])
    image = sheet["cover"].get("file") if needs_cover(sheet["kind"], sheet["files"]) else None
    if image and target.network != "tiktok":
        wanted.append(image)
    issue = Issue.all_objects.filter(pk=target.publication.issue_id).first()
    learnt = {}
    for file in wanted:
        name = file.get("hash") or file["key"]
        if name in target.media:
            continue
        now = media.look_again(issue, file, fresh=True)
        if now.get("broken") or (file.get("hash") and now.get("hash") and now["hash"] != file["hash"]):
            # the item's isn't the one that was reviewed any more; another network of the post may have it
            there = _uploaded(target, name)
            if there is None:
                raise SendError("file_unreadable" if now.get("broken") else "changed_meanwhile", file.get("name") or "")
            target.media = {**target.media, name: there}
            target.save(update_fields=["media", "updated_at"])
            continue
        with tempfile.TemporaryDirectory(prefix="zil-post-") as folder:
            path, kind, extension, facts = media.prepare(file, folder, lambda: _alive(target), target.network)
            real = {**file, **facts, "type": kind}
            if file is not image:
                wrong = [row for row in check_file(real, sheet["kind"], target.network) if row["level"] == BLOCK]
                if wrong:
                    raise SendError(wrong[0]["code"], data=wrong[0]["data"])
                learnt[file["key"]] = {key: facts[key] for key in ("seconds", "codec", "hdr", "width", "height")}
            address = zil_metricool.upload_file(account.blog_id, path, kind, extension, lambda: _alive(target))
        target.media = {**target.media, name: address}
        target.save(update_fields=["media", "updated_at"])
    if learnt:
        publication = target.publication
        publication.files = [{**file, **learnt.get(file["key"], {})} for file in publication.files]
        publication.save(update_fields=["files", "updated_at"])
    addresses = [target.media[file.get("hash") or file["key"]] for file in sheet["files"]]
    cover = target.media.get(image.get("hash") or image["key"]) if image else None
    return addresses, cover


def _uploaded(target, name):
    """The address of a file that another network of the post, already in, went up with."""
    others = target.publication.targets.filter(
        account_id=target.account_id, state__in=(Target.SCHEDULED, Target.PAUSED), media__has_key=name
    )
    return next((media[name] for media in others.values_list("media", flat=True)), None)


def _find_by_file(target, addresses, text, kind):
    """A post of the network that already carries these files, or without files, the same text at the
    same hour. Never one that belongs to another send."""
    account = target.account
    start, end = target.publish_at - AROUND, target.publish_at + AROUND
    rows = zil_metricool.list_posts(
        account.blog_id, start.astimezone(TZ).replace(tzinfo=None), end.astimezone(TZ).replace(tzinfo=None)
    )
    others = set(Target.objects.exclude(pk=target.pk).exclude(post_uuid="").values_list("post_uuid", flat=True))
    for raw in rows:
        found = shape(raw)
        if found["networks"] != [target.network] or str(raw["uuid"]) in others:
            continue
        if addresses and set(addresses) & set(found["media"]):
            return raw
        same = found["text"] == text and found["date"] == _local(target.publish_at)[:16] and found.get("kind") == kind
        if not addresses and same:
            return raw
    return None


def _keep_copy(account, raw):
    """Put what Metricool just answered in Ops' copy, without waiting for the next reading."""
    from plane.utils.zil_publications import _parse, _save_posts

    _save_posts(account, [_parse(raw)])


def _settle_created(target, raw, expected):
    """The post exists: read it back and compare. What isn't as it was sent is stopped there, so
    nothing goes out that nobody reviewed."""
    account = target.account
    Target.objects.filter(pk=target.pk).update(post_uuid=str(raw["uuid"]), post_id=str(raw["id"]))
    target.post_uuid, target.post_id = str(raw["uuid"]), str(raw["id"])
    found = zil_metricool.get_post(account.blog_id, raw["id"]) or _find_uuid(target)
    if found is None:
        raise MetricoolError("unknown")
    wrong = _mismatch(expected, shape(found))
    if wrong:
        stopped = found if found.get("draft") else _stop_there(account, found)
        _keep_copy(account, stopped)
        ZilMetricoolPost.objects.filter(account=account, post_uuid=target.post_uuid).update(paused=True)
        Target.objects.filter(pk=target.pk).update(post_id=str(stopped["id"]), sent=shape(stopped))
        return _fail(target, "mismatch", ", ".join(wrong))
    _keep_copy(account, found)
    Target.objects.filter(pk=target.pk).update(
        state=Target.SCHEDULED,
        post_id=str(found["id"]),
        sent={**shape(found), "cover_source": expected["cover_url"]},
        cause="",
        detail="",
        updated_at=timezone.now(),
    )
    target.refresh_from_db()
    note(target.publication, "scheduled", network=target.network, at=target.publish_at.isoformat())
    settle_item(target.publication)
    _stop_with_brand([target])
    return target


def _stop_there(account, raw):
    """Leave a post as a draft: it stays, and doesn't go out. Returns it as it was left."""
    changed = zil_metricool.replace_post(account.blog_id, raw["id"], {**raw, "draft": True})
    found = zil_metricool.get_post(account.blog_id, changed["id"])
    if found is None or not found.get("draft"):
        raise MetricoolError("unknown")
    return found


def send(target_id):
    """Send one network of a publication. Runs in the worker; safe to be called twice: only the first
    one takes it."""
    claimed = Target.objects.filter(pk=target_id, state=Target.SENDING, cause="").update(
        cause="working", touched_at=timezone.now()
    )
    if not claimed:
        return None
    target = Target.objects.select_related("publication", "account").get(pk=target_id)
    lock = f"zil-send:{target.network}:{target.handle or target.account_id}"
    if not cache.add(lock, str(target.pk), timeout=LOCK_SECONDS):
        # another post of the same user is going in: this one waits its turn
        from plane.bgtasks.zil_publication_task import send_publication

        Target.objects.filter(pk=target.pk, cause="working").update(cause="", touched_at=timezone.now())
        send_publication.apply_async(args=[str(target.pk)], countdown=20)
        return target
    try:
        return _send(target)
    finally:
        cache.delete(lock)


def _stop_with_brand(targets):
    """The brand was paused while these were on their way in: they stop too."""
    for target in targets:
        target.refresh_from_db()
        target.account.refresh_from_db()
        if target.state != Target.SCHEDULED or target.account.paused_at is None:
            continue
        try:
            pause(target, target.account.paused_by)
        except (SendError, MetricoolError) as exc:
            # the open alert of a stopped brand counts what still goes out
            logger.warning("post not paused", extra={"post": target.post_uuid, "code": exc.code})


def _send(target):
    account, publication = target.account, target.publication
    try:
        issue = Issue.all_objects.filter(pk=publication.issue_id).first()
        if account is None:
            raise SendError("no_account")
        if issue is None or issue.deleted_at is not None:
            raise SendError("not_sent")
        sheet = sheets.as_sheet(publication, issue)
        if publication.reviewed_print != sheets.full_print(sheet) or sheets.publish_at(sheet) != target.publish_at:
            # it changed between "Programar" and here: only what someone reviewed goes in
            raise SendError("changed_meanwhile")
        account.refresh_from_db()
        stops = sheets.blocked(
            sheets.account_problems(
                account, [target.network], handles=sheets.current_handles(account.blog_id, fresh=True)
            )
        )
        if stops:
            raise SendError(stops[0]["code"], data=stops[0]["data"])
        addresses, cover = _upload(target, sheet, account)
        if target.publish_at <= timezone.now():
            raise SendError("past")
        account.refresh_from_db()
        if account.paused_at is not None:
            raise SendError("brand_paused")
        body = build(sheet, target.network, target.publish_at, addresses, cover)
        expected = shape(body)
        raw = _find_by_file(target, addresses, expected["text"], expected.get("kind"))
        if raw is None:
            # from here on it may exist. A send given up on meanwhile creates nothing
            asked = Target.objects.filter(pk=target.pk, state=Target.SENDING).update(
                created_there_at=timezone.now(), touched_at=timezone.now()
            )
            if not asked:
                return None
            try:
                raw = zil_metricool.create_post(account.blog_id, body)
            except MetricoolError as exc:
                if exc.code != "unknown":
                    # it said no: there is nothing to look for
                    Target.objects.filter(pk=target.pk).update(created_there_at=None)
                raise
        try:
            return _settle_created(target, raw, expected)
        except MetricoolError:
            # it is there, and nobody could read whether it is right
            raise MetricoolError("unknown") from None
    except media.MediaError as exc:
        return _fail(target, exc.code, exc.name)
    except SendError as exc:
        return _fail(target, exc.code, exc.detail or ", ".join(str(value) for value in exc.data.values()))
    except MetricoolError as exc:
        if exc.code == "unknown":
            return _unconfirmed(target)
        return _fail(target, f"metricool_{exc.code}", exc.detail)


def _unconfirmed(target):
    Target.objects.filter(pk=target.pk).update(
        state=Target.UNCONFIRMED, cause="", touched_at=timezone.now(), updated_at=timezone.now()
    )
    target.refresh_from_db()
    note(target.publication, "unconfirmed", network=target.network)
    return target


def look_for(target, now=None):
    """Whether a send without an answer went in. Found, it is read and compared like any other; twice
    not found, a person decides."""
    now = now or timezone.now()
    issue = Issue.all_objects.filter(pk=target.publication.issue_id).first()
    sheet = sheets.as_sheet(target.publication, issue)
    addresses = [target.media.get(file.get("hash") or file["key"]) for file in sheet["files"]]
    if None in addresses:
        if target.created_there_at is None:
            # it never got to have its files up: nothing was created
            return _fail(target, "not_sent")
        # it was asked for with other files than the ficha has: it is looked for by the ones that went up
        addresses = list(target.media.values())
    image = sheet["cover"].get("file") or {}
    body = build(
        sheet, target.network, target.publish_at, addresses, target.media.get(image.get("hash") or image.get("key"))
    )
    expected = shape(body)
    raw = _find_uuid(target) if target.post_uuid else None
    raw = raw or _find_by_file(target, addresses, expected["text"], expected.get("kind"))
    if raw is not None:
        return _settle_created(target, raw, expected)
    if now - target.touched_at < BETWEEN_LOOKS:
        # someone looked again right away: Metricool may only be slow, and it doesn't count as a look
        return target
    Target.objects.filter(pk=target.pk).update(searches=target.searches + 1, touched_at=now, updated_at=now)
    target.refresh_from_db()
    if target.searches == LOOKS:
        note(target.publication, "not_found", network=target.network)
    return target


def rescue(account, now):
    """The sends of an account that stopped halfway: what may exist is looked for, what never got to
    Metricool is said to have failed. Nothing is created again."""
    stopped = Q(cause="working", touched_at__lt=now - SILENT) | Q(cause="", touched_at__lt=now - QUEUED)
    for target in Target.objects.filter(stopped, account=account, state=Target.SENDING):
        if target.created_there_at is None:
            given_up = Target.objects.filter(pk=target.pk, state=Target.SENDING, created_there_at__isnull=True).update(
                state=Target.FAILED, cause="not_sent", updated_at=now
            )
            if given_up:
                note(target.publication, "failed", network=target.network, cause="not_sent")
        else:
            _unconfirmed(target)
    for target in Target.objects.filter(
        account=account, state=Target.UNCONFIRMED, searches__lt=LOOKS, touched_at__lt=now - BETWEEN_LOOKS
    ).select_related("publication", "account"):
        look_for(target, now)
    _late_ones(account, now)
    for publication in ZilPublication.objects.filter(targets__account=account, pending_at__lt=now - QUEUED).distinct():
        # an edit that died halfway: what each network has is what counts, and `different` shows it
        note(publication, "edit_failed", cause="not_sent")
        ZilPublication.objects.filter(pk=publication.pk).update(pending={}, pending_at=None, pending_by=None)


def _late_ones(account, now):
    """A send given up on that shows up in Metricool after all: it is told as one that is there again,
    and as the second one when it was sent once more."""
    given_up = Target.objects.filter(
        account=account, state=Target.CANCELLED, post_uuid="", created_there_at__isnull=False, publish_at__gt=now
    )
    for target in given_up:
        files = set(target.media.values())
        posts = ZilMetricoolPost.objects.filter(
            account=account, publish_at__range=(target.publish_at - AROUND, target.publish_at + AROUND)
        ).exclude(post_uuid__in=Target.objects.exclude(post_uuid="").values("post_uuid"))
        for post in posts:
            if files & set(post.shape.get("media") or []) and [r["network"] for r in post.networks] == [target.network]:
                Target.objects.filter(pk=target.pk).update(post_uuid=post.post_uuid, post_id=post.post_id)
                break


# ---------------------------------------------------------------------------
# Finding a post again
# ---------------------------------------------------------------------------


def _find_uuid(target):
    """The post as Metricool has it now, whatever its id is by now, or None."""
    blog = target.account.blog_id
    if target.post_id:
        raw = zil_metricool.get_post(blog, target.post_id)
        if raw is not None and str(raw["uuid"]) == target.post_uuid:
            return raw
    now = timezone.now()
    start, end = min(target.publish_at, now) - AROUND, now + FAR
    rows = zil_metricool.list_posts(
        blog, start.astimezone(TZ).replace(tzinfo=None), end.astimezone(TZ).replace(tzinfo=None)
    )
    return next((raw for raw in rows if str(raw["uuid"]) == target.post_uuid), None)


def is_there(target):
    """Whether Metricool still has the post of a network."""
    return _find_uuid(target) is not None


def _status(raw, network):
    return next((str(row.get("status")) for row in raw["providers"] if row["network"] == network), "")


def _require_waiting(raw, target):
    """Only a post still waiting is touched: one going out could go out twice."""
    if _status(raw, target.network) not in ("PENDING", "DRAFT", "AWAITING_CONFIRMATION"):
        raise SendError("already_out")


# ---------------------------------------------------------------------------
# Editing something scheduled
# ---------------------------------------------------------------------------


def push(target, sheet, moment, over=False):
    """Make the post in Metricool what the ficha says now. `over`: a person saw what was changed there
    and wants Ops' version."""
    account = target.account
    if min(target.publish_at, moment) - timezone.now() < TOO_LATE:
        raise SendError("too_late")
    raw = _find_uuid(target)
    if raw is None:
        raise SendError("gone")
    _require_waiting(raw, target)
    current = shape(raw)
    theirs = differences(as_read(target.sent), current)
    if not over and theirs:
        # so the person sees what it says there before writing over it
        _keep_copy(account, raw)
        raise SendError("edited_there", data={"changes": theirs})
    addresses, cover = _upload(target, sheet, account)
    body = build(sheet, target.network, moment, addresses, cover)
    body["draft"] = target.state == Target.PAUSED
    expected = shape(body)
    changed = _mismatch(expected, current)
    # an image of cover is told by its address in what was sent
    if not changed and cover and cover not in (target.sent.get("cover_source"), current["cover_url"]):
        changed = ["cover_url"]
    if changed == ["date"]:
        try:
            zil_metricool.move_post(account.blog_id, raw["id"], moment)
        except MetricoolError as exc:
            if exc.code == "not_found":
                raise SendError("edited_there") from None
            if exc.code != "unknown":
                raise
            # no answer: what it has now says whether it was done
    elif changed:
        own = {key: value for key, value in body.items() if key.endswith("Data")}
        merged = {**copy.deepcopy(raw), **body}
        for key, value in own.items():
            merged[key] = {**(raw.get(key) or {}), **value}
        for key in ("videoThumbnailUrl", "videoCoverMilliseconds"):
            if key not in body:
                merged.pop(key, None)
        if target.network == "instagram" and "collaborators" not in own.get("instagramData", {}):
            merged["instagramData"].pop("collaborators", None)
        if len(raw.get("mediaAltText") or []) == len(addresses) and raw.get("media") == addresses:
            merged["mediaAltText"] = raw["mediaAltText"]
        try:
            written = zil_metricool.replace_post(account.blog_id, raw["id"], merged)
            target.post_id = str(written["id"])
        except MetricoolError as exc:
            if exc.code == "not_found":
                raise SendError("edited_there") from None
            if exc.code != "unknown":
                raise
            # no answer: what it has now says whether it was done
    found = _find_uuid(target)
    if found is None:
        raise SendError("edit_unconfirmed")
    wrong = _mismatch(expected, shape(found))
    if wrong:
        raise SendError("edit_unconfirmed", ", ".join(wrong))
    sent = {**shape(found), "cover_source": cover or ""}
    Target.objects.filter(pk=target.pk).update(
        post_id=str(found["id"]), sent=sent, publish_at=moment, cause="", detail="", updated_at=timezone.now()
    )
    target.refresh_from_db()
    _keep_copy(account, found)
    return target


def _pack(sheet):
    """A ficha as plain values, to keep while Metricool answers."""
    return {
        **{name: sheet[name] for name in (*CONTENT, "by_hand")},
        **({"cover_preview": sheet["cover_preview"]} if "cover_preview" in sheet else {}),
        "date": sheet["date"].isoformat(),
        "time": sheet["time"].strftime("%H:%M"),
    }


def _unpack(values):
    return {
        **values,
        "date": date.fromisoformat(values["date"]),
        "time": time.fromisoformat(values["time"]),
    }


def _uploads_needed(publication, sheet):
    files = [*sheet["files"], *([sheet["cover"]["file"]] if sheet["cover"].get("file") else [])]
    names = {file.get("hash") or file["key"] for file in files}
    return any(names - set(t.media) for t in publication.targets.filter(state__in=(Target.SCHEDULED, Target.PAUSED)))


def edit(publication, sheet, user, over=False, later=False):
    """Change something that is already scheduled: first in Metricool, then here. Right away when there
    is nothing to upload; with a new file, or many at once (`later`), in the worker. Returns
    {"pending": bool, "results": {…}}."""
    from plane.bgtasks.zil_publication_task import apply_publication_edit

    states = set(publication.targets.filter(state__in=Target.LIVE).values_list("state", flat=True))
    if states & {Target.SENDING, Target.UNCONFIRMED}:
        raise SendError("sending")
    now = timezone.now()
    # only what this change adds goes in as new: a network that isn't in any more was cancelled
    added = [network for network in sheet["networks"] if network not in publication.networks]
    taken = ZilPublication.objects.filter(pk=publication.pk, pending_at__isnull=True).update(
        pending={**_pack(sheet), "added": added}, pending_at=now, pending_by=user
    )
    if not taken:
        raise SendError("being_edited")
    if later or _uploads_needed(publication, sheet):
        apply_publication_edit.delay(str(publication.pk), over)
        return {"pending": True, "results": {}}
    return {"pending": False, "results": apply_edit(publication.pk, over)}


def apply_edit(publication_id, over=False):
    """Take the pending edit of a publication to each of its networks, and to Ops once Metricool has it.
    Returns {network: {"ok"} | {"error", "detail"}}."""
    publication = ZilPublication.objects.get(pk=publication_id)
    if not publication.pending:
        return {}
    sheet, user = _unpack(publication.pending), publication.pending_by
    added = sheet.pop("added")
    moment, results = sheets.publish_at(sheet), {}
    try:
        for target in publication.targets.filter(state__in=(Target.SCHEDULED, Target.PAUSED)).select_related(
            "account", "publication"
        ):
            try:
                if target.network in sheet["networks"]:
                    push(target, sheet, moment, over)
                else:
                    cancel(target, user)
                results[target.network] = {"ok": True}
            except SendError as exc:
                results[target.network] = {"error": exc.code, "detail": exc.detail, **exc.data}
            except media.MediaError as exc:
                results[target.network] = {"error": exc.code, "detail": exc.name}
            except MetricoolError as exc:
                results[target.network] = {"error": f"metricool_{exc.code}", "detail": exc.detail}
        done = [network for network, result in results.items() if "ok" in result]
        if done or not results:
            _save_edit(publication, sheet, user)
    finally:
        ZilPublication.objects.filter(pk=publication.pk).update(pending={}, pending_at=None, pending_by=None)
    for network, result in results.items():
        if "ok" in result:
            note(publication, "edited", user, network)
        else:
            note(publication, "edit_failed", user, network, cause=result["error"], detail=result["detail"])
    if done:
        _send_added(publication, added, moment, user)
    _stop_with_brand(publication.targets.filter(state=Target.SCHEDULED).select_related("account", "publication"))
    return results


def _save_edit(publication, sheet, user):
    """The ficha and the item become what at least one network already has; one that didn't take it
    shows as different."""
    before = sheets.client_print(sheets.as_sheet(publication, Issue.all_objects.get(pk=publication.issue_id)))
    for name in CONTENT:
        setattr(publication, name, sheet[name])
    publication.cover_preview = sheet.get("cover_preview", publication.cover_preview)
    publication.source = {
        **publication.source,
        "own": sorted({*(publication.source.get("own") or []), "text", "files", "networks", "kind"}),
    }
    # it passed the same checks as the first time, and who saved it is in the history
    publication.reviewed_print = sheets.full_print(sheet)
    publication.reviewed_at, publication.reviewed_by = timezone.now(), user
    _since_approved(publication, before, sheets.client_print(sheet))
    publication.save()
    publication.targets.filter(state=Target.BY_HAND).update(publish_at=sheets.publish_at(sheet))
    issue = Issue.all_objects.filter(pk=publication.issue_id).first()
    if issue is not None:
        move_item(issue, user, target_date=sheet["date"], target_time=sheet["time"])
        sheets.sync_labels(issue, sheet["networks"], sheet["kind"], user)


def _since_approved(publication, before, after):
    """It is already in: why it changed after the approval is asked for, without stopping it. Back to what
    was approved, there is nothing to explain."""
    vouched = {publication.approved_print, (publication.outside or {}).get("print")} - {"", None}
    if after in vouched:
        publication.flags = {name: since for name, since in publication.flags.items() if name != "reason"}
    elif before in vouched:
        publication.flags = {**publication.flags, "reason": timezone.now().isoformat()}


def _send_added(publication, added, moment, user):
    """The networks added to something scheduled go in as a send of their own."""
    from plane.bgtasks.zil_publication_task import send_publication

    have = set(publication.targets.exclude(state=Target.CANCELLED).values_list("network", flat=True))
    account = ZilMetricoolAccount.objects.filter(zil_brand_id=publication.zil_brand_id).first()
    for network in added:
        if network in have or account is None:
            continue
        target = Target.objects.create(
            publication=publication,
            account=account,
            network=network,
            handle=account.handles.get(network) or "",
            publish_at=moment,
            touched_at=timezone.now(),
            scheduled_by=user,
        )
        note(publication, "sent", user, network, at=moment.isoformat())
        send_publication.delay(str(target.pk))


def out_of_step(target, sheet):
    """What a scheduled network has otherwise than the ficha: an edit that one didn't take."""
    moment = sheets.publish_at(sheet)
    if not target.sent or moment is None or sheet["kind"] not in INSTAGRAM_TYPES:
        return []
    addresses = [target.media.get(file.get("hash") or file["key"]) for file in sheet["files"]]
    image = sheet["cover"].get("file")
    expected = shape(build(sheet, target.network, moment, addresses, image and (image.get("hash") or image["key"])))
    found = as_read(target.sent)
    if None in addresses:
        expected["media"] = found.get("media")
    return [name for name in _mismatch(expected, found) if name not in ("draft", "media")]


# ---------------------------------------------------------------------------
# Pausing and cancelling
# ---------------------------------------------------------------------------


def _as_left(target, before, after):
    """What is kept as sent once Ops stops a post or lets it go: how Metricool has it now, but what
    someone had changed there is still told as a change."""
    before, after = shape(before), shape(after)
    theirs = [name for name in differences(as_read(target.sent), before) if name != "draft"]
    return {**target.sent, **after, **{name: target.sent.get(name) for name in theirs}}


def pause(target, user=None):
    """Stop it from going out, keeping it there. Asked until its hour: it may go out all the same."""
    raw = _find_uuid(target)
    if raw is None:
        raise SendError("gone")
    _require_waiting(raw, target)
    found = raw if raw.get("draft") else _stop_there(target.account, raw)
    _keep_copy(target.account, found)
    ZilMetricoolPost.objects.filter(account=target.account, post_uuid=target.post_uuid).update(paused=True)
    sent = _as_left(target, raw, found)
    Target.objects.filter(pk=target.pk).update(
        state=Target.PAUSED, post_id=str(found["id"]), sent=sent, updated_at=timezone.now()
    )
    target.refresh_from_db()
    note(target.publication, "paused", user, target.network)
    settle_item(target.publication)
    return target


def resume(target, user=None):
    """Let a paused post go out at its hour. One whose hour passed needs a new one first: Metricool
    could publish it on the spot."""
    if target.publish_at - timezone.now() < TOO_LATE:
        raise SendError("past")
    raw = _find_uuid(target)
    if raw is None:
        raise SendError("gone")
    _require_waiting(raw, target)
    if shape(raw)["date"] != _local(target.publish_at)[:16]:
        raise SendError("edited_there", data={"changes": ["date"]})
    written = zil_metricool.replace_post(target.account.blog_id, raw["id"], {**raw, "draft": False})
    found = zil_metricool.get_post(target.account.blog_id, written["id"])
    if found is None or found.get("draft"):
        raise SendError("edit_unconfirmed")
    _keep_copy(target.account, found)
    ZilMetricoolPost.objects.filter(account=target.account, post_uuid=target.post_uuid).update(paused=False)
    Target.objects.filter(pk=target.pk).update(
        state=Target.SCHEDULED,
        post_id=str(found["id"]),
        sent=_as_left(target, raw, found),
        updated_at=timezone.now(),
    )
    target.refresh_from_db()
    note(target.publication, "resumed", user, target.network)
    settle_item(target.publication)
    return target


def cancel(target, user=None, settle=True):
    """Take it out of Metricool and check it is out. Raises when that can't be said for certain.
    `settle=False` when it is about to go in again: the item's state waits for that."""
    if target.state == Target.BY_HAND or (not target.post_uuid and target.state in (Target.FAILED, Target.CANCELLED)):
        return _cancelled(target, user, settle)
    if target.state == Target.SENDING:
        # not asked for yet: it is given up, and the send creates nothing
        given_up = Target.objects.filter(pk=target.pk, state=Target.SENDING, created_there_at__isnull=True).update(
            state=Target.CANCELLED, updated_at=timezone.now()
        )
        if not given_up:
            raise SendError("sending")
        target.refresh_from_db()
        return _cancelled(target, user, settle)
    if target.state == Target.UNCONFIRMED:
        target = look_for(target)
        if target.state == Target.UNCONFIRMED:
            if target.searches < LOOKS:
                raise SendError("still_looking")
            return _cancelled(target, user, settle)
        if target.state == Target.FAILED and not target.post_uuid:
            return _cancelled(target, user, settle)
    raw = _find_uuid(target)
    if raw is not None:
        if _status(raw, target.network) in ("PUBLISHED", "PUBLISHING"):
            raise SendError("already_out")
        try:
            zil_metricool.delete_post(target.account.blog_id, raw["id"])
        except MetricoolError as exc:
            # not found may be an old id; what is there now says it
            if exc.code not in ("not_found", "unknown"):
                raise
        if _find_uuid(target) is not None:
            raise SendError("not_cancelled")
    known = ZilMetricoolPost.objects.filter(
        account=target.account, post_uuid=target.post_uuid, removed_at__isnull=False
    ).exists()
    # Metricool lists only the last ones deleted; the watch may have seen an older one there
    if not known and target.post_uuid not in zil_metricool.deleted_uuids(target.account.blog_id):
        raise SendError("not_cancelled")
    ZilMetricoolPost.objects.filter(account=target.account, post_uuid=target.post_uuid).update(
        removed_at=timezone.now(), missing_since=None
    )
    return _cancelled(target, user, settle)


def _cancelled(target, user, settle=True):
    Target.objects.filter(pk=target.pk).update(state=Target.CANCELLED, updated_at=timezone.now())
    target.refresh_from_db()
    note(target.publication, "cancelled", user, target.network)
    if settle:
        settle_item(target.publication)
    return target


def pause_brand(account, user):
    """Stop everything ahead in the account, what was loaded straight in Metricool too. Returns
    {"stopped": n, "failed": [titles]}."""
    from plane.utils.zil_publications import refresh_alerts

    ZilMetricoolAccount.objects.filter(pk=account.pk).update(paused_at=timezone.now(), paused_by=user)
    account.refresh_from_db()
    ours = {
        target.post_uuid: target
        for target in Target.objects.filter(account=account).exclude(post_uuid="").select_related("publication")
    }
    stopped, failed = 0, []
    for post in ZilMetricoolPost.objects.filter(
        account=account, publish_at__gt=timezone.now(), removed_at__isnull=True, draft=False
    ).order_by("publish_at"):
        target = ours.get(post.post_uuid)
        try:
            if target is not None and target.state == Target.SCHEDULED:
                with alone(target.publication_id):
                    pause(target, user)
            else:
                _pause_theirs(account, post)
            stopped += 1
        except (SendError, MetricoolError) as exc:
            logger.warning("post not paused", extra={"post": post.post_uuid, "code": exc.code})
            failed.append({"post": str(post.pk), "error": exc.code})
    refresh_alerts(account.zil_brand_id)
    return {"stopped": stopped, "failed": failed}


def _pause_theirs(account, post):
    raw = _find_post(account, post)
    if raw is None:
        raise SendError("gone")
    _keep_copy(account, raw if raw.get("draft") else _stop_there(account, raw))
    ZilMetricoolPost.objects.filter(pk=post.pk).update(paused=True)


def _find_post(account, post):
    raw = zil_metricool.get_post(account.blog_id, post.post_id)
    if raw is not None and str(raw["uuid"]) == post.post_uuid:
        return raw
    now = timezone.now().astimezone(TZ).replace(tzinfo=None)
    rows = zil_metricool.list_posts(account.blog_id, now - AROUND, now + FAR)
    return next((row for row in rows if str(row["uuid"]) == post.post_uuid), None)


def resume_brand(account, user):
    """Let what was paused go out again. What passed its hour meanwhile stays paused and is returned as
    `late`: a person gives it another."""
    from plane.utils.zil_publications import refresh_alerts

    ZilMetricoolAccount.objects.filter(pk=account.pk).update(paused_at=None, paused_by=None)
    account.refresh_from_db()
    ours = {
        target.post_uuid: target
        for target in Target.objects.filter(account=account, state=Target.PAUSED).select_related(
            "publication", "account"
        )
    }
    resumed, late, failed = 0, 0, []
    for post in ZilMetricoolPost.objects.filter(account=account, paused=True, removed_at__isnull=True):
        if post.publish_at - timezone.now() < TOO_LATE:
            late += 1
            continue
        try:
            if post.post_uuid in ours:
                with alone(ours[post.post_uuid].publication_id):
                    resume(ours[post.post_uuid], user)
            else:
                raw = _find_post(account, post)
                if raw is None:
                    raise SendError("gone")
                written = zil_metricool.replace_post(account.blog_id, raw["id"], {**raw, "draft": False})
                found = zil_metricool.get_post(account.blog_id, written["id"])
                if found is None or found.get("draft"):
                    raise SendError("edit_unconfirmed")
                _keep_copy(account, found)
                ZilMetricoolPost.objects.filter(pk=post.pk).update(paused=False)
            resumed += 1
        except (SendError, MetricoolError) as exc:
            failed.append({"post": str(post.pk), "error": exc.code})
    refresh_alerts(account.zil_brand_id)
    return {"resumed": resumed, "late": late, "failed": failed}


# ---------------------------------------------------------------------------
# What someone did straight in Metricool
# ---------------------------------------------------------------------------


def _their_files(addresses):
    """Files that only exist in Metricool, as the ficha keeps files."""
    return [
        {
            "key": f"metricool:{address}",
            "name": address.rsplit("/", 1)[-1].split("?")[0],
            "type": mimetypes.guess_type(address.split("?")[0])[0] or "image/jpeg",
            "hash": address,
        }
        for address in addresses
    ]


def bring(target, user):
    """Take to the ficha what was changed in Metricool: text, hour, first comment, cover and files."""
    raw = _find_uuid(target)
    if raw is None:
        raise SendError("gone")
    found, publication = shape(raw), target.publication
    issue = Issue.all_objects.filter(pk=publication.issue_id).first()
    before = sheets.client_print(sheets.as_sheet(publication, issue)) if issue else ""
    moment = datetime.fromisoformat(found["date"]).replace(tzinfo=TZ)
    if len(publication.networks) > 1:
        if found["text"] != text_for({"text": publication.text, "texts": publication.texts}, target.network):
            publication.texts = {**publication.texts, target.network: found["text"]}
    else:
        publication.text, publication.texts = found["text"], {}
    publication.first_comment = found["first_comment"]
    if found["cover_ms"] is not None and found["cover_ms"] != publication.cover.get("ms"):
        publication.cover, publication.cover_preview = {**publication.cover, "ms": found["cover_ms"]}, ""
    known = target.media
    if found["media"] != target.sent.get("media"):
        publication.files = _their_files(found["media"])
        known = {**known, **{address: address for address in found["media"]}}
    publication.source = {
        **publication.source,
        "own": sorted({*(publication.source.get("own") or []), "text", "files", "networks", "kind"}),
    }
    if issue is not None:
        now = {**sheets.as_sheet(publication, issue), "date": moment.date(), "time": moment.time()}
        _since_approved(publication, before, sheets.client_print(now))
    publication.save()
    Target.objects.filter(pk=target.pk).update(
        sent={**found, "cover_source": target.sent.get("cover_source") or ""},
        media=known,
        post_id=str(raw["id"]),
        publish_at=moment,
        state=Target.PAUSED if found["draft"] else Target.SCHEDULED,
        updated_at=timezone.now(),
    )
    _keep_copy(target.account, raw)
    if issue is not None:
        move_item(issue, user, target_date=moment.date(), target_time=moment.time())
    note(publication, "brought", user, target.network)
    settle_item(publication)


def keep(target, user):
    """A post cancelled from Ops that someone restored in Metricool stays there, and is Ops' again."""
    if target.state != Target.CANCELLED:
        return
    others = target.publication.targets.filter(network=target.network).exclude(state=Target.CANCELLED)
    if others.exists():
        raise SendError("has_network")
    raw = _find_uuid(target)
    if raw is None:
        raise SendError("gone")
    _require_waiting(raw, target)
    Target.objects.filter(pk=target.pk).update(
        state=Target.PAUSED if raw.get("draft") else Target.SCHEDULED, updated_at=timezone.now()
    )
    target.refresh_from_db()
    # it may have come back with another hour or text: the ficha takes what is there
    bring(target, user)


def adopt(post, issue, mapping, user):
    """Tie a post loaded straight in Metricool to an item of the calendar: from then on Ops looks after
    it like one of its own."""
    account = post.account
    if Target.objects.filter(post_uuid=post.post_uuid).exclude(state=Target.CANCELLED).exists():
        raise SendError("taken")
    raw = _find_post(account, post)
    if raw is None:
        raise SendError("gone")
    found = shape(raw)
    if len(found["networks"]) != 1:
        # one post for several networks can't be corrected one by one
        raise SendError("several_networks")
    publication = sheets.sheet_of(issue, mapping)
    with alone(publication.pk):
        publication.refresh_from_db()
        try:
            return _adopt(post, issue, publication, raw, user)
        except IntegrityError:
            # someone tied it to another item at the same time
            raise SendError("taken") from None


@transaction.atomic
def _adopt(post, issue, publication, raw, user):
    account, found = post.account, shape(raw)
    network = found["networks"][0]
    if publication.targets.exclude(state=Target.CANCELLED).filter(network=network).exists():
        raise SendError("has_network")
    kinds = {"REEL": "REEL", "STORY": "STORY", "POST": "CAROUSEL" if len(found["media"]) > 1 else "POST"}
    if publication.targets.exclude(state=Target.CANCELLED).exists():
        if found["text"] != text_for({"text": publication.text, "texts": publication.texts}, network):
            publication.texts = {**publication.texts, network: found["text"]}
    else:
        publication.text, publication.networks = found["text"], []
        # what is up there, not what the item has: they may not be the same
        publication.files = _their_files(found["media"])
    publication.kind = kinds.get(found.get("kind") or found.get("facebook_kind") or "", publication.kind)
    publication.networks = sorted({*publication.networks, network})
    publication.first_comment = found["first_comment"]
    if found["cover_ms"] is not None:
        publication.cover = {**publication.cover, "ms": found["cover_ms"]}
    publication.source = {
        **publication.source,
        "own": sorted({*(publication.source.get("own") or []), "text", "files", "networks", "kind"}),
    }
    publication.save()
    target = Target.objects.create(
        publication=publication,
        account=account,
        network=network,
        handle=account.handles.get(network) or "",
        state=Target.PAUSED if found["draft"] else Target.SCHEDULED,
        publish_at=post.publish_at,
        # nothing of it is uploaded again unless someone changes its files
        media={
            **{address: address for address in found["media"]},
            **dict(zip([file.get("hash") or file["key"] for file in publication.files], found["media"])),
        },
        sent=found,
        post_uuid=post.post_uuid,
        post_id=str(raw["id"]),
        scheduled_by=user,
    )
    local = post.publish_at.astimezone(TZ)
    move_item(issue, user, target_date=local.date(), target_time=local.time())
    sheets.sync_labels(issue, publication.networks, publication.kind, user)
    note(publication, "adopted", user, network)
    settle_item(publication)
    return target


# ---------------------------------------------------------------------------
# The item follows
# ---------------------------------------------------------------------------


def move_item(issue, user, **fields):
    """Change the item's date, hour or state the way a person would, with its history."""
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    from plane.bgtasks.issue_activities_task import issue_activity

    def plain(value):
        if isinstance(value, time):
            return value.strftime("%H:%M:%S")
        return str(value) if value is not None else None

    changed = {name: value for name, value in fields.items() if getattr(issue, name) != value}
    if not changed:
        return
    before = {name: plain(getattr(issue, name)) for name in changed}
    for name, value in changed.items():
        setattr(issue, name, value)
    names = ["state" if name == "state_id" else name for name in changed]
    if user is not None:
        issue.updated_by = user
    # in the worker nobody is signed in, and it would be left without a name
    issue.save(update_fields=[*names, "updated_by", "updated_at"], disable_auto_set_user=True)
    if user is None:
        return
    after = {name: plain(value) for name, value in changed.items()}
    arguments = {
        "type": "issue.activity.updated",
        "requested_data": json.dumps(after, cls=DjangoJSONEncoder),
        "actor_id": str(user.id),
        "issue_id": str(issue.id),
        "project_id": str(issue.project_id),
        "current_instance": json.dumps(before, cls=DjangoJSONEncoder),
        "epoch": int(timezone.now().timestamp()),
    }
    transaction.on_commit(lambda: issue_activity.delay(**arguments))


def settle_item(publication):
    """The item's state says where the publication is: Programado once every network is in, Publicado
    once every one is out, and back to Aprobado when nothing of it is scheduled any more."""
    from plane.utils.zil_client_portal import publication_state

    issue = Issue.objects.filter(pk=publication.issue_id).select_related("state").first()
    if issue is None or issue.state is None or issue.state.group == "cancelled":
        return
    targets = list(publication.targets.exclude(state=Target.CANCELLED).select_related("scheduled_by"))
    states = {target.state for target in targets}
    user = next((target.scheduled_by for target in targets if target.scheduled_by), None)
    if targets and states == {Target.PUBLISHED}:
        stage = "published"
    elif targets and states <= {Target.SCHEDULED, Target.PUBLISHED, Target.BY_HAND}:
        stage = "scheduled"
    elif not targets or states <= {Target.PAUSED, Target.FAILED}:
        stage = "approved"
    else:
        return
    state = publication_state(issue.project_id, stage, issue.state)
    if state is not None and state.id != issue.state_id:
        move_item(issue, user, state_id=state.id)
