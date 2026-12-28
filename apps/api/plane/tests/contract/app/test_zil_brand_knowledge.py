# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# ruff: noqa: F811 (the fixtures imported from the scripts tests are the arguments)
"""The knowledge of a brand: people keep it in the "Marca" tab and an agent through the API, which also reads
the brand's scripts and what came in, comments beside a script and is woken by the client and the team."""

import json
import uuid
from datetime import timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient

from plane.db.models import (
    ZilPublicationAlert,
    ZilMetricoolAccount,
    APIToken,
    BotTypeEnum,
    Issue,
    IssueComment,
    McpOAuthClient,
    McpOAuthGrant,
    ProjectMember,
    User,
    Workspace,
    WorkspaceMember,
    ZilBrandKnowledge,
    ZilBrandPass,
    ZilBrandProject,
    ZilClientPortal,
    ZilScript,
    ZilScriptCheck,
    ZilScriptComment,
    ZilScriptVersion,
)
from plane.tests.contract.app.test_zil_script_comments import ask_changes, comments_url, listed
from plane.tests.contract.app.test_zil_scripts import (  # noqa: F401 (fixtures)
    KFC,
    WENDYS,
    activities,
    as_user,
    brand,
    cliente,
    cm,
    emails,
    kfc,
    new_batch,
    portal_url,
    push,
    save,
    sent_batch,
    service_key,
    team_url,
    write,
)

DELIVER = "plane.bgtasks.zil_agent_events_task.deliver_zil_agent_event.delay"
ZIL_ENV = {"ZIL_BASE_URL": "https://zil.test", "ZIL_SERVICE_SECRET": "secret"}
SAID = "El logo va siempre en blanco"


def with_key(user):
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=user, label="agent").token)
    return client


def make_agent(workspace, project=None, name="Bruno"):
    email = f"{name.lower()}.agent@zil.global"
    user = User.objects.create(
        email=email, username=email, display_name=name, is_bot=True, bot_type=BotTypeEnum.ZIL_AGENT
    )
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
    if project is not None:
        ProjectMember.objects.create(project=project, member=user, role=15)
    return user


@pytest.fixture
def bruno(workspace, kfc):
    return make_agent(workspace, kfc.project)


@pytest.fixture
def agent(bruno):
    return with_key(bruno)


@pytest.fixture
def events():
    with mock.patch.dict("os.environ", ZIL_ENV), mock.patch(DELIVER) as task:
        yield task


@pytest.fixture
def other_unit(workspace, kfc, create_user):
    """The same brand, worked by another workspace too."""
    unit = Workspace.objects.create(name="Zil", slug="zil", owner=create_user)
    WorkspaceMember.objects.create(workspace=unit, member=create_user, role=20)
    push(unit, [brand(KFC, "KFC", team=["otro@zil.test"])])
    return ZilBrandProject.objects.select_related("project__workspace").get(workspace=unit, zil_brand_id=KFC)


def app(project, path=""):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/zil-brand/knowledge/{path}"


def api(project, path=""):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/zil-brand/{path}"


def fact(**extra):
    return {"id": str(uuid.uuid4()), "topic": "visual", "text": "Logo en blanco", "fixed": True, **extra}


def heard(**extra):
    """What an agent writes: someone said it, when and in which words."""
    return fact(
        **{
            "side": "client",
            "said_by": "Marta",
            "said_on": "2026-12-01",
            "quote": SAID,
            "source": "call",
            "source_ref": "call:1",
            "source_label": "Llamada del 01/12",
            **extra,
        }
    )


def post(client, url, body=None, code=201):
    response = client.post(url, body or {}, format="json")
    assert response.status_code == code, response.data
    return response.data


def refused(response, status, code):
    assert (response.status_code, response.data["code"]) == (status, code), response.data


def handed_over(script):
    """The team asked Bruno to read it: only then does he comment on it."""
    reader = User.objects.get(email="bruno.agent@zil.global")
    ZilClientPortal.objects.filter(project__zil_scripts=script["id"]).update(script_agent=reader)
    if not ZilScriptCheck.objects.filter(script_id=script["id"]).exists():
        ZilScriptCheck.objects.create(script_id=script["id"], stage=ZilScriptCheck.AGENT, reader=reader)


def script_with(cm, workspace, project, body_html="", **extra):
    batch = new_batch(cm, workspace, project, count=1)
    return batch, save(cm, workspace, project, batch, write(batch["scripts"][0], body_html=body_html, **extra))


