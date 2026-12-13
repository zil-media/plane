# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from unittest import mock

import pytest
import requests
from rest_framework.test import APIClient

from plane.db.models import Project, ProjectMember, User, WorkspaceMember, ZilBrandProject

BRAND = "0123456789abcdef0123c001"
INVITE = "0123456789abcdef0123d001"
LONG_EMAIL = "maria.fernanda.rodriguez@misionesdecosolutions.com.ar"
LONG_NAME = "Maria Fernanda Rodriguez de la Vega Sosa"
REQUEST = "plane.utils.zil_client.requests.request"


class FakeResponse:
    def __init__(self, code, body=None):
        self.status_code = code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def invite_row(email=LONG_EMAIL, name=LONG_NAME):
    return {
        "id": INVITE,
        "email": email,
        "name": name,
        "invitedAt": "2026-12-01T10:00:00Z",
        "opsStatus": "invited",
        "opsInvitedAt": "2026-12-01T10:05:00Z",
        "opsLastLogin": None,
    }


@pytest.fixture(autouse=True)
def zil_env():
    with mock.patch.dict("os.environ", {"ZIL_SERVICE_SECRET": "secret", "ZIL_BASE_URL": "https://zil.test"}):
        yield


@pytest.fixture
def brand(workspace, create_user):
    project = Project.objects.create(name="Misiones de Cosolu Marca", identifier="MDC", workspace=workspace)
    ZilBrandProject.objects.create(
        workspace=workspace, project=project, zil_brand_id=BRAND, kind=ZilBrandProject.BRAND_KIND
    )
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


def url(project, suffix=""):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/zil-portal/client-access/{suffix}"


