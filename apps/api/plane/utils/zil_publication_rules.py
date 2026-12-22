# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What each network accepts, in one place, and the checks a post passes before it is scheduled.

Metricool warns of nothing: it takes a text that is too long, an empty one or a broken file as if they
were going out. So all of it is checked here. Limits read on 2026-12-22 from:
- Instagram: developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media
- Facebook reels: developers.facebook.com/docs/video-api/guides/reels-publishing
- TikTok: developers.tiktok.com/doc/content-posting-api-reference-direct-post
- the rest, and what Metricool itself accepts of each network:
  help.metricool.com/en/publishing-requirements-for-images-and-videos-from-metricool-vfc8n and
  help.metricool.com/en/character-limit-for-each-social-network-6e93w
Where Metricool and the network differ, the lower one.
"""

# Python imports
import re
from datetime import date, timedelta

MB = 1024 * 1024

NETWORKS = ("instagram", "tiktok", "facebook", "linkedin", "youtube")
KINDS = ("REEL", "POST", "CAROUSEL", "STORY")
# what each network can publish from here
NETWORK_KINDS = {
    "instagram": {"REEL", "POST", "CAROUSEL", "STORY"},
    "facebook": {"REEL", "POST", "CAROUSEL", "STORY"},
    "tiktok": {"REEL", "POST", "CAROUSEL"},
    "linkedin": {"REEL", "POST", "CAROUSEL"},
    "youtube": {"REEL"},
}
TEXT_LIMIT = {"instagram": 2200, "tiktok": 2000, "facebook": 16192, "linkedin": 3000, "youtube": 5000}
COMMENT_LIMIT = {"instagram": 2200, "tiktok": 150, "facebook": 8000, "linkedin": 1250, "youtube": 10000}
TITLE_LIMIT = 100
INSTAGRAM_HASHTAGS = 30
INSTAGRAM_MENTIONS = 20
INSTAGRAM_COLLABORATORS = 3
# above it Instagram may show the post to fewer people; the sources don't agree, so it only warns
MANY_HASHTAGS = 5
# the API takes 20 on Instagram, but Metricool was only seen with 10
CAROUSEL = (2, 10)
STORY_SERIES = 10

# (shortest, longest) in seconds, and the heaviest, of a video
VIDEO = {
    ("instagram", "STORY"): (3, 60, 100 * MB),
    ("instagram", ""): (3, 15 * 60, 300 * MB),
    ("facebook", "STORY"): (3, 60, 500 * MB),
    ("facebook", "REEL"): (3, 90, 500 * MB),
    ("facebook", ""): (1, 240 * 60, 500 * MB),
    ("tiktok", ""): (3, 10 * 60, 500 * MB),
    ("linkedin", ""): (3, 15 * 60, 512 * MB),
    # up to three minutes it is a Short, the only thing Ops publishes there
    ("youtube", ""): (1, 3 * 60, 500 * MB),
}
IMAGE_BYTES = {
    "instagram": 8 * MB,
    "facebook": 30 * MB,
    "tiktok": 20 * MB,
    "linkedin": 5 * MB,
}
FACEBOOK_STORY_IMAGE = 4 * MB
# width / height of a picture in the feed
IMAGE_RATIO = {"instagram": (3 / 4, 1.91), "linkedin": (2 / 3, 3)}
VIDEO_TYPES = ("video/mp4", "video/quicktime")
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
COVER_BYTES = 8 * MB

# two posts of the same account closer than this compete with each other
NEAR = timedelta(hours=1)

BLOCK, WARN, NOTE = "block", "warn", "note"

# what a person takes out while pasting: labels, links to the material and gaps nobody filled
LEFTOVERS = (
    re.compile(
        r"^\s*(?:copy|copie|caption|texto|link|links|video|drive|hashtags?|guion|gui[oó]n|portada)\s*:", re.I | re.M
    ),
    re.compile(r"^\s*(?:copy|copie|caption|portada)\s+[-–—]\s", re.I | re.M),
    # one text per network, written one after the other: each goes in its own
    re.compile(
        r"^\s*(?:copy|copie|caption|texto)\s+(?:para\s+|de\s+)?"
        r"(?:instagram|ig|facebook|fb|tik\s?tok|tt|linkedin|youtube|yt|historias?|stories)\b\s*(?::|[-–—]\s|$)",
        re.I | re.M,
    ),
    re.compile(r"https?://(?:drive|docs)\.google\.com/\S*", re.I),
    re.compile(r"@?\[[^\]\n]{1,80}\]"),
    re.compile(r"^\s*(?:hook|gancho|desarrollo|cuerpo|cierre|cta|escena\s*\d*|voz en off|v\.?o\.?)\s*:", re.I | re.M),
    re.compile(r"\b(?:XXX+|lorem ipsum)\b", re.I),
)
# one, or several without a space between them
HASHTAG = re.compile(r"(?<![\w&])(?:#\w+)+")
INVISIBLE = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
MENTION = re.compile(r"(?<![\w.])@[\w.]+")
# words a sentence doesn't end in
LOOSE_ENDS = {
    *("a al con de del e el en la las los lo o para pero por que se si sin su sus tu tus un una unos unas y".split()),
}


def leftovers(text):
    """The pieces of a text that were never meant to go out, in order."""
    found = []
    for pattern in LEFTOVERS:
        found += [(match.start(), match.group(0).strip()) for match in pattern.finditer(text or "")]
    return [piece for _, piece in sorted(found)]


def _unfinished(text):
    """Whether the text (its hashtags aside) stops in the middle of something."""
    body = HASHTAG.sub("", text).strip()
    if not body:
        return None
    if any(body.count(a) > body.count(b) for a, b in (("(", ")"), ("¿", "?"), ("¡", "!"), ("«", "»"))):
        return "open"
    last = re.search(r"([\w']+)\W*$", body)
    ends = body[-1]
    if last and last.group(1).lower() in LOOSE_ENDS and ends not in ".!?…":
        return "cut"
    if ends in ",;(":
        return "cut"
    return None


def _easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def holiday(day):
    """The name of the national holiday of Argentina that day falls on, or None."""
    fixed = {
        (1, 1): "Año Nuevo",
        (3, 24): "Día de la Memoria",
        (4, 2): "Malvinas",
        (5, 1): "Día del Trabajador",
        (5, 25): "25 de Mayo",
        (6, 20): "Día de la Bandera",
        (7, 9): "Día de la Independencia",
        (12, 8): "Inmaculada Concepción",
        (12, 25): "Navidad",
    }
    if (day.month, day.day) in fixed:
        return fixed[(day.month, day.day)]
    easter = _easter(day.year)
    moving = {easter - timedelta(days=48): "Carnaval", easter - timedelta(days=47): "Carnaval"}
    moving[easter - timedelta(days=2)] = "Viernes Santo"
    for month, number, name in (
        (6, 17, "Güemes"),
        (8, 17, "San Martín"),
        (10, 12, "Diversidad Cultural"),
        (11, 20, "Soberanía Nacional"),
    ):
        # law 27.399: Tuesday and Wednesday go to the Monday before, Thursday and Friday to the next one
        real = date(day.year, month, number)
        shift = {1: -1, 2: -2, 3: 4, 4: 3}.get(real.weekday(), 0)
        moving[real + timedelta(days=shift)] = name
    return moving.get(day)


def is_video(file):
    return str(file.get("type") or "").startswith("video/")


def needs_cover(kind, files):
    """A video that stays on the profile needs a cover someone chose; a story has none, and pictures
    are their own."""
    return kind != "STORY" and len(files) == 1 and is_video(files[0])


def _problem(code, level, field, network="", **data):
    return {"code": code, "level": level, "field": field, "network": network, "data": data}


def _check_text(network, kind, text, comment):
    out = []
    if len(text) > TEXT_LIMIT[network]:
        out.append(_problem("text_long", BLOCK, "text", network, count=len(text), max=TEXT_LIMIT[network]))
    if network == "instagram" and kind != "STORY":
        tags, mentions = _hashtags(text), len(MENTION.findall(text))
        # Instagram counts the first comment's with the text's
        if tags + _hashtags(comment) > INSTAGRAM_HASHTAGS:
            out.append(
                _problem(
                    "hashtags_max", BLOCK, "text", network, count=tags + _hashtags(comment), max=INSTAGRAM_HASHTAGS
                )
            )
        elif tags > MANY_HASHTAGS:
            out.append(_problem("hashtags_many", WARN, "text", network, count=tags, max=MANY_HASHTAGS))
        if mentions > INSTAGRAM_MENTIONS:
            out.append(_problem("mentions_max", BLOCK, "text", network, count=mentions, max=INSTAGRAM_MENTIONS))
    return out


def _hashtags(text):
    return sum(match.count("#") for match in HASHTAG.findall(text or ""))


def check_file(file, kind, network):
    """What is wrong with one file on one network, from what is known of it."""
    out, name = [], file.get("name") or ""
    size, width, height = file.get("size") or 0, file.get("width") or 0, file.get("height") or 0
    if is_video(file):
        if file["type"] not in VIDEO_TYPES:
            return [_problem("file_type", BLOCK, "files", network, name=name)]
        shortest, longest, heaviest = VIDEO.get((network, kind)) or VIDEO[(network, "")]
        seconds = file.get("seconds")
        if seconds is not None and seconds < shortest:
            out.append(_problem("video_short", BLOCK, "files", network, seconds=round(seconds), min=shortest))
        if seconds is not None and seconds > longest + 0.5:
            out.append(_problem("video_long", BLOCK, "files", network, seconds=round(seconds), max=longest))
        if size > heaviest:
            out.append(_problem("file_big", BLOCK, "files", network, name=name, mb=size // MB, max=heaviest // MB))
        return out
    if file.get("type") not in IMAGE_TYPES:
        return [_problem("file_type", BLOCK, "files", network, name=name)]
    heaviest = FACEBOOK_STORY_IMAGE if (network, kind) == ("facebook", "STORY") else IMAGE_BYTES.get(network)
    # a PNG or WebP goes out as a JPG, which weighs less: the converted file is weighed when it is sent
    if heaviest and size > heaviest and file["type"] == "image/jpeg":
        out.append(_problem("file_big", BLOCK, "files", network, name=name, mb=size // MB, max=heaviest // MB))
    ratio = IMAGE_RATIO.get(network)
    if ratio and kind != "STORY" and width and height and not ratio[0] - 0.01 <= width / height <= ratio[1] + 0.01:
        out.append(_problem("image_ratio", BLOCK, "files", network, name=name, width=width, height=height))
    return out


def _check_files(sheet):
    kind, files, networks = sheet["kind"], sheet["files"], sheet["networks"]
    if not files:
        return [_problem("no_file", BLOCK, "files")]
    out = [
        _problem("file_unreadable", BLOCK, "files", name=file.get("name") or "") for file in files if file.get("broken")
    ]
    files = [file for file in files if not file.get("broken")]
    videos = [file for file in files if is_video(file)]
    if kind == "REEL" and files and (len(files) != 1 or not videos):
        out.append(_problem("reel_files", BLOCK, "files", count=len(files)))
    if kind == "POST" and len(files) > 1:
        out.append(_problem("post_files", BLOCK, "files", count=len(files)))
    if kind == "CAROUSEL" and not CAROUSEL[0] <= len(files) <= CAROUSEL[1]:
        out.append(_problem("carousel_files", BLOCK, "files", count=len(files), min=CAROUSEL[0], max=CAROUSEL[1]))
    if kind == "CAROUSEL" and videos and "tiktok" in networks:
        out.append(_problem("carousel_video", BLOCK, "files", "tiktok"))
    if kind == "STORY" and len(files) > STORY_SERIES:
        out.append(_problem("story_files", BLOCK, "files", count=len(files), max=STORY_SERIES))
    keys = [file.get("hash") or file["key"] for file in files]
    if len(set(keys)) < len(keys):
        # Metricool drops the repeated ones without a word
        out.append(_problem("file_twice", BLOCK, "files"))
    for file in files:
        for network in networks:
            if network in NETWORK_KINDS:
                out += check_file(file, kind, network)
        wide = (file.get("width") or 0) > (file.get("height") or 0) > 0
        if kind in ("REEL", "STORY") and wide:
            out.append(_problem("horizontal", WARN, "files", name=file.get("name") or ""))
        if is_video(file) and file.get("hdr"):
            out.append(_problem("file_hdr", BLOCK, "files", name=file.get("name") or ""))
        if is_video(file) and file.get("seconds") is None:
            out.append(_problem("video_unknown", WARN, "files", name=file.get("name") or ""))
    return out


def _check_cover(sheet):
    kind, files, cover = sheet["kind"], sheet["files"], sheet["cover"]
    if not needs_cover(kind, files) or files[0].get("broken"):
        return []
    frame, image = cover.get("ms"), cover.get("file")
    if frame is None and not image:
        return [_problem("no_cover", BLOCK, "cover")]
    out = []
    if frame is None and "tiktok" in sheet["networks"]:
        # it takes an image only on some accounts; a frame always works
        out.append(_problem("cover_frame", BLOCK, "cover", "tiktok"))
    seconds = files[0].get("seconds")
    if frame is not None and seconds is not None and frame > seconds * 1000:
        out.append(_problem("cover_past_end", BLOCK, "cover"))
    if image:
        if image.get("broken") or image.get("type") not in IMAGE_TYPES:
            out.append(_problem("cover_type", BLOCK, "cover"))
        elif (image.get("size") or 0) > COVER_BYTES and image["type"] == "image/jpeg":
            out.append(_problem("cover_big", BLOCK, "cover", mb=image["size"] // MB, max=COVER_BYTES // MB))
        width, height = image.get("width") or 0, image.get("height") or 0
        if kind == "REEL" and width and height and abs(width / height - 9 / 16) > 0.02:
            out.append(_problem("cover_ratio", WARN, "cover", width=width, height=height))
    return out


def text_for(sheet, network):
    own = (sheet.get("texts") or {}).get(network)
    return own if own is not None else sheet["text"]


def check(sheet, publish_at, now):
    """Everything about the post itself (the account, the approval and what is already scheduled are
    looked at by plane.utils.zil_publication_sheet). `publish_at` is None without a date or an hour; `now`
    comes in the brands' time, so its day is theirs."""
    out = []
    kind, networks = sheet["kind"], sheet["networks"]
    if sheet["date"] is None:
        out.append(_problem("no_date", BLOCK, "date"))
    elif sheet["date"] < now.date():
        # whatever hour it had: asking for one would only lead here
        out.append(_problem("past", BLOCK, "date"))
    elif sheet["time"] is None:
        out.append(_problem("no_time", BLOCK, "time"))
    elif publish_at <= now:
        out.append(_problem("past", BLOCK, "date"))
    else:
        name = holiday(sheet["date"])
        if name:
            out.append(_problem("holiday", NOTE, "date", name=name))
        if sheet["time"].hour < 7:
            out.append(_problem("early", NOTE, "time"))
    if not networks:
        out.append(_problem("no_network", BLOCK, "networks"))
    if kind not in KINDS:
        out.append(_problem("no_kind", BLOCK, "kind"))
    else:
        out += [
            _problem("network_kind", BLOCK, "networks", network)
            for network in networks
            if kind not in NETWORK_KINDS.get(network, ())
        ]
    if sheet["by_hand"]:
        return out
    texts = {text_for(sheet, network) for network in networks} or {sheet["text"]}
    if kind != "STORY":
        if any(not INVISIBLE.sub("", text).strip() for text in texts):
            out.append(_problem("no_text", BLOCK, "text"))
        for network in networks:
            if network in TEXT_LIMIT:
                out += _check_text(network, kind, text_for(sheet, network), sheet["first_comment"])
        endings = {_unfinished(text) for text in texts}
        out += [_problem(f"text_{ending}", WARN, "text") for ending in ("open", "cut") if ending in endings]
    pieces = [piece for text in sorted(texts) for piece in leftovers(text)]
    pieces += leftovers(sheet["first_comment"])
    if pieces:
        out.append(_problem("leftovers", BLOCK, "text", pieces=list(dict.fromkeys(pieces))[:6]))
    if sheet["first_comment"]:
        if kind == "STORY":
            out.append(_problem("comment_story", BLOCK, "first_comment"))
        for network in networks:
            if len(sheet["first_comment"]) > COMMENT_LIMIT.get(network, 1000):
                out.append(_problem("comment_long", BLOCK, "first_comment", network, max=COMMENT_LIMIT[network]))
    if sheet["collaborators"]:
        if "instagram" not in networks or kind == "STORY":
            out.append(_problem("collaborators_network", BLOCK, "collaborators"))
        if len(sheet["collaborators"]) > INSTAGRAM_COLLABORATORS:
            out.append(_problem("collaborators_max", BLOCK, "collaborators", max=INSTAGRAM_COLLABORATORS))
    if "youtube" in networks:
        title = sheet["video_title"]
        if not INVISIBLE.sub("", title).strip():
            out.append(_problem("no_title", BLOCK, "video_title", "youtube"))
        if leftovers(title):
            out.append(_problem("leftovers", BLOCK, "video_title", "youtube", pieces=leftovers(title)[:6]))
        # developers.google.com/youtube/v3/docs/videos: neither the title nor the description take them
        for field, text in (("video_title", title), ("text", text_for(sheet, "youtube"))):
            if re.search(r"[<>]", text):
                out.append(_problem("angle_brackets", BLOCK, field, "youtube"))
    if kind in KINDS:
        out += _check_files(sheet) + _check_cover(sheet)
    return out