@pytest.mark.contract
@pytest.mark.django_db
class TestWhoReadsIt:
    def test_only_the_team_of_the_brand(self, workspace, kfc, cm, cliente, bruno):
        post(cm, app(kfc.project), fact())
        stranger = User.objects.create(email="nadie@zil.test", username="nadie")
        WorkspaceMember.objects.create(workspace=workspace, member=stranger, role=15)
        guest = User.objects.create(email="invitado@zil.test", username="invitado")
        WorkspaceMember.objects.create(workspace=workspace, member=guest, role=5)
        ProjectMember.objects.create(project=kfc.project, member=guest, role=5)
        lost = make_agent(workspace, name="Ada")

        for client in (cliente, as_user(stranger), as_user(guest)):
            assert client.get(app(kfc.project)).status_code == 403
            assert client.post(app(kfc.project), fact(), format="json").status_code == 403
        for user in (stranger, guest, lost, User.objects.get(email="cliente@kfc.test")):
            client = with_key(user)
            for path in ("knowledge/", "scripts/", "calendar/?month=2026-12", "calls/", "news/"):
                assert client.get(api(kfc.project, path)).status_code == 403
            assert client.post(api(kfc.project, "pass/"), {}, format="json").status_code == 403
        assert ZilBrandKnowledge.objects.count() == 1

        ProjectMember.objects.filter(member=bruno).update(is_active=False)
        assert with_key(bruno).get(api(kfc.project, "knowledge/")).status_code == 403

    def test_a_project_that_is_no_brand_has_none(self, workspace, kfc, cm, create_user):
        plain = kfc.project.__class__.objects.create(name="Otro", identifier="OTR", workspace=workspace)
        ProjectMember.objects.create(project=plain, member=create_user, role=20)
        assert as_user(create_user).get(app(plain)).status_code == 404

    def test_an_agent_only_lists_the_brands_it_is_on(self, workspace, kfc, agent, cm):
        post(cm, app(kfc.project), fact())
        rows = agent.get(f"/api/v1/workspaces/{workspace.slug}/zil-brands/").data
        assert rows == [
            {
                "project_id": str(kfc.project_id),
                "name": "KFC",
                "zil_brand_id": KFC,
                "read_until": None,
                "knowledge": 1,
                "news": 0,
                "drafts": 0,
                "to_read": 0,
                "publishing": 0,
            }
        ]
        wendys = ZilBrandProject.objects.get(zil_brand_id=WENDYS).project
        assert agent.get(api(wendys, "knowledge/")).status_code == 403

    def test_every_workspace_of_the_brand_shares_it_and_another_brand_does_not(self, kfc, cm, other_unit, create_user):
        item = post(cm, app(kfc.project), fact())
        other = as_user(User.objects.get(email="otro@zil.test"))

        assert [row["id"] for row in other.get(app(other_unit.project)).data["items"]] == [item["id"]]
        post(other, app(other_unit.project, f"{item['id']}/retire/"), {"reason": "Cambió"}, code=200)
        assert cm.get(app(kfc.project)).data["items"] == []

        wendys = ZilBrandProject.objects.select_related("project__workspace").get(zil_brand_id=WENDYS).project
        admin = as_user(create_user)
        assert admin.get(app(wendys)).data["retired"] == []
        refused(admin.patch(app(wendys, f"{item['id']}/"), {"fixed": False}, format="json"), 404, "knowledge_missing")
        refused(admin.post(app(wendys), fact(id=item["id"]), format="json"), 409, "id_taken")

    def test_nothing_of_it_reaches_the_portal(self, workspace, kfc, cm, cliente, agent):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        item = post(agent, api(kfc.project, "knowledge/"), heard(text="SECRETO del equipo"))
        body = {
            "id": str(uuid.uuid4()),
            "quote": "Hook: lo que se dice",
            "text": "OJO interno",
            "knowledge": [item["id"]],
        }
        handed_over(script)
        post(agent, api(kfc.project, f"scripts/{script['id']}/comments/"), body)

        for url in (portal_url(kfc.project), portal_url(kfc.project, f"{batch['id']}/")):
            seen = cliente.get(url)
            assert seen.status_code == 200
            said = json.dumps(seen.data, default=str)
            assert "SECRETO" not in said and "OJO" not in said and SAID not in said and "Bruno" not in said


@pytest.mark.contract
@pytest.mark.django_db
class TestPeople:
    def test_a_person_writes_with_only_the_topic_the_text_and_whether_it_is_fixed(self, kfc, cm):
        item = post(cm, app(kfc.project), fact())

        assert (item["source"], item["side"], item["status"]) == ("team", "team", "current")
        assert item["said_by"] == item["author"]["name"] and item["author"]["agent"] is False
        assert (item["quote"], item["said_on"], item["source_path"], item["previous"]) == ("", None, None, [])
        data = cm.get(app(kfc.project)).data
        assert data["items"] == [item] and data["pass"] is None and data["can_edit"] is True

    def test_the_same_one_sent_twice_is_kept_once(self, kfc, cm):
        body = fact()
        first = post(cm, app(kfc.project), body)
        assert post(cm, app(kfc.project), body, code=200) == first
        # the answer got lost and they went on writing: what they wrote last holds
        again = post(cm, app(kfc.project), {**body, "text": "Otra cosa"}, code=200)
        assert (again["id"], again["text"]) == (first["id"], "Otra cosa")
        assert ZilBrandKnowledge.objects.count() == 1

    @pytest.mark.parametrize(
        "extra",
        [
            {"id": "x"},
            {"topic": "otro"},
            {"text": "  "},
            {"text": "x" * 601},
            {"fixed": "si"},
            {"side": "nadie"},
            {"quote": "x" * 3001},
            {"said_on": "mañana"},
            {"said_on": "2100-01-01"},
            {"text": ["x"]},
        ],
    )
    def test_what_is_wrong_is_refused_never_cut(self, kfc, cm, extra):
        assert cm.post(app(kfc.project), {**fact(), **extra}, format="json").status_code == 400
        assert not ZilBrandKnowledge.objects.exists()

    def test_correcting_changes_the_wording_and_nothing_else(self, kfc, cm, agent):
        item = post(agent, api(kfc.project, "knowledge/"), heard())
        body = {"text": "El logo, en blanco", "topic": "limits", "fixed": False, "quote": "otra", "source": "team"}
        fixed = cm.patch(app(kfc.project, f"{item['id']}/"), body, format="json").data
        assert fixed == {**item, "text": "El logo, en blanco", "topic": "limits", "fixed": False, "by_person": True}

    def test_replacing_keeps_the_chain_and_closes_the_old_one(self, kfc, cm):
        first = post(cm, app(kfc.project), fact(text="Uno"))
        second_body = fact(text="Dos", reason="Lo cambiaron")
        second = post(cm, app(kfc.project, f"{first['id']}/replace/"), second_body)
        third = post(cm, app(kfc.project, f"{second['id']}/replace/"), fact(text="Tres"))

        assert [row["text"] for row in third["previous"]] == ["Dos", "Uno"]
        assert third["previous"][1]["ended_reason"] == "Lo cambiaron" and third["previous"][1]["ended_by"]
        data = cm.get(app(kfc.project)).data
        assert [row["text"] for row in data["items"]] == ["Tres"] and data["retired"] == []
        # a retry of the same change is that change
        again = post(cm, app(kfc.project, f"{first['id']}/replace/"), second_body, code=200)
        assert again["id"] == second["id"] and ZilBrandKnowledge.objects.count() == 3

    def test_a_closed_one_stays_closed(self, kfc, cm):
        old = post(cm, app(kfc.project), fact())
        post(cm, app(kfc.project, f"{old['id']}/replace/"), fact())
        gone = post(cm, app(kfc.project), fact())
        post(cm, app(kfc.project, f"{gone['id']}/retire/"), code=200)

        for pk in (old["id"], gone["id"]):
            refused(cm.patch(app(kfc.project, f"{pk}/"), {"text": "x"}, format="json"), 409, "knowledge_closed")
            refused(cm.post(app(kfc.project, f"{pk}/replace/"), fact(), format="json"), 409, "knowledge_closed")
            refused(cm.post(app(kfc.project, f"{pk}/retire/"), {}, format="json"), 409, "knowledge_closed")
        refused(cm.post(app(kfc.project, f"{old['id']}/restore/"), {}, format="json"), 409, "knowledge_closed")
        assert ZilBrandKnowledge.objects.count() == 3

    def test_a_retired_one_comes_back(self, kfc, cm):
        item = post(cm, app(kfc.project), fact())
        retired = post(cm, app(kfc.project, f"{item['id']}/retire/"), {"reason": "Ya no"}, code=200)
        assert (retired["status"], retired["ended_reason"]) == ("retired", "Ya no") and retired["ended_by"]
        assert [row["id"] for row in cm.get(app(kfc.project)).data["retired"]] == [item["id"]]

        assert post(cm, app(kfc.project, f"{item['id']}/restore/"), code=200) == item


