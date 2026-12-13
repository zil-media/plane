# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.views.project.zil_brand import serialize_brand_ops
from plane.authentication.views.zil_sync import ZilServiceView
from plane.db.models import ZilBrandOps, ZilBrandProject, ZilBrandResponsible
from plane.utils.exception_logger import log_exception


class ZilBrandPeopleEndpoint(ZilServiceView):
    """Who answers for each brand, as the "Marca" tab shows it: the Responsable of each unit and the CMs a cargo.

    GET → {brands: [{brand_id, responsibles: [{workspace_slug, business_unit, email}], community_managers: [email]}]},
    only the brands where someone is loaded and still works the brand (a unit with nobody, or with
    someone who left the brand there, is left out, as the tab leaves it empty). Read-only: Zil's
    Relaciones page reads it to say who is responsible for each client.
    """

    def get(self, request):
        try:
            brand_ids = set(ZilBrandResponsible.objects.values_list("zil_brand_id", flat=True))
            brand_ids |= set(
                ZilBrandOps.objects.filter(community_managers__isnull=False).values_list("zil_brand_id", flat=True)
            )
            brands = []
            for brand_id in sorted(brand_ids):
                mapping = (
                    ZilBrandProject.objects.filter(
                        zil_brand_id=brand_id,
                        kind=ZilBrandProject.BRAND_KIND,
                        project__deleted_at__isnull=True,
                        project__archived_at__isnull=True,
                        workspace__deleted_at__isnull=True,
                    )
                    .select_related("workspace")
                    .first()
                )
                if mapping is None:
                    continue
                ops = serialize_brand_ops(mapping)
                email = {person["id"]: person["email"] for person in ops["team"]}
                slugs = {
                    str(workspace_id): slug
                    for workspace_id, slug in ZilBrandProject.objects.filter(
                        zil_brand_id=brand_id, kind=ZilBrandProject.BRAND_KIND
                    ).values_list("workspace_id", "workspace__slug")
                }
                responsibles = [
                    {
                        "workspace_slug": slugs.get(unit["workspace_id"]),
                        "business_unit": unit["business_unit"],
                        "email": email[unit["member_id"]],
                    }
                    for unit in ops["responsibles"]
                    if unit["member_id"] in email
                ]
                cms = [email[pk] for pk in ops["community_manager_ids"] if pk in email]
                if responsibles or cms:
                    brands.append({"brand_id": brand_id, "responsibles": responsibles, "community_managers": cms})
            return Response({"brands": brands}, status=status.HTTP_200_OK)
        except Exception as e:
            log_exception(e)
            return Response({"error": "brand_people_failed"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
