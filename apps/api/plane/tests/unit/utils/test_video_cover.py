# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from unittest import mock

import pytest

from plane.utils import video_cover as module
from plane.utils.video_cover import video_cover

VIDEO = "https://www.tiktok.com/@zart.revestimiento/video/7515135930991250744?_r=1&_t=ZS-9CFXbOc0GqE"
COVER = "https://p16-common-sign.tiktokcdn.com/tos-maliva-p-0068/cover.jpeg?x-expires=1829156400"
PAGE = f'<html><head><meta property="og:image" content="{COVER}"></head></html>'.encode()


class FakeRedis:
    def __init__(self):
        self.data = {}

    def set(self, key, value, ex=None):
        self.data[key] = value.encode() if isinstance(value, str) else value
        return True

    def get(self, key):
        return self.data.get(key)


@pytest.fixture
def redis():
    fake = FakeRedis()
    with mock.patch.object(module, "redis_instance", return_value=fake):
        yield fake


def page(body=PAGE, ok=True):
    response = mock.MagicMock(ok=ok)
    fetch = mock.patch.object(module, "safe_get", return_value=(response, "https://www.tiktok.com/"))
    read = mock.patch.object(module, "read_capped_body", return_value=(body, False))
    return fetch, read


@pytest.mark.unit
class TestVideoCover:
    def test_reads_the_cover_from_the_video_page_as_a_crawler(self, redis):
        fetch, read = page()
        with fetch as get, read:
            assert video_cover(VIDEO) == COVER
        url = get.call_args.args[0]
        assert url == "https://www.tiktok.com/@_/video/7515135930991250744"
        assert "facebookexternalhit" in get.call_args.kwargs["headers"]["User-Agent"]

    def test_keeps_it_and_asks_tiktok_once(self, redis):
        fetch, read = page()
        with fetch as get, read:
            video_cover(VIDEO)
            assert video_cover(VIDEO) == COVER
        assert get.call_count == 1

    def test_a_page_without_cover_gives_none_and_is_not_asked_again_soon(self, redis):
        fetch, read = page(body=b"<html></html>")
        with fetch as get, read:
            assert video_cover(VIDEO) is None
            assert video_cover(VIDEO) is None
        assert get.call_count == 1

    def test_tiktok_refusing_gives_none(self, redis):
        with mock.patch.object(module, "safe_get", side_effect=ValueError("blocked")):
            assert video_cover(VIDEO) is None

    @pytest.mark.parametrize(
        "url",
        [
            "",
            None,
            "https://evil.example/@a/video/7515135930991250744",
            "https://www.tiktok.com.evil.example/@a/video/7515135930991250744",
            "http://www.tiktok.com/@a/video/7515135930991250744",
            "https://www.tiktok.com/@a/photo/7515135930991250744",
            "https://vm.tiktok.com/ZMhvqjqjB/",
            "https://www.instagram.com/reels/Db3_H9Wp0cf/",
        ],
    )
    def test_fetches_nothing_but_a_tiktok_video(self, redis, url):
        with mock.patch.object(module, "safe_get") as get:
            assert video_cover(url) is None
        get.assert_not_called()
