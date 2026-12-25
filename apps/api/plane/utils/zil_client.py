# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Read-only client for Zil Workspace clients (MgmtClient), used to link folders.

Zil is the source of truth for clients; Plane only searches them and caches
display fields on PageZilClientLink. Requires ZIL_BASE_URL + ZIL_SERVICE_SECRET.
"""

# Python imports
import os
import re

# Third party imports
import requests

# Django imports
from django.utils import timezone

# Module imports
from plane.utils.exception_logger import log_exception

OBJECT_ID_RE = re.compile(r"^[a-f0-9]{24}$")
ZIL_TIMEOUT_SECONDS = 4
DRAFT_REVIEW_TIMEOUT_SECONDS = 16


class ZilUnavailable(Exception):
    pass


def apply_zil_client_fields(link, client):
    """Copy Zil's client DTO into a PageZilClientLink's cached display fields."""
    link.alias = (client.get("alias") or "")[:255]
    link.company_name = (client.get("companyName") or "")[:255]
    link.lifecycle_status = (client.get("lifecycleStatus") or "")[:32]
    link.business_unit_slug = (client.get("businessUnitSlug") or "")[:64]
    # only when the source says it: the live profile carries no logo and must not blank the cached one
    if "logoUrl" in client:
        link.logo_url = client.get("logoUrl") or ""
    link.synced_at = timezone.now()


def zil_enabled():
    return bool(os.environ.get("ZIL_BASE_URL") and os.environ.get("ZIL_SERVICE_SECRET"))


def is_valid_client_id(client_id):
    return bool(client_id) and bool(OBJECT_ID_RE.match(str(client_id)))


def _get(path, params):
    base = os.environ.get("ZIL_BASE_URL", "").rstrip("/")
    secret = os.environ.get("ZIL_SERVICE_SECRET", "")
    try:
        return requests.get(
            f"{base}{path}",
            params=params,
            headers={"X-Zil-Service-Key": secret},
            timeout=ZIL_TIMEOUT_SECONDS,
        )
    except Exception as e:
        log_exception(e)
        raise ZilUnavailable() from e


def _post(path, payload, timeout=ZIL_TIMEOUT_SECONDS * 2):
    base = os.environ.get("ZIL_BASE_URL", "").rstrip("/")
    secret = os.environ.get("ZIL_SERVICE_SECRET", "")
    try:
        return requests.post(
            f"{base}{path}",
            json=payload,
            headers={"X-Zil-Service-Key": secret},
            timeout=timeout,
        )
    except Exception as e:
        log_exception(e)
        raise ZilUnavailable() from e


def search_zil_clients(workspace_slug, q="", limit=20, actor_email=None):
    """Active clients of the Business Units mapped to this workspace, each with its active brands.

    With `actor_email`, only the ones that person can pick (Zil decides: a director or finance
    sees them all, anyone else the clients of the projects they are assigned to). Raises ZilUnavailable.
    """
    params = {"workspaceSlug": workspace_slug, "q": q[:100], "limit": limit}
    if actor_email:
        params["actor"] = actor_email
    resp = _get("/api/sso/clients", params)
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        return resp.json().get("clients") or []
    except ValueError as e:
        raise ZilUnavailable() from e


def get_zil_client(workspace_slug, client_id):
    """A single client, or None when it doesn't exist or belongs to another workspace's BUs."""
    if not is_valid_client_id(client_id):
        return None
    resp = _get(f"/api/sso/clients/{client_id}", {"workspaceSlug": workspace_slug})
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        return resp.json().get("client")
    except ValueError as e:
        raise ZilUnavailable() from e


def get_zil_brand(workspace_slug, brand_id, actor_email):
    """A brand's live sheet (specs strip, assets, team, calls) as `actor_email` may see it, or None
    when Zil says no (unknown brand, another workspace's, or not on the brand's team). Never carries
    the client's legal data. Raises ZilUnavailable."""
    if not is_valid_client_id(brand_id):
        return None
    resp = _get(f"/api/sso/brands/{brand_id}", {"workspaceSlug": workspace_slug, "actor": actor_email})
    if resp.status_code in (403, 404):
        return None
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        return resp.json()
    except ValueError as e:
        raise ZilUnavailable() from e


def _material_item(row):
    """One thing Relaciones found about the brand, kept to the fields Ops may have."""
    if not isinstance(row, dict) or not row.get("id"):
        return None
    said_by, call = row.get("said_by"), row.get("call")
    brands = row.get("brands")
    return {
        **{key: row.get(key) for key in ("id", "found_at", "at", "source", "text", "quote")},
        "said_by": {key: said_by.get(key) for key in ("side", "name")} if isinstance(said_by, dict) else None,
        "call": {key: call.get(key) for key in ("id", "title")} if isinstance(call, dict) else None,
        # only what Workspace says is this brand's for sure
        "brand_certain": row.get("brand_certain") is True,
        "brands": [name for name in brands if isinstance(name, str)] if isinstance(brands, list) else [],
    }


