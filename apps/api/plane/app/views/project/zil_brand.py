# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The brands (Marcas) a person works on, and a brand's live sheet from Zil Workspace."""

# Python imports
import uuid
from zoneinfo import ZoneInfo

# Django imports
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.db.models import (
    ProjectMember,
    ZilBrandClient,
    ZilBrandCover,
    ZilBrandOps,
    ZilBrandProject,
    ZilBrandResponsible,
)
from plane.utils.zil_client import (
    OBJECT_ID_RE,
    ZilUnavailable,
    get_zil_brand,
    invite_brand_client,
    is_valid_client_id,
    list_brand_client_access,
    revoke_brand_client,
    zil_brand_relay,
    zil_enabled,
)
from ..base import BaseAPIView

# what the sheet may carry, field by field: anything else Zil sends is dropped, so the client's
# legal data never reaches Ops even if Workspace sent it by mistake
BRAND_FIELDS = ("id", "name", "logoUrl", "color", "status")
SPEC_FIELDS = ("key", "label", "value", "hint")
LIST_FIELDS = {
    "assets": ("id", "type", "kind", "name", "url", "externalId", "notes"),
    "files": ("id", "name", "type", "url"),
    "team": ("name", "email", "role"),
    "calls": ("id", "title", "date", "purpose", "summary", "url"),
    "projects": ("workspaceSlug", "businessUnit"),
}


def _pick(row, fields):
    return {key: row.get(key) for key in fields} if isinstance(row, dict) else None


def _rows(rows, fields):
    if not isinstance(rows, list):
        return []
    return [picked for picked in (_pick(row, fields) for row in rows) if picked]


def whitelist_sheet(body):
    """The brand sheet as Ops shows it, rebuilt from the allowed fields only."""
    specs = body.get("specs")
    sheet = {key: _rows(body.get(key), fields) for key, fields in LIST_FIELDS.items()}
    sheet["specs"] = (
        {"strip": _rows(specs.get("strip"), SPEC_FIELDS)[:3], "items": _rows(specs.get("items"), SPEC_FIELDS)}
        if isinstance(specs, dict)
        else None
    )
    sheet["brand"] = _pick(body.get("brand") or {}, BRAND_FIELDS)
    return sheet


def serialize_brand_project(mapping):
    project = mapping.project
    return {
        "project_id": str(project.id),
        "identifier": project.identifier,
        "name": project.name,
        "brand_id": mapping.zil_brand_id,
        "logo_url": mapping.logo_url,
        "color": mapping.color,
        "status": mapping.status,
        "archived": project.archived_at is not None,
        "kind": mapping.kind,
    }


OPS_PEOPLE = ("community_managers",)
OPS_LINKS = ("materials_links", "finals_links")
MAX_LINKS = 30
MAX_LINK_NAME = 120
MAX_COVERS = 30
BRANDS_TZ = ZoneInfo("America/Argentina/Buenos_Aires")
validate_link = URLValidator(schemes=["http", "https"])


def brand_team(zil_brand_id):
    """The active memberships of everyone on the brand, in every workspace that works it.

    A brand worked by several Business Units has one project per workspace: its team is all of
    them, so a Meraki CM shows on the brand in Zil's workspace too.
    """
    return ProjectMember.objects.filter(
        project__zil_brand__zil_brand_id=zil_brand_id,
        project__zil_brand__kind=ZilBrandProject.BRAND_KIND,
        project__zil_brand__deleted_at__isnull=True,
        project__deleted_at__isnull=True,
        # a unit that stopped working the brand (its project archived) or a removed workspace is off it
        project__archived_at__isnull=True,
        workspace__deleted_at__isnull=True,
        is_active=True,
        member__is_bot=False,
        member__is_active=True,
    )


def brand_ops(mapping):
    """The brand's shared row (unsaved and empty while nobody loaded anything)."""
    found = ZilBrandOps.objects.filter(zil_brand_id=mapping.zil_brand_id).first()
    return found or ZilBrandOps(zil_brand_id=mapping.zil_brand_id)


def brand_units(zil_brand_id):
    """The live projects of the brand, one per Business Unit (workspace) that works it, by unit name."""
    return (
        ZilBrandProject.objects.filter(
            zil_brand_id=zil_brand_id,
            kind=ZilBrandProject.BRAND_KIND,
            project__deleted_at__isnull=True,
            project__archived_at__isnull=True,
            workspace__deleted_at__isnull=True,
        )
        .select_related("workspace")
        .order_by("workspace__name")
    )


