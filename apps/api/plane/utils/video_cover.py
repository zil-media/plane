# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The cover of a TikTok reference. TikTok's oEmbed stopped sending `thumbnail_url`, and its page
only shows the cover (og:image) to link-preview crawlers, which a browser can't be: the API asks
for it and keeps it a day."""

import hashlib
import logging
import re

from bs4 import BeautifulSoup

from plane.bgtasks.work_item_link_task import MAX_BODY_READ_SECONDS, MAX_TITLE_HTML_BYTES, extract_og_metadata
from plane.bgtasks.work_item_link_task import safe_get
from plane.settings.redis import redis_instance
from plane.utils.url_security import read_capped_body

logger = logging.getLogger("plane.worker")

# only a TikTok video page: the one thing this fetches, so it can't be pointed anywhere else
TIKTOK_VIDEO = re.compile(r"^https://(?:www\.|m\.)?tiktok\.com/@[\w.\-]+/video/(\d{5,25})(?:[/?#].*)?$")
CRAWLER = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
KEEP = 24 * 3600
MISS_KEEP = 3600


def video_cover(url):
    """The cover image URL of a TikTok video page, or None (not a TikTok video, or none found)."""
    match = TIKTOK_VIDEO.match(str(url or "").strip())
    if not match:
        return None
    video_id = match.group(1)
    key = f"video_cover:tiktok:{hashlib.sha1(video_id.encode()).hexdigest()}"
    redis = redis_instance()
    cached = redis.get(key)
    if cached is not None:
        cached = cached.decode() if isinstance(cached, bytes) else cached
        return cached or None
    cover = None
    try:
        response, _ = safe_get(
            f"https://www.tiktok.com/@_/video/{video_id}", headers={"User-Agent": CRAWLER}, timeout=5
        )
        if response.ok:
            html, _ = read_capped_body(response, MAX_TITLE_HTML_BYTES, MAX_BODY_READ_SECONDS)
            image = extract_og_metadata(BeautifulSoup(html, "html.parser"))["og_image"]
            if image and image.startswith("https://"):
                cover = image
        else:
            response.close()
    except Exception as exc:  # noqa: BLE001 - a missing cover only leaves the card without a picture
        logger.info("TikTok cover not found for %s: %s", video_id, exc)
    redis.set(key, cover or "", ex=KEEP if cover else MISS_KEEP)
    return cover