def get_zil_brand_material(workspace_slug, brand_id, actor_email, since):
    """What the client said about the brand in chats, groups and calls, found after `since`:
    {items, until}, or None when Zil says no to `actor_email`. Raises ZilUnavailable."""
    if not is_valid_client_id(brand_id):
        return None
    resp = _get(
        f"/api/sso/brands/{brand_id}/material",
        {"workspaceSlug": workspace_slug, "actor": actor_email, "since": since.isoformat()},
    )
    if resp.status_code in (403, 404):
        return None
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        body = resp.json()
    except ValueError as e:
        raise ZilUnavailable() from e
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        raise ZilUnavailable()
    return {"items": [item for item in map(_material_item, body["items"]) if item], "until": body.get("until")}


def search_zil_projects(workspace_slug, q="", limit=20, actor_email=None, client_id=None, brand_id=None):
    """Active projects (TimeProject) of the Business Units mapped to this workspace. Raises ZilUnavailable.

    `actor_email` keeps the ones that person can pick; `client_id` / `brand_id` the ones of that
    client (and of that brand or without one), so a work item's Proyecto matches its Cliente.
    """
    params = {"workspaceSlug": workspace_slug, "q": q[:100], "limit": limit}
    for key, value in (("actor", actor_email), ("clientId", client_id), ("brandId", brand_id)):
        if value:
            params[key] = value
    resp = _get("/api/sso/projects", params)
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        return resp.json().get("projects") or []
    except ValueError as e:
        raise ZilUnavailable() from e


def get_issue_erp_refs(workspace_slug, issue_id, actor_email):
    """The ERP client/project whose planeLinks[] point at this work item: {client, project}.

    `actor_email` is who is looking: Zil trims what it answers to what that person may see (a brand's
    operator gets the brand, never the client's name)."""
    resp = _get(
        "/api/zil/issue-refs",
        {"workspace_slug": workspace_slug, "plane_issue_id": issue_id, "actor_email": actor_email},
    )
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        data = resp.json()
    except ValueError as e:
        raise ZilUnavailable() from e
    return {"client": data.get("client"), "project": data.get("project")}


def set_issue_erp_ref(payload):
    """Ask Zil to (re)link or unlink a work item to a client/project; Zil owns the link.

    Returns the new {client, project}, or None when the ERP entity doesn't belong to the
    workspace (404). Raises ZilUnavailable otherwise.
    """
    resp = _post("/api/zil/issue-refs", payload)
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        data = resp.json()
    except ValueError as e:
        raise ZilUnavailable() from e
    return {"client": data.get("client"), "project": data.get("project")}


def file_workspace_bug(payload):
    """File in Zil Workspace a bug whose cause the Ops fixer traced there: {id, trackingUrl}.

    Idempotent on payload["opsBugId"] (a retry returns the report already filed). Raises
    ZilUnavailable when Zil doesn't take it.
    """
    resp = _post("/api/zil/bug-reports", payload)
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        data = resp.json()
    except ValueError as e:
        raise ZilUnavailable() from e
    if not data.get("id"):
        raise ZilUnavailable()
    return {"id": data["id"], "tracking_url": data.get("trackingUrl") or ""}


def review_draft(kind, title, text, screen):
    """Zil Workspace's draft reviewer, for the support forms: {ready, questions}, or None.

    Never raises. The review is a hint over a draft the person already wrote: Zil being down or
    answering something unexpected means no review panel, never a broken form (the same contract
    the reviewer has inside Workspace).
    """
    try:
        # Workspace gives the model up to 15s: giving up sooner throws away a review already paid for.
        resp = _post(
            "/api/zil/draft-review",
            {"kind": kind, "title": title, "text": text, "screen": screen},
            timeout=DRAFT_REVIEW_TIMEOUT_SECONDS,
        )
    except ZilUnavailable:
        return None
    if resp.status_code != 200:
        return None
    try:
        review = resp.json().get("review")
    except ValueError:
        return None
    if not isinstance(review, dict) or not isinstance(review.get("ready"), bool):
        return None
    questions = review.get("questions")
    return {"ready": review["ready"], "questions": questions if isinstance(questions, list) else []}


# ERP entity types that keep a document array a Plane attachment can be saved into.
ZIL_DOC_TARGET_TYPES = ("Lead", "MgmtClient")


