# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from unittest import mock

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.authentication.utils.zil_provisioning import _upsert_membership
from plane.db.models import User, WorkspaceMember

ZIL_ENV = {"ZIL_SERVICE_SECRET": "secret"}


@pytest.fixture(autouse=True)
def service_key():
    with mock.patch.dict("os.environ", ZIL_ENV):
        yield


def post(path, body):
    client = APIClient()
    client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
    response = client.post(path, body, format="json")
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data


def staff(workspace, email="nuevo@meraki.test", **extra):
    return {
        "email": email,
        "name": "Nuevo Editor",
        "role": "operativo",
        "workspaces": [{"slug": workspace.slug, "name": workspace.name, "role": "operativo"}],
        "authoritative": True,
        **extra,
    }


@pytest.mark.contract
class TestStaffStandIn:
    @pytest.mark.django_db
    def test_user_sync_gives_staff_who_never_signed_in_their_workspaces(self, workspace):
        response = post("/api/zil/sync/user/", staff(workspace, email="Nuevo@Meraki.test"))

        assert response["status"] == "synced"
        nuevo = User.objects.get(email="nuevo@meraki.test")
        assert nuevo.is_active and not nuevo.is_bot and nuevo.is_password_autoset
        assert nuevo.last_login_time is None and nuevo.last_logout_time is None
        assert (nuevo.first_name, nuevo.last_name) == ("Nuevo", "Editor")
        assert WorkspaceMember.objects.get(workspace=workspace, member=nuevo, role=15).is_active
        assert nuevo.profile.is_onboarded and nuevo.profile.last_workspace_id == workspace.id

    @pytest.mark.django_db
    def test_the_nightly_reconcile_gives_them_their_workspaces_once(self, workspace):
        body = {"workspaces": [], "users": [staff(workspace)]}
        first = post("/api/zil/sync/reconcile/", body)
        second = post("/api/zil/sync/reconcile/", body)

        assert first["users"]["provisioned"] == 1 and first["users"]["synced"] == 1
        assert second["users"]["provisioned"] == 0 and second["users"]["synced"] == 1
        assert User.objects.filter(email="nuevo@meraki.test").count() == 1
        assert WorkspaceMember.objects.filter(workspace=workspace, member__email="nuevo@meraki.test").count() == 1

    @pytest.mark.django_db
    def test_no_account_without_workspaces_or_when_suspended(self, workspace):
        response = post(
            "/api/zil/sync/reconcile/",
            {
                "workspaces": [],
                "users": [
                    staff(workspace, email="sinbu@meraki.test", workspaces=[]),
                    staff(workspace, email="suspendido@meraki.test", suspended=True),
                ],
            },
        )
        skipped = post("/api/zil/sync/user/", staff(workspace, email="otro@meraki.test", workspaces=[]))

        assert response["users"]["provisioned"] == 0 and response["users"]["skipped"] == 2
        assert skipped["status"] == "skipped"
        assert not User.objects.filter(email__endswith="@meraki.test").exists()

    @pytest.mark.django_db
    def test_a_bot_with_that_email_gets_no_account_nor_workspace(self, workspace):
        User.objects.create(email="bot@meraki.test", username="bot", is_bot=True)

        post("/api/zil/sync/user/", staff(workspace, email="bot@meraki.test"))
        response = post(
            "/api/zil/sync/reconcile/", {"workspaces": [], "users": [staff(workspace, email="bot@meraki.test")]}
        )

        assert response["users"]["provisioned"] == 0
        assert User.objects.filter(email="bot@meraki.test").count() == 1
        assert not WorkspaceMember.objects.filter(workspace=workspace, member__email="bot@meraki.test").exists()

    @pytest.mark.django_db
    @pytest.mark.parametrize("nightly", [False, True])
    def test_suspended_and_back_before_signing_in_they_can_enter(self, workspace, nightly):
        def sync(**extra):
            user = staff(workspace, **extra)
            if nightly:
                return post("/api/zil/sync/reconcile/", {"workspaces": [], "users": [user]})
            return post("/api/zil/sync/user/", user)

        sync()
        sync(suspended=True)
        nuevo = User.objects.get(email="nuevo@meraki.test")
        assert not nuevo.is_active
        sync()
        nuevo.refresh_from_db()
        assert nuevo.is_active and nuevo.last_logout_time is None
        assert WorkspaceMember.objects.get(workspace=workspace, member=nuevo).is_active

    @pytest.mark.django_db
    def test_an_account_somebody_used_is_not_reopened(self, workspace):
        post("/api/zil/sync/user/", staff(workspace))
        User.objects.filter(email="nuevo@meraki.test").update(last_login_time=timezone.now())
        post("/api/zil/sync/user/", staff(workspace, suspended=True))
        post("/api/zil/sync/user/", staff(workspace))
        assert not User.objects.get(email="nuevo@meraki.test").is_active

    @pytest.mark.django_db(transaction=True)
    def test_losing_the_race_for_a_membership_keeps_the_workspace(self, workspace):
        nuevo = User.objects.create(email="nuevo@meraki.test", username="nuevo")
        WorkspaceMember.objects.create(workspace=workspace, member=nuevo, role=5)
        real, asked = WorkspaceMember.objects.filter, []

        def late(*args, **kwargs):
            asked.append(kwargs)
            # the other sync's row isn't there yet the first time it looks
            return real(*args, **kwargs) if len(asked) > 1 else WorkspaceMember.objects.none()

        with mock.patch.object(WorkspaceMember.objects, "filter", side_effect=late), transaction.atomic():
            member = _upsert_membership(workspace, nuevo, 15)
        assert member.role == 15
