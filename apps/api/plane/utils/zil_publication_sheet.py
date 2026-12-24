# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The "ficha" of a post (ZilPublication): what goes out, where it comes from and what it lacks.

It fills itself from the item (the script's copy, or the description without its labels and links; the
files; the labels) and follows it until a person changes a field here: from then on that field is
theirs, and a later change in the item is shown instead of copied. `problems` is the one list of what
stops a post or is worth a look, used by the review, by the send and by every edit.
"""

# Python imports
import hashlib
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Third party imports
from bs4 import BeautifulSoup, NavigableString

# Django imports
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Exists, OuterRef, Q

# Module imports
from plane.db.models import (
    Issue,
    IssueLabel,
    Label,
    User,
    ZilBrandProject,
    ZilClientPortal,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPostReview,
    ZilPublication,
    ZilPublicationTarget as Target,
    ZilScript,
)
from plane.utils import zil_metricool, zil_publication_media as media
from plane.utils.zil_client_portal import STATUS_REVIEW, simple_status
from plane.utils.zil_metricool import MetricoolError
from plane.utils.zil_scripts import approved_copies
from plane.utils.zil_publication_rules import BLOCK, NEAR, NETWORKS, NOTE, WARN, check, text_for

TZ = ZoneInfo(zil_metricool.TIMEZONE)
KIND_LABELS = {"reel": "REEL", "post": "POST", "carrusel": "CAROUSEL", "historia": "STORY"}
KIND_NAMES = {value: key.capitalize() for key, value in KIND_LABELS.items()}
NETWORK_LABEL_NAMES = {
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "facebook": "Facebook",
    "linkedin": "LinkedIn",
    "youtube": "YouTube",
}
# how far back the same text or file counts as a repetition
REPEAT = timedelta(days=180)
SHORT_TEXT = 20
# where in the ficha what changed in the item is told
CLIENT_FLAGS = ("client_changes", "client_undo")
ITEM_FIELDS = {"text": "text", "files": "files", "labels": "networks"}

COPY_LABEL = re.compile(
    r"^\s*(?:copy|copie|caption|texto)(?:\s+(?:final|del post|para redes))?(?:\s*:|\s+[-–—](?=\s))?\s*", re.I
)
SCRIPT_LABEL = re.compile(r"^\s*(?:hook|gancho|desarrollo|cuerpo|cierre|cta|guion|gui[oó]n)\s*:?\s*", re.I)
OTHER_LABEL = re.compile(r"^\s*(?:links?|video|drive|material|referencias?|portada)(?:\s*:|\s+[-–—]\s).*$", re.I)
DRIVE_LINK = re.compile(r"https?://(?:drive|docs)\.google\.com/\S*", re.I)


# ---------------------------------------------------------------------------
# From the item
# ---------------------------------------------------------------------------


BLOCK_TAGS = {
    *("p div li ul ol h1 h2 h3 h4 h5 h6 blockquote pre table tr td th section article body html".split()),
}


def _names(soup):
    """{user id: name} of the people mentioned, as the description shows them."""
    ids = [tag.get("entity_identifier") for tag in soup.find_all("mention-component")]
    known = [value for value in ids if value and re.fullmatch(r"[0-9a-fA-F-]{36}", value)]
    if not known:
        return {}
    return {str(pk): name for pk, name in User.objects.filter(pk__in=known).values_list("pk", "display_name")}


def _lines(html):
    """A description as the text a person reads in it, a line per paragraph, with its line breaks, the
    marks of its lists and where its links go. Nothing it shows is left out without a trace."""
    soup = BeautifulSoup(html or "", "lxml")
    names, lines = _names(soup), []
    line, mark = None, ""

    def close():
        nonlocal line
        if line is not None:
            lines.extend(line.split("\n"))
            line = None

    def write(text):
        nonlocal line, mark
        if line is None and not text.strip(" \t\r\n"):
            # what separates two paragraphs in the HTML isn't text
            return
        line, mark = (line if line is not None else mark) + text, ""

    def walk(node):
        nonlocal line, mark
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:
                    write(str(child))
                continue
            if child.name == "br":
                line, mark = (line if line is not None else mark) + "\n", ""
            elif child.name == "mention-component":
                # Ops' mention is of someone of the team, never the account of a network
                write(f"@[{names.get(str(child.get('entity_identifier')), '?')}]")
            elif child.name == "a" and DRIVE_LINK.match(child.get("href") or ""):
                # a linked word that points to the material is a label, not copy
                continue
            elif child.name in BLOCK_TAGS:
                close()
                before = len(lines)
                if child.name == "li" and child.get("data-type") != "taskItem":
                    mark = _mark(child)
                walk(child)
                close()
                if len(lines) == before and child.name not in ("ul", "ol", "body", "html"):
                    lines.append("")
                mark = ""
            else:
                walk(child)
                href = str(child.get("href") or "") if child.name == "a" else ""
                shown = re.sub(r"^https?://(?:www\.)?|/$", "", child.get_text().strip())
                if href.startswith("http") and shown and shown[0] not in "#@" and shown not in href:
                    write(f" ({href})")

    walk(soup)
    close()
    return "\n".join(lines).replace("\xa0", " ").split("\n")


def _mark(item):
    """What the editor draws before an item of a list."""
    if item.parent is None or item.parent.name != "ol":
        return "• "
    start = str(item.parent.get("start") or "1")
    return f"{(int(start) if start.isdigit() else 1) + len(item.find_previous_siblings('li'))}. "


def copy_from(html):
    """(before, copy, sure) of a description: its text as is, the copy without labels and links to the
    material, and whether that is certain (with a script inside, only what follows "Copy" is taken)."""
    lines = _lines(html)
    before = re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in lines)).strip()
    starts = [index for index, line in enumerate(lines) if COPY_LABEL.match(line) and _is_label(line, COPY_LABEL)]
    scripted = sum(bool(SCRIPT_LABEL.match(line) and _is_label(line, SCRIPT_LABEL)) for line in lines) >= 2
    if starts:
        lines = lines[starts[-1] :]
        lines[0] = COPY_LABEL.sub("", lines[0], count=1)
        end = next((i for i, line in enumerate(lines[1:], 1) if _is_label(line, SCRIPT_LABEL)), len(lines))
        lines = lines[:end]
    elif scripted:
        return before, "", False
    kept = [DRIVE_LINK.sub("", line).rstrip() for line in lines if not OTHER_LABEL.match(line)]
    copy = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    # with a "Copy" in it, what follows that is the text, script or not
    return before, copy, True


def _is_label(line, pattern):
    """Whether the line starts with the label itself ("Copy:", or "Copy" alone) and not with a sentence."""
    match = pattern.match(line)
    return bool(match and (re.search(r"[:–—-]", match.group(0)) or not line[match.end() :].strip()))


def _item_text(issue):
    copy = approved_copies([issue.id]).get(issue.id)
    if not copy:
        # not approved yet: the one being written, for the team; the client doesn't read it (`client_copy`)
        content = ZilScript.objects.filter(issue_id=issue.id).values_list("content", flat=True).first() or {}
        copy = str(((content.get("boxes") or {}).get("copy") or {}).get("text") or "").strip()
    if copy:
        return {"from": "script", "before": copy, "text": copy, "sure": True}
    before, text, sure = copy_from(issue.description_html)
    return {"from": "description", "before": before, "text": text, "sure": sure}


def _item_labels(issue):
    names = [
        name.strip().lower()
        for name in IssueLabel.objects.filter(issue_id=issue.id, label__deleted_at__isnull=True).values_list(
            "label__name", flat=True
        )
    ]
    kinds = [KIND_LABELS[name] for name in names if name in KIND_LABELS]
    # two formats is a question for a person, not a choice for Ops
    return [network for network in NETWORKS if network in names], kinds[0] if len(set(kinds)) == 1 else ""


def _file_ids(files):
    return [f"{file['key']}:{file.get('hash') or ''}" for file in files]


def _live(publication):
    return publication.pk is not None and publication.targets.filter(state__in=Target.LIVE).exists()


def _follow(publication, issue, fresh=False, arriving=()):
    """Bring what nobody changed in the ficha up to the item. What is scheduled stays as it went.
    `arriving`: the files the request being answered puts in their place itself."""
    own, source = set(publication.source.get("own") or []), dict(publication.source)
    text, files = _item_text(issue), media.item_files(issue, fresh=fresh)
    networks, kind = _item_labels(issue)
    seen = {"text": text["text"], "files": _file_ids(files), "labels": [*networks, kind]}
    if not _live(publication):
        if "text" not in own:
            publication.text = text["text"]
            source.update({key: text[key] for key in ("from", "before", "sure")}, seen_text=text["text"])
        if "files" not in own:
            before = [file["key"] for file in publication.files]
            publication.files = [file for file in files if file["key"] in before or file["key"] not in arriving]
            source["seen_files"] = seen["files"]
            if before and before != [file["key"] for file in publication.files]:
                # the frame was of another video
                publication.cover, publication.cover_preview = {}, ""
        if "networks" not in own:
            publication.networks = networks
        if "kind" not in own:
            publication.kind = kind
        if not own & {"networks", "kind"}:
            source["seen_labels"] = seen["labels"]
        publication.title = issue.name[:255]
    source["item"] = seen
    publication.source = source
    if _live(publication):
        # it is in Metricool with the files that were reviewed, whatever became of them in the item
        return
    if "files" in own:
        by_key = {file["key"]: file for file in files}
        publication.files = [
            by_key.get(file["key"]) or media.look_again(issue, file, fresh=fresh) for file in publication.files
        ]
    image = publication.cover.get("file")
    if image:
        publication.cover = {**publication.cover, "file": media.look_again(issue, image, fresh=fresh)}


def item_changes(publication):
    """What changed in the item since the ficha took it, when the ficha no longer follows it."""
    source = publication.source
    item = source.get("item") or {}
    out = []
    if "seen_text" in source and item.get("text") != source["seen_text"] and item.get("text") != publication.text:
        out.append("text")
    if (
        "seen_files" in source
        and item.get("files") != source["seen_files"]
        and item.get("files") != _file_ids(publication.files)
    ):
        out.append("files")
    if "seen_labels" in source and item.get("labels") != source["seen_labels"]:
        out.append("labels")
    return out


def item_warnings(publication):
    return [_problem(f"item_{field}", WARN, ITEM_FIELDS[field]) for field in item_changes(publication)]


def mapping_of(project_id):
    return (
        ZilBrandProject.objects.filter(project_id=project_id, kind=ZilBrandProject.BRAND_KIND)
        .select_related("project", "workspace")
        .first()
    )


FOLLOWED = [
    "title",
    "text",
    "files",
    "networks",
    "kind",
    "cover",
    "cover_preview",
    "source",
]


def sheet_of(issue, mapping=None, fresh=False, arriving=()):
    """The item's ficha, made the first time and brought up to date with the item every time. None for
    an item that isn't a brand's."""
    mapping = mapping or mapping_of(issue.project_id)
    if mapping is None:
        return None
    publication = ZilPublication.objects.filter(issue_id=issue.id).first()
    if publication is None:
        publication, _ = ZilPublication.objects.get_or_create(
            issue_id=issue.id, defaults={"project_id": issue.project_id, "zil_brand_id": mapping.zil_brand_id}
        )
    before = {name: getattr(publication, name) for name in FOLLOWED}
    _follow(publication, issue, fresh, arriving)
    if any(getattr(publication, name) != value for name, value in before.items()):
        with transaction.atomic():
            now = ZilPublication.objects.select_for_update().get(pk=publication.pk)
            if now.updated_at == publication.updated_at:
                publication.save(update_fields=[*FOLLOWED, "updated_at"])
                return publication
        # someone saved the ficha while the item was being read: theirs stays
        return sheet_of(issue, mapping, fresh, arriving)
    return publication


def sheets_of(issues, mapping):
    """{issue id: ficha} of several items, their files looked up side by side."""

    def one(issue):
        try:
            return issue.id, sheet_of(issue, mapping)
        finally:
            connection.close()

    if len(issues) < 4 or connection.in_atomic_block:
        return {issue.id: sheet_of(issue, mapping) for issue in issues}
    with ThreadPoolExecutor(6) as pool:
        return dict(pool.map(one, issues))


def sync_labels(issue, networks, kind, user=None):
    """The item's network and format labels say what the ficha says; its other labels are kept."""
    wanted = {NETWORK_LABEL_NAMES[network].lower() for network in networks if network in NETWORK_LABEL_NAMES}
    if kind in KIND_NAMES:
        wanted.add(KIND_NAMES[kind].lower())
    managed = {name.lower() for name in NETWORK_LABEL_NAMES.values()} | set(KIND_LABELS)
    labels = {
        label.name.strip().lower(): label
        for label in Label.objects.filter(project_id=issue.project_id)
        if label.name.strip().lower() in managed
    }
    rows = IssueLabel.objects.filter(issue_id=issue.id, label__in=labels.values()).select_related("label")
    have = {row.label.name.strip().lower(): row for row in rows}
    for name, row in have.items():
        if name not in wanted:
            row.delete(soft=False)
    for name in wanted - set(have):
        if name in labels:
            IssueLabel.objects.create(
                issue_id=issue.id,
                label=labels[name],
                project_id=issue.project_id,
                workspace_id=issue.workspace_id,
                created_by=user,
            )
    publication = ZilPublication.objects.filter(issue_id=issue.id).first()
    if publication is not None:
        # from here on, labels that say something else were changed by someone in the item
        networks, kind = _item_labels(issue)
        source = {**publication.source, "seen_labels": [*networks, kind]}
        source["item"] = {**(source.get("item") or {}), "labels": source["seen_labels"]}
        ZilPublication.objects.filter(pk=publication.pk).update(source=source)