def serialize_brand_ops(mapping, ops=None):
    """What Ops itself keeps on the brand: who runs it and where its Drive folders are, plus its team.

    People show only while they are on the brand's team: someone Zil takes off the brand (in every
    workspace) stops showing as its CM, and shows again if they come back. A unit's Responsable
    shows only while they work the brand in that unit.
    """
    ops = ops or brand_ops(mapping)
    team = {}
    for membership in brand_team(mapping.zil_brand_id).select_related("member", "member__avatar_asset", "workspace"):
        user = membership.member
        person = team.setdefault(
            str(user.id),
            {
                "id": str(user.id),
                "display_name": user.display_name or user.first_name or user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "avatar_url": user.avatar_url or "",
                "business_units": [],
                "business_unit_ids": [],
            },
        )
        if str(membership.workspace_id) not in person["business_unit_ids"]:
            person["business_unit_ids"].append(str(membership.workspace_id))
            person["business_units"].append(membership.workspace.name)

    def on_team(people):
        if ops.pk is None:
            return []
        return [str(pk) for pk in people.filter(id__in=team).order_by("display_name").values_list("id", flat=True)]

    chosen = {
        str(row.workspace_id): str(row.member_id)
        for row in ZilBrandResponsible.objects.filter(zil_brand_id=mapping.zil_brand_id)
    }
    responsibles = []
    for unit in brand_units(mapping.zil_brand_id):
        unit_id = str(unit.workspace_id)
        member_id = chosen.get(unit_id)
        on_unit = member_id in team and unit_id in team[member_id]["business_unit_ids"] if member_id else False
        responsibles.append(
            {"workspace_id": unit_id, "business_unit": unit.workspace.name, "member_id": member_id if on_unit else None}
        )

    return {
        "community_manager_ids": on_team(ops.community_managers),
        "responsibles": responsibles,
        "materials_links": ops.materials_links,
        "finals_links": ops.finals_links,
        "covers": [
            {
                "member_id": str(row.member_id),
                "cover_id": str(row.cover_id),
                "starts_on": row.starts_on.isoformat(),
                "ends_on": row.ends_on.isoformat(),
            }
            for row in ZilBrandCover.objects.filter(
                zil_brand_id=mapping.zil_brand_id, ends_on__gte=timezone.localdate(timezone=BRANDS_TZ)
            )
            if str(row.member_id) in team and str(row.cover_id) in team
        ],
        "team": sorted(team.values(), key=lambda person: person["display_name"].lower()),
    }


def team_member_ids(zil_brand_id, member_ids):
    """The ids, as given, when every one is on the brand's team (in any workspace); None otherwise."""
    if not isinstance(member_ids, list) or not all(isinstance(pk, str) for pk in member_ids):
        return None
    member_ids = list(dict.fromkeys(member_ids))
    try:
        found = brand_team(zil_brand_id).filter(member_id__in=member_ids).values("member_id").distinct().count()
    except (ValidationError, ValueError):
        return None
    return member_ids if found == len(member_ids) else None


def clean_responsibles(zil_brand_id, items):
    """{workspace_id: member_id | None} when every item names a unit of the brand and someone who
    works the brand in that unit (None clears it); None when anything is off."""
    if not isinstance(items, list):
        return None
    units = {str(pk) for pk in brand_units(zil_brand_id).values_list("workspace_id", flat=True)}
    cleaned = {}
    for item in items:
        if not isinstance(item, dict):
            return None
        if "member_id" not in item:
            return None
        unit_id, member_id = item.get("workspace_id"), item["member_id"]
        if unit_id not in units or not (member_id is None or isinstance(member_id, str)):
            return None
        if member_id is not None:
            try:
                on_unit = brand_team(zil_brand_id).filter(workspace_id=unit_id, member_id=member_id).exists()
            except (ValidationError, ValueError):
                return None
            if not on_unit:
                return None
        cleaned[unit_id] = member_id
    return cleaned


def clean_covers(zil_brand_id, items):
    """[{member_id, cover_id, starts_on, ends_on}] of two different people of the brand's team and a
    period that isn't over; None when anything is off."""
    if not isinstance(items, list) or len(items) > MAX_COVERS:
        return None
    today = timezone.localdate(timezone=BRANDS_TZ)
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            return None
        member_id, cover_id = item.get("member_id"), item.get("cover_id")
        try:
            starts_on, ends_on = (parse_date(str(item.get(key) or "")) for key in ("starts_on", "ends_on"))
        except ValueError:
            return None
        if not starts_on or not ends_on or ends_on < starts_on or ends_on < today or member_id == cover_id:
            return None
        if team_member_ids(zil_brand_id, [member_id, cover_id]) is None:
            return None
        cleaned.append({"member_id": member_id, "cover_id": cover_id, "starts_on": starts_on, "ends_on": ends_on})
    return cleaned


def clean_links(links):
    """[{name, url}] with names trimmed and every url an http(s) link; None when anything is off."""
    if not isinstance(links, list) or len(links) > MAX_LINKS:
        return None
    cleaned = []
    for link in links:
        if not isinstance(link, dict):
            return None
        url = str(link.get("url") or "").strip()
        name = str(link.get("name") or "").strip()[:MAX_LINK_NAME]
        try:
            validate_link(url)
        except ValidationError:
            return None
        cleaned.append({"name": name, "url": url})
    return cleaned


