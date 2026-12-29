# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Scripts written straight in Ops ("Guiones" tab) and reviewed by the brand's clients in the portal."""

import json
import uuid
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueAssignee,
    IssueComment,
    IssueLabel,
    Label,
    Notification,
    User,
    ZilBrandProject,
    ZilClientPortal,
    ZilPostReview,
    ZilScript,
    ZilScriptComment,
    ZilScriptVerdict,
)

KFC = "0123456789abcdef0123c001"
WENDYS = "0123456789abcdef0123c002"
EMAIL_TASK = "plane.bgtasks.agent_pipeline_task.send_support_email_task.delay"
ACTIVITY_TASK = "plane.bgtasks.issue_activities_task.issue_activity.delay"


@pytest.fixture(autouse=True)
def service_key():
    with mock.patch.dict("os.environ", {"ZIL_SERVICE_SECRET": "secret"}):
        yield


@pytest.fixture(autouse=True)
def activities():
    with mock.patch(ACTIVITY_TASK) as task:
        yield task


@pytest.fixture
def emails():
    with mock.patch(EMAIL_TASK) as task:
        yield task


def push(workspace, brands):
    client = APIClient()
    client.credentials(HTTP_X_ZIL_SERVICE_KEY="secret")
    body = {"workspace_slug": workspace.slug, "brands": brands, "authoritative": True}
    response = client.post("/api/zil/sync/brand-projects/", body, format="json")
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data


def brand(brand_id, name, clients=(), team=()):
    members = [{"email": e} for e in team] + [{"email": e, "role": "client"} for e in clients]
    return {
        "brandId": brand_id,
        "name": name,
        "logo": f"https://zil.test/logos/{brand_id}.png",
        "color": "#E2231A",
        "status": "active",
        "members": members,
        "membersAuthoritative": True,
    }