# ---------------------------------------------------------------------------
# What it is, as values
# ---------------------------------------------------------------------------


def as_sheet(publication, issue):
    """The ficha with the item's date and hour, as the checks read it."""
    return {
        "date": issue.target_date,
        "time": issue.target_time,
        **{
            name: getattr(publication, name)
            for name in (
                "kind",
                "networks",
                "text",
                "texts",
                "files",
                "cover",
                "first_comment",
                "collaborators",
                "video_title",
                "by_hand",
            )
        },
    }


def publish_at(sheet):
    if sheet["date"] is None or sheet["time"] is None:
        return None
    return datetime.combine(sheet["date"], sheet["time"].replace(tzinfo=None), tzinfo=TZ)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def client_view(sheet):
    """What the client approves: the texts, the files, the day and hour, and the networks."""
    return {
        "texts": {network: text_for(sheet, network).strip() for network in sorted(sheet["networks"])},
        "files": [file.get("hash") or file["key"] for file in sheet["files"]],
        "names": [file.get("name") or "" for file in sheet["files"]],
        "date": sheet["date"].isoformat() if sheet["date"] else None,
        "time": sheet["time"].strftime("%H:%M") if sheet["time"] else None,
        "networks": sorted(sheet["networks"]),
    }


def client_print(sheet):
    view = client_view(sheet)
    view.pop("names")
    return _hash(view)