def get_issue_erp_doc_targets(issue_id, workspace_slug, actor_email):
    """The ERP records linked to this work item that can hold documents: [{type, id, name}], as the
    person asking (`actor_email`) may see them."""
    resp = _get(
        "/api/zil/entity-meta",
        {"plane_entity_id": issue_id, "workspace_slug": workspace_slug, "actor_email": actor_email},
    )
    if resp.status_code == 404:
        return []
    if resp.status_code != 200:
        raise ZilUnavailable()
    try:
        links = resp.json().get("links") or []
    except ValueError as e:
        raise ZilUnavailable() from e
    return [
        {"type": link["type"], "id": link["id"], "name": link.get("name") or ""}
        for link in links
        if link.get("type") in ZIL_DOC_TARGET_TYPES and link.get("id")
    ]


def save_issue_doc_to_zil(payload):
    """Ask Zil to copy a work item attachment into a linked Lead/MgmtClient's documents.

    Returns True, or None when that ERP entity isn't linked to the work item (404).
    Raises ZilUnavailable otherwise.
    """
    resp = _post("/api/zil/plane-doc", payload)
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise ZilUnavailable()
    return True


ZIL_RELAY_TIMEOUT_SECONDS = 15


def zil_client_relay(method, client_id, subpath, workspace_slug, actor_email, json=None, files=None):
    """Relay a client-profile call (profile, assets, brand files) to Zil as `actor_email` (see _relay)."""
    return _relay(method, f"/api/sso/clients/{client_id}{subpath}", workspace_slug, actor_email, json, files)


def zil_brand_relay(method, brand_id, subpath, workspace_slug, actor_email, json=None):
    """Relay a brand-sheet call (assets) to Zil as `actor_email` (see _relay)."""
    return _relay(method, f"/api/sso/brands/{brand_id}{subpath}", workspace_slug, actor_email, json)


def _relay(method, path, workspace_slug, actor_email, json=None, files=None):
    """Zil re-checks the actor's access to the workspace and the record's scope, so Plane only
    forwards. Returns (status_code, body dict). Raises ZilUnavailable when Zil can't be reached.
    """
    base = os.environ.get("ZIL_BASE_URL", "").rstrip("/")
    secret = os.environ.get("ZIL_SERVICE_SECRET", "")
    try:
        resp = requests.request(
            method,
            f"{base}{path}",
            params={"workspaceSlug": workspace_slug, "actor": actor_email},
            json=json,
            files=files,
            headers={"X-Zil-Service-Key": secret},
            timeout=ZIL_RELAY_TIMEOUT_SECONDS,
        )
    except Exception as e:
        log_exception(e)
        raise ZilUnavailable() from e
    if resp.status_code >= 500:
        raise ZilUnavailable()
    try:
        body = resp.json()
    except ValueError:
        body = {}
    return resp.status_code, body


def _brand_client_access(method, brand_id, subpath, workspace_slug, actor_email, json=None):
    """One call to a brand's client-access endpoints in Zil, as `actor_email`.

    Zil decides who may manage a brand's client access. Returns (status_code, body dict); 400/403/404
    come back as they are. Raises ZilUnavailable on a network failure or a 5xx.
    """
    base = os.environ.get("ZIL_BASE_URL", "").rstrip("/")
    secret = os.environ.get("ZIL_SERVICE_SECRET", "")
    try:
        resp = requests.request(
            method,
            f"{base}/api/sso/brands/{brand_id}/client-access{subpath}",
            params={"workspaceSlug": workspace_slug, "actor": actor_email},
            json=json,
            headers={"X-Zil-Service-Key": secret},
            timeout=ZIL_RELAY_TIMEOUT_SECONDS,
        )
    except Exception as e:
        log_exception(e)
        raise ZilUnavailable() from e
    if resp.status_code >= 500:
        raise ZilUnavailable()
    try:
        body = resp.json()
    except ValueError:
        body = {}
    return resp.status_code, body if isinstance(body, dict) else {}


def list_brand_client_access(workspace_slug, brand_id, actor_email):
    """(status, {invites, contacts}) of a brand's client access. Raises ZilUnavailable."""
    return _brand_client_access("GET", brand_id, "", workspace_slug, actor_email)


def invite_brand_client(workspace_slug, brand_id, actor_email, email, name=None):
    """(status, {invite}) after inviting `email` to the brand's client portal. Raises ZilUnavailable."""
    payload = {"email": email}
    if name:
        payload["name"] = name
    return _brand_client_access("POST", brand_id, "", workspace_slug, actor_email, json=payload)


def revoke_brand_client(workspace_slug, brand_id, actor_email, invite_id):
    """(status, {success}) after removing a client's access. Raises ZilUnavailable."""
    return _brand_client_access("DELETE", brand_id, f"/{invite_id}", workspace_slug, actor_email)
