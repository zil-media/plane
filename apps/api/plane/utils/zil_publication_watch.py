# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What became of the posts scheduled from Ops, at every round of the watch (plane.utils.zil_publications).

`settle` brings each one up to what Metricool's copy says (published, failed); `problems` compares the
three versions of a scheduled post (what was sent, what Metricool has, what Ops' calendar says) and
names whatever doesn't match. Nothing is corrected by itself: a person decides which one is right.
"""

# Python imports
from datetime import timedelta

# Django imports
from django.db.models import Exists, OuterRef
from django.utils import timezone

# Module imports
from plane.db.models import (
    Issue,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPostReview,
    ZilPublication,
    ZilPublicationAlert as Alert,
    ZilPublicationTarget as Target,
)
from plane.utils import zil_publication_send as send
from plane.utils import zil_publication_sheet as sheets
from plane.utils.zil_metricool import differences

# how far back a send that failed, or one Ops says is out, still matters
RECENT = timedelta(days=14)
# a collaborator has this long to accept: after it the post isn't on their profile
INVITED = timedelta(hours=24)
# the network said no after Metricool tried: the alert of the post itself already tells it
OF_THE_NETWORK = "network"
FLAGS = {"client_changes": Alert.CLIENT_CHANGES, "client_undo": Alert.CLIENT_UNDO, "reason": Alert.REASON}


def _targets(account, now):
    return list(
        Target.objects.filter(account=account, publish_at__gte=now - RECENT)
        .select_related("publication", "account")
        .order_by("publish_at")
    )


def _copies(account, targets):
    uuids = [target.post_uuid for target in targets if target.post_uuid]
    return {post.post_uuid: post for post in ZilMetricoolPost.objects.filter(account=account, post_uuid__in=uuids)}


def needing(now):
    """The accounts with something of Ops' that can't wait for the hourly reading: a send halfway, one
    without an answer, a post to publish by hand now, or a client who just asked for something."""
    sending = Target.objects.filter(state=Target.SENDING) | Target.objects.filter(
        state=Target.UNCONFIRMED, searches__lt=send.LOOKS
    )
    by_hand = Target.objects.filter(state=Target.BY_HAND, publish_at__range=(now - timedelta(hours=1), now))
    asked = ZilPublication.objects.exclude(flags={}).filter(updated_at__gte=now - timedelta(hours=1))
    return {
        *sending.values_list("account_id", flat=True),
        *by_hand.values_list("account_id", flat=True),
        *ZilMetricoolAccount.objects.filter(zil_brand_id__in=asked.values_list("zil_brand_id", flat=True)).values_list(
            "pk", flat=True
        ),
    }


def settle(account, now):
    """The sends that stopped halfway, and the posts that went out or failed since the last round."""
    from plane.utils.zil_publications import error_cause, network_state

    send.rescue(account, now)
    targets = _targets(account, now)
    copies = _copies(account, targets)
    for target in targets:
        post = copies.get(target.post_uuid)
        if post is None or post.removed_at is not None:
            continue
        if target.state not in (Target.SCHEDULED, Target.PAUSED, Target.PUBLISHED, Target.FAILED):
            continue
        row = next((row for row in post.networks if row["network"] == target.network), None)
        if row is None:
            continue
        state = network_state(post, row, now)
        if state in ("published", "published_no_link"):
            if target.state == Target.PUBLISHED and target.url == row["url"]:
                continue
            first = target.state != Target.PUBLISHED
            Target.objects.filter(pk=target.pk).update(
                state=Target.PUBLISHED,
                url=row["url"],
                published_at=target.published_at or now,
                cause="",
                detail="",
                updated_at=now,
            )
            if first:
                send.note(target.publication, "published", network=target.network, url=row["url"])
                send.settle_item(target.publication)
        elif state in ("failed", "not_published") and target.state == Target.SCHEDULED:
            Target.objects.filter(pk=target.pk).update(
                state=Target.FAILED, cause=OF_THE_NETWORK, detail=row["detail"][:1000], updated_at=now
            )
            why = error_cause(row["detail"]) if state == "failed" else state
            send.note(target.publication, "failed", network=target.network, cause=why, detail=row["detail"][:300])
            send.settle_item(target.publication)


def deviation(target, post, issue, now):
    """(kind of alert, what differs) of a scheduled network, or (None, [])."""
    waiting = target.publish_at > now
    if target.state == Target.CANCELLED:
        # cancelled from Ops, and there again
        back = post is not None and post.removed_at is None and post.publish_at > now and not post.draft
        return (Alert.RESTORED, []) if back and post.missing_since is None else (None, [])
    if target.state not in (Target.SCHEDULED, Target.PAUSED) or post is None:
        return None, []
    if post.removed_at is not None:
        return (Alert.REMOVED, []) if waiting else (None, [])
    if not waiting and post.publish_at <= now:
        return None, []
    sent = send.as_read(target.sent)
    if post.shape and sent:
        changed = differences(sent, post.shape)
        if changed:
            return Alert.EDITED, changed
    if issue is None or issue.deleted_at is not None or issue.archived_at is not None:
        return Alert.ORPHAN, []
    if issue.project.archived_at is not None:
        return Alert.ORPHAN, []
    if issue.state is not None and issue.state.group == "cancelled":
        return Alert.ORPHAN, []
    if target.publication.pending_at is None:
        changed = send.out_of_step(target, sheets.as_sheet(target.publication, issue))
        if changed:
            return Alert.DIFFERENT, changed
    return None, []


def _of(target, kind, now, post=None, evidence="", cause="", detail=""):
    return {
        "kind": kind,
        "network": target.network,
        "evidence": evidence or target.publish_at.isoformat(),
        "cause": cause,
        "detail": detail[:1000],
        "post": post,
        "publication": target.publication,
    }


def problems(account, now):
    """{key: fields} of everything wrong with what was scheduled from Ops, for `_reconcile`."""
    targets = _targets(account, now)
    copies = _copies(account, targets)
    issues = {
        issue.id: issue
        for issue in Issue.all_objects.filter(
            pk__in={target.publication.issue_id for target in targets}
        ).select_related("state", "project")
    }
    out, taken = {}, set()
    for target in targets:
        if target.state != Target.CANCELLED:
            taken.add((target.publication_id, target.network))
    for target in targets:
        post, name = copies.get(target.post_uuid), f"{target.pk}"
        if target.state == Target.FAILED and target.cause != OF_THE_NETWORK:
            out[f"not_sent:{name}"] = _of(target, Alert.NOT_SENT, now, cause=target.cause, detail=target.detail)
        elif target.state == Target.UNCONFIRMED and target.searches >= send.LOOKS:
            out[f"send_unconfirmed:{name}"] = _of(target, Alert.SEND_UNCONFIRMED, now)
        elif target.state == Target.BY_HAND and target.publish_at <= now:
            out[f"by_hand:{name}"] = _of(target, Alert.BY_HAND, now, detail=target.publication.by_hand_note)
        elif target.state == Target.PUBLISHED and target.network == "instagram":
            names = target.publication.collaborators
            if names and target.published_at and target.published_at + INVITED <= now:
                who = ", ".join(f"@{name}" for name in names)
                out[f"collaboration:{name}"] = _of(target, Alert.COLLABORATION, now, post=post, detail=who)
        kind, changed = deviation(target, post, issues.get(target.publication.issue_id), now)
        if kind == Alert.RESTORED and (target.publication_id, target.network) in taken:
            # there is another one of that network in: this one would be the second
            changed = ["twice"]
        if kind is not None:
            evidence = " ".join([target.publish_at.isoformat(), *changed, post.post_id if post else ""])[:128]
            out[f"{kind}:{name}"] = _of(target, kind, now, post=post, evidence=evidence, detail=",".join(changed))
    going = Target.objects.filter(publication=OuterRef("pk"), state__in=(*Target.LIVE, Target.PUBLISHED))
    # one that isn't scheduled any more says it in its ficha, where it stops it
    for publication in ZilPublication.objects.filter(Exists(going), zil_brand_id=account.zil_brand_id).exclude(
        flags={}
    ):
        for flag, since in publication.flags.items():
            out[f"{flag}:{publication.pk}"] = {
                "kind": FLAGS[flag],
                "network": "",
                "evidence": since,
                "cause": "",
                "detail": "",
                "post": None,
                "publication": publication,
            }
    if account.paused_at is not None:
        going = ZilMetricoolPost.objects.filter(
            account=account, publish_at__gt=now, removed_at__isnull=True, draft=False
        ).count()
        out["brand_stopped"] = {
            "kind": Alert.BRAND_STOPPED,
            "network": "",
            "evidence": account.paused_at.isoformat(),
            "at_risk": going,
        }
    return out


def flag(issue_id, name, now=None):
    """The client asked for changes, or took their approval back, on a post that is on its way or that
    they had approved: a person has to deal with it. Heard at the next round of the watch."""
    publication = ZilPublication.objects.filter(issue_id=issue_id).first()
    if publication is None:
        return False
    approved = ZilPostReview.objects.filter(issue_id=issue_id, approved_at__isnull=False).exists()
    if not approved and not publication.targets.filter(state__in=Target.LIVE).exists():
        return False
    publication.flags = {**publication.flags, name: (now or timezone.now()).isoformat()}
    publication.save(update_fields=["flags", "updated_at"])
    send.note(publication, name)
    return True


def unflag(publication, *names):
    """A person dealt with it."""
    left = {name: since for name, since in publication.flags.items() if name not in names}
    if left != publication.flags:
        publication.flags = left
        publication.save(update_fields=["flags", "updated_at"])
        Alert.objects.filter(key__in=[f"{name}:{publication.pk}" for name in names], resolved_at__isnull=True).update(
            resolved_at=timezone.now(), updated_at=timezone.now()
        )