def full_print(sheet):
    """Everything the team looks at before saying "Está bien"."""
    cover = sheet["cover"]
    image = cover.get("file") or {}
    return _hash(
        {
            **client_view(sheet),
            "kind": sheet["kind"],
            "cover": [cover.get("ms"), image.get("hash") or image.get("key")],
            "comment": sheet["first_comment"].strip(),
            "collaborators": sheet["collaborators"],
            "title": sheet["video_title"].strip(),
            "by_hand": sheet["by_hand"],
        }
    )


# ---------------------------------------------------------------------------
# The client's approval
# ---------------------------------------------------------------------------


def record_approval(issue):
    """The client just approved the post in the portal: keep what they approved."""
    publication = sheet_of(issue)
    if publication is None:
        return
    sheet = as_sheet(publication, issue)
    if client_copy(issue) is None:
        # they read the description: when the ficha says something else (the copy of a script they haven't
        # approved), that is still to be approved
        sheet = {**sheet, "text": copy_from(issue.description_html)[1]}
    publication.approved_print, publication.approved = client_print(sheet), client_view(sheet)
    # whatever they had asked for before is answered by this yes
    publication.outside, publication.flags = {}, {}
    publication.save(update_fields=["approved_print", "approved", "outside", "flags", "updated_at"])


