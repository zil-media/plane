# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Tandas (plane.utils.zil_shoots) and the production collaborators of a brand.

What matters: a collaborator comes in the roster and gets a portal account, never a project
membership nor the client's portal; the team makes a work item a tanda and picks its filmmaker among
the brand's collaborators; moving the tanda moves its pieces forward up to "Revisión interna" and no
further; the filmmaker sees only their tandas and "Grabado" sends the tanda to "Edición".
"""

import json
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    Issue,
    IssueComment,
    IssueLabel,
    IssueLink,
    ProjectMember,
    State,
    User,
    ZilBrandClient,
    ZilBrandProject,
    ZilClientPortal,
    ZilPostReview,
    ZilScript,
    ZilScriptBatch,
    ZilShoot,
)
from plane.utils.zil_brand_projects import apply_user_brand_projects
from plane.utils.zil_client_portal import PortalDenied, client_brands, portal_for
from plane.utils.zil_scripts import outcome
from plane.utils.zil_shoots import (
    CHANGES_LABEL,
    ShootError,
    batch_shoot,
    dispatch_shoot_events,
    follow_tanda,
    mark_changes,
    record_shoot,
    remind_filmmakers,
    save_shoot,
    shoot_from_batch,
)

KFC = "0123456789abcdef0123c001"
WENDYS = "0123456789abcdef0123c002"
EMAIL_TASK = "plane.bgtasks.agent_pipeline_task.send_support_email_task.delay"
ACTIVITY = "plane.bgtasks.issue_activities_task.issue_activity.delay"


@pytest.fixture(autouse=True)
def service_key():
    with mock.patch.dict("os.environ", {"ZIL_SERVICE_SECRET": "secret"}):
        yield


@pytest.fixture(autouse=True)
def emails():
    with mock.patch(EMAIL_TASK) as task:
        yield task


@pytest.fixture(autouse=True)
def activity():
    with mock.patch(ACTIVITY) as task:
        yield task


def push(workspace, brands):
    client = APIClient()
    client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
    body = {"workspace_slug": workspace.slug, "brands": brands, "authoritative": True}
    response = client.post("/api/zil/sync/brand-projects/", body, format="json")
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data


def brand(brand_id, name, team=(), clients=(), collaborators=()):
    members = (
        [{"email": e} for e in team]
        + [{"email": e, "role": "client"} for e in clients]
        + [{"email": e, "role": "collaborator", "kind": k, "name": "Juan Film"} for e, k in collaborators]
    )
    return {
        "brandId": brand_id,
        "name": name,
        "logo": None,
        "color": "#E2231A",
        "status": "active",
        "members": members,
        "membersAuthoritative": True,
    }


def mapping_of(brand_id):
    return ZilBrandProject.objects.select_related("project").get(zil_brand_id=brand_id)


def as_user(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def state(project, name):
    return State.objects.get(project=project, name=name)


def work_item(project, name, state_name="Producción", parent=None):
    return Issue.objects.create(
        name=name,
        project=project,
        workspace_id=project.workspace_id,
        state=state(project, state_name),
        parent=parent,
        description_html=f"<p>{name} guion</p>",
    )


@pytest.fixture
def kfc(workspace):
    push(workspace, [brand(KFC, "KFC", clients=["cliente@kfc.test"], collaborators=[("juan@film.test", "filmmaker")])])
    return mapping_of(KFC)


@pytest.fixture
def juan(kfc):
    return User.objects.get(email="juan@film.test")


@pytest.fixture
def tanda(kfc, create_user, juan):
    project = kfc.project
    tanda = work_item(project, "Tanda 02/12")
    for name in ("Bacon", "Último bocado", "Combo"):
        work_item(project, name, parent=tanda)
    ProjectMember.objects.get_or_create(
        project=project, member=create_user, defaults={"role": 20, "workspace_id": project.workspace_id}
    )
    filmmaker = ZilBrandClient.objects.get(brand_project=kfc, email="juan@film.test")
    save_shoot(
        tanda, {"shoot_date": "2026-12-02", "location": "Local Palermo", "filmmaker_id": str(filmmaker.id)}, create_user
    )
    return tanda


@pytest.mark.contract
class TestRoster:
    @pytest.mark.django_db
    def test_a_collaborator_gets_a_portal_account_of_their_kind_and_no_membership(self, kfc, juan, emails):
        row = ZilBrandClient.objects.get(brand_project=kfc, email="juan@film.test")
        assert row.kind == ZilBrandClient.FILMMAKER_KIND and row.user_id == juan.id
        assert not ProjectMember.objects.filter(project=kfc.project, member=juan, is_active=True).exists()
        # only clients are invited: a collaborator signs in with their Zil account
        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=True)
        push(
            kfc.workspace,
            [brand(KFC, "KFC", clients=["cliente@kfc.test"], collaborators=[("juan@film.test", "filmmaker")])],
        )
        row.refresh_from_db()
        assert row.invited_at is None

    @pytest.mark.django_db
    def test_the_kind_follows_the_roster_and_leaving_it_removes_the_account(self, workspace, kfc):
        push(workspace, [brand(KFC, "KFC", collaborators=[("juan@film.test", "editor")])])
        assert ZilBrandClient.objects.get(brand_project=kfc, email="juan@film.test").kind == "editor"
        push(workspace, [brand(KFC, "KFC")])
        assert not ZilBrandClient.objects.filter(brand_project=kfc, email="juan@film.test").exists()

    @pytest.mark.django_db
    def test_a_bad_kind_is_a_creator_and_a_client_sent_twice_stays_a_client(self, workspace):
        push(
            workspace,
            [
                {
                    **brand(KFC, "KFC"),
                    "members": [
                        {"email": "x@film.test", "role": "collaborator", "kind": "boss"},
                        {"email": "c@kfc.test", "role": "client"},
                        {"email": "c@kfc.test", "role": "collaborator", "kind": "filmmaker"},
                    ],
                }
            ],
        )
        mapping = mapping_of(KFC)
        assert ZilBrandClient.objects.get(brand_project=mapping, email="x@film.test").kind == "creator"
        assert ZilBrandClient.objects.get(brand_project=mapping, email="c@kfc.test").kind == "client"

    @pytest.mark.django_db
    def test_the_fast_path_never_makes_a_collaborator_a_member_of_that_brand(self, workspace, kfc, juan):
        apply_user_brand_projects("juan@film.test", [{"brandId": KFC, "role": "guest"}], authoritative=True, user=juan)
        assert not ProjectMember.objects.filter(project=kfc.project, member=juan, is_active=True).exists()

    @pytest.mark.django_db
    def test_a_collaborator_never_sees_the_clients_portal(self, kfc, juan):
        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=True)
        assert client_brands(juan) == []
        with pytest.raises(PortalDenied):
            portal_for(juan, kfc.project_id)
        body = as_user(juan).get("/api/public/portal/").json()
        assert body == {"brands": [], "collaborator": True}


@pytest.mark.contract
class TestFollow:
    @pytest.mark.django_db
    def test_the_pieces_follow_the_tanda_forward_up_to_internal_review(self, tanda, create_user):
        project = tanda.project
        tanda.state = state(project, "Edición")
        tanda.save()
        assert follow_tanda(tanda, create_user.id) == 3
        assert set(Issue.objects.filter(parent=tanda).values_list("state__name", flat=True)) == {"Edición"}

        tanda.state = state(project, "Revisión interna")
        tanda.save()
        follow_tanda(tanda, create_user.id)
        assert set(Issue.objects.filter(parent=tanda).values_list("state__name", flat=True)) == {"Revisión interna"}

    @pytest.mark.django_db
    def test_from_internal_review_on_each_piece_moves_alone(self, tanda, create_user):
        project = tanda.project
        tanda.state = state(project, "Aprobación cliente")
        tanda.save()
        assert follow_tanda(tanda, create_user.id) == 0
        assert set(Issue.objects.filter(parent=tanda).values_list("state__name", flat=True)) == {"Producción"}

    @pytest.mark.django_db
    def test_a_piece_ahead_or_done_stays_and_going_back_moves_nothing(self, tanda, create_user):
        project = tanda.project
        ahead, done, behind = Issue.objects.filter(parent=tanda).order_by("sequence_id")
        ahead.state = state(project, "Aprobación cliente")
        ahead.save()
        done.state = state(project, "Publicado")
        done.save()
        tanda.state = state(project, "Edición")
        tanda.save()
        assert follow_tanda(tanda, create_user.id) == 1
        behind.refresh_from_db()
        assert behind.state.name == "Edición"
        assert Issue.objects.get(pk=ahead.pk).state.name == "Aprobación cliente"
        assert Issue.objects.get(pk=done.pk).state.name == "Publicado"

        tanda.state = state(project, "Producción")
        tanda.save()
        assert follow_tanda(tanda, create_user.id) == 0

    @pytest.mark.django_db
    def test_a_state_change_of_a_tanda_from_any_path_moves_its_pieces(self, tanda, create_user):
        tanda.state = state(tanda.project, "Edición")
        tanda.save()
        dispatch_shoot_events(
            "issue.activity.updated",
            str(tanda.id),
            str(create_user.id),
            requested_data=json.dumps({"state_id": str(tanda.state_id)}),
        )
        assert set(Issue.objects.filter(parent=tanda).values_list("state__name", flat=True)) == {"Edición"}

    @pytest.mark.django_db
    def test_a_plain_work_item_with_sub_items_is_not_a_tanda(self, kfc, create_user):
        parent = work_item(kfc.project, "No es tanda")
        child = work_item(kfc.project, "Hija", parent=parent)
        parent.state = state(kfc.project, "Edición")
        parent.save()
        dispatch_shoot_events(
            "issue.activity.updated",
            str(parent.id),
            str(create_user.id),
            json.dumps({"state_id": str(parent.state_id)}),
        )
        child.refresh_from_db()
        assert child.state.name == "Producción"


@pytest.mark.contract
class TestTeam:
    @pytest.mark.django_db
    def test_the_team_makes_a_work_item_a_tanda_and_picks_the_filmmaker(
        self, session_client, workspace, kfc, create_user
    ):
        project = kfc.project
        ProjectMember.objects.get_or_create(
            project=project, member=create_user, defaults={"role": 20, "workspace_id": project.workspace_id}
        )
        tanda = work_item(project, "Tanda")
        url = f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{tanda.id}/zil-shoot/"

        before = session_client.get(url).json()
        assert before["is_brand"] and before["shoot"] is None
        assert [c["email"] for c in before["collaborators"]] == ["juan@film.test"]

        filmmaker = before["collaborators"][0]["id"]
        made = session_client.put(url, {"shoot_date": "2026-12-02", "filmmaker_id": filmmaker}, format="json")
        assert made.status_code == status.HTTP_200_OK, made.data
        assert made.json()["shoot"]["filmmaker"]["email"] == "juan@film.test"
        assert made.json()["shoot"]["shoot_date"] == "2026-12-02"

        assert session_client.delete(url).json()["shoot"] is None

    @pytest.mark.django_db
    def test_the_filmmaker_must_be_a_collaborator_of_the_brand(self, workspace, kfc, create_user):
        tanda = work_item(kfc.project, "Tanda")
        client_row = ZilBrandClient.objects.get(brand_project=kfc, email="cliente@kfc.test")
        with pytest.raises(ShootError):
            save_shoot(tanda, {"filmmaker_id": str(client_row.id)}, create_user)

    @pytest.mark.django_db
    def test_a_new_filmmaker_hears_of_the_tanda_by_email(self, tanda, emails, django_capture_on_commit_callbacks):
        other = work_item(tanda.project, "Otra tanda")
        filmmaker = ZilBrandClient.objects.get(email="juan@film.test")
        emails.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            save_shoot(other, {"filmmaker_id": str(filmmaker.id)}, tanda.created_by or filmmaker.user)
        assert emails.called


@pytest.mark.contract
class TestPortal:
    @pytest.mark.django_db
    def test_the_filmmaker_sees_their_tandas_with_pieces_and_scripts(self, tanda, juan):
        client = as_user(juan)
        shoots = client.get("/api/public/portal/shoots/").json()["shoots"]
        assert [s["name"] for s in shoots] == ["Tanda 02/12"]
        assert shoots[0]["pieces"] == 3 and shoots[0]["location"] == "Local Palermo"

        detail = client.get(f"/api/public/portal/shoots/{shoots[0]['id']}/").json()
        assert [p["name"] for p in detail["pieces"]] == ["Bacon", "Último bocado", "Combo"]
        assert detail["pieces"][0]["description_html"] == "<p>Bacon guion</p>"

    @pytest.mark.django_db
    def test_someone_else_or_a_brand_left_gives_nothing(self, tanda, juan, workspace):
        shoot = ZilShoot.objects.get(issue=tanda)
        stranger = User.objects.create(email="otro@film.test", username="otro")
        assert as_user(stranger).get(f"/api/public/portal/shoots/{shoot.id}/").status_code == 404
        push(workspace, [brand(KFC, "KFC", clients=["cliente@kfc.test"])])
        assert as_user(juan).get("/api/public/portal/shoots/").json()["shoots"] == []

    @pytest.mark.django_db
    def test_grabado_leaves_the_link_and_sends_the_tanda_to_editing(
        self, tanda, juan, django_capture_on_commit_callbacks
    ):
        shoot = ZilShoot.objects.get(issue=tanda)
        client = as_user(juan)
        bad = client.post(f"/api/public/portal/shoots/{shoot.id}/recorded/", {"link": "drive"}, format="json")
        assert bad.status_code == 400
        with django_capture_on_commit_callbacks(execute=True):
            done = client.post(
                f"/api/public/portal/shoots/{shoot.id}/recorded/",
                {"link": "https://drive.google.com/drive/folders/abc"},
                format="json",
            )
        assert done.status_code == 200, done.data
        shoot.refresh_from_db()
        tanda.refresh_from_db()
        assert shoot.recorded_link == "https://drive.google.com/drive/folders/abc" and shoot.recorded_by_id == juan.id
        assert tanda.state.name == "Edición"
        assert IssueLink.objects.filter(issue=tanda, url="https://drive.google.com/drive/folders/abc").exists()
        assert IssueComment.objects.filter(issue=tanda, access="INTERNAL", actor=juan).exists()

    @pytest.mark.django_db
    def test_a_piece_not_shot_leaves_the_tanda(self, tanda, juan):
        shoot = ZilShoot.objects.get(issue=tanda)
        piece = Issue.objects.filter(parent=tanda).order_by("sequence_id").first()
        detail = as_user(juan).delete(f"/api/public/portal/shoots/{shoot.id}/pieces/{piece.id}/").json()
        assert len(detail["pieces"]) == 2
        piece.refresh_from_db()
        assert piece.parent_id is None and piece.state.name == "Producción"

    @pytest.mark.django_db
    def test_the_filmmaker_writes_internal_comments_only(self, tanda, juan):
        shoot = ZilShoot.objects.get(issue=tanda)
        made = as_user(juan).post(
            f"/api/public/portal/shoots/{shoot.id}/comments/", {"text": "Llego 10 min tarde"}, format="json"
        )
        assert made.status_code == 201
        assert IssueComment.objects.get(issue=tanda, actor=juan).access == "INTERNAL"

    @pytest.mark.django_db
    def test_record_shoot_refuses_a_link_that_is_not_a_web_address(self, tanda, juan):
        with pytest.raises(ShootError):
            record_shoot(ZilShoot.objects.get(issue=tanda), "javascript:alert(1)", juan)
        assert ZilShoot.objects.get(issue=tanda).recorded_at is None
        assert timezone.now()


@pytest.mark.contract
class TestMore:
    @pytest.mark.django_db
    def test_armar_tanda_takes_the_approved_scripts_and_again_the_new_ones(self, kfc, create_user):
        project = kfc.project
        batch = ZilScriptBatch.objects.create(project=project, title="Guiones diciembre")
        posts = []
        for position, status_ in enumerate(("approved", "approved", "review")):
            post = work_item(project, f"Guion {position}")
            ZilScript.objects.create(batch=batch, project=project, issue=post, position=position, status=status_)
            posts.append(post)
        with pytest.raises(ShootError):
            shoot_from_batch(ZilScriptBatch.objects.create(project=project, title="Vacío"), create_user)

        shoot, taken = shoot_from_batch(batch, create_user)
        assert taken == 2 and shoot.issue.name == "Guiones diciembre" and shoot.issue.state.name == "Producción"
        assert set(Issue.objects.filter(parent=shoot.issue).values_list("pk", flat=True)) == {posts[0].pk, posts[1].pk}

        ZilScript.objects.filter(issue=posts[2]).update(status="approved")
        again, taken = shoot_from_batch(batch, create_user)
        assert again.pk == shoot.pk and taken == 1
        assert Issue.objects.filter(parent=shoot.issue).count() == 3

    @pytest.mark.django_db
    def test_a_published_post_is_not_offered_for_a_tanda(self, kfc, create_user):
        project = kfc.project
        batch = ZilScriptBatch.objects.create(project=project, title="Noviembre")
        post = work_item(project, "Ya salió")
        post.state = State.objects.get(project=project, name="Publicado")
        post.save()
        ZilScript.objects.create(batch=batch, project=project, issue=post, position=0, status="approved")

        assert batch_shoot(batch) == (None, 0)
        assert outcome(post) == "published"
        assert outcome(Issue(state=None, external_source="carga-historica")) == "unpublished"
        assert outcome(work_item(project, "En camino")) is None
        with pytest.raises(ShootError):
            shoot_from_batch(batch, create_user)

    @pytest.mark.django_db
    def test_the_tanda_shows_con_cambios_while_the_client_sent_pieces_back(self, tanda, create_user):
        piece = Issue.objects.filter(parent=tanda).first()
        ZilPostReview.objects.create(issue=piece, project=tanda.project, started_at=timezone.now(), rounds_used=1)
        piece.state = state(tanda.project, "Edición")
        piece.save()
        dispatch_shoot_events(
            "issue.activity.updated", str(piece.id), str(create_user.id), json.dumps({"state_id": "x"})
        )
        assert IssueLabel.objects.filter(issue=tanda, label__name=CHANGES_LABEL).exists()
        assert mark_changes(tanda)
        piece.state = state(tanda.project, "Programado")
        piece.save()
        assert not mark_changes(tanda)

    @pytest.mark.django_db
    def test_the_filmmaker_is_reminded_the_day_before_once(self, tanda, emails):
        from datetime import date

        emails.reset_mock()
        assert remind_filmmakers(today=date(2026, 12, 1)) == 1
        assert emails.call_count == 1
        assert remind_filmmakers(today=date(2026, 12, 1)) == 0
        assert remind_filmmakers(today=date(2026, 11, 30)) == 0


@pytest.mark.contract
class TestDriveFolder:
    @pytest.mark.django_db
    def test_the_date_asks_workspace_for_the_folder_and_keeps_it_on_the_tanda(
        self, kfc, create_user, django_capture_on_commit_callbacks
    ):
        tanda = work_item(kfc.project, "Tanda")
        work_item(kfc.project, "Bacon", parent=tanda)
        answer = mock.Mock(status_code=200, json=lambda: {"url": "https://drive.google.com/drive/folders/dia"})
        with (
            mock.patch("plane.utils.zil_client.zil_enabled", return_value=True),
            mock.patch("plane.utils.zil_client._post", return_value=answer) as post,
            django_capture_on_commit_callbacks(execute=True),
        ):
            save_shoot(tanda, {"shoot_date": "2026-12-16"}, create_user)
        path, body = post.call_args[0]
        assert path == "/api/zil/shoot-folder"
        assert body["brandId"] == KFC and body["date"] == "2026-12-16" and body["email"] == create_user.email
        assert [p["title"] for p in body["pieces"]] == ["Bacon"]
        shoot = ZilShoot.objects.get(issue=tanda)
        assert shoot.drive_folder_url == "https://drive.google.com/drive/folders/dia"
        assert IssueLink.objects.filter(issue=tanda, title="Carpeta de la jornada").count() == 1

    @pytest.mark.django_db
    def test_without_a_folder_from_workspace_nothing_breaks(self, kfc, create_user, django_capture_on_commit_callbacks):
        tanda = work_item(kfc.project, "Tanda")
        answer = mock.Mock(status_code=409, text="NO_BRAND_FOLDER")
        with (
            mock.patch("plane.utils.zil_client.zil_enabled", return_value=True),
            mock.patch("plane.utils.zil_client._post", return_value=answer),
            django_capture_on_commit_callbacks(execute=True),
        ):
            save_shoot(tanda, {"shoot_date": "2026-12-16"}, create_user)
        assert ZilShoot.objects.get(issue=tanda).drive_folder_url == ""
