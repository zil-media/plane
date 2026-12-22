# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The copy of a file that goes to Metricool, with real files made on the spot."""

import shutil
import subprocess

import pytest

from plane.utils import zil_publication_media as media

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg"),
]


@pytest.fixture
def made(tmp_path, monkeypatch):
    """Make a file with ffmpeg and hand it out as if it had been downloaded."""

    def make(name, *arguments):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", *arguments, str(path)], check=True)
        monkeypatch.setattr(media, "download", lambda file, folder, alive=None: str(path))
        return str(path)

    return make


VIDEO = ("-f", "lavfi", "-i", "testsrc=size=180x320:rate=30:duration=1", "-pix_fmt", "yuv420p")


def test_an_h264_video_goes_as_it_is(made, tmp_path):
    path = made("a.mp4", *VIDEO, "-c:v", "libx264")
    out, kind, extension, facts = media.prepare({"key": "drive:a", "name": "a.mp4", "type": "video/mp4"}, str(tmp_path))
    assert (out, kind, extension) == (path, "video/mp4", "mp4")
    assert (facts["width"], facts["height"], round(facts["seconds"])) == (180, 320, 1)


def test_an_iphone_video_is_converted(made, tmp_path):
    made("a.mov", *VIDEO, "-c:v", "libx265", "-x265-params", "log-level=error")
    out, kind, extension, facts = media.prepare(
        {"key": "drive:a", "name": "a.mov", "type": "video/quicktime"}, str(tmp_path)
    )
    assert (kind, extension) == ("video/mp4", "mp4")
    assert media.probe(out)["codec"] == "h264"
    assert round(facts["seconds"]) == 1


def test_an_hdr_video_is_refused(made, tmp_path):
    made(
        "a.mov",
        *VIDEO[:4],
        "-pix_fmt",
        "yuv420p10le",
        "-c:v",
        "libx265",
        "-x265-params",
        "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc",
        "-color_trc",
        "arib-std-b67",
    )
    with pytest.raises(media.MediaError, match="file_hdr"):
        media.prepare({"key": "drive:a", "name": "a.mov", "type": "video/quicktime"}, str(tmp_path))


def test_a_transparent_png_goes_out_as_a_jpg(made, tmp_path):
    made("a.png", "-f", "lavfi", "-i", "color=red@0.0:size=100x100,format=rgba", "-frames:v", "1")
    out, kind, extension, facts = media.prepare({"key": "drive:a", "name": "a.png", "type": "image/png"}, str(tmp_path))
    assert (kind, extension, facts["width"]) == ("image/jpeg", "jpg", 100)
    pixel = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", out, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout[:3]
    # over white, not black
    assert min(pixel) > 240


def test_a_broken_file_never_goes(made, tmp_path, monkeypatch):
    path = tmp_path / "a.mp4"
    path.write_bytes(b"not a video")
    monkeypatch.setattr(media, "download", lambda file, folder, alive=None: str(path))
    with pytest.raises(media.MediaError, match="file_unreadable"):
        media.prepare({"key": "drive:a", "name": "a.mp4", "type": "video/mp4"}, str(tmp_path))


def test_only_metricools_own_addresses_are_fetched():
    assert media.of_metricool("https://static.metricool.com/a.mp4")
    assert not media.of_metricool("http://static.metricool.com/a.mp4")
    assert not media.of_metricool("https://metricool.com.evil.test/a.mp4")