def client_copy(issue):
    """The texts the client reads in the portal: [{"networks", "text"}], one per different text. While nobody
    of the team looked at the ficha, the copy of the script they approved; None: the description."""
    publication = ZilPublication.objects.filter(issue_id=issue.id).first()
    prepared = publication is not None and (
        publication.reviewed_at is not None or "text" in (publication.source.get("own") or [])
    )
    if not prepared:
        copy = approved_copies([issue.id]).get(issue.id)
        return [{"networks": [], "text": copy}] if copy else None
    out = {}
    for network in publication.networks or [""]:
        text = text_for({"text": publication.text, "texts": publication.texts}, network)
        out.setdefault(text, []).append(network)
    return [{"networks": [name for name in names if name], "text": text} for text, names in out.items()]


def client_files(issue_ids):
    """{issue id: files} of the posts that go out with the ficha's files and not with whatever the item has:
    those are the ones the client sees and approves."""
    out = {}
    for publication in ZilPublication.objects.filter(issue_id__in=issue_ids):
        if "files" in (publication.source.get("own") or []) or _live(publication):
            out[publication.issue_id] = publication.files
    return out


# someone deleted it in Metricool: Ops still has it as scheduled, and it isn't going out
GONE = Exists(
    ZilMetricoolPost.objects.filter(
        account=OuterRef("account"), post_uuid=OuterRef("post_uuid"), removed_at__isnull=False
    )
)