@pytest.mark.contract
@pytest.mark.django_db
class TestAgentWrites:
    def test_it_writes_what_was_said_with_who_when_and_the_words(self, kfc, agent):
        body = heard()
        item = post(agent, api(kfc.project, "knowledge/"), body)
        assert {key: item[key] for key in body} == body
        assert item["author"] == {"id": item["author"]["id"], "name": "Bruno", "agent": True}
        assert post(agent, api(kfc.project, "knowledge/"), body, code=200) == item

    @pytest.mark.parametrize(
        "extra,code",
        [
            ({"quote": ""}, "quote_missing"),
            ({"said_on": None}, "said_on_missing"),
            ({"source": "team"}, "source_missing"),
            ({"source": None}, "source_missing"),
            ({"source": "script", "source_ref": ""}, "source_not_found"),
            ({"source": "script", "source_ref": "comment:nada"}, "source_not_found"),
            ({"source": "script", "source_ref": f"comment:{uuid.uuid4()}"}, "source_not_found"),
        ],
    )
    def test_without_them_it_writes_nothing(self, kfc, agent, extra, code):
        refused(agent.post(api(kfc.project, "knowledge/"), heard(**extra), format="json"), 422, code)
        assert not ZilBrandKnowledge.objects.exists()

    def test_the_quote_of_a_comment_reads_in_it_and_the_comment_is_of_the_brand(
        self, workspace, kfc, cm, cliente, agent, bruno
    ):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        ask_changes(cliente, kfc.project, batch, batch["scripts"][0], text="El logo va\nsiempre en blanco")
        comment = ZilScriptComment.objects.get(from_client=True)
        said = {"source": "script", "source_ref": f"comment:{comment.id}"}

        item = post(agent, api(kfc.project, "knowledge/"), heard(**said))
        assert item["source_path"].endswith(f"/scripts?script={batch['scripts'][0]['id']}")
        post(agent, api(kfc.project, "knowledge/"), heard(**said, quote="Hook"))
        wrong = agent.post(api(kfc.project, "knowledge/"), heard(**said, quote="El logo va en negro"), format="json")
        refused(wrong, 422, "quote_not_found")

        wendys = ZilBrandProject.objects.select_related("project__workspace").get(zil_brand_id=WENDYS).project
        ProjectMember.objects.create(project=wendys, member=bruno, role=15)
        refused(agent.post(api(wendys, "knowledge/"), heard(**said), format="json"), 422, "source_not_found")

    def test_what_a_client_wrote_on_a_post_or_when_discarding_is_a_source_too(self, workspace, kfc, cm, cliente, agent):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "discarded", "reason": SAID}, format="json")
        assert cliente.post(f"{base}send/", {"confirm": True}, format="json").status_code == 200
        post(agent, api(kfc.project, "knowledge/"), heard(source="script", source_ref=f"script:{script['id']}"))

        issue = Issue.objects.get(pk=script["issue_id"])
        comment = IssueComment.objects.create(
            issue=issue, project=kfc.project, comment_html=f"<p>{SAID}</p>", access="EXTERNAL"
        )
        item = post(
            agent, api(kfc.project, "knowledge/"), heard(source="publication", source_ref=f"comment:{comment.id}")
        )
        assert item["source_path"].endswith(f"-{issue.sequence_id}/")

    def test_it_corrects_replaces_and_retires_its_own(self, kfc, agent):
        item = post(agent, api(kfc.project, "knowledge/"), heard())
        url = api(kfc.project, f"knowledge/{item['id']}/")
        assert agent.patch(url, {"text": "Logo: blanco"}, format="json").data["text"] == "Logo: blanco"
        new = post(agent, f"{url}replace/", heard(text="Logo en negro", reason="Cambió"))
        assert new["previous"][0]["text"] == "Logo: blanco"
        assert post(agent, api(kfc.project, f"knowledge/{new['id']}/retire/"), code=200)["status"] == "retired"

    def test_it_never_touches_what_a_person_wrote_corrected_or_closed(self, kfc, cm, agent, bruno):
        written = post(cm, app(kfc.project), fact())
        corrected = post(agent, api(kfc.project, "knowledge/"), heard())
        cm.patch(app(kfc.project, f"{corrected['id']}/"), {"text": "Mejor dicho"}, format="json")
        restored = post(agent, api(kfc.project, "knowledge/"), heard())
        post(cm, app(kfc.project, f"{restored['id']}/retire/"), code=200)
        # there is no way back for it, not even with a session of its own
        assert agent.post(api(kfc.project, f"knowledge/{restored['id']}/restore/")).status_code == 404
        refused(as_user(bruno).post(app(kfc.project, f"{restored['id']}/restore/")), 403, "written_by_person")
        post(cm, app(kfc.project, f"{restored['id']}/restore/"), code=200)

        for pk in (written["id"], corrected["id"], restored["id"]):
            url = api(kfc.project, f"knowledge/{pk}/")
            refused(agent.patch(url, {"text": "x"}, format="json"), 403, "written_by_person")
            refused(agent.post(f"{url}retire/", {}, format="json"), 403, "written_by_person")

    @pytest.mark.parametrize("touched", ["corrected", "restored"])
    def test_what_a_person_corrected_stands_against_what_was_said_before(self, touched, kfc, cm, agent):
        item = post(agent, api(kfc.project, "knowledge/"), heard())
        url = app(kfc.project, f"{item['id']}/")
        assert item["by_person"] is False
        if touched == "corrected":
            cm.patch(url, {"text": "Logo en blanco, salvo en packaging"}, format="json")
        else:
            post(cm, f"{url}retire/", code=200)
            post(cm, f"{url}restore/", code=200)
        day = timezone.localdate(timezone=ZoneInfo("America/Argentina/Buenos_Aires"))
        replace = api(kfc.project, f"knowledge/{item['id']}/replace/")
        before = heard(text="Siempre en blanco", said_on=(day - timedelta(days=1)).isoformat())
        response = agent.post(replace, before, format="json")
        refused(response, 403, "written_by_person")
        assert day.isoformat() in response.data["error"]
        assert agent.get(api(kfc.project, "knowledge/")).data["items"][0]["by_person"] is True
        post(agent, replace, heard(text="Ahora en negro", said_on=day.isoformat()))

    def test_a_correction_over_another_persons_is_told(self, kfc, cm):
        item = post(cm, app(kfc.project), fact())
        url, was = app(kfc.project, f"{item['id']}/"), {key: item[key] for key in ("topic", "text", "fixed")}
        assert cm.patch(url, {"text": "Uno", "was": was}, format="json").status_code == 200
        refused(cm.patch(url, {"text": "Otro", "was": was}, format="json"), 409, "knowledge_closed")
        # what the other person didn't touch is no clash
        assert cm.patch(url, {"fixed": not item["fixed"], "was": was}, format="json").data["text"] == "Uno"

    def test_it_replaces_a_persons_only_with_something_the_client_said_later(self, workspace, kfc, cm, agent):
        written = post(cm, app(kfc.project), fact(said_on="2026-12-05", side="client", said_by="Marta"))
        url = api(kfc.project, f"knowledge/{written['id']}/replace/")
        batch, script = script_with(cm, workspace, kfc.project)
        pk = str(uuid.uuid4())
        post(cm, comments_url(workspace, kfc.project, batch, script), {"id": pk, "text": SAID, "quote": "x"}, code=200)

        for body in (
            heard(said_on="2026-12-04"),
            heard(said_on="2026-12-06", side="team"),
            # the team's comment is not the client's word, whatever it is said to be
            heard(said_on="2026-12-06", source="script", source_ref=f"comment:{pk}"),
        ):
            refused(agent.post(url, body, format="json"), 403, "written_by_person")
        assert post(agent, url, heard(said_on="2026-12-06"))["previous"][0]["id"] == written["id"]


