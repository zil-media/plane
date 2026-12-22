# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What is scheduled can't be deleted, archived or moved behind Metricool's back.

Every way to change an item asks here first. The web shows what will happen and calls the publication's
own action (cancel, move), which goes to Metricool before it touches Ops; anything else is refused.
"""

# Module imports
from plane.db.models import Issue, ZilPublication, ZilPublicationTarget as Target

DELETE, ARCHIVE, MOVE, STATE, FILE = "delete", "archive", "move", "state", "file"
CODE = "publication_scheduled"
MESSAGES = {
    DELETE: "It is scheduled in Metricool or already published: cancel it there first",
    ARCHIVE: "It is scheduled in Metricool: cancel it first",
    MOVE: "It is scheduled in Metricool: change its date from its publication",
    STATE: "It is scheduled in Metricool: its state follows the publication",
    FILE: "It is part of a post scheduled in Metricool: cancel it first",
}


def family(issue_id):
    """An item and everything under it: deleting it deletes them all."""
    found, level = [], [issue_id]
    while level:
        found += level
        level = list(Issue.objects.filter(parent_id__in=level).exclude(pk__in=found).values_list("pk", flat=True))
    return found


def held(issue_ids, what):
    """Which of these items can't be changed that way, as a set of ids."""
    states = (*Target.LIVE, Target.PUBLISHED) if what == DELETE else Target.LIVE
    return set(
        Target.objects.filter(publication__issue_id__in=list(issue_ids), state__in=states).values_list(
            "publication__issue_id", flat=True
        )
    )


def refusal(issue_ids, what):
    """The answer for a change that can't be made, or None when it can."""
    stopped = held(issue_ids, what)
    if not stopped:
        return None
    return {"error": MESSAGES[what], "code": CODE, "issues": sorted(str(issue_id) for issue_id in stopped)}


def file_refusal(issue_id, asset_id=None, link=None):
    """The answer for taking out of an item a file its scheduled post goes out with, or None."""
    publication = ZilPublication.objects.filter(issue_id=issue_id, targets__state__in=Target.LIVE).first()
    if publication is None:
        return None
    cover = publication.cover.get("file")
    used = {file["key"] for file in [*publication.files, *([cover] if cover else [])]}
    if link is None:
        going = {f"asset:{asset_id}"}
    else:
        from plane.utils.zil_publication_media import link_keys

        going = link_keys(link)
    if not used & going:
        return None
    return {"error": MESSAGES[FILE], "code": CODE, "issues": [str(issue_id)]}


def change_refusal(issue, attrs):
    """The same for an update of an item's fields: its date, its hour and its state are the
    publication's while it is scheduled. {field: message} or None."""
    if issue is None:
        return None
    moved = [name for name in ("target_date", "target_time") if name in attrs and attrs[name] != getattr(issue, name)]
    restated = "state" in attrs and getattr(attrs["state"], "id", None) != issue.state_id
    if not moved and not restated:
        return None
    if not held([issue.id], MOVE):
        return None
    if moved:
        return {moved[0]: MESSAGES[MOVE], "code": CODE}
    return {"state_id": MESSAGES[STATE], "code": CODE}
