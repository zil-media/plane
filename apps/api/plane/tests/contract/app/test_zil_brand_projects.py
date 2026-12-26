# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.authentication.utils.zil_provisioning import provision_user_workspaces
from plane.db.models import (
    BotTypeEnum,
    Project,
    ProjectIdentifier,
    ProjectMember,
    State,
    User,
    Workspace,
    WorkspaceMember,
    ZilBrandClient,
    ZilBrandMember,
    ZilBrandProject,
    ZilBrandRoster,
)
from plane.utils.zil_brand_projects import save_brand_member

KFC = "0123456789abcdef0123a001"
WENDYS = "0123456789abcdef0123a002"
SANTO_A = "0123456789abcdef0123a003"
SANTO_B = "0123456789abcdef0123a004"
EXTRA = ["0123456789abcdef0123b%03d" % n for n in range(10)]
ZIL_ENV = {"ZIL_SERVICE_SECRET": "secret"}


@pytest.fixture(autouse=True)
def service_key():
    with mock.patch.dict("os.environ", ZIL_ENV):
        yield


def push(workspace, brands, authoritative=True, computed_at=None, **extra):
    client = APIClient()
    client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
    body = {"workspace_slug": workspace.slug, "brands": brands, "authoritative": authoritative, **extra}
    if computed_at is not None:
        body["computed_at"] = computed_at.isoformat()
    response = client.post("/api/zil/sync/brand-projects/", body, format="json")
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data


def brand(brand_id, name, members=None, status_="active", members_authoritative=True, color="#E2231A"):
    return {
        "brandId": brand_id,
        "name": name,
        "logo": f"https://zil.test/logos/{brand_id}.png",
        "color": color,
        "status": status_,
        "members": members or [],
        "membersAuthoritative": members_authoritative,
    }


def project_of(brand_id):
    return ZilBrandProject.objects.select_related("project").get(zil_brand_id=brand_id).project


def project_of_in(workspace, brand_id):
    return ZilBrandProject.objects.select_related("project").get(workspace=workspace, zil_brand_id=brand_id).project


def make_user(workspace, email, role=15, **fields):
    user = User.objects.create(email=email, username=email.split("@")[0], **fields)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    return user


def active_member_ids(project):
    return set(ProjectMember.objects.filter(project=project, is_active=True).values_list("member_id", flat=True))


def result_of(response, brand_id):
    return next(r for r in response["brands"] if r["brandId"] == brand_id)


@pytest.mark.contract
class TestBrandProjectCreation:
    @pytest.mark.django_db
    def test_a_brand_gets_a_private_project_with_its_color_identifier_and_states(self, workspace):
        response = push(workspace, [brand(KFC, "KFC")])

        project = project_of(KFC)
        assert response["created"] == 1
        assert result_of(response, KFC) == {
            "brandId": KFC,
            "projectId": str(project.id),
            "identifier": "KFC",
            "status": "created",
            "error": None,
            "clients": [],
        }
        assert project.network == 0 and project.name == "KFC" and project.identifier == "KFC"
        assert project.logo_props["icon"]["color"] == "#E2231A"
        # the brand's logo is the project's icon (Logo draws it; the colored icon is the fallback)
        assert project.logo_props["image"] == {"url": f"https://zil.test/logos/{KFC}.png"}
        assert ProjectIdentifier.objects.filter(project=project, name="KFC").exists()
        assert State.objects.filter(project=project).count() >= 5
        mapping = ZilBrandProject.objects.get(zil_brand_id=KFC)
        assert mapping.logo_url.endswith(f"{KFC}.png") and mapping.kind == "brand"

    @pytest.mark.django_db
    def test_brand_names_plane_rejects_are_project_names(self, workspace):
        push(workspace, [brand(WENDYS, "Wendy's"), brand(KFC, "Dean & Dennys")])
        assert project_of(WENDYS).name == "Wendy's"
        assert project_of(WENDYS).identifier == "WENDY"
        assert project_of(KFC).name == "Dean & Dennys"

    @pytest.mark.django_db
    def test_two_brands_with_one_name_get_a_suffix_from_the_brand_not_the_client(self, workspace):
        push(workspace, [brand(SANTO_A, "Santo"), brand(SANTO_B, "Santo")])
        names = {project_of(SANTO_A).name, project_of(SANTO_B).name}
        assert names == {"Santo", "Santo · A004"}
        assert project_of(SANTO_A).identifier != project_of(SANTO_B).identifier

    @pytest.mark.django_db
    def test_workspace_admins_join_every_brand_as_admin_and_agents_never(self, workspace):
        director = make_user(workspace, "director@zil.global", role=20)
        agent = User.objects.create(email="ada@agents.zil", username="ada", is_bot=True, bot_type=BotTypeEnum.ZIL_AGENT)
        WorkspaceMember.objects.create(workspace=workspace, member=agent, role=15)

        # on the team or not, a director is on every brand of the workspace
        team = [{"email": "director@zil.global", "role": "member"}]
        push(workspace, [brand(KFC, "KFC", members=team), brand(WENDYS, "Wendy's")])

        for brand_id in (KFC, WENDYS):
            assert ProjectMember.objects.get(project=project_of(brand_id), member=director, is_active=True).role == 20
            assert agent.id not in active_member_ids(project_of(brand_id))

    @pytest.mark.django_db
    def test_the_agent_of_the_accounts_is_on_every_live_brand_also_on_a_new_one(self, workspace):
        def make_agent(name, member=True):
            agent = User.objects.create(
                email=f"{name}@agents.zil", username=name, is_bot=True, bot_type=BotTypeEnum.ZIL_AGENT
            )
            if member:
                WorkspaceMember.objects.create(workspace=workspace, member=agent, role=20)
            return agent

        bruno, ada, elsewhere = make_agent("bruno"), make_agent("ada"), make_agent("vera", member=False)
        person = make_user(workspace, "ana@zil.global", role=15)
        push(workspace, [brand(KFC, "KFC"), brand(WENDYS, "Wendy's", status_="archived")])
        assert bruno.id not in active_member_ids(project_of(KFC))

        # by the email Zil knows them by; a person or an agent of another workspace never comes in this way
        agents = ["Bruno@agents.zil", "ana@zil.global", "vera@agents.zil", None]
        push(workspace, [brand(KFC, "KFC"), brand(SANTO_A, "Santo")], agents=agents)
        for brand_id in (KFC, SANTO_A):
            on_it = active_member_ids(project_of(brand_id))
            assert bruno.id in on_it and not on_it & {ada.id, elsewhere.id, person.id}
            assert ProjectMember.objects.get(project=project_of(brand_id), member=bruno).role == 15

        # taken off by hand, they come back; a list without them (an older Zil) takes nobody off
        ProjectMember.objects.filter(project=project_of(KFC), member=bruno).update(is_active=False)
        push(workspace, [brand(KFC, "KFC"), brand(SANTO_A, "Santo")], agents=agents)
        assert bruno.id in active_member_ids(project_of(KFC))
        push(workspace, [brand(KFC, "KFC"), brand(SANTO_A, "Santo")])
        push(workspace, [brand(KFC, "KFC"), brand(SANTO_A, "Santo")], agents="bruno@agents.zil")
        assert bruno.id in active_member_ids(project_of(KFC))

    @pytest.mark.django_db
    def test_an_existing_project_named_like_the_brand_is_adopted(self, workspace):
        studio = Project.objects.create(workspace=workspace, name="Rimón Café", identifier="RIMON", network=2)

        response = push(workspace, [brand(KFC, "Rimón Café")])

        assert response["adopted"] == 1 and response["created"] == 0
        assert project_of(KFC).id == studio.id
        studio.refresh_from_db()
        assert studio.network == 0 and studio.identifier == "RIMON"
        assert Project.objects.filter(workspace=workspace, name__iexact="Rimón Café").count() == 1