@pytest.mark.contract
@pytest.mark.django_db
class TestScripts:
    BODY = (
        '<h2 data-id="p1">Hook</h2><p data-id="a">El <strong>lo</strong>go va,&nbsp;el logo vuelve</p>'
        '<ul><li><p data-id="b">Cierra con el <span data-comment-id="z">logo</span></p></li></ul>'
    )

    def comment(self, agent, project, script, status=201, **extra):
        handed_over(script)
        body = {"id": str(uuid.uuid4()), "text": "Va en blanco", **extra}
        response = agent.post(api(project, f"scripts/{script['id']}/comments/"), body, format="json")
        assert response.status_code == status, response.data
        return response.data

    @pytest.fixture
    def known(self, kfc, agent):
        return [post(agent, api(kfc.project, "knowledge/"), heard())["id"]]

    def test_a_comment_lands_on_its_passage_and_the_panel_reads_what_backs_it(self, workspace, kfc, cm, agent, known):
        _, script = script_with(cm, workspace, kfc.project, self.BODY)
        self.comment(agent, kfc.project, script, quote="Cierra con  el logo", knowledge=known)

        row = listed(cm, workspace, kfc.project)["comments"][0]
        assert (row["block"], row["nth"], row["quote"]) == ("b", 0, "Cierra con el logo")
        assert (row["from"], row["author"], row["agent"]) == ("team", "Bruno", True)
        assert row["knowledge"] == [
            {
                "id": known[0],
                "text": "Logo en blanco",
                "quote": SAID,
                "said_by": "Marta",
                "said_on": "2026-12-01",
                "source_label": "Llamada del 01/12",
                "fixed": True,
                "status": "current",
            }
        ]

    def test_words_that_read_more_than_once_need_which_one(self, workspace, kfc, cm, agent, known):
        _, script = script_with(cm, workspace, kfc.project, self.BODY)
        said = {"knowledge": known, "quote": "logo"}

        answer = self.comment(agent, kfc.project, script, 422, **said)
        assert (answer["code"], answer["count"]) == ("quote_ambiguous", 3)
        assert self.comment(agent, kfc.project, script, 422, **said, nth=3)["code"] == "quote_ambiguous"
        assert self.comment(agent, kfc.project, script, 422, **{**said, "quote": "nada"})["code"] == "quote_not_found"
        assert self.comment(agent, kfc.project, script, 422, knowledge=known)["code"] == "quote_missing"
        assert not ZilScriptComment.objects.exists()

        # across the bold inside a word, the second of its block
        assert self.comment(agent, kfc.project, script, **said, nth=1)["comments"][0]["nth"] == 1
        row = self.comment(agent, kfc.project, script, **said, nth=2)["comments"][1]
        assert (row["block"], row["nth"]) == ("b", 0)

    def test_a_script_never_opened_as_a_document_is_placed_by_its_part(self, workspace, kfc, cm, agent, known):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        parts = [{**part, "voice": "Uno dos\n\nDos tres"} for part in script["parts"][:2]]
        save(cm, workspace, kfc.project, batch, {**script, "parts": parts})

        row = self.comment(agent, kfc.project, script, quote="Dos tres", nth=1, knowledge=known)["comments"][0]
        assert (row["block"], row["part_id"], row["nth"]) == ("", parts[1]["id"], 0)

    def test_what_backs_a_comment_are_current_facts_of_the_brand(self, workspace, kfc, cm, agent, known):
        _, script = script_with(cm, workspace, kfc.project, self.BODY)
        other = ZilBrandKnowledge.objects.create(zil_brand_id=WENDYS, topic="voice", text="x")
        gone = post(agent, api(kfc.project, "knowledge/"), heard())["id"]
        post(agent, api(kfc.project, f"knowledge/{gone}/retire/"), code=200)

        said = {"quote": "Cierra con el"}
        for pk in (str(other.id), gone, "x"):
            answer = self.comment(agent, kfc.project, script, 422, **said, knowledge=[*known, pk])
            assert answer["code"] == "knowledge_not_current"

    def test_a_retry_is_the_same_comment_even_if_the_text_changed(self, workspace, kfc, cm, agent, known):
        batch, script = script_with(cm, workspace, kfc.project, self.BODY)
        body = {"id": str(uuid.uuid4()), "quote": "Cierra con el", "knowledge": known}
        self.comment(agent, kfc.project, script, **body)
        save(cm, workspace, kfc.project, batch, {**script, "body_html": "<p>Otro texto</p>"})
        assert len(self.comment(agent, kfc.project, script, **body)["comments"]) == 1

    def test_it_replies_and_can_do_nothing_else_to_a_script(self, workspace, kfc, cm, agent, known):
        batch, script = script_with(cm, workspace, kfc.project, self.BODY)
        pk = str(uuid.uuid4())
        self.comment(agent, kfc.project, script, id=pk, quote="Cierra con el", knowledge=known)
        reply = self.comment(agent, kfc.project, script, parent=pk, text="Listo")["comments"][0]["replies"][0]
        assert (reply["author"], reply["agent"], reply["text"]) == ("Bruno", True, "Listo")

        url = api(kfc.project, f"scripts/{script['id']}/")
        for method in (agent.patch, agent.put, agent.delete, agent.post):
            assert method(url, {"resolved": True}, format="json").status_code in (403, 405)
        assert agent.patch(f"{url}comments/{pk}/", {"resolved": True}, format="json").status_code == 404
        # its key opens nothing of the team's own tab
        inside = team_url(workspace, kfc.project, f"{batch['id']}/send/")
        assert agent.post(inside, {"scripts": [script["id"]]}, format="json").status_code in (401, 403)

    def test_a_script_reads_as_people_read_it(self, workspace, kfc, cm, cliente, agent):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        ask_changes(cliente, kfc.project, batch, script)
        save(cm, workspace, kfc.project, batch, {**script, "body_html": self.BODY})

        data = agent.get(api(kfc.project, f"scripts/{script['id']}/")).data
        assert data["text"] == "Hook\nEl logo va, el logo vuelve\nCierra con el logo"
        assert (data["status"], data["comments_open"], data["version"]) == ("changes", 1, 1)
        sent = next(row for row in data["versions"] if row["kind"] == "sent")
        assert "Hook: lo que se dice" in sent["text"] and sent["feedback"]["decision"] == "changes"
        assert data["comments"][0]["text"] == "Más directo" and data["issue_path"].endswith("/")
        assert agent.get(api(kfc.project, f"scripts/{uuid.uuid4()}/")).status_code == 404

    def test_the_list_by_where_each_one_is(self, workspace, kfc, cm, agent):
        batch = new_batch(cm, workspace, kfc.project, count=5)
        draft, fixing, review, dropped, past = [row["id"] for row in batch["scripts"]]
        for pk, state in ((fixing, "changes"), (review, "review"), (dropped, "discarded"), (past, "approved")):
            ZilScript.objects.filter(pk=pk).update(status=state)
        Issue.objects.filter(zil_script__pk=past).update(external_source="carga-historica")

        def ids(query):
            return {row["id"] for row in agent.get(api(kfc.project, f"scripts/{query}")).data["scripts"]}

        assert ids("?scope=draft") == {draft, fixing}
        assert ids("?scope=open") == {draft, fixing, review}
        assert ids("?scope=history") == {dropped, past}
        assert ids("") == {draft, fixing, review, dropped, past}
        ZilScript.objects.filter(pk=draft).update(updated_at=timezone.now() + timedelta(hours=1))
        assert ids(f"?updated_since={timezone.now().isoformat().replace('+', '%2B')}") == {draft}
        assert agent.get(api(kfc.project, "scripts/?scope=x")).status_code == 400
        rows = agent.get(api(kfc.project, "scripts/")).data["scripts"]
        assert {row["id"] for row in rows if row["historical"]} == {past}

    def test_the_posts_of_a_month(self, workspace, kfc, cm, agent):
        details = {"format": "Reel", "network": "TikTok"}
        _, script = script_with(cm, workspace, kfc.project, publish_date="2026-12-31", details=details)
        Issue.objects.create(name="Reunión interna", project=kfc.project, target_date="2026-12-10")

        posts = agent.get(api(kfc.project, "calendar/?month=2026-12")).data["posts"]
        assert [(row["date"], row["networks"], row["format"], row["state"], row["script_id"]) for row in posts] == [
            ("2026-12-31", ["TikTok"], "Reel", "Guion", script["id"])
        ]
        assert agent.get(api(kfc.project, "calendar/?month=2027-01")).data["posts"] == []
        assert agent.get(api(kfc.project, "calendar/")).status_code == 400