def removed(target):
    return target.gone and target.state in (Target.SCHEDULED, Target.PAUSED)


def dropped(issue_ids):
    """{issue id} of the posts nothing of which is going out any more: every network of them was deleted
    in Metricool. The item stays in "Programado" until someone of the team decides."""
    left = defaultdict(list)
    targets = Target.objects.filter(
        publication__issue_id__in=issue_ids, state__in=(*Target.LIVE, Target.PUBLISHED)
    ).select_related("publication")
    for target in targets.annotate(gone=GONE):
        left[target.publication.issue_id].append(removed(target))
    return {issue_id for issue_id, gone in left.items() if all(gone)}


def drop_approval(issue_id):
    """The post is back with the client: their yes, and what they had asked for, are of the one before."""
    ZilPublication.objects.filter(issue_id=issue_id).update(approved_print="", approved={}, flags={})


def _changed_since(approved, now):
    """What is different from what the client approved: [{field, network, before, after}]."""
    out = []
    for network in sorted({*approved["texts"], *now["texts"]} & {*now["networks"]}):
        before, after = approved["texts"].get(network), now["texts"].get(network)
        if before is not None and before != after:
            out.append({"field": "text", "network": network, "before": before, "after": after})
    if approved["files"] != now["files"]:
        out.append({"field": "files", "network": "", "before": approved["names"], "after": now["names"]})
    for field in ("date", "time", "networks"):
        if approved[field] != now[field]:
            out.append({"field": field, "network": "", "before": approved[field], "after": now[field]})
    return out


