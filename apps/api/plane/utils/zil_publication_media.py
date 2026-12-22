# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The files of a post: what each one is, and the copy of it that the networks take.

A file is known by its key: "asset:<id>" for one uploaded to the work item, "drive:<id>" for one of
Drive, read as someone of the team who can open it, "metricool:<address>" for one that was loaded
straight there. ffprobe tells what Drive or the browser don't, and
ffmpeg converts only what a network would refuse and looks the same converted.
"""

# Python imports
import json
import logging
import mimetypes
import os
import subprocess
from urllib.parse import urlparse

# Third party imports
import requests

# Module imports
from plane.db.models import FileAsset, IssueLink
from plane.settings.storage import S3Storage
from plane.utils import zil_drive

logger = logging.getLogger("plane.worker")

MEDIA_TYPES = ("video/", "image/")
PROBE_SECONDS = 25
CONVERT_SECONDS = 20 * 60
ALIVE_SECONDS = 15
HDR = ("smpte2084", "arib-std-b67")


class MediaError(Exception):
    """`code`: "file_unreadable", "file_hdr" or "file_convert"."""

    def __init__(self, code, name=""):
        super().__init__(code)
        self.code = code
        self.name = name


def probe(source):
    """{width, height, seconds, codec, pixels, audio, hdr} of a video or picture, by path or address,
    or None when ffprobe can't tell."""
    try:
        done = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", source],
            capture_output=True,
            timeout=PROBE_SECONDS,
            check=True,
        )
        info = json.loads(done.stdout)
    except (subprocess.SubprocessError, OSError, ValueError):
        # never the command: the address in it opens the file
        logger.warning("ffprobe could not read a file")
        return None
    streams = info.get("streams") or []
    video = next((row for row in streams if row.get("codec_type") == "video"), None)
    if video is None:
        return None
    audio = next((row for row in streams if row.get("codec_type") == "audio"), None)
    width, height = video.get("width"), video.get("height")
    turned = next((row.get("rotation") for row in video.get("side_data_list") or [] if "rotation" in row), 0)
    if int(float(turned or 0)) % 180:
        width, height = height, width
    seconds = (info.get("format") or {}).get("duration") or video.get("duration")
    return {
        "width": width,
        "height": height,
        "seconds": float(seconds) if seconds else None,
        "codec": video.get("codec_name") or "",
        "pixels": video.get("pix_fmt") or "",
        "audio": (audio or {}).get("codec_name") or "",
        "hdr": video.get("color_transfer") in HDR,
    }


# ---------------------------------------------------------------------------
# What the item has
# ---------------------------------------------------------------------------


def _asset_file(asset, storage):
    attributes, stored = asset.attributes or {}, asset.storage_metadata or {}
    kind = str(attributes.get("type") or "").lower()
    known = stored.get("zil_probe")
    if known is None and kind.startswith(MEDIA_TYPES):
        known = probe(storage.generate_presigned_url(object_name=asset.asset.name, expiration=600))
        if known is not None:
            stored = {**stored, "zil_probe": known}
            FileAsset.objects.filter(pk=asset.pk).update(storage_metadata=stored)
    known = known or {}
    video = kind.startswith("video/")
    return {
        "key": f"asset:{asset.id}",
        "name": attributes.get("name") or "",
        "type": kind,
        "size": int(asset.size or attributes.get("size") or 0),
        "hash": str(stored.get("ETag") or stored.get("etag") or "").strip('"'),
        "width": known.get("width"),
        "height": known.get("height"),
        "seconds": known.get("seconds") if video else None,
        "codec": known.get("codec") or "",
        "hdr": bool(known.get("hdr")),
    }


def _drive_file(file_id, emails, fresh):
    """A file of Drive as the first person who can open it sees it, or None."""
    for email in emails:
        details = zil_drive.file_details(file_id, email, fresh=fresh)
        if details:
            return {"key": f"drive:{file_id}", "by": email, "codec": "", "hdr": False, **details}
    return None