def answer(status_code, body=None):
    response = mock.Mock(status_code=status_code)
    response.json.return_value = body
    return response


@pytest.mark.contract
@pytest.mark.django_db
class TestNews:
    def test_what_clients_and_people_did_since_then_without_the_historical_load(
        self, workspace, kfc, cm, cliente, agent
    ):
        batch = sent_batch(cm, workspace, kfc.project, count=2)
        asked, old = batch["scripts"]
        known = post(agent, api(kfc.project, "knowledge/"), heard())["id"]
        mine = {"id": str(uuid.uuid4()), "quote": "Cierre: lo que se dice", "text": "Ojo", "knowledge": [known]}
        handed_over(asked)
        post(agent, api(kfc.project, f"scripts/{asked['id']}/comments/"), mine)
        url = comments_url(workspace, kfc.project, batch, asked)
        post(cm, url, {"id": str(uuid.uuid4()), "parent": mine["id"], "text": "Tenés razón"}, code=200)
        ask_changes(cliente, kfc.project, batch, asked)
        # a comment on the finished post, apart from any review
        client = User.objects.get(email="cliente@kfc.test")
        said = IssueComment.objects.create(
            issue_id=asked["issue_id"],
            project=kfc.project,
            actor=client,
            access="EXTERNAL",
            comment_html="<p>Más luz</p>",
        )
        IssueComment.objects.filter(pk=said.pk).update(created_at=timezone.now() - timedelta(days=1))
        # the same, from the documents of past months
        Issue.objects.filter(pk=old["issue_id"]).update(external_source="carga-historica")
        row = ZilScriptComment.objects.create(script_id=old["id"], from_client=True, text="Viejo")
        IssueComment.objects.create(
            issue_id=old["issue_id"], project=kfc.project, actor=client, access="EXTERNAL", comment_html="<p>Viejo</p>"
        )
        ZilScriptVersion.objects.filter(script_id=old["id"]).update(feedback={"decision": "approved"})

        news = agent.get(api(kfc.project, "news/")).data
        assert [(r["text"], r["script"], r["quote"]) for r in news["client_comments"]] == [
            ("Más directo", asked["id"], "Hook")
        ]
        assert [(r["decision"], r["script"], r["number"]) for r in news["reviews"]] == [("changes", asked["id"], 1)]
        # what the review left on the post isn't told twice
        assert [r["text"] for r in news["publication_comments"]] == ["Más luz"]
        assert [(r["text"], r["comment"]) for r in news["replies"]] == [("Tenés razón", "Ojo")]
        assert [r["id"] for r in news["drafts"]] == [asked["id"]]
        assert news["material"] == [] and news["material_unavailable"] is True
        brands = agent.get(f"/api/v1/workspaces/{workspace.slug}/zil-brands/").data
        assert (brands[0]["news"], brands[0]["drafts"]) == (4, 1)

        # read until there: only what comes after
        note = {"read_until": news["until"], "note": "Dos cosas"}
        assert post(agent, api(kfc.project, "pass/"), note, code=200)["by"] == "Bruno"
        ZilScriptComment.objects.filter(pk=row.pk).update(created_at=timezone.now())
        after = agent.get(api(kfc.project, "news/")).data
        assert after["since"] == news["until"]
        kinds = ("client_comments", "reviews", "publication_comments", "replies", "drafts")
        # what came in just now is told once more, and what was already there isn't
        assert [len(after[kind]) for kind in kinds] == [1, 1, 0, 1, 1]
        ZilBrandPass.objects.update(read_until=timezone.now())
        read = agent.get(api(kfc.project, "news/")).data
        assert not any(read[kind] for kind in kinds) and read["until"] == read["since"]
        assert cm.get(app(kfc.project)).data["pass"]["note"] == "Dos cosas"

    def test_it_covers_the_units_of_the_brand_the_agent_is_on(self, workspace, kfc, cm, agent, bruno, other_unit):
        batch = new_batch(as_user(User.objects.get(email="otro@zil.test")), other_unit.workspace, other_unit.project, 1)
        ZilScriptComment.objects.create(script_id=batch["scripts"][0]["id"], from_client=True, text="Allá")

        assert agent.get(api(kfc.project, "news/")).data["client_comments"] == []
        WorkspaceMember.objects.create(workspace=other_unit.workspace, member=bruno, role=15)
        ProjectMember.objects.create(project=other_unit.project, member=bruno, role=15)
        found = agent.get(api(kfc.project, "news/")).data["client_comments"]
        assert [(row["workspace_slug"], row["project_id"]) for row in found] == [("zil", str(other_unit.project_id))]

    def test_what_was_still_being_kept_while_it_read_is_told_the_next_time(self, workspace, kfc, cm, agent):
        _, script = script_with(cm, workspace, kfc.project)
        read = agent.get(api(kfc.project, "news/")).data
        post(agent, api(kfc.project, "pass/"), {"read_until": read["until"]}, code=200)
        # written before the agent read, and kept after
        late = ZilScriptComment.objects.create(script_id=script["id"], from_client=True, text="Sin música")
        ZilScriptComment.objects.filter(pk=late.pk).update(created_at=timezone.now() - timedelta(seconds=10))

        news = agent.get(api(kfc.project, "news/")).data
        assert [row["text"] for row in news["client_comments"]] == ["Sin música"]
        # what is there is told at once, never held back
        assert timezone.now() - timedelta(minutes=1) < parse_datetime(news["until"]) < late.created_at

    def test_a_comment_that_names_it_is_a_reply_and_is_told_once(self, workspace, kfc, cm, agent, bruno):
        batch, script = script_with(cm, workspace, kfc.project)
        url = comments_url(workspace, kfc.project, batch, script)
        known = [post(agent, api(kfc.project, "knowledge/"), heard())["id"]]
        mine, opens, reply = (str(uuid.uuid4()) for _ in range(3))
        beside = {"id": mine, "quote": "Hook: lo que", "text": "Ojo @Bruno", "knowledge": known}
        handed_over(script)
        post(agent, api(kfc.project, f"scripts/{script['id']}/comments/"), beside)
        post(cm, url, {"id": opens, "quote": "Cierre", "text": "@bruno, ¿va?"}, code=200)
        post(cm, url, {"id": reply, "parent": mine, "text": "Sí @Bruno"}, code=200)
        post(cm, url, {"id": str(uuid.uuid4()), "quote": "x", "text": "Para @Brunoteca y bruno@zil.test"}, code=200)
        # what a client writes is already in their comments
        ZilScriptComment.objects.create(script_id=script["id"], from_client=True, text="@Bruno", author=bruno)

        news = agent.get(api(kfc.project, "news/")).data
        assert [(r["id"], r["parent"], r["quote"], r["comment"], r["text"]) for r in news["replies"]] == [
            (opens, opens, "Cierre", "", "@bruno, ¿va?"),
            (reply, mine, "Hook: lo que", "Ojo @Bruno", "Sí @Bruno"),
        ]
        brand_row = agent.get(f"/api/v1/workspaces/{workspace.slug}/zil-brands/").data[0]
        assert brand_row["news"] == len(news["replies"]) + len(news["client_comments"])
        # it isn't for whoever else reads the brand
        assert with_key(User.objects.get(email="cm@zil.test")).get(api(kfc.project, "news/")).data["replies"] == []

    def test_a_connection_granted_for_one_workspace_reads_no_other(self, workspace, kfc, other_unit):
        person = User.objects.get(email="cm@zil.test")
        WorkspaceMember.objects.create(workspace=other_unit.workspace, member=person, role=15)
        ProjectMember.objects.create(project=other_unit.project, member=person, role=15)
        batch = new_batch(as_user(person), other_unit.workspace, other_unit.project, 1)
        ZilScriptComment.objects.create(script_id=batch["scripts"][0]["id"], from_client=True, text="Allá")
        token = APIToken.objects.create(user=person, label="connector", workspace=workspace)
        app_client = McpOAuthClient.objects.create(client_id="claude")
        grant = McpOAuthGrant.objects.create(client=app_client, api_token=token, refresh_hash="x")
        connection = APIClient()
        connection.credentials(HTTP_X_API_KEY=token.token)
        brands = f"/api/v1/workspaces/{workspace.slug}/zil-brands/"

        assert connection.get(api(other_unit.project, "news/")).status_code == 403
        assert connection.get(api(kfc.project, "news/")).data["client_comments"] == []
        assert connection.get(brands).data[0]["news"] == 0

        McpOAuthGrant.objects.filter(pk=grant.pk).update(all_workspaces=True)
        found = connection.get(api(kfc.project, "news/")).data["client_comments"]
        assert [row["text"] for row in found] == ["Allá"] and connection.get(brands).data[0]["news"] == 1

    def test_the_pass_never_goes_back(self, kfc, agent):
        now = timezone.now()
        post(agent, api(kfc.project, "pass/"), {"read_until": now.isoformat()}, code=200)
        before = {"read_until": (now - timedelta(days=2)).isoformat(), "note": "tarde"}
        kept = post(agent, api(kfc.project, "pass/"), before, code=200)
        assert kept == {"read_until": now.isoformat(), "by": "Bruno", "note": ""}
        for value in ((now + timedelta(days=1)).isoformat(), "ayer", None):
            assert agent.post(api(kfc.project, "pass/"), {"read_until": value}, format="json").status_code == 400
        assert ZilBrandPass.objects.count() == 1
        assert agent.get(api(kfc.project, "news/?since=ayer")).status_code == 400

    def test_what_workspace_found_comes_as_the_agent_and_kept_to_its_fields(self, workspace, kfc, agent):
        item = {
            "id": "m1",
            "found_at": "2026-12-20T10:00:00Z",
            "at": "2026-12-19T10:00:00Z",
            "source": "grupo",
            "text": "Quiere menos texto",
            "quote": "menos texto",
            "said_by": {"side": "cliente", "name": "Marta", "phone": "+54 11"},
            "call": None,
            "brand_certain": False,
            "brands": ["KFC", "Wendys"],
            "client": "DEGASA SA",
        }
        body = {"items": [item], "until": "2026-12-20T10:00:00Z"}
        get = "plane.utils.zil_client.requests.get"
        with mock.patch.dict("os.environ", ZIL_ENV), mock.patch(get, return_value=answer(200, body)) as call:
            news = agent.get(api(kfc.project, "news/?since=2026-12-01T00:00:00Z")).data
        assert call.call_args.args[0] == f"https://zil.test/api/sso/brands/{KFC}/material"
        assert call.call_args.kwargs["params"] == {
            "workspaceSlug": workspace.slug,
            "actor": "bruno.agent@zil.global",
            "since": "2026-12-01T00:00:00+00:00",
        }
        kept = {key: value for key, value in item.items() if key != "client"}
        assert news["material"] == [{**kept, "said_by": {"side": "cliente", "name": "Marta"}}]
        assert news["material_unavailable"] is False
        # the pass closes up to where Workspace handed over: the rest is for the next time, not lost
        assert news["until"] == "2026-12-20T10:00:00+00:00"
        with mock.patch.dict("os.environ", ZIL_ENV), mock.patch(get, return_value=answer(200, body)):
            assert (
                agent.get(api(kfc.project, "news/?since=2026-12-21T00:00:00Z")).data["until"].startswith("2026-12-21")
            )

    def test_workspace_down_is_said_not_shown_as_nothing(self, kfc, agent):
        get = "plane.utils.zil_client.requests.get"
        for reply in ({"side_effect": TimeoutError()}, {"return_value": answer(500)}, {"return_value": answer(403)}):
            with mock.patch.dict("os.environ", ZIL_ENV), mock.patch(get, **reply):
                assert agent.get(api(kfc.project, "calls/")).data == {"calls": [], "unavailable": True}
                assert agent.get(api(kfc.project, "news/")).data["material_unavailable"] is True
        call = {"id": "c1", "title": "Kickoff", "date": "2026-12-01", "purpose": None, "summary": "x", "url": "u"}
        with mock.patch.dict("os.environ", ZIL_ENV), mock.patch(get, return_value=answer(200, {"calls": [call]})):
            data = agent.get(api(kfc.project, "calls/")).data
        assert data == {"calls": [{k: v for k, v in call.items() if k != "url"}], "unavailable": False}