def as_user(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.contract
class TestClientAccess:
    @pytest.mark.django_db
    def test_list_relays_to_zil_as_the_actor(self, brand, create_user):
        body = {
            "invites": [invite_row()],
            "contacts": [{"email": LONG_EMAIL, "name": LONG_NAME, "roles": ["primary", "billing"]}],
        }
        with mock.patch(REQUEST, return_value=FakeResponse(200, body)) as call:
            response = as_user(create_user).get(url(brand))

        assert response.status_code == 200
        assert response.json() == {"can_manage": True, **body}
        args, kwargs = call.call_args
        assert args == ("GET", f"https://zil.test/api/sso/brands/{BRAND}/client-access")
        assert kwargs["params"] == {"workspaceSlug": brand.workspace.slug, "actor": create_user.email}
        assert kwargs["headers"] == {"X-Zil-Service-Key": "secret"}

    @pytest.mark.django_db
    def test_list_when_zil_says_403_hides_the_controls(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(403, {"error": "forbidden"})):
            response = as_user(create_user).get(url(brand))

        assert response.status_code == 200
        assert response.json() == {"can_manage": False, "invites": [], "contacts": []}

    @pytest.mark.django_db
    def test_list_when_zil_does_not_see_the_brand_is_404(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(404, {"error": "not found"})):
            assert as_user(create_user).get(url(brand)).status_code == 404

    @pytest.mark.django_db
    def test_invite_sends_email_and_name(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(200, {"invite": invite_row()})) as call:
            response = as_user(create_user).post(
                url(brand), {"email": f"  {LONG_EMAIL} ", "name": LONG_NAME}, format="json"
            )

        assert response.status_code == 200
        assert response.json() == {"invite": invite_row()}
        args, kwargs = call.call_args
        assert args == ("POST", f"https://zil.test/api/sso/brands/{BRAND}/client-access")
        assert kwargs["json"] == {"email": LONG_EMAIL, "name": LONG_NAME}
        assert kwargs["params"]["actor"] == create_user.email

    @pytest.mark.django_db
    def test_invite_without_name_sends_only_the_email(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(200, {"invite": invite_row()})) as call:
            as_user(create_user).post(url(brand), {"email": LONG_EMAIL}, format="json")

        assert call.call_args.kwargs["json"] == {"email": LONG_EMAIL}

    @pytest.mark.django_db
    def test_invalid_email_from_zil_passes_through_as_400(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(400, {"message": "El email no es válido"})):
            response = as_user(create_user).post(url(brand), {"email": "maria.fernanda.rodriguez@"}, format="json")

        assert response.status_code == 400
        assert response.json() == {"error": "El email no es válido"}  # Zil answers {message}

    @pytest.mark.django_db
    def test_missing_email_is_400_without_calling_zil(self, brand, create_user):
        with mock.patch(REQUEST) as call:
            response = as_user(create_user).post(url(brand), {"name": LONG_NAME}, format="json")

        assert response.status_code == 400
        call.assert_not_called()

    @pytest.mark.django_db
    def test_invite_403_and_404_pass_through(self, brand, create_user):
        for code in (403, 404):
            with mock.patch(REQUEST, return_value=FakeResponse(code, {"error": "no"})):
                assert as_user(create_user).post(url(brand), {"email": LONG_EMAIL}, format="json").status_code == code

    @pytest.mark.django_db
    def test_revoke_relays_the_invite_id(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(200, {"success": True})) as call:
            response = as_user(create_user).delete(url(brand, f"{INVITE}/"))

        assert response.status_code == 200
        assert response.json() == {"success": True}
        args, kwargs = call.call_args
        assert args == ("DELETE", f"https://zil.test/api/sso/brands/{BRAND}/client-access/{INVITE}")
        assert kwargs["params"]["actor"] == create_user.email

    @pytest.mark.django_db
    def test_revoke_with_a_bad_invite_id_is_400_without_calling_zil(self, brand, create_user):
        with mock.patch(REQUEST) as call:
            response = as_user(create_user).delete(url(brand, "not-an-object-id/"))

        assert response.status_code == 400
        call.assert_not_called()

    @pytest.mark.django_db
    def test_revoke_of_an_invite_zil_does_not_see_is_404(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(404, {"error": "not found"})):
            assert as_user(create_user).delete(url(brand, f"{INVITE}/")).status_code == 404

    @pytest.mark.django_db
    def test_revoke_403_passes_through(self, brand, create_user):
        with mock.patch(REQUEST, return_value=FakeResponse(403, {"error": "forbidden"})):
            assert as_user(create_user).delete(url(brand, f"{INVITE}/")).status_code == 403

    @pytest.mark.django_db
    def test_a_project_that_is_not_a_brand_is_404_everywhere(self, workspace, create_user):
        project = Project.objects.create(name="Interno", identifier="INT", workspace=workspace)
        ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)

        with mock.patch(REQUEST) as call:
            client = as_user(create_user)
            assert client.get(url(project)).status_code == 404
            assert client.post(url(project), {"email": LONG_EMAIL}, format="json").status_code == 404
            assert client.delete(url(project, f"{INVITE}/")).status_code == 404
        call.assert_not_called()

    @pytest.mark.django_db
    @pytest.mark.parametrize("failure", ["network", "5xx"])
    def test_zil_down_is_503(self, brand, create_user, failure):
        side = (
            {"side_effect": requests.ConnectionError("down")}
            if failure == "network"
            else {"return_value": FakeResponse(502, {})}
        )
        client = as_user(create_user)
        with mock.patch(REQUEST, **side):
            assert client.get(url(brand)).status_code == 503
            assert client.post(url(brand), {"email": LONG_EMAIL}, format="json").status_code == 503
            assert client.delete(url(brand, f"{INVITE}/")).status_code == 503

    @pytest.mark.django_db
    def test_a_project_guest_cannot_use_it(self, brand, workspace):
        guest = User.objects.create(
            email="invitado.externo.largo@misionesdecosolutions.com.ar", username="invitado.externo.largo"
        )
        WorkspaceMember.objects.create(workspace=workspace, member=guest, role=5)
        ProjectMember.objects.create(project=brand, member=guest, workspace=workspace, role=5)

        with mock.patch(REQUEST) as call:
            client = as_user(guest)
            assert client.get(url(brand)).status_code == 403
            assert client.post(url(brand), {"email": LONG_EMAIL}, format="json").status_code == 403
            assert client.delete(url(brand, f"{INVITE}/")).status_code == 403
        call.assert_not_called()
