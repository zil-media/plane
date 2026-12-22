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


def test_a_photo_named_as_a_video_never_goes_as_one(made, tmp_path):
    photo = made("foto.jpg", "-f", "lavfi", "-i", "testsrc=size=180x320", "-frames:v", "1")
    assert media.probe(photo)["type"] == "image/jpeg"
    with pytest.raises(media.MediaError, match="file_type"):
        media.prepare({"key": "drive:a", "name": "a.mp4", "type": "video/mp4"}, str(tmp_path))


@pytest.mark.parametrize("name", ["a.jpg", "a.mp4", "a.png"])
def test_what_is_neither_a_picture_nor_a_video_is_told(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"Esto es un texto cualquiera.\n" * 200)
    assert media.probe(str(path)) == {"unreadable": True}


def test_a_file_that_isnt_there_isnt_a_broken_one(tmp_path):
    assert media.probe(str(tmp_path / "nada.mp4")) is None


def test_a_turned_photo_is_read_as_it_is_seen(made):
    path = made("a.jpg", "-f", "lavfi", "-i", "testsrc=size=320x180", "-frames:v", "1")
    with open(path, "rb") as file:
        plain = file.read()
    # the EXIF of a phone held upright: orientation 6
    exif = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0\x06\0\0\0\0\0\0"
    with open(path, "wb") as file:
        file.write(plain[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + plain[2:])
    facts = media.probe(path)
    assert (facts["width"], facts["height"]) == (180, 320)


def test_an_odd_size_is_converted_all_the_same(made, tmp_path):
    made("a.mp4", *VIDEO[:2], "-i", "testsrc=size=179x319:rate=30:duration=1", "-pix_fmt", "yuv444p", "-c:v", "libx264")
    out, *_ = media.prepare({"key": "drive:a", "name": "a.mp4", "type": "video/mp4"}, str(tmp_path))
    facts = media.probe(out)
    assert (facts["width"], facts["height"], facts["pixels"]) == (178, 318, "yuv420p")


@pytest.mark.parametrize("network,size", [("instagram", (1920, 3414)), ("youtube", (2160, 3840))])
def test_only_instagram_gets_a_4k_video_smaller(made, tmp_path, network, size):
    made(
        "a.mp4",
        *VIDEO[:2],
        "-i",
        "testsrc=size=2160x3840:rate=30:duration=0.2",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
    )
    file = {"key": "drive:a", "name": "a.mp4", "type": "video/mp4"}
    out, *_ = media.prepare(file, str(tmp_path), network=network)
    facts = media.probe(out)
    assert (facts["width"], facts["height"]) == size


def test_only_metricools_own_addresses_are_fetched():
    assert media.of_metricool("https://static.metricool.com/a.mp4")
    assert not media.of_metricool("http://static.metricool.com/a.mp4")
    assert not media.of_metricool("https://metricool.com.evil.test/a.mp4")
