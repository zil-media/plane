# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Client for Metricool, where the brands' posts are scheduled: the only door to it.

One key opens every client's account: it stays on the server (METRICOOL_KEY + METRICOOL_USER_ID)
and never goes to a log or the browser. Without METRICOOL_SEND=1 Ops creates nothing there; what is
already scheduled can still be read, corrected, stopped and cancelled.
"""

# Python imports
import base64
import hashlib
import os
from datetime import datetime
from zoneinfo import ZoneInfo

# Third party imports
import requests

BASE_URL = "https://app.metricool.com/api"
TIMEOUT_SECONDS = 30
TIMEZONE = "America/Argentina/Buenos_Aires"

# the field of a Metricool brand that says which user is connected on each network
NETWORK_FIELDS = {
    "instagram": "instagram",
    "facebook": "facebook",
    "tiktok": "tiktok",
    "youtube": "youtube",
    "linkedin": "linkedinCompany",
}


class MetricoolError(Exception):
    """`code`: "auth" (the key or the plan stopped working), "not_found", "busy" (too many calls),
    "rejected" (it said no, with its words in `detail`), "down" (nothing was written) or "unknown" (a
    write without an answer: it may have been done)."""

    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def metricool_enabled():
    return bool(os.environ.get("METRICOOL_KEY") and os.environ.get("METRICOOL_USER_ID"))


def sending_enabled():
    """The general switch: off, no post is created from Ops."""
    return metricool_enabled() and os.environ.get("METRICOOL_SEND") == "1"


def _words(response):
    """Why it said no, for a person: its message when it gives one, or all it answered."""
    try:
        body = response.json()
    except ValueError:
        body = None
    said = [body.get(name) for name in ("detail", "message", "title")] if isinstance(body, dict) else []
    return next((text for text in said if isinstance(text, str) and text), response.text)[:500]


def _call(method, path, body=None, **params):
    writes = method != "GET"
    try:
        response = requests.request(
            method,
            f"{BASE_URL}{path}",
            params={**params, "userId": os.environ.get("METRICOOL_USER_ID", "")},
            json=body,
            headers={"X-Mc-Auth": os.environ.get("METRICOOL_KEY", ""), "Accept": "application/json"},
            timeout=TIMEOUT_SECONDS,
        )
    except requests.ConnectTimeout:
        raise MetricoolError("down") from None
    except requests.RequestException:
        # the original carries the request with the key's header: it must not reach a log
        raise MetricoolError("unknown" if writes else "down") from None
    if response.status_code in (401, 403):
        raise MetricoolError("auth")
    if response.status_code == 404:
        raise MetricoolError("not_found")
    if response.status_code == 429:
        raise MetricoolError("busy")
    if writes and 400 <= response.status_code < 500:
        raise MetricoolError("rejected", _words(response))
    if not 200 <= response.status_code < 300:
        raise MetricoolError("unknown" if writes else "down")
    if response.status_code == 204 or (writes and not response.content):
        return {"data": None}
    try:
        return response.json()
    except ValueError:
        raise MetricoolError("unknown" if writes else "down") from None


def _get(path, **params):
    return _call("GET", path, **params)


def _list(value):
    """An answer that isn't the list it should be is a failure, never "there is nothing"."""
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise MetricoolError("down")
    return value


def _data(body):
    if not isinstance(body, dict) or "data" not in body:
        raise MetricoolError("down")
    return body["data"]


def list_accounts():
    """{blog id: {"name", "picture", "handles"}} of every account the key opens."""
    body = _get("/admin/simpleProfiles")
    rows = _list(_data(body) if isinstance(body, dict) else body)
    return {
        str(row["id"]): {
            "name": str(row.get("label") or ""),
            "picture": str(row.get("picture") or ""),
            "handles": {network: str(row[field]) for network, field in NETWORK_FIELDS.items() if row.get(field)},
        }
        for row in rows
        if row.get("id") and not row.get("deleted")
    }