def readers(issue, link=None):
    """Whose eyes to read the item's Drive files with: who pasted the link, who wrote the item, and the
    brand's people, in case the first one lost access."""
    from plane.db.models import ProjectMember

    people = [link.created_by if link else None, issue.updated_by, issue.created_by]
    emails = [person.email for person in people if person is not None]
    emails += list(
        ProjectMember.objects.filter(project_id=issue.project_id, is_active=True, member__is_bot=False)
        .order_by("-role", "created_at")
        .values_list("member__email", flat=True)[:5]
    )
    return list(dict.fromkeys(email for email in emails if email))


def _attachments(issue):
    assets = FileAsset.objects.filter(
        issue_id=issue.id,
        entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        is_uploaded=True,
        is_deleted=False,
    ).order_by("created_at")
    # covers are uploaded to the item too; they aren't what goes out
    return [
        asset
        for asset in assets
        if str((asset.attributes or {}).get("type") or "").lower().startswith(MEDIA_TYPES)
        and asset.external_source != "zil_cover"
    ]


def item_files(issue, fresh=False):
    """The pictures and videos of the item, in order: what was uploaded, then what its Drive links and
    its description point at (a folder is its files, by name). A Drive link nobody can open comes back
    as `broken`: it must not pass for a post without it."""
    storage = S3Storage()
    found = [_asset_file(asset, storage) for asset in _attachments(issue)]
    sources = []
    for link in IssueLink.objects.filter(issue_id=issue.id).select_related("created_by").order_by("created_at"):
        source_id = zil_drive.drive_id(link.url)
        if source_id:
            sources.append((source_id, link.title or "Drive", readers(issue, link)))
    written = [i for i in zil_drive.drive_ids_in(issue.description_html) if i not in {row[0] for row in sources}]
    sources += [(source_id, "Drive", readers(issue)) for source_id in written]
    for source_id, title, emails in sources:
        file = _drive_file(source_id, emails, fresh)
        if file is None:
            found.append({"key": f"drive:{source_id}", "name": title, "type": "", "broken": True})
        elif file["type"] == zil_drive.FOLDER_TYPE:
            inside = zil_drive.folder_items(source_id, file["by"])
            rows = [_drive_file(row["id"], [file["by"]], fresh) for row in inside]
            found += [row for row in rows if row]
            if not inside:
                found.append({"key": f"drive:{source_id}", "name": file["name"], "type": "", "broken": True})
        elif file["type"].startswith(MEDIA_TYPES):
            found.append(file)
    unique = {}
    for file in found:
        unique.setdefault(file["key"], file)
    return list(unique.values())


def look_again(issue, file, fresh=False):
    """A file of the ficha as it is now: gone or without permission it comes back `broken`."""
    kind, _, value = file["key"].partition(":")
    if kind == "metricool":
        return file
    if kind == "asset":
        asset = FileAsset.objects.filter(
            pk=value, issue_id=issue.id, is_uploaded=True, is_deleted=False, deleted_at__isnull=True
        ).first()
        now = _asset_file(asset, S3Storage()) if asset else None
    else:
        now = _drive_file(value, list(dict.fromkeys([file.get("by") or "", *readers(issue)])), fresh)
    if now is None:
        return {**file, "broken": True}
    if not now.get("codec") and file.get("hash") == now.get("hash"):
        # what the worker learnt from the real file stays while the file is the same
        now = {**now, **{key: file[key] for key in ("codec", "hdr", "seconds") if file.get(key)}}
    return now


# ---------------------------------------------------------------------------
# The copy that goes out
# ---------------------------------------------------------------------------


def of_metricool(address):
    """Whether an address is one of Metricool's own: nothing else is ever fetched by address."""
    parsed = urlparse(address)
    return parsed.scheme == "https" and str(parsed.hostname).endswith((".metricool.com", ".amazonaws.com"))


def _of_metricool(address):
    """The answer with a file that only exists in Metricool, or None."""
    if not of_metricool(address):
        return None
    try:
        response = requests.get(address, stream=True, timeout=(4, 30), allow_redirects=False)
    except requests.RequestException:
        return None
    return response if response.status_code == 200 else None