@pytest.mark.contract
class TestBrandRosterIdempotency:
    @pytest.mark.django_db
    def test_the_same_roster_twice_changes_nothing(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        roster = [brand(KFC, "KFC", members=[{"email": "ana@zil.global", "role": "member"}])]
        push(workspace, roster)
        membership = ProjectMember.objects.get(project=project_of(KFC), member=ana)
        before = (membership.updated_at, project_of(KFC).updated_at)

        again = push(workspace, roster)

        assert result_of(again, KFC)["status"] == "unchanged"
        assert again["created"] == again["members_added"] == again["members_removed"] == 0
        membership.refresh_from_db()
        assert (membership.updated_at, project_of(KFC).updated_at) == before
        assert ProjectMember.objects.filter(project=project_of(KFC), member=ana).count() == 1
        assert ZilBrandProject.objects.filter(zil_brand_id=KFC).count() == 1


@pytest.mark.contract
class TestBrandRosterOrder:
    @pytest.mark.django_db
    def test_an_older_roster_is_ignored(self, workspace):
        now = timezone.now()
        push(workspace, [brand(KFC, "KFC"), brand(WENDYS, "Wendy's")], computed_at=now)

        stale = push(workspace, [brand(KFC, "KFC")], computed_at=now - timedelta(minutes=5))

        assert stale["stale"] is True
        assert project_of(WENDYS).archived_at is None
        assert ZilBrandRoster.objects.get(workspace=workspace).synced_at == now

    @pytest.mark.django_db
    def test_an_older_roster_never_grants_access_back(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        now = timezone.now()
        team = [{"email": "ana@zil.global", "role": "member"}]
        push(workspace, [brand(KFC, "KFC", members=team)], computed_at=now - timedelta(minutes=10))
        push(workspace, [brand(KFC, "KFC", members=[])], computed_at=now)

        push(workspace, [brand(KFC, "KFC", members=team)], computed_at=now - timedelta(minutes=5))

        assert ana.id not in active_member_ids(project_of(KFC))

    @pytest.mark.django_db
    def test_a_roster_from_the_future_is_refused(self, workspace):
        client = APIClient()
        client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
        response = client.post(
            "/api/zil/sync/brand-projects/",
            {
                "workspace_slug": workspace.slug,
                "brands": [brand(KFC, "KFC")],
                "authoritative": True,
                "computed_at": (timezone.now() + timedelta(hours=1)).isoformat(),
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not ZilBrandProject.objects.exists()

    @pytest.mark.django_db
    def test_only_the_service_key_can_push(self, workspace):
        response = APIClient().post(
            "/api/zil/sync/brand-projects/", {"workspace_slug": workspace.slug, "brands": []}, format="json"
        )
        assert response.status_code in (401, 403)


@pytest.mark.contract
class TestEmptyRosterGuard:
    @pytest.mark.django_db
    def test_an_empty_authoritative_roster_archives_nothing(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        push(workspace, [brand(KFC, "KFC", members=[{"email": "ana@zil.global"}]), brand(WENDYS, "Wendy's")])

        response = push(workspace, [], computed_at=timezone.now())

        assert response["refused"] == "empty_roster" and response["archived"] == 0
        assert project_of(KFC).archived_at is None and project_of(WENDYS).archived_at is None
        assert ana.id in active_member_ids(project_of(KFC))

    @pytest.mark.django_db
    def test_a_roster_that_would_archive_most_brands_needs_force(self, workspace):
        everyone = [brand(b, f"Marca {n}") for n, b in enumerate(EXTRA)]
        push(workspace, everyone)

        truncated = push(workspace, everyone[:2])
        assert truncated["refused"] == "archive_fuse" and truncated["archived"] == 0
        assert not Project.objects.filter(zil_brand__isnull=False, archived_at__isnull=False).exists()

        forced = push(workspace, everyone[:2], force=True)
        assert forced["archived"] == 8

    @pytest.mark.django_db
    def test_empty_members_without_authority_revoke_nobody(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        push(workspace, [brand(KFC, "KFC", members=[{"email": "ana@zil.global"}])])

        push(workspace, [brand(KFC, "KFC", members=[], members_authoritative=False)])

        assert ana.id in active_member_ids(project_of(KFC))


@pytest.mark.contract
class TestBrandRename:
    @pytest.mark.django_db
    def test_renaming_the_brand_renames_the_project_but_not_its_identifier(self, workspace):
        push(workspace, [brand(KFC, "Kentucky")])
        identifier = project_of(KFC).identifier

        response = push(workspace, [brand(KFC, "KFC Argentina")])

        assert response["renamed"] == 1 and result_of(response, KFC)["status"] == "updated"
        assert project_of(KFC).name == "KFC Argentina" and project_of(KFC).identifier == identifier

    @pytest.mark.django_db
    def test_a_project_renamed_by_hand_keeps_its_name(self, workspace):
        push(workspace, [brand(KFC, "KFC")])
        project = project_of(KFC)
        project.name = "KFC (equipo)"
        project.save()

        push(workspace, [brand(KFC, "KFC Argentina")])

        assert project_of(KFC).name == "KFC (equipo)"


@pytest.mark.contract
class TestBrandArchive:
    @pytest.mark.django_db
    def test_an_archived_brand_archives_its_project_and_coming_back_restores_it(self, workspace):
        push(workspace, [brand(KFC, "KFC"), brand(WENDYS, "Wendy's")])

        archived = push(workspace, [brand(KFC, "KFC", status_="archived"), brand(WENDYS, "Wendy's")])
        assert archived["archived"] == 1 and result_of(archived, KFC)["status"] == "archived"
        assert project_of(KFC).archived_at is not None and project_of(KFC).deleted_at is None

        back = push(workspace, [brand(KFC, "KFC"), brand(WENDYS, "Wendy's")])
        assert back["restored"] == 1 and project_of(KFC).archived_at is None

    @pytest.mark.django_db
    def test_a_brand_leaving_an_authoritative_roster_is_archived_never_deleted(self, workspace):
        push(workspace, [brand(KFC, "KFC"), brand(WENDYS, "Wendy's")])

        partial = push(workspace, [brand(WENDYS, "Wendy's")], authoritative=False)
        assert project_of(KFC).archived_at is None and partial["archived"] == 0

        push(workspace, [brand(WENDYS, "Wendy's")])
        assert project_of(KFC).archived_at is not None
        assert Project.all_objects.filter(pk=project_of(KFC).pk, deleted_at__isnull=True).exists()


@pytest.mark.contract
class TestBrandMembers:
    @pytest.mark.django_db
    def test_the_team_becomes_the_members_and_leaving_it_revokes(self, workspace, create_user):
        ana = make_user(workspace, "ana@zil.global")
        beto = make_user(workspace, "beto@zil.global", role=5)
        team = [{"email": "ANA@zil.global", "role": "member"}, {"email": "beto@zil.global", "role": "guest"}]

        push(workspace, [brand(KFC, "KFC", members=team)])
        project = project_of(KFC)
        assert ProjectMember.objects.get(project=project, member=ana).role == 15
        assert ProjectMember.objects.get(project=project, member=beto).role == 5

        response = push(workspace, [brand(KFC, "KFC", members=team[:1])])
        assert response["members_removed"] == 1
        # plus the workspace admin of the fixtures, who is on every brand
        assert active_member_ids(project) == {ana.id, create_user.id}

    @pytest.mark.django_db
    def test_an_operator_never_gets_project_admin(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        push(workspace, [brand(KFC, "KFC")])
        ProjectMember.objects.create(project=project_of(KFC), member=ana, role=20)

        push(workspace, [brand(KFC, "KFC", members=[{"email": "ana@zil.global"}])])

        assert ProjectMember.objects.get(project=project_of(KFC), member=ana).role == 15

    @pytest.mark.django_db
    def test_a_director_stays_with_an_empty_team_and_leaves_when_no_longer_admin(self, workspace):
        director = make_user(workspace, "director@zil.global", role=20)
        push(workspace, [brand(KFC, "KFC")])
        push(workspace, [brand(KFC, "KFC", members=[])])
        assert director.id in active_member_ids(project_of(KFC))

        WorkspaceMember.objects.filter(workspace=workspace, member=director).update(role=15)
        push(workspace, [brand(KFC, "KFC", members=[])])
        assert director.id not in active_member_ids(project_of(KFC))

    @pytest.mark.django_db
    def test_someone_who_never_signed_in_gets_an_account_on_the_brand_and_keeps_it_on_sign_in(self, workspace):
        team = [{"email": "Nueva@zil.global"}, {"email": "invitada@zil.global", "role": "guest"}]
        response = push(workspace, [brand(KFC, "KFC", members=team), brand(WENDYS, "Wendy's", members=team[:1])])

        assert response["users_provisioned"] == 2 and response["members_pending"] == 0
        nueva = User.objects.get(email="nueva@zil.global")
        assert nueva.is_active and not nueva.is_bot and nueva.is_password_autoset and nueva.last_logout_time is None
        assert nueva.profile.language == "es"
        assert WorkspaceMember.objects.get(workspace=workspace, member=nueva, role=15).is_active
        invitada = User.objects.get(email="invitada@zil.global")
        assert WorkspaceMember.objects.get(workspace=workspace, member=invitada).role == 5
        assert ProjectMember.objects.get(project=project_of(KFC), member=invitada).role == 5
        # one account for both brands of the push
        assert {nueva.id, invitada.id} <= active_member_ids(project_of(KFC))
        assert nueva.id in active_member_ids(project_of(WENDYS))

        provision_user_workspaces(nueva, [{"slug": workspace.slug, "name": workspace.name, "role": "operativo"}])
        assert nueva.id in active_member_ids(project_of(KFC))
        # a second push makes no second account
        assert push(workspace, [brand(KFC, "KFC", members=team)])["users_provisioned"] == 0

    @pytest.mark.django_db
    def test_a_deactivated_account_is_not_brought_back_by_the_roster(self, workspace):
        gone = User.objects.create(
            email="gone@zil.global", username="gone", is_active=False, last_logout_time=timezone.now()
        )
        response = push(workspace, [brand(KFC, "KFC", members=[{"email": "gone@zil.global"}])])

        assert response["users_provisioned"] == 0 and response["members_pending"] == 1
        gone.refresh_from_db()
        assert not gone.is_active
        assert not WorkspaceMember.objects.filter(member=gone).exists()
        assert gone.id not in active_member_ids(project_of(KFC))

    @pytest.mark.django_db
    def test_a_stand_in_account_joins_each_workspace_of_its_brands_with_its_highest_role(self, workspace, create_user):
        meraki = Workspace.objects.create(name="Meraki", slug="meraki", owner=create_user)
        # guest on the first brand, member on the second: the workspace role is the higher one
        push(
            workspace,
            [
                brand(KFC, "KFC", members=[{"email": "nueva@zil.global", "role": "guest"}]),
                brand(WENDYS, "Wendy's", members=[{"email": "nueva@zil.global"}]),
            ],
        )
        response = push(meraki, [brand(KFC, "KFC", members=[{"email": "nueva@zil.global"}])])

        nueva = User.objects.get(email="nueva@zil.global")
        assert response["users_provisioned"] == 0 and response["members_pending"] == 0
        assert WorkspaceMember.objects.get(workspace=workspace, member=nueva).role == 15
        assert WorkspaceMember.objects.get(workspace=meraki, member=nueva).role == 15
        assert ProjectMember.objects.get(project=project_of_in(workspace, KFC), member=nueva).role == 5
        assert ProjectMember.objects.get(project=project_of_in(workspace, WENDYS), member=nueva).role == 15
        assert nueva.id in active_member_ids(project_of_in(meraki, KFC))

    @pytest.mark.django_db
    def test_someone_who_signed_in_is_never_added_to_a_workspace_by_the_roster(self, workspace, create_user):
        other = Workspace.objects.create(name="Otra", slug="otra", owner=create_user)
        real = make_user(other, "real@zil.global", last_login_time=timezone.now())
        guest = make_user(workspace, "guest@zil.global", role=5, last_login_time=timezone.now())

        team = [{"email": "real@zil.global"}, {"email": "guest@zil.global"}]
        response = push(workspace, [brand(KFC, "KFC", members=team)])

        assert response["members_pending"] == 1 and response["users_provisioned"] == 0
        assert not WorkspaceMember.objects.filter(workspace=workspace, member=real).exists()
        assert WorkspaceMember.objects.get(workspace=workspace, member=guest).role == 5
        assert ProjectMember.objects.get(project=project_of(KFC), member=guest).role == 5

    @pytest.mark.django_db
    def test_a_new_account_is_told_once_by_email_to_sign_in(
        self, workspace, create_user, django_capture_on_commit_callbacks
    ):
        make_user(workspace, "ana@zil.global", last_login_time=timezone.now())
        team = [{"email": "ana@zil.global"}, {"email": "nueva@zil.global"}]
        with (
            mock.patch("plane.bgtasks.agent_pipeline_task.send_support_email_task.delay") as email,
            mock.patch("django.conf.settings.WEB_URL", "https://ops.zil.test"),
        ):
            with django_capture_on_commit_callbacks(execute=True):
                push(workspace, [brand(KFC, "KFC", members=team), brand(WENDYS, "Wendy's", members=team)])
            with django_capture_on_commit_callbacks(execute=True):
                push(workspace, [brand(KFC, "KFC", members=team)])

        # only the account just made, once, with the way in to its workspace; never who has one
        email.assert_called_once()
        to, subject, _heading, paragraphs, cta_label, cta_url = email.call_args.args
        assert to == ["nueva@zil.global"] and "Zil Ops" in subject
        assert any(workspace.name in paragraph for paragraph in paragraphs)
        assert cta_url == f"https://ops.zil.test/{workspace.slug}/" and cta_label

    @pytest.mark.django_db
    def test_a_dry_run_sends_no_email(self, workspace, django_capture_on_commit_callbacks):
        with mock.patch("plane.bgtasks.agent_pipeline_task.send_support_email_task.delay") as email:
            with django_capture_on_commit_callbacks(execute=True):
                push(workspace, [brand(KFC, "KFC", members=[{"email": "nueva@zil.global"}])], dry_run=True)
        email.assert_not_called()

    @pytest.mark.django_db
    def test_a_dry_run_makes_no_account(self, workspace):
        response = push(workspace, [brand(KFC, "KFC", members=[{"email": "nueva@zil.global"}])], dry_run=True)
        assert response["users_provisioned"] == 1
        assert not User.objects.filter(email="nueva@zil.global").exists()

    @pytest.mark.django_db
    def test_one_brand_failing_does_not_stop_the_revocations_of_the_others(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        team = [{"email": "ana@zil.global"}]
        push(workspace, [brand(KFC, "KFC", members=team), brand(WENDYS, "Wendy's", members=team)])

        real_apply = __import__("plane.utils.zil_brand_projects", fromlist=["x"])._apply_brand

        def fail_for_kfc(workspace_, brand_, *args, **kwargs):
            if brand_["id"] == KFC:
                raise RuntimeError("logo inválido")
            return real_apply(workspace_, brand_, *args, **kwargs)

        with mock.patch("plane.utils.zil_brand_projects._apply_brand", side_effect=fail_for_kfc):
            response = push(workspace, [brand(KFC, "KFC", members=team), brand(WENDYS, "Wendy's", members=[])])

        assert result_of(response, KFC)["status"] == "error" and "logo" in result_of(response, KFC)["error"]
        assert result_of(response, WENDYS)["status"] == "updated"
        assert ana.id not in active_member_ids(project_of(WENDYS))
        assert project_of(KFC).archived_at is None


@pytest.mark.contract
class TestBrandRosterDryRun:
    @pytest.mark.django_db
    def test_a_dry_run_reports_and_keeps_nothing(self, workspace):
        make_user(workspace, "ana@zil.global")
        response = push(workspace, [brand(KFC, "KFC", members=[{"email": "ana@zil.global"}])], dry_run=True)

        # ana and the workspace admin of the fixtures
        assert response["dry_run"] is True and response["created"] == 1 and response["members_added"] == 2
        assert not ZilBrandProject.objects.exists() and not ZilBrandRoster.objects.exists()
        assert not Project.objects.filter(name="KFC").exists()


@pytest.mark.contract
class TestClientFoldersSuperseded:
    @pytest.mark.django_db
    def test_the_old_client_folders_push_stops_once_brands_arrive(self, workspace):
        push(workspace, [brand(KFC, "KFC")])
        client = APIClient()
        client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
        response = client.post(
            "/api/zil/sync/client-folders/",
            {"workspace_slug": workspace.slug, "clients": [{"id": KFC, "alias": "Grupo"}], "authoritative": True},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK and response.data["superseded"] is True


@pytest.mark.contract
class TestArchivedBrandsWithoutProject:
    @pytest.mark.django_db
    def test_an_archived_brand_never_seen_gets_no_project(self, workspace):
        response = push(workspace, [brand(KFC, "KFC"), brand(WENDYS, "Wendys", status_="archived")])

        assert response["created"] == 1 and response["skipped"] == 1 and response["refused"] is None
        assert result_of(response, WENDYS) == {
            "brandId": WENDYS,
            "projectId": None,
            "identifier": None,
            "status": "skipped",
            "error": None,
        }
        assert not ZilBrandProject.objects.filter(zil_brand_id=WENDYS).exists()

    @pytest.mark.django_db
    def test_many_archived_brands_on_a_first_run_neither_create_nor_trip_the_fuse(self, workspace):
        roster = [brand(KFC, "KFC")] + [brand(b, f"Vieja {n}", status_="archived") for n, b in enumerate(EXTRA)]
        response = push(workspace, roster)
        assert response["created"] == 1 and response["skipped"] == 10 and response["refused"] is None
        assert ZilBrandProject.objects.count() == 1


@pytest.mark.contract
class TestAdoptionCleanup:
    @pytest.mark.django_db
    def test_adopting_drops_pending_invitations_and_unrequested_agents(self, workspace):
        from plane.db.models import ProjectMemberInvite

        studio = Project.objects.create(workspace=workspace, name="Rimon Cafe", identifier="RIMON")
        agent = User.objects.create(email="ada@agents.zil", username="ada", is_bot=True, bot_type=BotTypeEnum.ZIL_AGENT)
        WorkspaceMember.objects.create(workspace=workspace, member=agent, role=15)
        ProjectMember.objects.create(project=studio, member=agent, role=15)
        ProjectMemberInvite.objects.create(project=studio, email="x@zil.global", token="t", role=15)

        push(workspace, [brand(KFC, "Rimon Cafe")])

        assert not ProjectMemberInvite.objects.filter(project=studio).exists()
        assert agent.id not in active_member_ids(studio)


@pytest.mark.contract
class TestUserBrandProjectsFastPath:
    def sync_user(self, body):
        client = APIClient()
        client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
        response = client.post("/api/zil/sync/user/", body, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data
        return response.data

    @pytest.mark.django_db
    def test_a_client_role_here_joins_nothing_and_makes_no_account(self, workspace):
        push(workspace, [brand(KFC, "KFC")])

        body = self.sync_user({"email": "cliente@kfc.test", "brand_projects": [{"brandId": KFC, "role": "client"}]})

        # clients come only in the brand roster; never as a member through the team's fast path
        assert body["brand_projects"] == {"added": 0, "removed": 0, "pending": 0, "provisioned": 0}
        assert not ZilBrandMember.objects.filter(email="cliente@kfc.test").exists()
        assert not ZilBrandClient.objects.filter(email="cliente@kfc.test").exists()

    @pytest.mark.django_db
    def test_someone_who_never_signed_in_gets_an_account_on_their_brands(self, workspace):
        push(workspace, [brand(KFC, "KFC")])

        body = self.sync_user(
            {
                "email": "nueva@zil.global",
                "brand_projects": [{"brandId": KFC, "role": "member", "workspace_slug": workspace.slug}],
            }
        )

        assert body["brand_projects"] == {"added": 1, "removed": 0, "pending": 0, "provisioned": 1}
        nueva = User.objects.get(email="nueva@zil.global")
        assert WorkspaceMember.objects.get(workspace=workspace, member=nueva).role == 15
        assert nueva.id in active_member_ids(project_of(KFC))

    @pytest.mark.django_db
    def test_a_stand_in_account_joins_its_brands_in_every_workspace(self, workspace, create_user):
        meraki = Workspace.objects.create(name="Meraki", slug="meraki", owner=create_user)
        push(workspace, [brand(KFC, "KFC")])
        push(meraki, [brand(KFC, "KFC")])

        body = self.sync_user({"email": "nueva@zil.global", "brand_projects": [{"brandId": KFC, "role": "member"}]})

        assert body["brand_projects"] == {"added": 2, "removed": 0, "pending": 0, "provisioned": 1}
        nueva = User.objects.get(email="nueva@zil.global")
        assert nueva.id in active_member_ids(project_of_in(workspace, KFC))
        assert nueva.id in active_member_ids(project_of_in(meraki, KFC))

    @pytest.mark.django_db
    def test_a_revoked_brand_is_left_at_once_and_the_rest_kept(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        team = [{"email": "ana@zil.global"}]
        push(workspace, [brand(KFC, "KFC", members=team), brand(WENDYS, "Wendys", members=team)])

        body = self.sync_user(
            {
                "email": "ana@zil.global",
                "brand_projects": [{"brandId": KFC, "role": "member", "workspace_slug": workspace.slug}],
                "brand_projects_authoritative": True,
            }
        )

        assert body["brand_projects"] == {"added": 0, "removed": 1, "pending": 0, "provisioned": 0}
        assert ana.id in active_member_ids(project_of(KFC))
        assert ana.id not in active_member_ids(project_of(WENDYS))
        assert not ZilBrandMember.objects.filter(email="ana@zil.global", brand_project__zil_brand_id=WENDYS).exists()
        # a brands-only call leaves the workspaces alone
        assert WorkspaceMember.objects.get(workspace=workspace, member=ana).is_active

    @pytest.mark.django_db
    def test_without_authority_it_only_adds(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        push(workspace, [brand(KFC, "KFC", members=[{"email": "ana@zil.global"}]), brand(WENDYS, "Wendys")])

        body = self.sync_user({"email": "ana@zil.global", "brand_projects": [{"brandId": WENDYS}]})

        assert body["brand_projects"]["added"] == 1
        assert ana.id in active_member_ids(project_of(KFC)) and ana.id in active_member_ids(project_of(WENDYS))

    @pytest.mark.django_db
    def test_someone_who_never_signed_in_loses_the_brand_their_account_was_made_for(self, workspace):
        push(workspace, [brand(KFC, "KFC", members=[{"email": "nueva@zil.global"}])])
        nueva = User.objects.get(email="nueva@zil.global")

        body = self.sync_user({"email": "nueva@zil.global", "brand_projects": [], "brand_projects_authoritative": True})

        assert body["brand_projects"]["removed"] == 1
        assert nueva.id not in active_member_ids(project_of(KFC))
        assert not ZilBrandMember.objects.filter(email="nueva@zil.global").exists()

    @pytest.mark.django_db
    def test_a_row_stored_by_a_concurrent_sync_is_updated_not_duplicated(self, workspace):
        push(workspace, [brand(KFC, "KFC")])
        mapping = ZilBrandProject.objects.get(zil_brand_id=KFC)
        # another request stored the person after this one read nothing
        ZilBrandMember.objects.create(brand_project=mapping, email="ian@zil.global", role=15)

        save_brand_member(mapping, "ian@zil.global", 20, None)

        rows = ZilBrandMember.objects.filter(brand_project=mapping, email="ian@zil.global")
        assert [row.role for row in rows] == [20]

    @pytest.mark.django_db
    def test_two_syncs_that_both_read_nothing_do_not_fail(self, workspace):
        push(workspace, [brand(KFC, "KFC")])
        mapping = ZilBrandProject.objects.get(zil_brand_id=KFC)
        ZilBrandMember.objects.create(brand_project=mapping, email="ian@zil.global", role=15)
        # the fast path's own read races the other request: it saw no row
        real_filter = ZilBrandMember.objects.filter
        first_read = {"done": False}

        def racing_filter(*args, **kwargs):
            if kwargs.get("brand_project") == mapping and not first_read["done"]:
                first_read["done"] = True
                return ZilBrandMember.objects.none()
            return real_filter(*args, **kwargs)

        with mock.patch.object(ZilBrandMember.objects, "filter", side_effect=racing_filter):
            body = self.sync_user({"email": "ian@zil.global", "brand_projects": [{"brandId": KFC, "role": "member"}]})

        assert body["brand_projects"]["provisioned"] == 1
        assert ZilBrandMember.objects.filter(brand_project=mapping, email="ian@zil.global").count() == 1


@pytest.mark.contract
class TestRefusedRosterChangesNoAccess:
    @pytest.mark.django_db
    def test_a_roster_the_fuse_refuses_revokes_nobody(self, workspace):
        # a broken roster: 2 of 10 brands, and the 2 with an empty authoritative team. Applied before
        # the fuse was decided, it emptied those projects and then refused only the archiving
        ana = make_user(workspace, "ana@zil.global")
        team = [{"email": "ana@zil.global", "role": "member"}]
        everyone = [brand(b, f"Marca {n}", members=team) for n, b in enumerate(EXTRA)]
        push(workspace, everyone)

        broken = [brand(b, f"Marca {n}", members=[]) for n, b in enumerate(EXTRA[:2])]
        response = push(workspace, broken)

        assert response["refused"] == "archive_fuse"
        assert response["members_removed"] == 0 and response["archived"] == 0
        for brand_id in EXTRA:
            assert ana.id in active_member_ids(project_of(brand_id))
            assert ZilBrandMember.objects.filter(brand_project__zil_brand_id=brand_id, email=ana.email).exists()

    @pytest.mark.django_db
    def test_with_force_the_same_roster_applies_in_full(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        team = [{"email": "ana@zil.global", "role": "member"}]
        push(workspace, [brand(b, f"Marca {n}", members=team) for n, b in enumerate(EXTRA)])

        response = push(workspace, [brand(b, f"Marca {n}", members=[]) for n, b in enumerate(EXTRA[:2])], force=True)

        assert response["refused"] is None and response["archived"] == 8
        assert ana.id not in active_member_ids(project_of(EXTRA[0]))


def client_rows(brand_id):
    return {row.email: row.user_id for row in ZilBrandClient.objects.filter(brand_project__zil_brand_id=brand_id)}


@pytest.mark.contract
class TestBrandClients:
    @pytest.mark.django_db
    def test_a_client_gets_an_account_and_joins_no_project_or_workspace(
        self, workspace, create_user, django_capture_on_commit_callbacks
    ):
        ana = make_user(workspace, "ana@zil.global")
        team = [{"email": "ana@zil.global"}, {"email": "Cliente@KFC.test", "role": "client"}]
        with mock.patch("plane.bgtasks.agent_pipeline_task.send_support_email_task.delay") as email:
            with django_capture_on_commit_callbacks(execute=True):
                response = push(workspace, [brand(KFC, "KFC", members=team)])

        cliente = User.objects.get(email="cliente@kfc.test")
        assert response["clients_added"] == 1 and response["users_provisioned"] == 1
        assert response["members_pending"] == 0
        assert client_rows(KFC) == {"cliente@kfc.test": cliente.id}
        assert cliente.is_active and cliente.is_password_autoset and cliente.profile.language == "es"
        assert not WorkspaceMember.objects.filter(member=cliente).exists()
        assert not ProjectMember.objects.filter(member=cliente).exists()
        assert active_member_ids(project_of(KFC)) == {ana.id, create_user.id}
        # the team's "you have access to Ops" email is not for clients (their invite is the portal's)
        email.assert_not_called()

        # the same roster again changes nothing
        again = push(workspace, [brand(KFC, "KFC", members=team)])
        assert again["clients_added"] == 0 and again["clients_removed"] == 0 and again["users_provisioned"] == 0
        assert result_of(again, KFC)["status"] == "unchanged"

    @pytest.mark.django_db
    def test_an_existing_account_is_linked_and_left_as_it_is(self, workspace, create_user):
        other = Workspace.objects.create(name="Otra", slug="otra", owner=create_user)
        real = make_user(other, "real@kfc.test", last_login_time=timezone.now())

        push(workspace, [brand(KFC, "KFC", members=[{"email": "real@kfc.test", "role": "client"}])])

        assert client_rows(KFC) == {"real@kfc.test": real.id}
        assert not WorkspaceMember.objects.filter(workspace=workspace, member=real).exists()
        assert WorkspaceMember.objects.get(workspace=other, member=real).role == 15

    @pytest.mark.django_db
    def test_someone_on_the_team_is_never_also_a_client(self, workspace):
        ana = make_user(workspace, "ana@zil.global")
        both = [{"email": "ana@zil.global", "role": "client"}, {"email": "ana@zil.global", "role": "guest"}]
        push(workspace, [brand(KFC, "KFC", members=both)])
        assert client_rows(KFC) == {}
        assert ProjectMember.objects.get(project=project_of(KFC), member=ana, is_active=True).role == 5

        # a client who joins the team stops being a client, even in a partial (non-authoritative) push
        push(workspace, [brand(WENDYS, "Wendy's", members=[{"email": "ana@zil.global", "role": "client"}])])
        assert client_rows(WENDYS) == {"ana@zil.global": ana.id}
        response = push(
            workspace,
            [brand(WENDYS, "Wendy's", members=[{"email": "ana@zil.global"}], members_authoritative=False)],
            authoritative=False,
        )
        assert response["clients_removed"] == 1 and client_rows(WENDYS) == {}
        assert ana.id in active_member_ids(project_of(WENDYS))

    @pytest.mark.django_db
    def test_leaving_an_authoritative_list_removes_the_client_and_a_partial_one_keeps_it(self, workspace):
        clients = [{"email": "uno@kfc.test", "role": "client"}, {"email": "dos@kfc.test", "role": "client"}]
        push(workspace, [brand(KFC, "KFC", members=clients)])

        push(workspace, [brand(KFC, "KFC", members=clients[:1], members_authoritative=False)])
        assert set(client_rows(KFC)) == {"uno@kfc.test", "dos@kfc.test"}

        response = push(workspace, [brand(KFC, "KFC", members=clients[:1])])
        assert response["clients_removed"] == 1 and set(client_rows(KFC)) == {"uno@kfc.test"}
        # the account stays; only the access goes
        assert User.objects.filter(email="dos@kfc.test", is_active=True).exists()

    @pytest.mark.django_db
    def test_a_client_is_per_workspace_like_the_brand_project(self, workspace, create_user):
        meraki = Workspace.objects.create(name="Meraki", slug="meraki", owner=create_user)
        cliente = [{"email": "cliente@kfc.test", "role": "client"}]
        push(workspace, [brand(KFC, "KFC", members=cliente)])
        push(meraki, [brand(KFC, "KFC", members=[])])

        rows = ZilBrandClient.objects.filter(email="cliente@kfc.test")
        assert [row.brand_project.workspace_id for row in rows] == [workspace.id]

    @pytest.mark.django_db
    def test_a_suspended_brand_pauses_its_clients_and_coming_back_resumes_them(self, workspace):
        cliente = [{"email": "cliente@kfc.test", "role": "client"}]
        push(workspace, [brand(KFC, "KFC", members=cliente), brand(WENDYS, "Wendy's")])
        before = client_rows(KFC)

        # suspended or dropped in Zil: sent as archived, with its clients still on the list
        archived = push(workspace, [brand(KFC, "KFC", members=cliente, status_="archived"), brand(WENDYS, "Wendy's")])
        assert archived["archived"] == 1 and archived["clients_removed"] == 0
        assert project_of(KFC).archived_at is not None and client_rows(KFC) == before

        # leaving the roster altogether archives it too, and keeps them as well
        push(workspace, [brand(WENDYS, "Wendy's")])
        assert client_rows(KFC) == before

        restored = push(workspace, [brand(KFC, "KFC", members=cliente), brand(WENDYS, "Wendy's")])
        assert restored["restored"] == 1 and restored["clients_added"] == 0
        assert project_of(KFC).archived_at is None and client_rows(KFC) == before

    @pytest.mark.django_db
    def test_a_deactivated_account_or_a_bot_gets_no_access(self, workspace):
        User.objects.create(email="gone@kfc.test", username="gone", is_active=False)
        User.objects.create(email="bot@kfc.test", username="bot", is_bot=True)
        clients = [{"email": "gone@kfc.test", "role": "client"}, {"email": "bot@kfc.test", "role": "client"}]

        response = push(workspace, [brand(KFC, "KFC", members=clients)])

        assert response["users_provisioned"] == 0
        assert client_rows(KFC) == {"gone@kfc.test": None, "bot@kfc.test": None}
        assert not User.objects.get(email="gone@kfc.test").is_active

    @pytest.mark.django_db
    def test_an_account_deactivated_later_loses_its_link(self, workspace):
        cliente = [{"email": "cliente@kfc.test", "role": "client"}]
        push(workspace, [brand(KFC, "KFC", members=cliente)])
        User.objects.filter(email="cliente@kfc.test").update(is_active=False)

        push(workspace, [brand(KFC, "KFC", members=cliente)])

        assert client_rows(KFC) == {"cliente@kfc.test": None}

    @pytest.mark.django_db
    def test_a_dry_run_makes_no_client_and_no_account(self, workspace):
        cliente = [{"email": "cliente@kfc.test", "role": "client"}]
        response = push(workspace, [brand(KFC, "KFC", members=cliente)], dry_run=True)

        assert response["clients_added"] == 1 and response["users_provisioned"] == 1
        assert not ZilBrandClient.objects.exists()
        assert not User.objects.filter(email="cliente@kfc.test").exists()

    @pytest.mark.django_db
    def test_a_roster_the_fuse_refuses_changes_no_client(self, workspace):
        cliente = [{"email": "cliente@kfc.test", "role": "client"}]
        push(workspace, [brand(KFC, "KFC", members=cliente)] + [brand(b, f"Marca {n}") for n, b in enumerate(EXTRA)])

        response = push(workspace, [brand(KFC, "KFC", members=[])])

        assert response["refused"] == "archive_fuse" and response["clients_removed"] == 0
        assert set(client_rows(KFC)) == {"cliente@kfc.test"}


@pytest.mark.contract
class TestBrandClientNames:
    @pytest.mark.django_db
    def test_a_client_account_takes_the_contact_name_from_zil(self, workspace):
        push(
            workspace,
            [brand(KFC, "KFC", members=[{"email": "lucia@kfc.test", "role": "client", "name": "Lucía Andina"}])],
        )

        user = User.objects.get(email="lucia@kfc.test")
        assert (user.first_name, user.last_name, user.display_name) == ("Lucía", "Andina", "Lucía Andina")

    @pytest.mark.django_db
    def test_an_account_without_a_name_gets_it_later_and_a_name_someone_set_is_kept(self, workspace):
        push(workspace, [brand(KFC, "KFC", members=[{"email": "lucia@kfc.test", "role": "client"}])])
        assert User.objects.get(email="lucia@kfc.test").display_name == "lucia"

        push(
            workspace,
            [brand(KFC, "KFC", members=[{"email": "lucia@kfc.test", "role": "client", "name": "Lucía Andina"}])],
        )
        user = User.objects.get(email="lucia@kfc.test")
        assert user.display_name == "Lucía Andina"

        user.first_name, user.last_name, user.display_name = "Lu", "", "Lu"
        user.save()
        push(
            workspace,
            [brand(KFC, "KFC", members=[{"email": "lucia@kfc.test", "role": "client", "name": "Otra Persona"}])],
        )
        assert User.objects.get(email="lucia@kfc.test").display_name == "Lu"