DRIVE = "https://drive.google.com/file/d/1DcHd1n2Ze-ZaYrsHdgxI-0uZ24fhe8Ov/view"
SHEET = {
    "files": [{"id": "f1", "name": "Manual.pdf", "type": "application/pdf", "url": "https://files.test/m"}],
    "assets": [
        {"id": "a1", "name": "Manual de marca", "kind": "link", "url": DRIVE, "notes": ""},
        {"id": "a2", "name": "KFC", "kind": "drive_folder", "url": "https://drive.google.com/drive/folders/1abcDEF"},
        {"id": "a3", "name": "Instagram", "kind": "social", "url": "https://instagram.com/kfc"},
    ],
    "team": [{"email": "sin@zil.test"}, {"email": "cm@zil.test"}],
}


@pytest.fixture
def sheet():
    get = "plane.utils.zil_client.requests.get"
    with mock.patch.dict("os.environ", ZIL_ENV), mock.patch(get, return_value=answer(200, SHEET)) as call:
        yield call


@pytest.mark.contract
@pytest.mark.django_db
class TestPublishing:
    def test_the_agent_reads_what_is_failing_to_go_out_until_it_is_solved(self, workspace, kfc, agent):
        account = ZilMetricoolAccount.objects.create(
            zil_brand_id=KFC, blog_id="1", name="KFC", linked_at=timezone.now()
        )
        other = ZilMetricoolAccount.objects.create(
            zil_brand_id=WENDYS, blog_id="2", name="Wendys", linked_at=timezone.now()
        )
        now = timezone.now()

        def alert(of, **extra):
            fields = {"kind": "connection", "network": "instagram", "key": "connection:instagram", "opened_at": now}
            return ZilPublicationAlert.objects.create(account=of, **{**fields, **extra})

        mine = alert(account)
        alert(account, key="old", resolved_at=now)
        alert(other)
        brands = f"/api/v1/workspaces/{workspace.slug}/zil-brands/"
        assert [row["publishing"] for row in agent.get(brands).data] == [1]
        found = agent.get(api(kfc.project, "news/")).data["publishing"]
        assert [(row["id"], row["taken_by"]) for row in found] == [(str(mine.id), None)]
        assert "Instagram está desconectado" in found[0]["what"] and "volver a conectar" in found[0]["todo"]

        # once read it no longer counts, though it is still there to be read
        ZilBrandPass.objects.create(zil_brand_id=KFC, read_until=now + timedelta(seconds=1))
        assert agent.get(brands).data[0]["publishing"] == 0
        assert len(agent.get(api(kfc.project, "news/")).data["publishing"]) == 1

        ZilPublicationAlert.objects.filter(pk=mine.pk).update(resolved_at=now)
        assert agent.get(brands).data[0]["publishing"] == 0
        assert agent.get(api(kfc.project, "news/")).data["publishing"] == []