def download(file, folder, alive=lambda: None):
    """The file itself, in `folder`. Raises MediaError when it can't be read whole."""
    kind, _, value = file["key"].partition(":")
    extension = os.path.splitext(file.get("name") or "")[1].lower() or mimetypes.guess_extension(file["type"]) or ""
    path = os.path.join(folder, f"original{extension}")
    if kind == "asset":
        asset = FileAsset.objects.filter(pk=value, is_deleted=False).first()
        if asset is None:
            raise MediaError("file_unreadable", file.get("name") or "")
        storage = S3Storage()
        try:
            storage.s3_client.download_file(storage.aws_storage_bucket_name, asset.asset.name, path)
        except Exception:
            logger.warning("asset not downloaded", extra={"asset": value})
            raise MediaError("file_unreadable", file.get("name") or "") from None
        return path
    upstream = _of_metricool(value) if kind == "metricool" else zil_drive.open_stream(value, file.get("by"), None)
    if upstream is None:
        raise MediaError("file_unreadable", file.get("name") or "")
    try:
        with open(path, "wb") as out:
            for piece in upstream.iter_content(chunk_size=8 * 1024 * 1024):
                out.write(piece)
                alive()
    except Exception:
        raise MediaError("file_unreadable", file.get("name") or "") from None
    finally:
        upstream.close()
    if file.get("size") and os.path.getsize(path) != file["size"]:
        raise MediaError("file_unreadable", file.get("name") or "")
    return path


def _convert(arguments, path, name, alive):
    command = ["ffmpeg", "-nostdin", "-y", "-v", "error", *arguments, path]
    try:
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            for _ in range(CONVERT_SECONDS // ALIVE_SECONDS):
                try:
                    process.wait(timeout=ALIVE_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    # a long video is still being converted
                    alive()
            else:
                process.kill()
    except OSError:
        logger.warning("ffmpeg is not there")
        raise MediaError("file_convert", name) from None
    if process.returncode != 0:
        logger.warning("ffmpeg could not convert a file")
        raise MediaError("file_convert", name)
    return path


def prepare(file, folder, alive=lambda: None):
    """(path, type, extension, facts) of the copy to upload. A picture that isn't a JPG becomes one; a
    video the networks don't take (HEVC, 4:2:2…) becomes H.264 at the same size. An HDR video would
    change its colours, so a person exports it again."""
    path, name = download(file, folder, alive), file.get("name") or ""
    facts = probe(path)
    if facts is None:
        raise MediaError("file_unreadable", name)
    base = os.path.splitext(path)[0]
    if not file["type"].startswith("video/"):
        if facts["codec"] != "mjpeg":
            # over white: a transparent PNG would come out black
            flat = f"color=white:s={facts['width']}x{facts['height']}[bg];[bg][0:v]overlay=shortest=1,format=yuvj420p"
            arguments = ["-i", path, "-filter_complex", flat, "-frames:v", "1", "-q:v", "2"]
            path = _convert(arguments, f"{base}.out.jpg", name, alive)
        return path, "image/jpeg", "jpg", {**facts, "seconds": None, "size": os.path.getsize(path)}
    if facts["hdr"]:
        raise MediaError("file_hdr", name)
    container = os.path.splitext(path)[1].lower()
    fits = facts["codec"] == "h264" and facts["pixels"] in ("yuv420p", "yuvj420p") and facts["audio"] in ("aac", "")
    if not fits:
        video = ["-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p"]
        sound = ["-c:a", "aac", "-b:a", "192k"]
        path = _convert(["-i", path, *video, *sound, "-movflags", "+faststart"], f"{base}.out.mp4", name, alive)
        container = ".mp4"
    kind = "video/quicktime" if container == ".mov" else "video/mp4"
    return path, kind, container.lstrip(".") or "mp4", {**facts, "size": os.path.getsize(path)}