def list_posts(blog_id, start, end):
    """The posts scheduled between two moments of Argentina (naive datetimes)."""
    return _list(
        _data(
            _get(
                "/v2/scheduler/posts",
                blogId=blog_id,
                start=start.strftime("%Y-%m-%dT%H:%M:%S"),
                end=end.strftime("%Y-%m-%dT%H:%M:%S"),
                timezone=TIMEZONE,
            )
        )
    )


def get_post(blog_id, post_id):
    """A post by its current id, or None when no post has it (it may live on under a new one)."""
    try:
        post = _data(_get(f"/v2/scheduler/posts/{post_id}", blogId=blog_id))
    except MetricoolError as exc:
        if exc.code == "not_found":
            return None
        raise
    return post if isinstance(post, dict) else None


def deleted_uuids(blog_id):
    """The uuids of the posts last deleted in the account."""
    data = _data(
        _get(
            "/v2/scheduler/posts/deleted",
            blogId=blog_id,
            orderBy="deletionDate",
            orderDirection="desc",
            timezone=TIMEZONE,
            pageSize=100,
        )
    )
    return {str(row.get("postUuid")) for row in _list(data.get("elements") if isinstance(data, dict) else data)}


def tiktok_privacy(blog_id):
    """Who may see what the account's TikTok publishes: the options it allows."""
    data = _data(_get("/v2/scheduler/catalogs/tiktok/creator-info", blogId=blog_id))
    return list((data or {}).get("privacyLevelOptions") or [])


# ---------------------------------------------------------------------------
# What Ops compares
# ---------------------------------------------------------------------------


def shape(raw):
    """What a person would notice of a post, the same way whether Ops wrote it or Metricool answered it.
    Two posts with the same shape go out the same."""
    networks = sorted(str(row["network"]) for row in raw["providers"])
    instagram, facebook, tiktok, youtube, linkedin = (
        raw.get(f"{name}Data") or {} for name in ("instagram", "facebook", "tiktok", "youtube", "linkedin")
    )
    date = raw["publicationDate"]
    moment = datetime.fromisoformat(date["dateTime"]).replace(tzinfo=ZoneInfo(date.get("timezone") or TIMEZONE))
    out = {
        "networks": networks,
        "date": moment.astimezone(ZoneInfo(TIMEZONE)).strftime("%Y-%m-%dT%H:%M"),
        "text": (raw.get("text") or "").replace("\r\n", "\n").strip(),
        "media": [url for url in raw.get("media") or [] if isinstance(url, str)],
        "draft": bool(raw.get("draft")),
        "auto": raw.get("autoPublish") is not False
        and ("instagram" not in networks or instagram.get("autoPublish") is not False),
        "approval": bool((raw.get("postApprovalData") or {}).get("approvalCriteria")),
        "cover_ms": raw.get("videoCoverMilliseconds"),
        "cover_url": raw.get("videoThumbnailUrl") or "",
        "first_comment": (raw.get("firstCommentText") or "").strip(),
    }
    if "instagram" in networks:
        out["kind"] = instagram.get("type") or ""
        out["collaborators"] = sorted(
            str(row.get("username") or "").lstrip("@").lower()
            for row in instagram.get("collaborators") or []
            if not row.get("deleted")
        )
    if "facebook" in networks:
        out["facebook_kind"] = facebook.get("type") or ""
    if "linkedin" in networks:
        out["linkedin_kind"] = linkedin.get("type") or ""
    if "tiktok" in networks:
        out["privacy"] = tiktok.get("privacyOption") or ""
    if "youtube" in networks:
        out["title"] = youtube.get("title") or ""
        # sent in capitals, answered in small letters
        out["youtube_kind"] = str(youtube.get("type") or "").upper()
        out["privacy_youtube"] = str(youtube.get("privacy") or "").upper()
    return out


def differences(expected, found):
    """The names of what isn't the same in two shapes."""
    return sorted(key for key in {*expected, *found} if expected.get(key) != found.get(key))


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _written(body):
    """The post a write answered with."""
    try:
        post = _data(body)
    except MetricoolError:
        post = None
    if not isinstance(post, dict) or not post.get("id") or not post.get("uuid"):
        raise MetricoolError("unknown")
    return post


