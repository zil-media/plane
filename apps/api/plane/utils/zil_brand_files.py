# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The files the team put on a brand ("Activos"), for the agent that reads them: the brand's identity files
in Workspace and the links to a Drive file. A Drive folder isn't one: only what someone chose is read."""

import logging

import requests

from plane.utils.zil_client import ZilUnavailable, get_zil_brand, zil_enabled
from plane.utils.zil_drive import drive_file_id, file_details, open_stream

log = logging.getLogger("plane.api")

READABLE = ("application/pdf", "image/jpeg", "image/png")
MAX_BYTES = 60 * 1024 * 1024
CHUNK = 256 * 1024


def _sheet(slug, zil_brand_id, user):
    """The brand's sheet, or None while Workspace gives no answer."""
    try:
        return get_zil_brand(slug, zil_brand_id, user.email) if zil_enabled() else None
    except ZilUnavailable:
        return None


def _rows(sheet, key):
    return [row for row in sheet.get(key) or [] if isinstance(row, dict) and row.get("id")]


def _refs(sheet):
    """{ref: row} of what can be read: "file:<id>" is in Workspace and "asset:<id>" is a link to Drive."""
    out = {f"file:{row['id']}": row for row in _rows(sheet, "files") if row.get("url")}
    return out | {f"asset:{row['id']}": row for row in _rows(sheet, "assets") if drive_file_id(row.get("url"))}


def files_of(slug, zil_brand_id, user):
    """{files: [{ref, name, notes}], unavailable}: what the brand has to read."""
    sheet = _sheet(slug, zil_brand_id, user)
    if sheet is None:
        return {"files": [], "unavailable": True}
    files = [
        {"ref": ref, "name": str(row.get("name") or ""), "notes": str(row.get("notes") or "")}
        for ref, row in _refs(sheet).items()
    ]
    return {"files": files, "unavailable": False}


def _from_drive(sheet, file_id):
    """Someone of the brand's team lent the link, so it is read as whoever of them can open it."""
    for person in sheet.get("team") or []:
        email = person.get("email") if isinstance(person, dict) else None
        details = file_details(file_id, email) if email else None
        if details:
            if details["type"] not in READABLE or details["size"] > MAX_BYTES:
                return None, "not_readable"
            return open_stream(file_id, email, None), details["type"]
    return None, "no_access"


def open_file(slug, zil_brand_id, user, ref):
    """(chunks, type) of one of the brand's files; else (None, why): "unavailable", "missing", "no_access"
    or "not_readable" (only PDFs and images are, up to a size)."""
    sheet = _sheet(slug, zil_brand_id, user)
    if sheet is None:
        return None, "unavailable"
    row = _refs(sheet).get(ref)
    if row is None:
        return None, "missing"
    if ref.startswith("asset:"):
        response, kind = _from_drive(sheet, drive_file_id(row["url"]))
        if response is None:
            return None, kind if kind not in READABLE else "unavailable"
    else:
        kind = str(row.get("type") or "").lower()
        if kind not in READABLE:
            return None, "not_readable"
        try:
            response = requests.get(row["url"], stream=True, timeout=(4, 30))
        except requests.RequestException:
            log.warning("Brand file %s failed", ref, exc_info=True)
            return None, "unavailable"
        if response.status_code != 200:
            response.close()
            return None, "unavailable"
    return response.iter_content(CHUNK), kind