@pytest.mark.contract
@pytest.mark.django_db
class TestFiles:
    DETAILS = "plane.utils.zil_brand_files.file_details"
    STREAM = "plane.utils.zil_brand_files.open_stream"

    def test_the_identity_files_and_the_links_to_a_drive_file_not_the_folders(self, kfc, agent, sheet):
        assert agent.get(api(kfc.project, "files/")).data == {
            "files": [
                {"ref": "file:f1", "name": "Manual.pdf", "notes": ""},
                {"ref": "asset:a1", "name": "Manual de marca", "notes": ""},
            ],
            "unavailable": False,
        }

    def test_a_drive_file_is_read_as_the_first_of_the_team_who_can_open_it(self, kfc, agent, sheet):
        manual = {"name": "Manual", "type": "application/pdf", "size": 10}
        stream = mock.Mock(iter_content=lambda size: iter([b"%PDF", b"-1"]))
        with (
            mock.patch(self.DETAILS, side_effect=lambda file_id, email: manual if email == "cm@zil.test" else None),
            mock.patch(self.STREAM, return_value=stream) as opened,
        ):
            response = agent.get(api(kfc.project, "files/asset:a1/"))
            assert b"".join(response.streaming_content) == b"%PDF-1"
        assert response["Content-Type"] == "application/pdf"
        assert opened.call_args.args == ("1DcHd1n2Ze-ZaYrsHdgxI-0uZ24fhe8Ov", "cm@zil.test", None)

    def test_what_cannot_be_read_says_why(self, kfc, agent, sheet):
        url = api(kfc.project, "files/asset:a1/")
        refused(agent.get(api(kfc.project, "files/asset:a2/")), 404, "file_missing")
        with mock.patch(self.DETAILS, return_value=None):
            refused(agent.get(url), 422, "file_no_access")
        for details in ({"type": "video/mp4", "size": 1}, {"type": "application/pdf", "size": 61 * 1024 * 1024}):
            with mock.patch(self.DETAILS, return_value=details):
                refused(agent.get(url), 422, "file_not_readable")
        with (
            mock.patch(self.DETAILS, return_value={"type": "application/pdf", "size": 1}),
            mock.patch(self.STREAM, return_value=None),
        ):
            refused(agent.get(url), 503, "file_unavailable")
        sheet.side_effect = TimeoutError()
        refused(agent.get(url), 503, "file_unavailable")
        assert agent.get(api(kfc.project, "files/")).data == {"files": [], "unavailable": True}

    def test_a_fact_from_a_file_needs_no_date_and_opens_the_brands_assets(self, kfc, cm, agent, sheet):
        url = api(kfc.project, "knowledge/")
        said = heard(source="file", source_ref="asset:a1", source_label="Manual de marca, p. 4", said_on=None)
        # with no date there is no saying it came after what a person wrote
        written = post(cm, app(kfc.project), fact())
        refused(agent.post(f"{url}{written['id']}/replace/", said, format="json"), 403, "written_by_person")
        item = post(agent, url, said)
        assert (item["said_on"], item["source"]) == (None, "file")
        assert item["source_path"] == f"/{kfc.project.workspace.slug}/projects/{kfc.project_id}/brand/assets"
        refused(
            agent.post(url, {**said, "id": str(uuid.uuid4()), "source_ref": "asset:a2"}, format="json"),
            422,
            "source_not_found",
        )
        refused(agent.post(url, heard(said_on=None), format="json"), 422, "said_on_missing")
        sheet.side_effect = TimeoutError()
        refused(agent.post(url, {**said, "id": str(uuid.uuid4())}, format="json"), 503, "files_unavailable")