def as_user(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def kfc(workspace, emails):
    """KFC with a CM (cm@zil.test), a client (cliente@kfc.test) and its portal on (2 rounds, 7 days)."""
    push(
        workspace,
        [
            brand(KFC, "KFC", clients=["cliente@kfc.test"], team=["cm@zil.test"]),
            brand(WENDYS, "Wendys", clients=["otra@w.test"]),
        ],
    )
    mapping = ZilBrandProject.objects.select_related("project").get(zil_brand_id=KFC)
    ZilClientPortal.objects.filter(project=mapping.project).update(enabled=True, change_rounds=2, change_days=7)
    for email in ("cliente@kfc.test", "otra@w.test"):
        User.objects.filter(email=email).update(last_login_time=timezone.now(), is_password_autoset=False)
    return mapping


@pytest.fixture
def cm(kfc):
    return as_user(User.objects.get(email="cm@zil.test"))


@pytest.fixture
def cliente(kfc):
    return as_user(User.objects.get(email="cliente@kfc.test"))


def team_url(workspace, project, path=""):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/zil-scripts/{path}"


def portal_url(project, path=""):
    return f"/api/public/portal/{project.id}/scripts/{path}"


def write(script, title="Mantenimiento de planta", **extra):
    """A ready script (with its publish date), as the panel sends it."""
    parts = [dict(part, voice=f"{part['label']}: lo que se dice") for part in script["parts"]]
    return {
        **script,
        "title": title,
        "parts": parts,
        "publish_date": script.get("publish_date") or "2026-12-17",
        **extra,
    }


def new_batch(cm, workspace, project, count=3):
    response = cm.post(team_url(workspace, project), {"title": "Diciembre", "count": count}, format="json")
    assert response.status_code == status.HTTP_201_CREATED, response.data
    return response.data


def save(cm, workspace, project, batch, script):
    response = cm.put(team_url(workspace, project, f"{batch['id']}/scripts/{script['id']}/"), script, format="json")
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data


def resolve_all(cm, workspace, project, batch, script):
    """The team takes care of everything the client asked for on the script."""
    base = team_url(workspace, project, f"{batch['id']}/scripts/{script['id']}/comments/")
    for comment in ZilScriptComment.objects.filter(script_id=script["id"], from_client=True, resolved_at=None):
        response = cm.patch(f"{base}{comment.id}/", {"resolved": True, "quote": comment.quote}, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data


def sent_batch(cm, workspace, project, count=3):
    """A batch whose scripts are all written and sent to the client."""
    batch = new_batch(cm, workspace, project, count)
    scripts = [
        save(cm, workspace, project, batch, write(s, title=f"Guion {i}")) for i, s in enumerate(batch["scripts"])
    ]
    response = cm.post(
        team_url(workspace, project, f"{batch['id']}/send/"), {"scripts": [s["id"] for s in scripts]}, format="json"
    )
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data


@pytest.mark.contract
class TestTeam:
    @pytest.mark.django_db
    def test_a_new_tab_makes_one_post_per_script_in_guion_with_hook_cuerpo_cierre(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=3)

        assert [s["code"] for s in batch["scripts"]] == ["01", "02", "03"]
        assert [p["label"] for p in batch["scripts"][0]["parts"]] == ["Hook", "Cuerpo", "Cierre"]
        scripts = ZilScript.objects.filter(batch_id=batch["id"]).select_related("issue__state")
        assert {s.issue.state.name for s in scripts} == {"Guion"}
        assert all(s.status == "draft" for s in scripts)
        listed = cm.get(team_url(workspace, kfc.project)).data["batches"]
        assert [b["title"] for b in listed] == ["Diciembre"]

    @pytest.mark.django_db
    def test_a_tab_needs_a_name_and_between_1_and_60_scripts(self, workspace, kfc, cm):
        for body in ({"title": "", "count": 3}, {"title": "Enero", "count": 0}, {"title": "Enero", "count": 61}):
            response = cm.post(team_url(workspace, kfc.project), body, format="json")
            assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.django_db
    def test_saving_keeps_the_post_in_step_name_date_and_network_and_format_labels(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        body = write(script, details={**script["details"], "network": "TikTok", "format": "Reel"})
        saved = save(cm, workspace, kfc.project, batch, {**body, "publish_date": "2026-12-17"})

        issue = ZilScript.objects.get(pk=script["id"]).issue
        assert issue.name == "Mantenimiento de planta" and str(issue.target_date) == "2026-12-17"
        labels = set(IssueLabel.objects.filter(issue=issue).values_list("label__name", flat=True))
        assert labels == {"TikTok", "Reel"}
        assert saved["title"] == "Mantenimiento de planta"
        bad = cm.put(
            team_url(workspace, kfc.project, f"{batch['id']}/scripts/{script['id']}/"),
            {**body, "publish_date": "mañana"},
            format="json",
        )
        assert bad.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.django_db
    def test_only_ready_scripts_go_and_the_client_gets_one_email(self, workspace, kfc, cm, emails):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        ready = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        emails.reset_mock()

        response = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"),
            {"scripts": [ready["id"], batch["scripts"][1]["id"]]},
            format="json",
        )

        statuses = {s["id"]: s["status"] for s in response.data["scripts"]}
        assert statuses == {ready["id"]: "review", batch["scripts"][1]["id"]: "draft"}
        # in the email of the batch, not at once
        assert not emails.called
        news = EmailNotificationLog.objects.get(entity="client_portal")
        assert (news.receiver.email, str(news.entity_identifier)) == ("cliente@kfc.test", ready["id"])

    @pytest.mark.django_db
    def test_with_the_portal_off_nothing_is_sent(self, workspace, kfc, cm):
        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=False)
        batch = new_batch(cm, workspace, kfc.project, count=1)
        ready = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))

        response = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [ready["id"]]}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST and response.data["code"] == "portal_off"
        assert ZilScript.objects.get(pk=ready["id"]).status == "draft"

    @pytest.mark.django_db
    def test_a_new_script_starts_empty_so_typing_never_appends_to_a_default(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]

        assert [p["time"] for p in script["parts"]] == ["", "", ""]
        assert script["title"] == "" and script["objective"] == "" and script["publish_date"] is None
        assert script["details"]["speaker"] == "" and script["details"]["duration"] == ""
        assert script["client_feedback"] is None

    @pytest.mark.django_db
    def test_a_script_without_publish_date_is_never_sent(self, workspace, kfc, cm, cliente, emails):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        undated, dated = batch["scripts"]
        undated = save(cm, workspace, kfc.project, batch, write(undated, title="Sin fecha", publish_date=""))
        dated = save(cm, workspace, kfc.project, batch, write(dated, title="Con fecha"))
        emails.reset_mock()

        response = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"),
            {"scripts": [undated["id"], dated["id"]]},
            format="json",
        )

        statuses = {s["id"]: s["status"] for s in response.data["scripts"]}
        assert statuses == {undated["id"]: "draft", dated["id"]: "review"}
        # only the dated one reaches the client
        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"]
        assert [s["id"] for s in seen] == [dated["id"]]

    @pytest.mark.django_db
    def test_a_script_nobody_sent_can_be_deleted_with_its_post(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=3)
        gone, keep, _ = batch["scripts"]
        issue_id = ZilScript.objects.get(pk=gone["id"]).issue_id

        response = cm.delete(team_url(workspace, kfc.project, f"{batch['id']}/scripts/{gone['id']}/"))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Issue.objects.filter(pk=issue_id).exists()
        listed = cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"]
        assert [s["id"] for s in listed][0] == keep["id"] and len(listed) == 2
        # a new script after deleting doesn't repeat a number
        added = cm.post(team_url(workspace, kfc.project, f"{batch['id']}/scripts/"), {}, format="json").data
        assert added["code"] == "04"

    @pytest.mark.django_db
    def test_a_script_already_sent_cannot_be_deleted(self, workspace, kfc, cm):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]

        response = cm.delete(team_url(workspace, kfc.project, f"{batch['id']}/scripts/{script['id']}/"))

        assert response.status_code == status.HTTP_400_BAD_REQUEST and response.data["code"] == "already_sent"
        assert Issue.objects.filter(pk=script["issue_id"]).exists()
        assert len(cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"]) == 1

    @pytest.mark.django_db
    def test_deleting_a_script_is_for_the_team_of_that_brand_only(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        url = team_url(workspace, kfc.project, f"{batch['id']}/scripts/{batch['scripts'][0]['id']}/")

        assert cliente.delete(url).status_code in (403, 404)
        assert ZilScript.objects.filter(pk=batch["scripts"][0]["id"]).exists()

    @pytest.mark.django_db
    def test_a_tab_can_be_renamed_and_untitled_posts_follow_its_name(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        titled = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Mantenimiento de planta"))
        long_name = "Enero 2027 · Campaña de lanzamiento de la nueva línea de pollo crispy"

        response = cm.patch(
            team_url(workspace, kfc.project, f"{batch['id']}/"), {"title": f"  {long_name}  "}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["title"] == long_name and len(response.data["scripts"]) == 2
        assert cm.get(team_url(workspace, kfc.project)).data["batches"][0]["title"] == long_name
        names = {s.code: s.issue.name for s in ZilScript.objects.filter(batch_id=batch["id"]).select_related("issue")}
        assert names["01"] == titled["title"] and names["02"] == f"Guion 02 · {long_name}"

    @pytest.mark.django_db
    def test_a_tab_keeps_a_name_and_only_its_own_team_renames_it(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        url = team_url(workspace, kfc.project, f"{batch['id']}/")

        assert cm.patch(url, {"title": "   "}, format="json").status_code == status.HTTP_400_BAD_REQUEST
        assert cm.patch(url, {}, format="json").status_code == status.HTTP_400_BAD_REQUEST
        assert cliente.patch(url, {"title": "Mío"}, format="json").status_code in (403, 404)
        missing = team_url(workspace, kfc.project, f"{uuid.uuid4()}/")
        assert cm.patch(missing, {"title": "X"}, format="json").status_code == status.HTTP_404_NOT_FOUND
        assert cm.get(team_url(workspace, kfc.project)).data["batches"][0]["title"] == "Diciembre"

    @pytest.mark.django_db
    def test_the_team_reads_what_the_client_asked_next_to_the_script(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        save(
            cm,
            workspace,
            kfc.project,
            batch,
            {**script, "questions": [{"id": "q1", "text": "¿Qué modelos hay en stock para la promoción de enero?"}]},
        )
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")
        base = portal_url(kfc.project, f"{batch['id']}/")
        comment = {
            "id": "c1",
            "part_id": script["parts"][1]["id"],
            "quote": "Cuerpo: lo que se dice",
            "text": "Más corto y sin mencionar el precio, que cambia cada semana.",
        }
        cliente.put(
            f"{base}{script['id']}/verdict/",
            {"decision": "changes", "comments": [comment], "answers": {"q1": "Dogo 180 y Pickup 250"}},
            format="json",
        )
        assert cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"][0]["client_feedback"] is None
        cliente.post(f"{base}send/", {"confirm": True}, format="json")

        listed = cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"][0]

        assert listed["client_feedback"] == {
            "version": 2,
            "comments": [
                {"part_id": comment["part_id"], "quote": comment["quote"], "text": comment["text"]},
            ],
            "answers": [
                {"question": "¿Qué modelos hay en stock para la promoción de enero?", "answer": "Dogo 180 y Pickup 250"}
            ],
        }
        # sent again, it is the client's turn: their old comments no longer sit on the script
        save(cm, workspace, kfc.project, batch, write(listed, title="Corregido"))
        resolve_all(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")
        assert cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"][0]["client_feedback"] is None

    @pytest.mark.django_db
    def test_the_client_cannot_use_the_team_panel(self, workspace, kfc, cliente):
        assert cliente.get(team_url(workspace, kfc.project)).status_code in (403, 404)


@pytest.mark.contract
class TestPortal:
    @pytest.mark.django_db
    def test_the_client_sees_the_batch_card_and_only_what_is_meant_for_them(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        script = write(batch["scripts"][0])
        script["boxes"]["production"] = {"text": "Planos internos", "client_visible": False}
        script["boxes"]["copy"] = {"text": "El copy", "client_visible": True}
        save(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        cards = cliente.get(portal_url(kfc.project)).data["batches"]
        assert cards == [{"id": batch["id"], "title": "Diciembre", "count": 1, "reviewed": 0}]
        detail = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data
        seen = detail["batch"]["scripts"]
        assert [s["id"] for s in seen] == [script["id"]]  # the draft one never leaves
        assert [section["kind"] for section in seen[0]["sections"]] == ["copy"]
        assert "Planos internos" not in str(detail)
        assert detail["batch"]["review"]["left"] == 2 and detail["batch"]["review"]["open"]

    @pytest.mark.django_db
    def test_a_client_of_another_brand_sees_nothing(self, workspace, kfc, cm):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        otra = as_user(User.objects.get(email="otra@w.test"))
        assert otra.get(portal_url(kfc.project)).status_code == status.HTTP_404_NOT_FOUND
        assert otra.get(portal_url(kfc.project, f"{batch['id']}/")).status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_the_team_previews_but_never_decides(self, workspace, kfc, cm):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script_id = batch["scripts"][0]["id"]
        assert cm.get(portal_url(kfc.project, f"{batch['id']}/")).status_code == status.HTTP_200_OK
        response = cm.put(
            portal_url(kfc.project, f"{batch['id']}/{script_id}/verdict/"), {"decision": "approved"}, format="json"
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.django_db
    def test_the_review_applies_each_decision_and_the_team_hears_it_once(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=3)
        a, b, c = batch["scripts"]
        question = {"id": "q1", "text": "¿Qué modelos hay en stock?"}
        save(cm, workspace, kfc.project, batch, {**a, "questions": [question]})
        # the question was added after sending: it reaches the client as the next version
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [a["id"]]}, format="json")
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{a['id']}/verdict/", {"decision": "approved", "answers": {"q1": "Dogo 180"}}, format="json")
        comment = {"id": "c1", "part_id": b["parts"][1]["id"], "quote": "lo que se dice", "text": "Más corto"}
        cliente.put(f"{base}{b['id']}/verdict/", {"decision": "changes", "comments": [comment]}, format="json")
        cliente.put(f"{base}{c['id']}/verdict/", {"decision": "discarded", "reason": "Ya lo hicimos"}, format="json")
        assert cliente.get(portal_url(kfc.project)).data["batches"][0]["reviewed"] == 3

        response = cliente.post(f"{base}send/", {"confirm": True}, format="json")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["counts"] == {"approved": 1, "changes": 1, "discarded": 1}
        scripts = {s.id.hex: s for s in ZilScript.objects.filter(batch_id=batch["id"]).select_related("issue__state")}
        get = lambda raw: scripts[raw.replace("-", "")]  # noqa: E731
        assert get(a["id"]).status == "approved" and get(a["id"]).issue.state.name == "Producción"
        assert get(b["id"]).status == "changes" and get(b["id"]).rounds_used == 1
        assert get(c["id"]).status == "discarded" and get(c["id"]).issue.state.name == "Idea"
        texts = " ".join(IssueComment.objects.filter(access="EXTERNAL").values_list("comment_html", flat=True))
        assert "Dogo 180" in texts and "«lo que se dice»" in texts and "Más corto" in texts and "Ya lo hicimos" in texts
        # one notice per person of the team (no CM set here: the project's team), for the whole review
        notices = Notification.objects.filter(title__contains="revisó")
        assert notices.count() == notices.values("receiver").distinct().count() >= 1
        # the notice opens the script that needs changes, not the first reviewed (the approved one)
        for notice in notices:
            assert notice.entity_identifier == get(b["id"]).issue_id
            assert notice.data["issue"]["id"] == str(get(b["id"]).issue_id)
            assert notice.data["zil_scripts"] == {
                "batch_id": batch["id"],
                "script_id": b["id"],
                "path": f"/{workspace.slug}/projects/{kfc.project.id}/scripts?script={b['id']}",
            }
        assert not ZilScriptVerdict.objects.exists()
        # nothing left to review: the card goes away
        assert cliente.get(portal_url(kfc.project)).data["batches"] == []

    @pytest.mark.django_db
    def test_with_nothing_to_fix_the_notice_opens_the_first_script_reviewed(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=2)
        a, b = batch["scripts"]
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{b['id']}/verdict/", {"decision": "approved"}, format="json")
        cliente.put(f"{base}{a['id']}/verdict/", {"decision": "approved"}, format="json")

        cliente.post(f"{base}send/", {"confirm": True}, format="json")

        notices = Notification.objects.filter(title__contains="revisó")
        assert notices.exists()
        assert {n.data["zil_scripts"]["script_id"] for n in notices} == {a["id"]}

    @pytest.mark.django_db
    def test_changes_are_refused_once_the_rounds_are_used(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = ZilScript.objects.get(pk=batch["scripts"][0]["id"])
        script.rounds_used = 2
        script.save()
        base = portal_url(kfc.project, f"{batch['id']}/")
        comment = {"id": "c1", "part_id": batch["scripts"][0]["parts"][0]["id"], "quote": "x", "text": "y"}
        cliente.put(f"{base}{script.id}/verdict/", {"decision": "changes", "comments": [comment]}, format="json")

        response = cliente.post(f"{base}send/", {"confirm": True}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        script.refresh_from_db()
        assert script.status == "review" and script.rounds_used == 2

    @pytest.mark.django_db
    def test_changes_are_refused_when_the_time_is_over(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        ZilScript.objects.filter(batch_id=batch["id"]).update(sent_at=timezone.now() - timedelta(days=30))
        script_id = batch["scripts"][0]["id"]
        base = portal_url(kfc.project, f"{batch['id']}/")
        comment = {"id": "c1", "part_id": batch["scripts"][0]["parts"][0]["id"], "quote": "x", "text": "y"}
        cliente.put(f"{base}{script_id}/verdict/", {"decision": "changes", "comments": [comment]}, format="json")

        assert cliente.post(f"{base}send/", {"confirm": True}, format="json").status_code == 400
        # approving is still possible
        cliente.put(f"{base}{script_id}/verdict/", {"decision": "approved"}, format="json")
        assert cliente.post(f"{base}send/", {"confirm": True}, format="json").status_code == 200

    @pytest.mark.django_db
    def test_a_script_sent_again_after_changes_is_a_new_version_with_a_clean_review(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        base = portal_url(kfc.project, f"{batch['id']}/")
        comment = {"id": "c1", "part_id": script["parts"][0]["id"], "quote": "x", "text": "y"}
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "changes", "comments": [comment]}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        # nothing fixed yet: nothing goes back
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")
        assert ZilScript.objects.get(pk=script["id"]).status == "changes"

        save(cm, workspace, kfc.project, batch, write(script, title="Corregido"))
        resolve_all(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        again = ZilScript.objects.get(pk=script["id"])
        assert again.status == "review" and again.version == 2 and again.rounds_used == 1
        detail = cliente.get(base).data
        assert detail["verdicts"] == {} and detail["batch"]["review"]["left"] == 1

    @pytest.mark.django_db
    def test_a_decided_script_cannot_be_changed_by_the_client(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script_id = batch["scripts"][0]["id"]
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{script_id}/verdict/", {"decision": "approved"}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")

        response = cliente.put(f"{base}{script_id}/verdict/", {"decision": "discarded"}, format="json")

        assert response.status_code == status.HTTP_409_CONFLICT
        assert cliente.get(base).data["verdicts"][script_id]["decision"] == "approved"


def versions(cm, workspace, project, batch, script):
    response = cm.get(team_url(workspace, project, f"{batch['id']}/scripts/{script['id']}/versions/"))
    assert response.status_code == status.HTTP_200_OK, response.data
    return response.data["versions"]


@pytest.mark.contract
class TestVersions:
    @pytest.mark.django_db
    def test_the_client_keeps_the_copy_they_were_sent_while_the_team_edits(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]

        saved = save(cm, workspace, kfc.project, batch, {**script, "title": "Otro título"})

        assert saved["unsent_changes"] is True
        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"][0]
        assert seen["title"] == "Guion 0" and seen["version"] == 1

    @pytest.mark.django_db
    def test_sending_the_edit_makes_v2_and_the_client_sees_what_changed_and_what_they_asked(
        self, workspace, kfc, cm, cliente
    ):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        hook = script["parts"][0]
        base = portal_url(kfc.project, f"{batch['id']}/")
        comment = {"id": "c1", "part_id": hook["id"], "quote": "Hook", "text": "Más directo"}
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "changes", "comments": [comment]}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")

        fixed = {**script, "parts": [{**hook, "voice": "Nuevo hook"}, *script["parts"][1:]]}
        save(cm, workspace, kfc.project, batch, fixed)
        resolve_all(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        seen = cliente.get(base).data["batch"]["scripts"][0]
        assert seen["version"] == 2 and seen["waiting"]
        assert seen["changes"] == {hook["id"]: {"voice": hook["voice"]}}
        assert seen["previous_feedback"]["version"] == 1
        assert seen["previous_feedback"]["comments"][0]["text"] == "Más directo"
        sent = [v["number"] for v in versions(cm, workspace, kfc.project, batch, script) if v["kind"] == "sent"]
        assert sent == [2, 1]

    @pytest.mark.django_db
    def test_an_approved_script_edited_and_sent_again_goes_back_to_review(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "approved"}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        assert ZilScript.objects.get(pk=script["id"]).issue.state.name == "Producción"

        save(cm, workspace, kfc.project, batch, {**script, "title": "Cambió el producto"})
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        again = ZilScript.objects.select_related("issue__state").get(pk=script["id"])
        assert again.status == "review" and again.version == 2 and again.issue.state.name == "Guion"

    @pytest.mark.django_db
    def test_a_persons_saves_group_into_one_stretch_and_restoring_keeps_the_current_text(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        save(cm, workspace, kfc.project, batch, write(script, title="Primera idea"))
        save(cm, workspace, kfc.project, batch, write(script, title="Primera idea, mejor"))
        edits = [v for v in versions(cm, workspace, kfc.project, batch, script) if v["kind"] == "edit"]
        assert len(edits) == 1 and edits[0]["content"]["title"] == "Primera idea, mejor"

        # an hour later, another stretch
        from plane.db.models import ZilScriptVersion

        ZilScriptVersion.objects.filter(pk=edits[0]["id"]).update(updated_at=timezone.now() - timedelta(hours=1))
        save(cm, workspace, kfc.project, batch, write(script, title="Segunda idea"))
        first = edits[0]["id"]

        restored = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/scripts/{script['id']}/versions/"),
            {"version": first},
            format="json",
        )

        assert restored.status_code == status.HTTP_200_OK and restored.data["title"] == "Primera idea, mejor"
        titles = [v["content"]["title"] for v in versions(cm, workspace, kfc.project, batch, script)]
        assert "Segunda idea" in titles  # the text before restoring is still there
        assert ZilScript.objects.get(pk=script["id"]).issue.name == "Primera idea, mejor"

    @pytest.mark.django_db
    def test_the_team_previews_a_tab_before_sending_anything(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Borrador"))

        preview = cm.get(portal_url(kfc.project, f"{batch['id']}/"))

        assert preview.status_code == status.HTTP_200_OK
        assert [s["title"] for s in preview.data["batch"]["scripts"]][0] == "Borrador"
        # the client sees nothing until it is sent
        assert cliente.get(portal_url(kfc.project, f"{batch['id']}/")).status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_each_script_has_its_own_rounds(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=2)
        ZilScript.objects.filter(pk=batch["scripts"][0]["id"]).update(rounds_used=2)

        seen = {s["id"]: s for s in cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"]}

        assert seen[batch["scripts"][0]["id"]]["review"]["open"] is False
        assert seen[batch["scripts"][1]["id"]]["review"]["open"] is True


@pytest.mark.contract
class TestEdgeCases:
    @pytest.mark.django_db
    def test_restoring_a_version_that_is_not_there_is_a_400(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        url = team_url(workspace, kfc.project, f"{batch['id']}/scripts/{batch['scripts'][0]['id']}/versions/")
        for version in ("no-es-un-id", "8f2a8d6e-0000-4000-8000-000000000000", None):
            assert cm.post(url, {"version": version}, format="json").status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.django_db
    def test_another_persons_newer_edit_is_never_overwritten(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        loaded = batch["scripts"][0]  # what both panels loaded
        other = as_user(User.objects.create(email="otra-cm@zil.test", username="otra-cm"))
        from plane.db.models import ProjectMember

        ProjectMember.objects.create(project=kfc.project, member=User.objects.get(email="otra-cm@zil.test"), role=15)
        save(other, workspace, kfc.project, batch, write(loaded, title="Lo de la otra persona"))

        stale = cm.put(
            team_url(workspace, kfc.project, f"{batch['id']}/scripts/{loaded['id']}/"),
            write(loaded, title="Lo mío"),
            format="json",
        )

        assert stale.status_code == status.HTTP_409_CONFLICT
        assert stale.data["script"]["title"] == "Lo de la otra persona"
        assert ZilScript.objects.get(pk=loaded["id"]).content["title"] == "Lo de la otra persona"
        # from the text they now have, the save goes through
        assert save(cm, workspace, kfc.project, batch, write(stale.data["script"], title="Lo mío"))["title"] == "Lo mío"

    @pytest.mark.django_db
    def test_my_own_saves_and_the_clients_review_never_count_as_a_conflict(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        loaded = batch["scripts"][0]
        save(cm, workspace, kfc.project, batch, write(loaded, title="Primera"))
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{loaded['id']}/verdict/", {"decision": "approved"}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")

        again = cm.put(
            team_url(workspace, kfc.project, f"{batch['id']}/scripts/{loaded['id']}/"),
            write(loaded, title="Segunda"),
            format="json",
        )

        assert again.status_code == status.HTTP_200_OK

    @pytest.mark.django_db
    def test_each_copy_gives_the_client_their_full_time(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        ZilScript.objects.filter(pk=script["id"]).update(sent_at=timezone.now() - timedelta(days=30))
        base = portal_url(kfc.project, f"{batch['id']}/")
        assert cliente.get(base).data["batch"]["scripts"][0]["review"]["open"] is False

        save(cm, workspace, kfc.project, batch, write(script, title="v2"))
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        assert cliente.get(base).data["batch"]["scripts"][0]["review"]["open"] is True

    @pytest.mark.django_db
    def test_the_api_refuses_empty_changes_and_a_discard_without_reason(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script_id = batch["scripts"][0]["id"]
        base = portal_url(kfc.project, f"{batch['id']}/")
        for verdict in ({"decision": "changes"}, {"decision": "discarded", "reason": "  "}):
            cliente.put(f"{base}{script_id}/verdict/", verdict, format="json")
            response = cliente.post(f"{base}send/", {"confirm": True}, format="json")
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            assert response.data["code"] in ("changes_empty", "reason_missing")
        assert ZilScript.objects.get(pk=script_id).status == "review"

    @pytest.mark.django_db
    def test_the_comment_counter_only_counts_the_current_copy(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        base = portal_url(kfc.project, f"{batch['id']}/")
        two = [
            {"id": "c1", "part_id": script["parts"][0]["id"], "quote": "Hook", "text": "uno"},
            {"id": "c2", "part_id": script["parts"][1]["id"], "quote": "Cuerpo", "text": "dos"},
        ]
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "changes", "comments": two}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        save(cm, workspace, kfc.project, batch, write(script, title="v2"))
        resolve_all(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")
        one = [{"id": "c3", "part_id": script["parts"][0]["id"], "quote": "Hook", "text": "tres"}]
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "changes", "comments": one}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")

        listed = cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"][0]

        assert listed["open_comments"] == 1

    @pytest.mark.django_db
    def test_another_projects_batch_is_not_reachable(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        wendys = ZilBrandProject.objects.get(zil_brand_id=WENDYS).project
        from plane.db.models import ProjectMember

        ProjectMember.objects.get_or_create(
            project=wendys, member=User.objects.get(email="cm@zil.test"), defaults={"role": 15}
        )
        script = batch["scripts"][0]
        assert (
            cm.put(
                team_url(workspace, wendys, f"{batch['id']}/scripts/{script['id']}/"), write(script), format="json"
            ).status_code
            == 404
        )
        assert (
            cm.post(
                team_url(workspace, wendys, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json"
            ).status_code
            == 404
        )

    @pytest.mark.django_db
    def test_a_guest_of_the_project_cannot_write_scripts(self, workspace, kfc):
        from plane.db.models import ProjectMember, WorkspaceMember

        guest = User.objects.create(email="invitado@zil.test", username="invitado")
        WorkspaceMember.objects.create(workspace=workspace, member=guest, role=5)
        ProjectMember.objects.create(project=kfc.project, member=guest, role=5)
        response = as_user(guest).post(team_url(workspace, kfc.project), {"title": "X", "count": 1}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.django_db
    def test_what_the_team_writes_reaches_the_client_as_text_never_as_html(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = write(batch["scripts"][0])
        script["boxes"]["copy"] = {"text": '<img src=x onerror="alert(1)">', "client_visible": True}
        script["boxes"]["references"] = {
            "text": 'javascript:alert(1)\nhttps://ok.test/"><script>',
            "client_visible": True,
        }
        save(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        sections = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"][0]["sections"]
        html = " ".join(section["html"] for section in sections)

        assert "<img" not in html and "<script" not in html and 'href="javascript' not in html

    @pytest.mark.django_db
    def test_the_references_reach_the_client_one_per_line_so_videos_can_play(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        shown, hidden = write(batch["scripts"][0]), write(batch["scripts"][1])
        shown["boxes"]["references"] = {
            "text": "  https://www.instagram.com/reel/DgvENhohMuK/  \n\n el de Nike, segundo 3\n",
            "client_visible": True,
        }
        hidden["boxes"]["references"] = {"text": "https://youtu.be/jNQXAC9IVRw", "client_visible": False}
        save(cm, workspace, kfc.project, batch, shown)
        save(cm, workspace, kfc.project, batch, hidden)
        cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"),
            {"scripts": [shown["id"], hidden["id"]]},
            format="json",
        )

        scripts = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"]
        by_id = {s["id"]: s for s in scripts}
        references = [s for s in by_id[shown["id"]]["sections"] if s["kind"] == "references"]
        assert references[0]["lines"] == ["https://www.instagram.com/reel/DgvENhohMuK/", "el de Nike, segundo 3"]
        assert not [s for s in by_id[hidden["id"]]["sections"] if s["kind"] == "references"]
        assert all("lines" not in s for s in by_id[shown["id"]]["sections"] if s["kind"] != "references")

    @pytest.mark.django_db
    def test_the_client_reacts_to_each_reference_and_the_team_sees_it(self, workspace, kfc, cm, cliente):
        reel, short, note = (
            "https://www.instagram.com/reel/DgvENhohMuK/",
            "https://youtube.com/shorts/jNQXAC9IVRw",
            "el de Nike, segundo 3",
        )
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = write(batch["scripts"][0])
        script["boxes"]["references"] = {"text": f"{reel}\n{short}\n{note}", "client_visible": True}
        save(cm, workspace, kfc.project, batch, script)
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")
        url = portal_url(kfc.project, f"{batch['id']}/{script['id']}/verdict/")

        saved = cliente.put(
            url,
            {
                "decision": "approved",
                # the order they reacted in is not the order they read them in
                "reactions": {short: "dislike", reel: "fire", "https://otro.test/": "like", note: "meh"},
            },
            format="json",
        )

        # only the copy's references and the two reactions there are
        assert saved.status_code == status.HTTP_200_OK, saved.data
        assert saved.data["reactions"] == {short: "dislike", reel: "fire"}
        reopened = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["verdicts"][script["id"]]
        assert reopened["reactions"] == {short: "dislike", reel: "fire"}

        sent = cliente.post(portal_url(kfc.project, f"{batch['id']}/send/"), {"confirm": True}, format="json")
        assert sent.status_code == status.HTTP_200_OK, sent.data

        # in Ops, in the team's order, on the post's comment
        texts = " ".join(IssueComment.objects.filter(access="EXTERNAL").values_list("comment_html", flat=True))
        assert texts.index(f'🔥 Me encanta: <a href="{reel}"') < texts.index(f'👎 No va: <a href="{short}"')
        # and on each cover of the editor
        team = cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"][0]
        assert team["reference_reactions"] == {reel: "fire", short: "dislike"}

    @pytest.mark.django_db
    def test_a_deleted_script_leaves_the_client_and_the_send(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=2)
        gone = batch["scripts"][0]["id"]
        # a sent script can't be deleted from the panel, but its post can still be removed in Ops
        ZilScript.objects.get(pk=gone).issue.delete()

        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"]
        assert [s["id"] for s in seen] == [batch["scripts"][1]["id"]]
        assert (
            cliente.put(
                portal_url(kfc.project, f"{batch['id']}/{gone}/verdict/"), {"decision": "approved"}, format="json"
            ).status_code
            == 404
        )

    @pytest.mark.django_db
    def test_limits_and_bad_input_are_refused_or_clipped(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        url = team_url(workspace, kfc.project, f"{batch['id']}/scripts/{script['id']}/")
        too_many = {**script, "parts": [dict(script["parts"][0], id=f"p{i}") for i in range(31)]}
        assert cm.put(url, too_many, format="json").status_code == 400
        assert (
            cm.put(url, {**script, "details": {**script["details"], "kind": "otro"}}, format="json").status_code == 400
        )
        long = save(cm, workspace, kfc.project, batch, {**script, "title": "x" * 600, "publish_date": ""})
        assert len(long["title"]) == 255 and long["publish_date"] is None


LONG_VOICE = (
    "Hoy te muestro cómo dejamos la planta lista para el invierno, paso por paso, sin saltearnos nada "
    "de lo que importa para que el equipo de mantenimiento llegue tranquilo a la primera helada del año."
)


def publish_to_client(project, script_id):
    """What the team does with an approved script's post: label it visible and publish it."""
    issue = ZilScript.objects.get(pk=script_id).issue
    IssueLabel.objects.create(
        issue=issue,
        label=Label.objects.get(project=project, name="Visible al cliente"),
        project=project,
        workspace_id=project.workspace_id,
    )
    ZilPostReview.objects.create(issue=issue, project=project, started_at=timezone.now())
    return issue


@pytest.mark.contract
class TestPostOwnerAndScript:
    @pytest.mark.django_db
    def test_sending_a_script_assigns_the_sender_only_where_nobody_is_assigned(self, workspace, kfc, cm, activities):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        a, b = [
            save(cm, workspace, kfc.project, batch, write(s, title=f"Guion {i}"))
            for i, s in enumerate(batch["scripts"])
        ]
        other = User.objects.create(email="otro@zil.test", username="otro@zil.test")
        ZilScript.objects.get(pk=b["id"]).issue.issue_assignee.create(
            assignee=other, project=kfc.project, workspace_id=kfc.project.workspace_id
        )
        assert not IssueAssignee.objects.filter(issue__zil_script__pk=a["id"]).exists()
        activities.reset_mock()

        cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [a["id"], b["id"]]}, format="json"
        )

        me = User.objects.get(email="cm@zil.test")
        assert list(IssueAssignee.objects.filter(issue__zil_script__pk=a["id"]).values_list("assignee", flat=True)) == [
            me.id
        ]
        assert list(IssueAssignee.objects.filter(issue__zil_script__pk=b["id"]).values_list("assignee", flat=True)) == [
            other.id
        ]
        # the assignment goes through the activity like one made from the work item
        updates = [c.kwargs for c in activities.call_args_list if c.kwargs["type"] == "issue.activity.updated"]
        assert len(updates) == 1
        assert updates[0]["issue_id"] == str(ZilScript.objects.get(pk=a["id"]).issue_id)
        assert updates[0]["actor_id"] == str(me.id)
        assert str(me.id) in updates[0]["requested_data"] and '"assignee_ids": []' in updates[0]["current_instance"]

    @pytest.mark.django_db
    def test_sending_again_keeps_the_first_assignee(self, workspace, kfc, cm):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        other = User.objects.create(email="otro@zil.test", username="otro@zil.test")
        issue = ZilScript.objects.get(pk=script["id"]).issue
        IssueAssignee.objects.filter(issue=issue).delete(soft=False)
        issue.issue_assignee.create(assignee=other, project=kfc.project, workspace_id=kfc.project.workspace_id)
        save(cm, workspace, kfc.project, batch, {**script, "title": "Otro título"})

        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")

        assert list(IssueAssignee.objects.filter(issue=issue).values_list("assignee", flat=True)) == [other.id]

    @pytest.mark.django_db
    def test_the_client_reads_the_approved_script_on_the_post_as_they_were_sent_it(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        parts = [
            dict(part, voice=LONG_VOICE, screen="Mantenimiento de planta", visual="Plano general")
            for part in script["parts"]
        ]
        boxes = {**script["boxes"], "production": {"text": "Nota interna del equipo", "client_visible": False}}
        script = save(
            cm,
            workspace,
            kfc.project,
            batch,
            {
                **script,
                "title": "Mantenimiento de planta",
                "parts": parts,
                "boxes": boxes,
                "publish_date": "2026-12-17",
            },
        )
        issue = publish_to_client(kfc.project, script["id"])
        post = portal_url(kfc.project).replace("/scripts/", f"/posts/{issue.id}/")

        # never sent: the client has no script on the post
        assert cliente.get(post).data["script"] is None
        cm.post(team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")
        # sent, not decided yet: still nothing
        assert cliente.get(post).data["script"] is None
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "approved"}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        # the team edits after the client approved: unsent text never reaches them
        save(
            cm,
            workspace,
            kfc.project,
            batch,
            {**script, "title": "Borrador del equipo", "objective": "Texto sin enviar"},
        )

        shown = cliente.get(post).data["script"]

        assert shown["version"] == 1 and shown["title"] == "Mantenimiento de planta"
        assert [part["voice"] for part in shown["parts"]] == [LONG_VOICE] * 3
        assert [part["label"] for part in shown["parts"]] == ["Hook", "Cuerpo", "Cierre"]
        assert "Texto sin enviar" not in str(shown) and "Borrador del equipo" not in str(shown)
        assert "Nota interna" not in str(shown)

    @pytest.mark.django_db
    def test_a_post_without_a_script_has_none_in_the_portal(self, workspace, kfc, cliente):
        from plane.tests.contract.app.test_zil_client_portal import item

        issue = item(kfc.project, "Carrusel de invierno")

        response = cliente.get(f"/api/public/portal/{kfc.project.id}/posts/{issue.id}/")

        assert response.status_code == status.HTTP_200_OK and response.data["script"] is None

    @pytest.mark.django_db
    def test_the_work_item_page_reads_its_script_and_a_post_without_one_gets_null(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Mantenimiento de planta"))
        url = team_url(workspace, kfc.project, f"by-issue/{script['issue_id']}/")

        found = cm.get(url)
        none = cm.get(team_url(workspace, kfc.project, f"by-issue/{kfc.project.id}/"))

        assert found.status_code == status.HTTP_200_OK
        assert found.data["script"]["id"] == script["id"] and found.data["script"]["title"] == "Mantenimiento de planta"
        assert found.data["script"]["status"] == "draft" and found.data["script"]["version"] == 1
        assert none.status_code == status.HTTP_200_OK and none.data == {"script": None}

    @pytest.mark.django_db
    def test_the_client_and_a_guest_cannot_read_the_team_script_of_a_post(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        issue_id = batch["scripts"][0]["issue_id"]

        assert cliente.get(team_url(workspace, kfc.project, f"by-issue/{issue_id}/")).status_code == 403


class FakeClaude:
    """Stands in for the Anthropic client: answers `title` and remembers each request."""

    def __init__(self, title="Galería exterior antideslizante para la pileta", error=None):
        self.title = title
        self.error = error
        self.requests = []
        self.messages = self

    details = {
        "format": "Reel",
        "network": "Instagram",
        "speaker": "El dueño a cámara",
        "objective": "Que quien tiene pileta pida la galería antideslizante",
    }

    def create(self, **request):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if "format" in (request.get("output_config") or {}):
            text = json.dumps(self.details)
        else:
            text = f"«{self.title}»."
        return mock.Mock(stop_reason="end_turn", content=[mock.Mock(type="text", text=text)])

    def title_requests(self):
        return [r for r in self.requests if "format" not in (r.get("output_config") or {})]

    def sheet_requests(self):
        return [r for r in self.requests if "format" in (r.get("output_config") or {})]


@pytest.fixture
def claude():
    fake = FakeClaude()
    with mock.patch("plane.utils.zil_script_ai._client", return_value=fake):
        yield fake


HOOK = "¿Tu pileta resbala? Esta galería exterior antideslizante aguanta el sol y el cloro todo el verano."


def untitled(script, hook=HOOK):
    """What the team writes when they skip the title: the hook and the rest of the parts."""
    return write(
        script,
        title="",
        parts=[dict(part, voice=hook if i == 0 else "Lo que se dice") for i, part in enumerate(script["parts"])],
    )


@pytest.mark.contract
class TestSuggestedTitle:
    """An untitled script gets a short title from its text (Claude Haiku 5.5): the panel and the
    calendar stop reading "Guion 1 · Diciembre"."""

    @pytest.mark.django_db
    def test_an_untitled_script_is_named_from_its_text_like_the_teams_other_titles(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        save(
            cm, workspace, kfc.project, batch, write(batch["scripts"][1], title="Porcelanato símil madera en el living")
        )

        saved = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][0]))

        script = ZilScript.objects.select_related("issue").get(pk=saved["id"])
        assert saved["title"] == "" and saved["auto_title"] == "Galería exterior antideslizante para la pileta"
        assert script.issue.name == "Galería exterior antideslizante para la pileta"
        request = claude.title_requests()[-1]
        assert request["model"] == "claude-haiku-5-5"
        prompt = request["messages"][0]["content"]
        assert HOOK in prompt and kfc.project.name in prompt and "Porcelanato símil madera en el living" in prompt

    @pytest.mark.django_db
    def test_the_teams_title_wins_and_costs_no_call(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)

        saved = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Junta para porcelanato"))

        assert claude.title_requests() == []
        assert ZilScript.objects.get(pk=saved["id"]).issue.name == "Junta para porcelanato"

    @pytest.mark.django_db
    def test_too_little_text_or_the_same_text_asks_nothing(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        bare = untitled(batch["scripts"][0], hook="Hola")
        bare["parts"] = [dict(part, voice="Hola" if i == 0 else "") for i, part in enumerate(bare["parts"])]
        save(cm, workspace, kfc.project, batch, bare)
        assert claude.title_requests() == []

        first = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][0]))
        # the panel never sends the suggestion back: saving the same text keeps it and asks nothing
        again = save(cm, workspace, kfc.project, batch, untitled(first))

        assert len(claude.title_requests()) == 1
        assert again["auto_title"] == first["auto_title"]

    @pytest.mark.django_db
    def test_each_change_of_text_gets_a_title_for_the_text_as_it_stands(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        first = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][0]))
        claude.title = "Galería antideslizante que no se mancha"

        later = save(cm, workspace, kfc.project, batch, untitled(first, hook=HOOK + " Y no se mancha."))

        assert len(claude.title_requests()) == 2
        assert "Y no se mancha." in claude.title_requests()[-1]["messages"][0]["content"]
        assert later["auto_title"] == "Galería antideslizante que no se mancha"

    @pytest.mark.django_db
    def test_a_long_answer_is_cut_at_a_word(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        claude.title = (
            "Baño en Posadas con porcelanato de 60x120 gris perla, junta del mismo tono y luz cálida antes y después"
        )

        saved = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][0]))

        assert len(saved["auto_title"]) <= 80
        assert claude.title.startswith(saved["auto_title"]) and claude.title[len(saved["auto_title"])] == " "

    @pytest.mark.django_db
    def test_a_script_left_without_a_suggestion_gets_one_when_it_is_sent(self, workspace, kfc, cm, cliente, claude):
        import anthropic
        import httpx2

        batch = new_batch(cm, workspace, kfc.project, count=1)
        down = FakeClaude(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.test")))
        with mock.patch("plane.utils.zil_script_ai._client", return_value=down):
            first = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][0]))
        assert first["auto_title"] == ""
        claude.title = "Galería antideslizante gris para la pileta"

        response = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [first["id"]]}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert {s["id"]: s["status"] for s in response.data["scripts"]} == {first["id"]: "review"}
        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"]
        assert [s["title"] for s in seen] == ["Galería antideslizante gris para la pileta"]

    @pytest.mark.django_db
    def test_without_a_key_or_when_claude_fails_the_script_saves_with_its_usual_name(self, workspace, kfc, cm):
        import anthropic
        import httpx2

        batch = new_batch(cm, workspace, kfc.project, count=2)
        no_key = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][0]))

        failing = FakeClaude(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.test")))
        with mock.patch("plane.utils.zil_script_ai._client", return_value=failing):
            failed = save(cm, workspace, kfc.project, batch, untitled(batch["scripts"][1]))

        for saved in (no_key, failed):
            script = ZilScript.objects.select_related("issue").get(pk=saved["id"])
            assert saved["auto_title"] == ""
            assert script.issue.name.startswith("Guion ") and script.issue.name.endswith("· Diciembre")
        # and without any title it is not ready to send
        response = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"), {"scripts": [no_key["id"]]}, format="json"
        )
        assert {s["id"]: s["status"] for s in response.data["scripts"]}[no_key["id"]] == "draft"


@pytest.mark.contract
class TestSheetFilledFromTheScript:
    """Once the script is written, the "Ficha" fields the team left empty are filled from its text."""

    @pytest.mark.django_db
    def test_a_written_script_gets_its_empty_sheet_fields_and_only_those_are_asked(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)

        saved = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Galería para la pileta"))

        assert saved["details"]["network"] == "Instagram"
        # 15 spoken words read at 2.5 a second, rounded up to 5 s: worked out, not asked
        assert saved["details"]["duration"] == "10 s" and saved["details"]["speaker"] == "El dueño a cámara"
        assert saved["details"]["kind"] == ""  # paid or organic is the media plan's call: never filled
        assert saved["objective"] == "Que quien tiene pileta pida la galería antideslizante"
        [request] = claude.sheet_requests()
        assert request["model"] == "claude-haiku-5-5"
        prompt = request["messages"][0]["content"]
        assert "Campos vacíos: network, speaker, objective" in prompt  # format was already Reel
        assert "Hook: lo que se dice" in prompt
        # the post follows: its network label comes from the filled sheet
        issue = ZilScript.objects.get(pk=saved["id"]).issue
        assert "Instagram" in set(issue.labels.values_list("name", flat=True))

    @pytest.mark.django_db
    def test_a_script_still_being_written_asks_nothing(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = write(batch["scripts"][0], title="Galería para la pileta")
        script["parts"] = [dict(part, voice=part["voice"] if i == 0 else "") for i, part in enumerate(script["parts"])]

        saved = save(cm, workspace, kfc.project, batch, script)

        assert claude.sheet_requests() == []
        assert saved["details"]["network"] == ""

    @pytest.mark.django_db
    def test_what_the_team_wrote_or_emptied_is_never_touched(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        mine = write(batch["scripts"][0], title="Galería para la pileta")
        mine["details"] = dict(mine["details"], network="TikTok")
        first = save(cm, workspace, kfc.project, batch, mine)
        assert first["details"]["network"] == "TikTok"
        assert (
            "network"
            not in claude.sheet_requests()[0]["messages"][0]["content"].split("Campos vacíos: ")[1].split("\n")[0]
        )

        # the team saw the fill (loaded_at after it) and emptied the speaker: it stays empty
        cleared = dict(first, details=dict(first["details"], speaker=""), loaded_at=first["loaded_at"])
        again = save(cm, workspace, kfc.project, batch, cleared)

        assert again["details"]["speaker"] == ""
        assert len(claude.sheet_requests()) == 1

    @pytest.mark.django_db
    def test_a_save_built_before_the_fill_arrived_keeps_it(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        typed = write(batch["scripts"][0], title="Galería para la pileta")
        filled = save(cm, workspace, kfc.project, batch, typed)

        # the panel kept typing while that save was out: its next save carries the old, empty sheet
        stale = dict(typed, objective="", loaded_at=batch["scripts"][0]["loaded_at"])
        stale["details"] = dict(typed["details"], duration="", speaker="", network="")
        later = save(cm, workspace, kfc.project, batch, stale)

        assert later["details"]["duration"] == filled["details"]["duration"] == "10 s"
        assert later["objective"] == filled["objective"]

    @pytest.mark.django_db
    def test_an_answer_outside_the_known_options_is_dropped(self, workspace, kfc, cm, claude):
        claude.details = dict(FakeClaude.details, network="Pinterest")
        batch = new_batch(cm, workspace, kfc.project, count=1)

        saved = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Galería para la pileta"))

        assert saved["details"]["network"] == ""
        assert saved["details"]["duration"] == "10 s"

    @pytest.mark.django_db
    def test_the_duration_comes_from_the_spoken_words_even_without_claude(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = write(batch["scripts"][0], title="Galería para la pileta")
        # 26 words: 10.4 s at 2.5 a second, so 15 s
        script["parts"] = [dict(p, voice=" ".join(["palabra"] * n)) for p, n in zip(script["parts"], (6, 15, 5))]

        saved = save(cm, workspace, kfc.project, batch, script)  # no key: Claude is off

        assert saved["details"]["duration"] == "15 s" and saved["details"]["speaker"] == ""

        # a key shows up later: the fields it couldn't ask are asked then (the duration isn't redone)
        fake = FakeClaude()
        with mock.patch("plane.utils.zil_script_ai._client", return_value=fake):
            again = save(cm, workspace, kfc.project, batch, dict(saved, loaded_at=saved["loaded_at"]))
        assert again["details"]["speaker"] == "El dueño a cámara" and again["details"]["duration"] == "15 s"
        assert "Campos vacíos: network, speaker, objective" in fake.sheet_requests()[0]["messages"][0]["content"]

    @pytest.mark.django_db
    def test_what_the_text_did_not_tell_is_not_asked_on_every_save(self, workspace, kfc, cm, claude):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        first = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], title="Galería para la pileta"))
        assert first["details"]["kind"] == "" and len(claude.sheet_requests()) == 1

        more = write(first, title="Galería para la pileta")
        more["parts"] = [dict(part, voice=part["voice"] + " Más texto.") for part in more["parts"]]
        save(cm, workspace, kfc.project, batch, dict(more, details=first["details"], objective=first["objective"]))

        assert len(claude.sheet_requests()) == 1