def approval_of(publication, sheet, portal, review):
    """{"status", "by", "at", "changes"}: "team" when the brand doesn't use the portal, "waiting",
    "approved", "changed" since it was approved, "outside" (someone of the team vouches for it) or
    "unknown" (approved before Ops kept what was approved)."""
    current = client_print(sheet)
    outside = publication.outside or {}
    out = {"status": "team", "by": None, "at": None, "changes": [], "outside": None}
    if outside.get("print") == current:
        return {**out, "status": "outside", "outside": {key: outside.get(key) for key in ("who", "when", "reason")}}
    if portal is None or not portal.enabled:
        return out
    if review is None or review.approved_at is None:
        return {**out, "status": "waiting"}
    person = review.approved_by
    out.update(
        by=(person.display_name or person.email) if person else None,
        at=review.approved_at.astimezone(TZ).isoformat(),
    )
    if not publication.approved_print:
        return {**out, "status": "unknown"}
    if publication.approved_print == current:
        return {**out, "status": "approved"}
    return {**out, "status": "changed", "changes": _changed_since(publication.approved, client_view(sheet))}


# ---------------------------------------------------------------------------
# What is wrong
# ---------------------------------------------------------------------------


def current_handles(blog_id, fresh=False):
    """{network: user} connected right now in Metricool."""
    key = f"zil-metricool-handles:{blog_id}"
    handles = None if fresh else cache.get(key)
    if handles is None:
        profile = zil_metricool.list_accounts().get(str(blog_id))
        handles = profile["handles"] if profile else {}
        cache.set(key, handles, 120)
    return handles


def _tiktok_open(blog_id):
    key = f"zil-metricool-tiktok:{blog_id}"
    allowed = cache.get(key)
    if allowed is None:
        allowed = "PUBLIC_TO_EVERYONE" in zil_metricool.tiktok_privacy(blog_id)
        cache.set(key, allowed, 600)
    return allowed


def _problem(code, level, field, network="", **data):
    return {"code": code, "level": level, "field": field, "network": network, "data": data}


def account_problems(account, networks, by_hand=False, handles=None):
    if account is None:
        return [_problem("no_account", BLOCK, "account")]
    out = []
    if not account.from_ops:
        out.append(_problem("elsewhere", BLOCK, "account"))
    if account.paused_at is not None:
        out.append(_problem("brand_paused", BLOCK, "account"))
    if by_hand or not networks:
        return out
    try:
        handles = current_handles(account.blog_id) if handles is None else handles
        for network in networks:
            was, now = account.handles.get(network), handles.get(network)
            if not now:
                out.append(_problem("not_connected", BLOCK, "networks", network))
            elif was and was != now:
                out.append(_problem("other_account", BLOCK, "networks", network, was=was, now=now))
        if "tiktok" in networks and handles.get("tiktok") and not _tiktok_open(account.blog_id):
            out.append(_problem("tiktok_private", BLOCK, "networks", "tiktok"))
    except MetricoolError:
        # the send checks the account again before it writes anything
        out.append(_problem("metricool_down", WARN, "account"))
    return out


def _same_text(a, b):
    a, b = (re.sub(r"\s+", " ", text or "").strip().lower() for text in (a, b))
    return len(a) >= SHORT_TEXT and a == b


def _neighbours(publication, account, network, moment):
    """What else that network's user has: from Ops in any brand (branches share an account), and what
    was loaded straight in Metricool."""
    handle = account.handles.get(network) or ""
    accounts = [
        row for row in ZilMetricoolAccount.objects.all() if handle and (row.handles or {}).get(network) == handle
    ] or [account]
    since = moment - REPEAT
    ours = [
        target
        for target in Target.objects.filter(account__in=accounts, network=network, publish_at__gte=since)
        .exclude(state__in=(Target.CANCELLED, Target.FAILED))
        .exclude(publication_id=publication.pk)
        .select_related("publication")
    ]
    mine = set(Target.objects.exclude(post_uuid="").values_list("post_uuid", flat=True))
    theirs = [
        post
        for post in ZilMetricoolPost.objects.filter(
            account__in=accounts, publish_at__gte=since, removed_at__isnull=True, draft=False
        )
        if post.post_uuid not in mine and any(row["network"] == network for row in post.networks)
    ]
    return ours, theirs