@pytest.mark.contract
@pytest.mark.django_db
class TestWaking:
    def test_a_review_with_something_to_read_wakes_once_the_agents_on_the_brand(
        self, workspace, kfc, cm, cliente, bruno, events
    ):
        make_agent(workspace, name="Ada")
        batch = sent_batch(cm, workspace, kfc.project, count=2)
        one, two = batch["scripts"]
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{one['id']}/verdict/", {"decision": "approved"}, format="json")
        ask_changes(cliente, kfc.project, batch, two)

        assert events.call_count == 1
        payload = events.call_args.args[0]
        sent = ZilScriptVersion.objects.get(script_id=two["id"], kind="sent")
        assert payload["eventId"] == f"ops:script_review:version:{sent.id}:{bruno.id}"
        assert (payload["kind"], payload["agentEmail"]) == ("script_review", bruno.email)
        assert payload["actor"]["email"] == "cliente@kfc.test"
        assert (payload["scriptId"], payload["scriptTitle"], payload["scriptCommentId"]) == (two["id"], "Guion 1", None)
        assert payload["text"] == "02 · Guion 1: con cambios\n- «Hook»: Más directo"
        assert payload["url"].endswith(f"/scripts?script={two['id']}") and payload["issueId"] == two["issue_id"]

    def test_a_review_with_nothing_to_read_wakes_nobody(self, workspace, kfc, cm, cliente, bruno, events):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{batch['scripts'][0]['id']}/verdict/", {"decision": "approved"}, format="json")
        assert cliente.post(f"{base}send/", {"confirm": True}, format="json").status_code == 200
        assert not events.called

    def test_a_person_wakes_it_on_its_thread_or_by_its_name(self, workspace, kfc, cm, agent, bruno, events):
        batch, script = script_with(cm, workspace, kfc.project)
        url = comments_url(workspace, kfc.project, batch, script)
        known = [post(agent, api(kfc.project, "knowledge/"), heard())["id"]]
        mine, theirs = str(uuid.uuid4()), str(uuid.uuid4())
        beside = api(kfc.project, f"scripts/{script['id']}/comments/")
        handed_over(script)
        post(agent, beside, {"id": mine, "quote": "Hook: lo que", "text": "Ojo @Bruno", "knowledge": known})
        post(agent, beside, {"id": str(uuid.uuid4()), "parent": mine, "text": "Y otra cosa @Bruno"})
        post(cm, url, {"id": theirs, "quote": "x", "text": "Para el equipo, bruno@zil.test y @Brunoteca"}, code=200)
        # an agent's own writing wakes nobody, nor does what is not for it
        assert not events.called

        reply = {"id": str(uuid.uuid4()), "parent": mine, "text": "¿Seguro?"}
        post(cm, url, reply, code=200)
        post(cm, url, reply, code=200)
        assert events.call_count == 1
        payload = events.call_args.args[0]
        assert payload["eventId"] == f"ops:script_reply:comment:{reply['id']}:{bruno.id}"
        assert (payload["kind"], payload["text"], payload["scriptId"]) == ("script_reply", "¿Seguro?", script["id"])
        assert payload["scriptCommentId"] == reply["id"] and payload["commentId"] is None

        post(cm, url, {"id": str(uuid.uuid4()), "parent": theirs, "text": "@bruno, ¿qué dijo?"}, code=200)
        assert events.call_count == 2

        ProjectMember.objects.filter(member=bruno).update(is_active=False)
        post(cm, url, {"id": str(uuid.uuid4()), "quote": "x", "text": "@Bruno"}, code=200)
        assert events.call_count == 2
