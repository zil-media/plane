# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Read-only client for Metricool, where the brands' posts are scheduled.

One key opens every client's account: it stays on the server (METRICOOL_KEY + METRICOOL_USER_ID)
and never goes to a log or the browser. Only GETs, on purpose.
"""

# Python imports
import os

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
}


class MetricoolError(Exception):
    """`code`: "auth" (the key or the plan stopped working), "not_found" or "down"."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def metricool_enabled():
    return bool(os.environ.get("METRICOOL_KEY") and os.environ.get("METRICOOL_USER_ID"))


def _get(path, **params):
    try:
        response = requests.get(
            f"{BASE_URL}{path}",
            params={**params, "userId": os.environ.get("METRICOOL_USER_ID", "")},
            headers={"X-Mc-Auth": os.environ.get("METRICOOL_KEY", ""), "Accept": "application/json"},
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        # the original carries the request with the key's header: it must not reach a log
        raise MetricoolError("down") from None
    if response.status_code in (401, 403):
        raise MetricoolError("auth")
    if response.status_code == 404:
        raise MetricoolError("not_found")
    if response.status_code != 200:
        raise MetricoolError("down")
    try:
        return response.json()
    except ValueError:
        raise MetricoolError("down") from None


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