def brand_mapping(slug, project_id):
    return (
        ZilBrandProject.objects.filter(workspace__slug=slug, project_id=project_id, kind=ZilBrandProject.BRAND_KIND)
        .select_related("project")
        .first()
    )


class ZilMyBrandsEndpoint(BaseAPIView):
    """GET → the Zil projects of the workspace the person is an active member of ("Mis marcas")."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST], level="WORKSPACE")
    def get(self, request, slug):
        mappings = (
            ZilBrandProject.objects.filter(
                workspace__slug=slug,
                project__deleted_at__isnull=True,
                project__project_projectmember__member=request.user,
                project__project_projectmember__is_active=True,
                project__project_projectmember__deleted_at__isnull=True,
            )
            .select_related("project")
            .distinct()
            .order_by("project__name")
        )
        return Response([serialize_brand_project(m) for m in mappings], status=status.HTTP_200_OK)


class ZilProjectBrandEndpoint(BaseAPIView):
    """GET → the project's brand, what Ops keeps on it and its live sheet from Zil Workspace (the "Marca" tab).
    PATCH → change what Ops keeps on it: the CMs a cargo (on the brand's team, in any workspace),
    the Responsable of each unit (`responsibles: [{workspace_id, member_id | null}]`, someone who
    works the brand in that unit; units left out keep theirs), who covers whom while away
    (`covers: [{member_id, cover_id, starts_on, ends_on}]`) and the Drive links of materiales and
    finales. Each other field sent replaces the whole list. It is the brand's, so every workspace
    that works the brand sees the change.

    404 when the project is not a brand's. When Zil is off or down the brand comes back with
    `sheet: null` and `unavailable: true`, so the tab still shows the brand.
    """

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        data = {
            "brand": serialize_brand_project(mapping),
            "ops": serialize_brand_ops(mapping),
            "sheet": None,
            "unavailable": False,
        }
        if not zil_enabled():
            data["unavailable"] = True
            return Response(data, status=status.HTTP_200_OK)
        try:
            body = get_zil_brand(slug, mapping.zil_brand_id, request.user.email)
        except ZilUnavailable:
            data["unavailable"] = True
            return Response(data, status=status.HTTP_200_OK)
        if body is not None:
            data["sheet"] = whitelist_sheet(body)
        return Response(data, status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        errors = {}
        people = {}
        for field in OPS_PEOPLE:
            key = f"{field[:-1]}_ids"
            if key not in request.data:
                continue
            member_ids = team_member_ids(mapping.zil_brand_id, request.data.get(key) or [])
            if member_ids is None:
                errors[key] = "Must be on the brand's team"
            else:
                people[field] = member_ids
        responsibles = None
        if "responsibles" in request.data:
            responsibles = clean_responsibles(mapping.zil_brand_id, request.data.get("responsibles") or [])
            if responsibles is None:
                errors["responsibles"] = "Each must be a unit of the brand and someone who works it there"
        covers = None
        if "covers" in request.data:
            covers = clean_covers(mapping.zil_brand_id, request.data.get("covers") or [])
            if covers is None:
                errors["covers"] = "Each must be two people of the brand's team and a period that isn't over"
        links = {}
        for field in OPS_LINKS:
            if field not in request.data:
                continue
            cleaned = clean_links(request.data.get(field) or [])
            if cleaned is None:
                errors[field] = f"Must be at most {MAX_LINKS} http(s) links"
            else:
                links[field] = cleaned
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            ops, _ = ZilBrandOps.objects.select_for_update().get_or_create(zil_brand_id=mapping.zil_brand_id)
            for field, member_ids in people.items():
                getattr(ops, field).set(member_ids)
            for field, cleaned in links.items():
                setattr(ops, field, cleaned)
            ops.save(update_fields=[*links, "updated_at", "updated_by"])
            for unit_id, member_id in (responsibles or {}).items():
                if member_id is None:
                    ZilBrandResponsible.objects.filter(zil_brand_id=mapping.zil_brand_id, workspace_id=unit_id).delete(
                        soft=False
                    )
                else:
                    ZilBrandResponsible.objects.update_or_create(
                        zil_brand_id=mapping.zil_brand_id, workspace_id=unit_id, defaults={"member_id": member_id}
                    )
            if covers is not None:
                ZilBrandCover.objects.filter(zil_brand_id=mapping.zil_brand_id).delete(soft=False)
                for cover in covers:
                    ZilBrandCover.objects.create(zil_brand_id=mapping.zil_brand_id, **cover)
        return Response({"ops": serialize_brand_ops(mapping, ops)}, status=status.HTTP_200_OK)


BRAND_ASSET_FIELDS = ("kind", "label", "url", "externalId", "notes")
ZIL_RELAY_ERRORS = {400, 403, 404, 409}


def relay_brand_asset(request, slug, project_id, method, subpath, json=None):
    """(body, None), or (None, the error response). Zil decides again whether the person may."""
    mapping = brand_mapping(slug, project_id)
    if mapping is None:
        return None, Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
    try:
        if not zil_enabled():
            raise ZilUnavailable()
        code, body = zil_brand_relay(method, mapping.zil_brand_id, subpath, slug, request.user.email, json=json)
    except ZilUnavailable:
        return None, Response({"error": "ZIL_UNAVAILABLE"}, status=status.HTTP_502_BAD_GATEWAY)
    if code in ZIL_RELAY_ERRORS:
        return None, Response({"error": body.get("message") or "ZIL_ERROR"}, status=code)
    if code >= 300:
        return None, Response({"error": "ZIL_UNAVAILABLE"}, status=status.HTTP_502_BAD_GATEWAY)
    return body, None


class ZilProjectBrandAssetsEndpoint(BaseAPIView):
    """POST → add an asset (link, Drive folder, profile…) to the brand, from the "Marca" tab. Zil owns it."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        data = {k: request.data[k] for k in BRAND_ASSET_FIELDS if k in request.data}
        body, error = relay_brand_asset(request, slug, project_id, "POST", "/assets", json=data)
        if error:
            return error
        return Response(_pick(body.get("asset"), LIST_FIELDS["assets"]), status=status.HTTP_201_CREATED)


class ZilProjectBrandAssetDetailEndpoint(BaseAPIView):
    """PATCH / DELETE → change an asset of the brand, or take it off the brand."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id, asset_id):
        if not is_valid_client_id(asset_id):
            return Response({"error": "Invalid asset id"}, status=status.HTTP_400_BAD_REQUEST)
        data = {k: request.data[k] for k in BRAND_ASSET_FIELDS if k in request.data and k != "kind"}
        body, error = relay_brand_asset(request, slug, project_id, "PATCH", f"/assets/{asset_id}", json=data)
        if error:
            return error
        return Response(_pick(body.get("asset"), LIST_FIELDS["assets"]), status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, asset_id):
        if not is_valid_client_id(asset_id):
            return Response({"error": "Invalid asset id"}, status=status.HTTP_400_BAD_REQUEST)
        _, error = relay_brand_asset(request, slug, project_id, "DELETE", f"/assets/{asset_id}")
        if error:
            return error
        return Response(status=status.HTTP_204_NO_CONTENT)


def serialize_portal(mapping, portal):
    """The "Portal del cliente" section of the Marca tab: on/off, its link and the client accounts."""
    from plane.utils.zil_client_portal import access_status, is_paused, just_invited, portal_url
    from plane.utils.zil_portal_activity import last_visits
    from plane.utils.zil_script_check import agent_of, approvers, reviewers_of
    from plane.utils.zil_script_comments import name_of

    who = reviewers_of(mapping.project_id)
    agent, approver = who.agent or agent_of(mapping.project_id), who.approver
    clients = (
        ZilBrandClient.objects.filter(brand_project=mapping, kind=ZilBrandClient.CLIENT_KIND)
        .select_related("user")
        .order_by("email")
    )
    visits = last_visits(mapping.project_id)
    return {
        "enabled": bool(portal and portal.enabled),
        "paused": is_paused(mapping.project, mapping),
        "url": portal_url(str(mapping.project_id)),
        "folder_id": str(portal.pages_folder_id) if portal and portal.pages_folder_id else None,
        # rounds of changes per post and the business days to ask for them from its first review (0: no limit)
        "change_rounds": portal.change_rounds if portal else 1,
        "change_days": portal.change_days if portal else 7,
        "script_review": {
            "agent": {"name": name_of(agent), "on": who.agent is not None} if agent else None,
            "rounds": portal.script_rounds if portal else 2,
            "approver": {"id": str(approver.id), "name": name_of(approver)} if approver else None,
            "people": [
                {"id": str(person.id), "display_name": name_of(person), "avatar_url": person.avatar_url or ""}
                for person in approvers(mapping.project_id)
            ],
        },
        "clients": [
            {
                "id": str(client.id),
                "email": client.email,
                "status": access_status(client),
                "just_invited": just_invited(client),
                "has_account": client.user_id is not None,
                "invited_at": client.invited_at,
                "last_login": client.user.last_login_time if client.user_id else None,
                # the last time they were in the portal (a session lasts weeks, so not their last login)
                "last_visit": visits.get(client.user_id) if client.user_id else None,
            }
            for client in clients
        ],
    }


class ZilProjectPortalEndpoint(BaseAPIView):
    """The brand's client portal, from the Marca tab.

    GET → on/off, link, the "Cliente" folder and the client accounts (they come from Zil Workspace).
    PATCH {enabled?, change_rounds?, change_days?, script_review?} → turn it on (every client never invited gets the
    invitation) or off; the rounds of changes per post and the business days to ask for them (0: no limit);
    `script_review` {agent?: bool, rounds?, approver?: member id | null}: who reads the scripts before they are sent.
    """

    def _reviewers(self, project_id, data):
        """The fields of the portal a `script_review` changes, or None when it says something that can't be."""
        from plane.utils.zil_script_check import MAX_ROUNDS, agent_of, can_approve, reviewers_of
        from plane.utils.zil_script_comments import uuid_of

        if not isinstance(data, dict):
            return None
        fields = {}
        if "agent" in data:
            if not isinstance(data["agent"], bool):
                return None
            agent = (reviewers_of(project_id).agent or agent_of(project_id)) if data["agent"] else None
            if data["agent"] and agent is None:
                return None
            fields["script_agent_id"] = agent.id if agent else None
        if "rounds" in data:
            if type(data["rounds"]) is not int or not 1 <= data["rounds"] <= MAX_ROUNDS:
                return None
            fields["script_rounds"] = data["rounds"]
        if "approver" in data:
            member = uuid_of(data["approver"]) if data["approver"] is not None else None
            if data["approver"] is not None and (member is None or not can_approve(project_id, member)):
                return None
            fields["script_approver_id"] = member
        return fields

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        from plane.db.models import ZilClientPortal

        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        portal = ZilClientPortal.objects.filter(project_id=project_id).first()
        return Response(serialize_portal(mapping, portal), status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id):
        from plane.utils.zil_client_portal import invite_pending, open_missing_windows, seed_brand_content
        from plane.utils.zil_script_check import reviewers_changed, reviewers_of

        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        reviewers_before = reviewers_of(project_id)
        enabled = request.data.get("enabled")
        if enabled is not None and not isinstance(enabled, bool):
            return Response({"enabled": "Must be true or false"}, status=status.HTTP_400_BAD_REQUEST)
        limits = {}
        for field, top in (("change_rounds", 20), ("change_days", 60)):
            if field in request.data:
                value = request.data.get(field)
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= top:
                    return Response({field: f"A whole number from 0 to {top}"}, status=status.HTTP_400_BAD_REQUEST)
                limits[field] = value
        if "script_review" in request.data:
            reviewers = self._reviewers(project_id, request.data["script_review"])
            if reviewers is None:
                return Response(
                    {"script_review": "agent on or off, 1 to 5 rounds and someone on the brand's team"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            limits.update(reviewers)
        if enabled is None and not limits:
            return Response({"enabled": "Nothing to change"}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            portal = seed_brand_content(mapping.project, request.user)
            changed = [field for field, value in limits.items() if getattr(portal, field) != value]
            for field in changed:
                setattr(portal, field, limits[field])
            if enabled is not None and portal.enabled != enabled:
                portal.enabled = enabled
                changed.append("enabled")
            if changed:
                portal.save(update_fields=[*changed, "updated_at"])
        if {"script_agent_id", "script_approver_id"} & set(changed):
            reviewers_changed(mapping.project, reviewers_before, request.user)
        if enabled:
            open_missing_windows(mapping.project, request.user)
            invite_pending(portal)
        return Response(serialize_portal(mapping, portal), status=status.HTTP_200_OK)


def _as_shared(issue):
    """What sharing changes in an item (it may have assigned the sharer): the list shows it without a reload."""
    from plane.db.models import IssueAssignee
    from plane.utils.zil_client_portal import _label_ids

    assignees = IssueAssignee.objects.filter(issue_id=issue.id).values_list("assignee_id", flat=True)
    return {"label_ids": _label_ids(issue.id), "assignee_ids": [str(pk) for pk in assignees]}


class ZilProjectPublishEndpoint(BaseAPIView):
    """Share several posts with the brand's clients at once ("Compartir con el cliente", on the Marca tab and
    on the calendar).

    GET → {"posts": [...]}: the posts the client sees (`published_at`: since when) and the ones still in
    the works that they don't, and whether each has a video or an image to show; "clients", the emails that hear
    of a month's calendar, and "told", {"2027-01": when they last did}. POST {issue_ids, notify?: "2027-01"} →
    shares the chosen ones (the client sees them from then on, their window for changes opens) and,
    with `notify`, emails them about that month's calendar (alone, it only emails) → {"published": n, "posts":
    {id: {"label_ids", "assignee_ids"}}, "notified": how many clients}.
    """

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        from django.db.models import Q

        from plane.db.models import Issue, ZilClientPortal, ZilPostReview
        from plane.utils.zil_client_portal import _clients_of, has_copy, media_issue_ids, visible_issues
        from plane.utils.zil_scripts import approved_copies

        mapping = brand_mapping(slug, project_id)
        portal = ZilClientPortal.objects.filter(project_id=project_id).first()
        if mapping is None or portal is None:
            return Response({"error": "Not a brand portal"}, status=status.HTTP_404_NOT_FOUND)
        shared = set(visible_issues(mapping.project).values_list("id", flat=True))
        issues = list(
            # a shoot isn't a post; what is out or cancelled is shared from the post itself
            Issue.issue_objects.filter(project=mapping.project)
            .filter(Q(pk__in=shared) | (~Q(state__group__in=("completed", "cancelled")) & Q(zil_shoot__isnull=True)))
            .select_related("state")
            .order_by("target_date", "target_time", "sequence_id")[:500]
        )
        ids = [issue.id for issue in issues]
        published = dict(ZilPostReview.objects.filter(issue_id__in=ids).values_list("issue_id", "started_at"))
        with_media = media_issue_ids(ids)
        with_copy = approved_copies(ids)
        return Response(
            {
                "posts": [
                    {
                        "id": str(issue.id),
                        "name": issue.name,
                        "sequence_id": issue.sequence_id,
                        "target_date": issue.target_date,
                        "target_time": issue.target_time.strftime("%H:%M") if issue.target_time else None,
                        "state": issue.state.name if issue.state else None,
                        "state_color": issue.state.color if issue.state else None,
                        "has_media": issue.id in with_media,
                        # the description, or the copy of the script they approved, is what they read under the video
                        "has_copy": has_copy(issue.description_html) or issue.id in with_copy,
                        "published_at": published.get(issue.id, issue.updated_at) if issue.id in shared else None,
                    }
                    for issue in issues
                ],
                "clients": sorted(_clients_of(mapping)),
                "told": {month: told["at"] for month, told in portal.told_months.items()},
            },
            status=status.HTTP_200_OK,
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        from datetime import datetime

        from plane.db.models import ZilClientPortal
        from plane.utils.zil_client_email import tell_month
        from plane.utils.zil_client_portal import _clients_of, is_paused, share_posts

        mapping = brand_mapping(slug, project_id)
        portal = ZilClientPortal.objects.filter(project_id=project_id).select_related("project__workspace").first()
        if mapping is None or portal is None:
            return Response({"error": "Not a brand portal"}, status=status.HTTP_404_NOT_FOUND)
        if not portal.enabled:
            return Response({"error": "Turn the portal on first"}, status=status.HTTP_409_CONFLICT)
        month = request.data.get("notify")
        if month is not None:
            try:
                month = datetime.strptime(str(month), "%Y-%m").date()
            except ValueError:
                return Response({"notify": "Unknown month"}, status=status.HTTP_400_BAD_REQUEST)
        raw = request.data.get("issue_ids")
        if not isinstance(raw, list) or not (raw or month) or len(raw) > 200:
            return Response({"issue_ids": "Pick the posts to publish"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            issue_ids = [uuid.UUID(str(value)) for value in raw]
        except ValueError:
            return Response({"issue_ids": "Unknown posts"}, status=status.HTTP_400_BAD_REQUEST)
        fresh = share_posts(portal, issue_ids, request.user) if issue_ids else []
        notified = tell_month(mapping, month) if month and not is_paused(mapping.project, mapping) else []
        portal.refresh_from_db(fields=["told_months"])
        # they had already been told of the month as it is
        unchanged = bool(month and not notified and f"{month:%Y-%m}" in portal.told_months and _clients_of(mapping))
        return Response(
            {
                "published": len(fresh),
                "posts": {str(issue.id): _as_shared(issue) for issue in fresh},
                "notified": len(notified),
                "unchanged": unchanged,
            },
            status=status.HTTP_200_OK,
        )


class ZilProjectPostShareEndpoint(BaseAPIView):
    """Share one post with the client, or stop sharing it ("Compartir con el cliente" on the post). Its
    state has no say in it and doesn't change.

    GET → {"shared", "portal_enabled", "gaps", "change_rounds", "change_days"}: `gaps` (media, copy,
    time) are what the post lacks, as warnings.
    POST → shares it (no email: that is the whole calendar's; repeating it changes nothing).
    DELETE → the client stops seeing it, with no email. Both → {"shared", "label_ids", "assignee_ids"}.
    """

    def _context(self, slug, project_id, issue_id):
        from plane.db.models import Issue, ZilClientPortal

        mapping = brand_mapping(slug, project_id)
        portal = ZilClientPortal.objects.filter(project_id=project_id).select_related("project").first()
        issue = Issue.issue_objects.filter(pk=issue_id, project_id=project_id).first()
        if mapping is None or portal is None or issue is None:
            return None
        return mapping, portal, issue

    @staticmethod
    def _answer(issue):
        from plane.utils.zil_client_portal import is_visible

        return Response({"shared": is_visible(issue), **_as_shared(issue)}, status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, issue_id):
        from plane.utils.zil_client_portal import is_visible, post_gaps

        context = self._context(slug, project_id, issue_id)
        if context is None:
            return Response({"error": "Not a brand post"}, status=status.HTTP_404_NOT_FOUND)
        _, portal, issue = context
        shared = is_visible(issue)
        pending = portal.enabled and not shared
        return Response(
            {
                "shared": shared,
                "portal_enabled": portal.enabled,
                "gaps": post_gaps(issue) if pending else [],
                "change_rounds": portal.change_rounds,
                "change_days": portal.change_days,
            },
            status=status.HTTP_200_OK,
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, issue_id):
        from plane.utils.zil_client_portal import share_posts

        context = self._context(slug, project_id, issue_id)
        if context is None:
            return Response({"error": "Not a brand post"}, status=status.HTTP_404_NOT_FOUND)
        _, portal, issue = context
        if not portal.enabled:
            return Response({"error": "Turn the portal on first"}, status=status.HTTP_409_CONFLICT)
        share_posts(portal, [issue.id], request.user)
        return self._answer(issue)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, issue_id):
        from plane.utils.zil_client_portal import stop_sharing

        context = self._context(slug, project_id, issue_id)
        if context is None:
            return Response({"error": "Not a brand post"}, status=status.HTTP_404_NOT_FOUND)
        stop_sharing(context[2], request.user)
        return self._answer(context[2])


class ZilProjectVideoAlertsEndpoint(BaseAPIView):
    """GET → {"issues": {issue_id: [{link_id, title, url}]}}: the work items whose Drive video the
    brand's clients can't open (Ops' calendar marks them; the client reads "being processed")."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id):
        from plane.db.models import IssueLink

        if brand_mapping(slug, project_id) is None:
            return Response({"issues": {}}, status=status.HTTP_200_OK)
        rows = IssueLink.objects.filter(
            project_id=project_id,
            metadata__zil_drive__status="broken",
            issue__deleted_at__isnull=True,
            issue__archived_at__isnull=True,
        ).values("id", "issue_id", "title", "url")[:500]
        issues = {}
        for row in rows:
            issues.setdefault(str(row["issue_id"]), []).append(
                {"link_id": str(row["id"]), "title": row["title"] or row["url"], "url": row["url"]}
            )
        return Response({"issues": issues}, status=status.HTTP_200_OK)


class ZilProjectPostActivityEndpoint(BaseAPIView):
    """GET → {"activity": …}: what the brand's clients did on a post published to them, for its work
    item (who opened it and when, how much of each video they watched, who approved it); null when
    it isn't a brand's post published to its clients."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, issue_id):
        from plane.db.models import Issue
        from plane.utils.zil_portal_activity import post_activity

        if brand_mapping(slug, project_id) is None:
            return Response({"activity": None}, status=status.HTTP_200_OK)
        issue = Issue.issue_objects.filter(project_id=project_id, pk=issue_id).select_related("zil_review").first()
        if issue is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"activity": post_activity(issue)}, status=status.HTTP_200_OK)


class ZilProjectPortalInviteEndpoint(BaseAPIView):
    """POST → send a client a new invitation link (the previous one stops working)."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, client_id):
        from plane.db.models import ZilClientPortal
        from plane.utils.zil_client_portal import invite_client, just_invited

        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        client = ZilBrandClient.objects.filter(
            brand_project=mapping, pk=client_id, kind=ZilBrandClient.CLIENT_KIND
        ).first()
        if client is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if not just_invited(client) and not invite_client(client):
            return Response(
                {"error": "The portal is off or paused, or the client has no account"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        portal = ZilClientPortal.objects.filter(project_id=project_id).first()
        return Response(serialize_portal(mapping, portal), status=status.HTTP_200_OK)


ZIL_UNAVAILABLE = {"error": "Zil Workspace is not available right now"}


def _relay_result(code, body, ok_body):
    """Zil's answer for the invite/revoke relays: `ok_body` on 2xx, 400/403/404 passed through."""
    if 200 <= code < 300:
        return Response(ok_body, status=status.HTTP_200_OK)
    if code in (400, 403, 404):
        return Response({"error": body.get("message") or body.get("error") or "Rejected by Zil Workspace"}, status=code)
    return Response(ZIL_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class ZilProjectClientAccessEndpoint(BaseAPIView):
    """Invite brand clients to the portal from the Marca tab, relayed to Zil Workspace (the source of
    truth: it re-pushes the roster to Ops, which creates the account and sends the invitation).

    GET → {can_manage, invites, contacts}; can_manage is false when Zil says this person can't manage
    the brand's client access. POST {email, name?} → {invite}.
    """

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        try:
            code, body = list_brand_client_access(slug, mapping.zil_brand_id, request.user.email)
        except ZilUnavailable:
            return Response(ZIL_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if code == status.HTTP_403_FORBIDDEN:
            return Response({"can_manage": False, "invites": [], "contacts": []}, status=status.HTTP_200_OK)
        if code == status.HTTP_404_NOT_FOUND:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if code != status.HTTP_200_OK:
            return Response(ZIL_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(
            {
                "can_manage": True,
                "invites": body.get("invites") or [],
                "contacts": body.get("contacts") or [],
            },
            status=status.HTTP_200_OK,
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        email = request.data.get("email")
        name = request.data.get("name")
        if not isinstance(email, str) or not email.strip():
            return Response({"error": "Email is required"}, status=status.HTTP_400_BAD_REQUEST)
        if name is not None and not isinstance(name, str):
            return Response({"error": "Name must be text"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            code, body = invite_brand_client(
                slug, mapping.zil_brand_id, request.user.email, email.strip(), (name or "").strip()[:200] or None
            )
        except ZilUnavailable:
            return Response(ZIL_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return _relay_result(code, body, {"invite": body.get("invite")})


class ZilProjectClientAccessDetailEndpoint(BaseAPIView):
    """DELETE → remove a client's access (their Zil invite id); Zil then drops them from the portal."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, invite_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)
        if not OBJECT_ID_RE.match(invite_id):
            return Response({"error": "Invalid invite id"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            code, body = revoke_brand_client(slug, mapping.zil_brand_id, request.user.email, invite_id)
        except ZilUnavailable:
            return Response(ZIL_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return _relay_result(code, body, {"success": True})


def serialize_page_comment(comment):
    """A page comment in the shape Ops' comment components read (TIssueComment), always external."""
    actor = comment.actor
    return {
        "id": str(comment.id),
        "workspace": str(comment.workspace_id),
        "project": str(comment.project_id),
        "issue": str(comment.page_id),
        "actor": str(comment.actor_id),
        "actor_detail": {
            "id": str(actor.id),
            "display_name": actor.display_name,
            "first_name": actor.first_name,
            "last_name": actor.last_name,
            "avatar_url": actor.avatar_url,
            "is_bot": actor.is_bot,
        },
        "comment_html": comment.comment_html,
        "comment_stripped": comment.comment_stripped,
        "created_at": comment.created_at,
        "updated_at": comment.updated_at,
        "edited_at": comment.edited_at,
        "created_by": str(comment.created_by_id) if comment.created_by_id else None,
        "access": "EXTERNAL",
        "attachments": [],
        "comment_reactions": [],
    }


def client_folder_page(slug, project_id, page_id):
    """The page when it is inside its brand project's "Cliente" folder, else None."""
    from plane.db.models import Page
    from plane.utils.zil_client_portal import is_in_client_folder

    page = Page.objects.filter(
        pk=page_id,
        workspace__slug=slug,
        project_pages__project_id=project_id,
        project_pages__deleted_at__isnull=True,
    ).first()
    return page if page is not None and is_in_client_folder(page) else None


class ZilPageClientCommentsEndpoint(BaseAPIView):
    """The conversation with the brand's clients on a page of the "Cliente" folder (the client sees it
    in the portal). GET → the comments. POST {comment_html} → the team's answer (the client gets an
    email). PATCH / DELETE on one → only its author."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id, page_id):
        from plane.db.models import ZilPageComment

        page = client_folder_page(slug, project_id, page_id)
        if page is None:
            return Response({"error": "Not a page of the client folder"}, status=status.HTTP_404_NOT_FOUND)
        comments = ZilPageComment.objects.filter(page=page).select_related("actor").order_by("created_at")
        return Response([serialize_page_comment(c) for c in comments], status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, page_id):
        from plane.db.models import ZilPageComment
        from plane.utils.content_validator import validate_html_content
        from plane.utils.zil_client_portal import notify_page_comment

        page = client_folder_page(slug, project_id, page_id)
        if page is None:
            return Response({"error": "Not a page of the client folder"}, status=status.HTTP_404_NOT_FOUND)
        html = str(request.data.get("comment_html") or "").strip()
        is_valid, error, sanitized = validate_html_content(html)
        if not is_valid or not html or html == "<p></p>":
            return Response({"comment_html": error or "Write a comment"}, status=status.HTTP_400_BAD_REQUEST)
        comment = ZilPageComment(
            page=page,
            project_id=project_id,
            workspace_id=page.workspace_id,
            actor=request.user,
            comment_html=sanitized or html,
        )
        comment.save(created_by_id=request.user.id)
        transaction.on_commit(lambda: notify_page_comment(page, comment, request.user))
        return Response(serialize_page_comment(comment), status=status.HTTP_201_CREATED)


class ZilPageClientCommentDetailEndpoint(BaseAPIView):
    """PATCH {comment_html} / DELETE one comment of the client conversation: only its author."""

    def _comment(self, request, slug, project_id, page_id, pk):
        from plane.db.models import ZilPageComment

        if client_folder_page(slug, project_id, page_id) is None:
            return None
        return ZilPageComment.objects.filter(pk=pk, page_id=page_id, actor=request.user).first()

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id, page_id, pk):
        from django.utils import timezone

        from plane.utils.content_validator import validate_html_content

        comment = self._comment(request, slug, project_id, page_id, pk)
        if comment is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        html = str(request.data.get("comment_html") or "").strip()
        is_valid, error, sanitized = validate_html_content(html)
        if not is_valid or not html:
            return Response({"comment_html": error or "Write a comment"}, status=status.HTTP_400_BAD_REQUEST)
        comment.comment_html = sanitized or html
        comment.edited_at = timezone.now()
        comment.save(update_fields=["comment_html", "comment_stripped", "edited_at", "updated_at"])
        return Response(serialize_page_comment(comment), status=status.HTTP_200_OK)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, page_id, pk):
        comment = self._comment(request, slug, project_id, page_id, pk)
        if comment is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        comment.delete(soft=False)
        return Response(status=status.HTTP_204_NO_CONTENT)