def create_post(blog_id, body):
    """Metricool has no key against duplicates: call it once, and on "unknown" look for the post."""
    if not sending_enabled():
        raise MetricoolError("off")
    return _written(_call("POST", "/v2/scheduler/posts", body=body, blogId=blog_id))


def replace_post(blog_id, post_id, body):
    """Send the whole post again: whatever is left out is erased. It comes back with another id."""
    return _written(_call("PUT", f"/v2/scheduler/posts/{post_id}", body=body, blogId=blog_id))


def move_post(blog_id, post_id, moment):
    """Change only when it goes out; it keeps its id."""
    date = {"dateTime": moment.astimezone(ZoneInfo(TIMEZONE)).strftime("%Y-%m-%dT%H:%M:%S"), "timezone": TIMEZONE}
    _call(
        "PATCH",
        f"/v2/scheduler/posts/{post_id}",
        body={"publicationDate": date},
        blogId=blog_id,
        fields="publicationDate",
    )


def delete_post(blog_id, post_id):
    _call("DELETE", f"/v2/scheduler/posts/{post_id}", blogId=blog_id)


# Metricool signs one address for a file under 5 MB and one per piece above that
SIMPLE_BYTES = 5 * 1024 * 1024
PIECE_BYTES = 16 * 1024 * 1024


def _put_piece(url, data, digest, content_type):
    try:
        response = requests.put(
            url,
            data=data,
            headers={"Content-Type": content_type, "x-amz-checksum-sha256": digest},
            timeout=(10, 180),
        )
    except requests.RequestException:
        raise MetricoolError("down") from None
    if response.status_code != 200:
        raise MetricoolError("down", f"upload {response.status_code}")
    return response.headers.get("ETag") or ""


def upload_file(blog_id, path, content_type, extension, alive=lambda: None):
    """Leave a file in Metricool and return its final address, the one a post keeps when it is read.
    `alive` is called after every piece, so a long upload shows it is still going."""
    try:
        return _upload_file(blog_id, path, content_type, extension, alive)
    except MetricoolError as exc:
        # a file left halfway publishes nothing: there is no post to look for
        raise MetricoolError("down" if exc.code == "unknown" else exc.code, exc.detail) from None


def _upload_file(blog_id, path, content_type, extension, alive):
    size = os.path.getsize(path)
    piece = SIMPLE_BYTES if size < SIMPLE_BYTES else PIECE_BYTES
    parts = []
    with open(path, "rb") as file:
        for start in range(0, size, piece):
            data = file.read(piece)
            digest = base64.b64encode(hashlib.sha256(data).digest()).decode()
            parts.append({"size": len(data), "startByte": start, "endByte": start + len(data), "hash": digest})
    request = {"resourceType": "planner", "contentType": content_type, "fileExtension": extension, "parts": parts}
    signed = _data(_call("PUT", "/v2/media/s3/upload-transactions", body=request, blogId=blog_id))
    alive()
    with open(path, "rb") as file:
        if signed.get("presignedUrl"):
            _put_piece(signed["presignedUrl"], file.read(), parts[0]["hash"], content_type)
            done = {"simple": {"fileUrl": signed["fileUrl"]}}
        else:
            etags = []
            for row in sorted(signed["parts"], key=lambda row: row["partNumber"]):
                file.seek(row["startByte"])
                data = file.read(row["endByte"] - row["startByte"])
                digest = base64.b64encode(hashlib.sha256(data).digest()).decode()
                etag = _put_piece(row["presignedUrl"], data, digest, content_type)
                etags.append({"partNumber": row["partNumber"], "etag": etag})
                alive()
            done = {"multipart": {"uploadId": signed["uploadId"], "key": signed["key"], "parts": etags}}
    finished = _data(_call("PATCH", "/v2/media/s3/upload-transactions", body=done, blogId=blog_id))
    address = finished.get("convertedFileUrl") or finished.get("fileUrl")
    if not address:
        raise MetricoolError("down", "upload without an address")
    return address