def _around(publication, sheet, account, moment, prints):
    """Repetitions and posts too close to this one."""
    out, story = [], sheet["kind"] == "STORY"
    hashes = {file.get("hash") or file["key"] for file in sheet["files"] if not file.get("broken")}
    for network in sheet["networks"]:
        ours, theirs = _neighbours(publication, account, network, moment)
        text = text_for(sheet, network)
        twin = None
        for target in ours:
            other = target.publication
            files = {file.get("hash") or file["key"] for file in other.files}
            same_file = bool(hashes & files)
            if same_file or (not story and _same_text(text, (other.texts or {}).get(network, other.text))):
                twin = {"title": other.title, "at": target.publish_at.astimezone(TZ).isoformat(), "file": same_file}
                break
        if twin is None and not story:
            post = next((row for row in theirs if _same_text(text, row.text)), None)
            if post:
                twin = {"title": "", "at": post.publish_at.astimezone(TZ).isoformat(), "file": False}
        if twin:
            accepted = story or publication.repeat_print == prints
            out.append(_problem("repeated", WARN if accepted else BLOCK, "files", network, **twin))
        if story:
            continue
        close = [t.publish_at for t in ours if t.publication.kind != "STORY"]
        close += [p.publish_at for p in theirs if p.kind != "STORY"]
        near = min((at for at in close if abs(at - moment) < NEAR), key=lambda at: abs(at - moment), default=None)
        if near:
            out.append(_problem("near", WARN, "time", network, at=near.astimezone(TZ).isoformat()))
    return out


class Context:
    """What the checks need of the brand, read once for many posts."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.account = ZilMetricoolAccount.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
        self.portal = ZilClientPortal.objects.filter(project_id=mapping.project_id).first()
        self._account_problems = {}

    def review(self, issue):
        if simple_status(issue.state) == STATUS_REVIEW:
            # it is with the client again: what they approved before doesn't count
            return None
        return ZilPostReview.objects.filter(issue_id=issue.id).select_related("approved_by").first()

    def of_account(self, network, by_hand):
        """The account's problems, per network, asked to Metricool once."""
        key = (network, by_hand)
        if key not in self._account_problems:
            self._account_problems[key] = account_problems(self.account, [network] if network else [], by_hand)
        return self._account_problems[key]


def problems(publication, sheet, context, issue, now, approval=None):
    """Everything that stops this post or is worth a look, in the order the review shows it."""
    moment = publish_at(sheet)
    found = [row for network in ["", *sheet["networks"]] for row in context.of_account(network, sheet["by_hand"])]
    unique = {json.dumps(row, sort_keys=True): row for row in found}
    out = [*unique.values(), *check(sheet, moment, now.astimezone(TZ))]
    approval = approval or approval_of(publication, sheet, context.portal, context.review(issue))
    if approval["status"] == "waiting":
        out.append(_problem("not_approved", BLOCK, "approval"))
    elif approval["status"] == "changed":
        out.append(_problem("changed_since", BLOCK, "approval"))
    elif approval["status"] == "unknown":
        out.append(_problem("approval_unknown", WARN, "approval"))
    # what the client said after their yes, until someone deals with it
    out += [_problem(name, BLOCK, "approval") for name in CLIENT_FLAGS if name in publication.flags]
    if publication.source.get("sure") is False and "text" not in (publication.source.get("own") or []):
        out.append(_problem("text_unsure", BLOCK, "text"))
    out += item_warnings(publication)
    if moment is not None and context.account is not None and not sheet["by_hand"]:
        out += _around(publication, sheet, context.account, moment, full_print(sheet))
    order = {BLOCK: 0, WARN: 1, NOTE: 2}
    return sorted(out, key=lambda row: order[row["level"]])


def blocked(found):
    return [row for row in found if row["level"] == BLOCK]


def month_items(project, first, last):
    """The items of the month a post can be made from: dated, not discarded, and not a day of shooting."""
    return list(
        Issue.issue_objects.filter(
            project=project, target_date__gte=first, target_date__lt=last, zil_shoot__isnull=True
        )
        .exclude(Q(state__group="cancelled"))
        .select_related("state", "created_by", "updated_by")
        .order_by("target_date", "target_time", "sequence_id")
    )
