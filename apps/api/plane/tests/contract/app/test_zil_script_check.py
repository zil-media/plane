# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# ruff: noqa: F811 (the fixtures imported from the other tests are the arguments)
"""The review of a script inside the team: the agent reads it, a person approves it, and it always ends."""

import threading
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from plane.db.models import (
    Notification,
    ProjectMember,
    User,
    WorkspaceMember,
    ZilScript,
    ZilScriptVersion,
)
from plane.tests.contract.app.test_zil_brand_knowledge import (  # noqa: F401 (fixtures)
    agent,
    api,
    bruno,
    events,
    heard,
    post,
    refused,
    with_key,
)
from plane.tests.contract.app.test_zil_scripts import (  # noqa: F401 (fixtures)
    activities,
    as_user,
    cliente,
    cm,
    emails,
    kfc,
    new_batch,
    portal_url,
    save,
    service_key,
    team_url,
    write,
)

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


def settings_url(project):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/zil-portal/"


@pytest.fixture
def boss(workspace, kfc):
    """The strategist, who approves."""
    user = User.objects.create(email="estratega@zil.test", username="estratega", display_name="Valentina")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=15)
    ProjectMember.objects.create(project=kfc.project, member=user, role=15)
    return as_user(user)


@pytest.fixture
def review(workspace, kfc, cm, boss, bruno):
    """Bruno reads (twice at most) and then Valentina approves."""
    approver = str(User.objects.get(email="estratega@zil.test").id)
    body = {"script_review": {"agent": True, "rounds": 2, "approver": approver}}
    response = cm.patch(settings_url(kfc.project), body, format="json")
    assert response.data["script_review"] == {
        "agent": {"name": "Bruno", "on": True},
        "rounds": 2,
        "approver": {"id": approver, "name": "Valentina"},
        "people": response.data["script_review"]["people"],
    }


class Tab:
    """The "Guiones" tab, as one person has it open."""

    def __init__(self, workspace, project, count=1):
        self.workspace, self.project, self.count = workspace, project, count

    def fill(self, cm):
        self.batch = new_batch(cm, self.workspace, self.project, count=self.count)
        self.ids = [save(cm, self.workspace, self.project, self.batch, write(s))["id"] for s in self.batch["scripts"]]
        return self

    def url(self, tail=""):
        return team_url(self.workspace, self.project, f"{self.batch['id']}/{tail}")

    def script(self, client, at=0):
        batches = client.get(team_url(self.workspace, self.project)).data["batches"]
        return next(b for b in batches if b["id"] == self.batch["id"])["scripts"][at]

    def check(self, client, at=0):
        return (self.script(client, at)["check"] or {}).get("state")

    def ask(self, client, *at, **extra):
        body = {"scripts": [self.ids[i] for i in at or range(self.count)], **extra}
        return post(client, self.url("review/"), body, code=200)["asked"]

    def answer(self, client, answer, at=0, **extra):
        return client.post(self.url(f"scripts/{self.ids[at]}/review/"), {"answer": answer, **extra}, format="json")

    def edit(self, client, voice, at=0):
        script = self.script(client, at)
        parts = [{**script["parts"][0], "voice": voice}, *script["parts"][1:]]
        return save(client, self.workspace, self.project, self.batch, {**script, "parts": parts})

    def comment(self, client, text="Cambiar", at=0):
        pk = str(uuid.uuid4())
        post(client, self.url(f"scripts/{self.ids[at]}/comments/"), {"id": pk, "quote": "Hook", "text": text}, code=200)
        return pk

    def settle(self, client, pk, at=0):
        url = self.url(f"scripts/{self.ids[at]}/comments/{pk}/")
        assert client.patch(url, {"resolved": True, "quote": "x"}, format="json").status_code == 200

    def mark(self, agent, at=0, status=201, **extra):
        """What the agent writes beside the script."""
        body = {"id": str(uuid.uuid4()), "quote": "Cierre: lo que se dice", "text": "Ojo", **extra}
        response = agent.post(api(self.project, f"scripts/{self.ids[at]}/comments/"), body, format="json")
        assert response.status_code == status, response.data
        return body["id"]

    def done(self, agent, at=0, standing=()):
        return post(agent, api(self.project, f"scripts/{self.ids[at]}/review/"), {"standing": [*standing]}, code=200)


@pytest.fixture
def tab(workspace, kfc, cm, review):
    return Tab(workspace, kfc.project).fill(cm)


def said_to(email):
    return list(
        Notification.objects.filter(receiver__email=email, data__has_key="zil_scripts")
        .order_by("created_at")
        .values_list("title", flat=True)
    )


class TestTheAgentsRounds:
    def test_it_ends_after_its_rounds_whatever_is_left(self, tab, cm, boss, agent, kfc):
        assert tab.ask(cm) == 1
        read = agent.get(api(kfc.project, "reviews/")).data["scripts"]
        assert [(r["id"], r["round"], r["last"], r["before"]) for r in read] == [(tab.ids[0], 1, False, None)]
        first = tab.mark(agent, suggestion="Cierre: otra cosa")
        assert tab.done(agent) == {"went": "back", "approver": "Valentina", "mail": None}
        check = tab.script(cm)["check"]
        assert (check["state"], check["by"], check["marks"]) == ("returned", "Bruno", [first])
        assert tab.script(cm)["comments"][0]["suggestion"] == "Cierre: otra cosa"
        # with something marked still open it doesn't go back
        assert tab.ask(cm) == 0

        tab.settle(cm, first)
        tab.edit(cm, "Hook: nuevo")
        assert tab.ask(cm) == 1
        again = agent.get(api(kfc.project, "reviews/")).data["scripts"][0]
        assert (again["round"], again["last"]) == (2, True)
        assert "Hook: lo que se dice" in again["before"]["text"] and "Hook: nuevo" in again["text"]
        assert [(m["id"], m["resolved"]["by"] != "") for m in again["before"]["marked"]] == [(first, True)]

        # still there, and something new: it goes on all the same
        new = tab.mark(agent)
        assert tab.done(agent, standing=[first])["went"] == "on"
        check = tab.script(cm)["check"]
        assert (check["state"], check["by"], check["read_by"]) == ("approver", "Valentina", "Bruno")
        assert set(check["marks"]) == {first, new}
        # nobody can hand it over to the agent any more
        assert tab.ask(cm) == 0
        tab.answer(boss, "returned")
        tab.settle(cm, first)
        tab.settle(cm, new)
        assert tab.ask(cm) == 1
        assert tab.check(cm) == "approver" and agent.get(api(kfc.project, "reviews/")).data["scripts"] == []

    def test_one_with_nothing_marked_goes_on_at_once(self, tab, cm, agent):
        tab.ask(cm)
        assert tab.done(agent)["went"] == "on"
        # the same answer sent twice changes nothing
        assert tab.done(agent)["went"] == "on"
        assert tab.script(cm)["check"]["marks"] == [] and tab.check(cm) == "approver"

    def test_with_one_round_it_never_returns(self, tab, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"rounds": 1}}, format="json")
        tab.ask(cm)
        tab.mark(agent)
        assert tab.done(agent)["went"] == "on"

    def test_it_only_comments_on_what_it_was_handed_while_it_reads(self, tab, cm, agent):
        tab.mark(agent, status=409)
        tab.ask(cm)
        tab.mark(agent)
        tab.done(agent)
        tab.mark(agent, status=409)

    def test_a_suggestion_is_for_one_paragraph(self, tab, cm, agent):
        tab.ask(cm)
        tab.mark(agent, quote="Hook: lo que se dice Desarrollo", suggestion="Otra", status=422)

    def test_the_writer_can_go_on_without_it(self, tab, cm, boss, agent):
        tab.ask(cm)
        assert tab.ask(cm, straight=True) == 1
        assert tab.check(cm) == "approver"
        assert tab.done(agent) == {"went": "taken", "approver": "Valentina", "mail": None}
        assert tab.check(cm) == "approver"

    def test_or_without_doing_what_it_marked(self, tab, cm, agent):
        tab.ask(cm)
        pk = tab.mark(agent)
        tab.done(agent)
        assert tab.ask(cm, straight=True) == 1
        assert tab.script(cm)["check"]["marks"] == [pk] and tab.check(cm) == "approver"

    def test_turned_off_while_it_reads_nothing_is_stuck(self, tab, cm, agent, kfc):
        tab.ask(cm)
        cm.patch(settings_url(kfc.project), {"script_review": {"agent": False}}, format="json")
        assert tab.check(cm) == "approver" and agent.get(api(kfc.project, "reviews/")).data["scripts"] == []

    def test_turned_on_again_it_starts_over_with_what_it_is_handed(self, tab, cm, agent, kfc, events):
        body = {"script_review": {"agent": False, "approver": None}}
        tab.ask(cm)
        cm.patch(settings_url(kfc.project), body, format="json")
        assert tab.check(cm) is None
        cm.patch(settings_url(kfc.project), {"script_review": {"agent": True}}, format="json")
        # nobody told it of the first one any more: it can be asked for again, and it hears of it
        assert tab.check(cm) is None and tab.script(cm)["next_reader"] == "agent"
        assert tab.ask(cm) == 1 and events.call_count == 2 and tab.check(cm) == "agent"

    def test_another_agent_on_the_brand_doesnt_take_its_place(self, tab, cm, workspace, kfc, bruno):
        from plane.tests.contract.app.test_zil_brand_knowledge import make_agent

        make_agent(workspace, kfc.project, name="Ana")
        assert cm.get(settings_url(kfc.project)).data["script_review"]["agent"] == {"name": "Bruno", "on": True}
        ProjectMember.objects.filter(member=bruno).update(is_active=False)
        assert cm.get(settings_url(kfc.project)).data["script_review"]["agent"] == {"name": "Ana", "on": False}

    def test_one_the_client_got_meanwhile_isnt_its_any_more(self, tab, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"approver": None}}, format="json")
        tab.ask(cm)
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["sent"] == 1
        assert agent.get(api(kfc.project, "reviews/")).data["scripts"] == [] and tab.check(cm) is None
        tab.mark(agent, status=409)
        assert tab.done(agent)["went"] == "taken" and said_to("cm@zil.test") == []

    def test_what_it_marked_goes_with_the_one_taken_from_it(self, tab, cm, boss, agent):
        tab.ask(cm)
        pk = tab.mark(agent)
        tab.ask(cm, straight=True)
        assert tab.script(cm)["check"]["marks"] == [pk]
        assert tab.answer(boss, "returned").status_code == 200
        # it finishes late, on one that went on without it and is with them again
        tab.settle(cm, pk)
        tab.ask(cm)
        assert tab.done(agent)["went"] == "taken" and tab.check(cm) == "approver"

    def test_a_text_it_didnt_read_can_be_read(self, tab, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"approver": None}}, format="json")
        tab.ask(cm)
        tab.done(agent)
        assert tab.check(cm) == "read"
        tab.edit(cm, "Hook: todo de nuevo")
        assert tab.check(cm) is None and tab.ask(cm) == 1
        tab.done(agent)
        tab.edit(cm, "Hook: y otra vez")
        # no rounds left, and nobody else: there is nothing to ask
        assert tab.script(cm)["next_reader"] is None and tab.ask(cm) == 0

    def test_it_finds_what_it_was_never_told_about(self, tab, cm, agent, workspace):
        brands = f"/api/v1/workspaces/{workspace.slug}/zil-brands/"
        assert agent.get(brands).data[0]["to_read"] == 0
        tab.ask(cm)
        assert agent.get(brands).data[0]["to_read"] == 1

    def test_the_other_agent_of_the_brand_has_no_say(self, tab, cm, workspace, kfc):
        from plane.tests.contract.app.test_zil_brand_knowledge import make_agent

        other = with_key(make_agent(workspace, kfc.project, name="Zoe"))
        tab.ask(cm)
        tab.mark(other, status=409)
        refused(other.post(api(kfc.project, f"scripts/{tab.ids[0]}/review/"), {}, format="json"), 400, "not_in_review")


class TestTheApproval:
    def test_nothing_is_sent_without_it_and_only_that_person_gives_it(self, tab, cm, boss, agent):
        tab.ask(cm, straight=True)
        send = {"scripts": tab.ids}
        assert post(cm, tab.url("send/"), send, code=200)["unapproved"] == 1
        refused(tab.answer(cm, "approved"), 400, "not_approver")
        assert tab.answer(boss, "approved").status_code == 200
        assert tab.check(cm) == "approved"
        assert post(cm, tab.url("send/"), send, code=200)["sent"] == 1

    def test_the_approver_needs_nobody_to_ask_but_does_approve(self, tab, boss):
        assert post(boss, tab.url("send/"), {"scripts": tab.ids}, code=200)["unapproved"] == 1
        assert tab.answer(boss, "approved").status_code == 200
        assert post(boss, tab.url("send/"), {"scripts": tab.ids}, code=200)["sent"] == 1

    def test_it_is_for_a_text(self, tab, cm, boss):
        tab.ask(cm, straight=True)
        tab.answer(boss, "approved")
        # who approved goes on writing: it is still approved
        tab.edit(boss, "Hook: de ella")
        assert tab.check(cm) == "approved"
        tab.edit(cm, "Hook: de la CM")
        assert tab.check(cm) is None
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["unapproved"] == 1
        # and it goes back to her, not to the agent
        tab.ask(cm)
        assert tab.check(cm) == "approver"

    @pytest.mark.parametrize("change", ["title", "objective", "speaker", "hidden box"])
    def test_it_is_for_everything_the_client_reads(self, change, tab, cm, boss):
        boxes = {"production": {"text": "NOTA INTERNA", "client_visible": False}}
        save(cm, tab.workspace, tab.project, tab.batch, {**tab.script(cm), "boxes": boxes})
        tab.answer(boss, "approved")
        script = tab.script(cm)
        changed = {
            "title": {"title": "Otro título"},
            "objective": {"objective": "Vender más"},
            "speaker": {"details": {**script["details"], "speaker": "El dueño"}},
            "hidden box": {
                "boxes": {**script["boxes"], "production": {"text": "NOTA INTERNA", "client_visible": True}}
            },
        }[change]
        save(cm, tab.workspace, tab.project, tab.batch, {**script, **changed})
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["unapproved"] == 1

    def test_what_claude_fills_in_doesnt_undo_it(self, tab, cm, boss):
        tab.answer(boss, "approved")
        script = ZilScript.objects.get()
        details = {**script.content["details"], "speaker": "Cualquiera", "duration": "30 s"}
        filled = {"speaker": "Cualquiera", "duration": "30 s", "objective": "Contar"}
        script.content = {**script.content, "details": details, "objective": "Contar", "auto_details": filled}
        script.save()
        assert tab.check(cm) == "approved"
        # taking it out is someone's change
        script.content = {**script.content, "objective": ""}
        script.save()
        assert tab.check(cm) is None

    def test_only_who_approves_now_keeps_it_by_writing(self, tab, cm, boss, kfc):
        tab.answer(boss, "approved")
        other = str(User.objects.get(email="cm@zil.test").id)
        cm.patch(settings_url(kfc.project), {"script_review": {"approver": other}}, format="json")
        assert tab.check(cm) == "approved"
        tab.edit(boss, "Hook: ya no le toca")
        assert tab.check(cm) is None

    def test_an_unfinished_one_is_not_approved(self, tab, cm, boss):
        script = tab.script(cm)
        save(cm, tab.workspace, tab.project, tab.batch, {**script, "parts": []})
        refused(tab.answer(boss, "approved"), 400, "incomplete")

    def test_what_they_say_after_giving_it_back_is_also_to_be_done(self, tab, cm, boss):
        tab.ask(cm, straight=True)
        first = tab.comment(boss, "Idea repetida")
        tab.answer(boss, "returned")
        more = tab.comment(boss, "Y falta el precio")
        tab.comment(cm, "Lo veo")
        assert tab.script(cm)["check"]["marks"] == [first, more]
        tab.settle(cm, first)
        assert tab.ask(cm) == 0

    def test_the_same_answer_twice_is_one(self, tab, cm, boss):
        tab.ask(cm, straight=True)
        tab.comment(boss, "Idea repetida")
        tab.answer(boss, "returned")
        tab.answer(boss, "returned")
        assert said_to("cm@zil.test") == ["Valentina te devolvió un guion"]
        tab.answer(boss, "approved")
        tab.answer(boss, "approved")
        assert said_to("cm@zil.test")[1:] == ["Valentina aprobó 1 guion"]
        # and one approved again is one
        tab.edit(cm, "Hook: otro")
        tab.answer(boss, "approved")
        assert said_to("cm@zil.test")[2:] == ["Valentina aprobó 1 guion"]

    def test_a_text_the_agent_didnt_read_doesnt_say_it_did(self, tab, cm, agent, kfc):
        tab.ask(cm)
        # changed since it was handed over, and read like that
        tab.edit(cm, "Hook: retocado")
        assert "retocado" in agent.get(api(kfc.project, "reviews/")).data["scripts"][0]["text"]
        tab.done(agent)
        assert tab.script(cm)["check"]["read_by"] == "Bruno"
        tab.edit(cm, "Hook: precio 2x1 que Bruno no leyó")
        assert (tab.check(cm), tab.script(cm)["check"]["read_by"]) == ("approver", None)

    def test_one_that_changed_since_they_read_it_is_not_approved(self, tab, cm, boss):
        tab.ask(cm, straight=True)
        seen = tab.script(boss)["loaded_at"]
        tab.edit(cm, "Hook: otra cosa")
        refused(tab.answer(boss, "approved", loaded_at=seen), 409, "conflict")

    def test_giving_it_back_says_why_and_it_returns_to_them(self, tab, cm, boss, agent, kfc):
        tab.ask(cm, straight=True)
        refused(tab.answer(boss, "returned"), 400, "say_why")
        pk = tab.comment(boss, "Idea repetida")
        assert tab.answer(boss, "returned").status_code == 200
        check = tab.script(cm)["check"]
        assert (check["state"], check["by"], check["marks"]) == ("returned", "Valentina", [pk])
        tab.settle(cm, pk)
        tab.ask(cm)
        assert tab.check(cm) == "approver" and agent.get(api(kfc.project, "reviews/")).data["scripts"] == []

    def test_what_the_client_asks_for_goes_to_them_and_not_to_the_agent(self, tab, cm, boss, agent, kfc):
        tab.answer(boss, "approved")
        post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)
        assert tab.ask(cm) == 0
        ZilScript.objects.update(status="changes")
        tab.edit(cm, "Hook: como pidió")
        tab.ask(cm)
        assert tab.check(cm) == "approver" and agent.get(api(kfc.project, "reviews/")).data["scripts"] == []

    def test_someone_no_longer_on_the_brand_holds_nothing_back(self, tab, cm, kfc):
        ProjectMember.objects.filter(member__email="estratega@zil.test").update(is_active=False)
        assert cm.get(settings_url(kfc.project)).data["script_review"]["approver"] is None
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["sent"] == 1


class TestWithoutOneOfThem:
    def test_with_nobody_there_is_nothing_to_ask_and_sending_is_as_always(self, workspace, kfc, cm, bruno):
        tab = Tab(workspace, kfc.project).fill(cm)
        refused(cm.post(tab.url("review/"), {"scripts": tab.ids}, format="json"), 400, "no_reviewer")
        assert tab.script(cm)["check"] is None
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["sent"] == 1

    def test_the_agent_alone_never_holds_the_sending(self, tab, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"approver": None}}, format="json")
        tab.ask(cm)
        tab.mark(agent)
        tab.done(agent)
        assert tab.check(cm) == "returned"
        tab.settle(cm, tab.script(cm)["check"]["marks"][0])
        tab.ask(cm)
        assert tab.done(agent) == {"went": "on", "approver": None, "mail": None}
        assert tab.check(cm) == "read" and tab.ask(cm) == 0
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["sent"] == 1

    def test_a_person_alone(self, tab, cm, kfc, events):
        cm.patch(settings_url(kfc.project), {"script_review": {"agent": False}}, format="json")
        tab.ask(cm)
        assert tab.check(cm) == "approver" and not events.called


class TestWhoHears:
    @pytest.fixture
    def two(self, workspace, kfc, cm, review):
        return Tab(workspace, kfc.project, count=2).fill(cm)

    def test_the_agent_is_woken_once_for_all_of_them(self, two, cm, bruno, events):
        two.ask(cm)
        payload = events.call_args.args[0]
        assert events.call_count == 1 and payload["kind"] == "script_check"
        assert payload["agentEmail"] == bruno.email and payload["actor"]["email"] == "cm@zil.test"
        assert payload["text"].split("\n") == [
            "«Diciembre»",
            "01 · Mantenimiento de planta",
            "02 · Mantenimiento de planta",
        ]
        assert payload["scriptId"] == two.ids[0]
        assert payload["eventId"].startswith("ops:script_check:check:")
        # asked again while it reads
        two.ask(cm)
        assert events.call_count == 1

    def test_each_person_hears_once_when_it_read_everything(self, two, cm, boss, agent):
        two.ask(cm)
        two.mark(agent)
        two.done(agent)
        assert said_to("cm@zil.test") == said_to("estratega@zil.test") == []
        two.done(agent, at=1)
        assert said_to("cm@zil.test") == ["Bruno te devolvió 1 guion"]
        assert said_to("estratega@zil.test") == ["1 guion espera tu aprobación"]
        two.answer(boss, "approved", at=1)
        assert said_to("cm@zil.test")[1:] == ["Valentina aprobó 1 guion"]

    def test_the_approved_are_told_also_when_the_last_one_comes_back(self, two, cm, boss):
        two.ask(cm, straight=True)
        two.answer(boss, "approved")
        two.comment(boss, at=1)
        two.answer(boss, "returned", at=1)
        assert said_to("cm@zil.test") == ["Valentina te devolvió un guion", "Valentina aprobó 1 guion"]

    @pytest.mark.parametrize("marks", [False, True])
    def test_where_nobody_approves_the_writer_hears_it_is_done(self, marks, two, cm, agent, kfc):
        body = {"script_review": {"approver": None, "rounds": 1}}
        cm.patch(settings_url(kfc.project), body, format="json")
        two.ask(cm)
        for at in (0, 1):
            if marks:
                two.mark(agent, at=at)
            two.done(agent, at=at)
        assert said_to("cm@zil.test") == ["Bruno terminó de leer 2 guiones"]
        found = Notification.objects.get(receiver__email="cm@zil.test", data__has_key="zil_scripts").message_stripped
        assert found.endswith("dejó comentarios" if marks else "no vio nada para cambiar")

    @pytest.mark.parametrize("first", ["returned", "sent"])
    def test_one_sent_meanwhile_doesnt_silence_the_rest(self, first, two, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"approver": None}}, format="json")
        two.ask(cm)

        def send():
            assert post(cm, two.url("send/"), {"scripts": two.ids[1:]}, code=200)["sent"] == 1

        if first == "sent":
            send()
        two.mark(agent)
        assert two.done(agent)["went"] == "back"
        if first == "returned":
            assert said_to("cm@zil.test") == []
            send()
        assert said_to("cm@zil.test") == ["Bruno te devolvió 1 guion"]

    def test_those_approved_while_it_read_the_last_one_are_told_too(self, two, cm, boss, agent):
        two.ask(cm)
        two.done(agent)
        two.answer(boss, "approved")
        two.mark(agent, at=1)
        two.done(agent, at=1)
        assert said_to("cm@zil.test") == ["Bruno te devolvió 1 guion", "Valentina aprobó 1 guion"]

    def test_one_handed_over_again_meanwhile_isnt_told_as_returned(self, two, cm, agent):
        two.ask(cm)
        pk = two.mark(agent)
        two.done(agent)
        two.settle(cm, pk)
        two.ask(cm, 0)
        two.done(agent, at=1)
        assert said_to("cm@zil.test") == [] and said_to("estratega@zil.test") == ["1 guion espera tu aprobación"]

    def test_one_changed_after_they_approved_it_isnt_told_as_ready(self, two, cm, boss):
        two.ask(cm, straight=True)
        two.answer(boss, "approved")
        two.edit(cm, "Hook: otra cosa")
        two.answer(boss, "approved", at=1)
        assert said_to("cm@zil.test") == ["Valentina aprobó 1 guion"]

    def test_sending_again_doesnt_repeat_what_was_told(self, two, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"approver": None}}, format="json")
        two.ask(cm)
        two.mark(agent)
        two.done(agent)
        for voice in ("Hook: v1", "Hook: v2", "Hook: v3"):
            two.edit(cm, voice, at=1)
            assert post(cm, two.url("send/"), {"scripts": two.ids[1:]}, code=200)["sent"] == 1
        assert said_to("cm@zil.test") == ["Bruno te devolvió 1 guion"]

    def test_turned_off_halfway_the_approver_hears_of_those_it_had_read_too(self, two, cm, agent, kfc):
        two.ask(cm)
        two.done(agent)
        cm.patch(settings_url(kfc.project), {"script_review": {"agent": False}}, format="json")
        assert said_to("estratega@zil.test") == ["2 guiones esperan tu aprobación"]

    def test_whoever_starts_approving_hears_of_what_waits_for_them(self, two, cm, agent, kfc):
        other = User.objects.create(email="otra@zil.test", username="otra", display_name="Otra")
        ProjectMember.objects.create(project=kfc.project, member=other, role=15)
        two.ask(cm)
        two.mark(agent)
        two.done(agent)
        body = {"script_review": {"agent": False, "approver": str(other.id)}}
        assert cm.patch(settings_url(kfc.project), body, format="json").status_code == 200
        # and who writes, of the one it had returned: nothing else is coming
        assert said_to("cm@zil.test") == ["Bruno te devolvió 1 guion"]
        assert said_to("otra@zil.test") == ["1 guion espera tu aprobación"] and said_to("estratega@zil.test") == []

    def test_deleting_the_last_one_lets_the_others_be_told(self, two, cm, boss, agent):
        two.ask(cm)
        two.done(agent)
        assert cm.delete(two.url(f"scripts/{two.ids[1]}/")).status_code == 204
        assert said_to("estratega@zil.test") == ["1 guion espera tu aprobación"]

    def test_deleting_the_last_one_to_approve_too(self, two, cm, boss):
        two.ask(cm, straight=True)
        two.answer(boss, "approved")
        assert cm.delete(two.url(f"scripts/{two.ids[1]}/")).status_code == 204
        assert said_to("cm@zil.test") == ["Valentina aprobó 1 guion"]

    @pytest.mark.django_db(transaction=True)
    def test_two_it_finishes_at_once_are_told_once(self, two, cm, agent, kfc):
        two.ask(cm)
        start = threading.Barrier(2)

        def finish(at):
            start.wait()
            try:
                two.done(agent, at=at)
            finally:
                connection.close()

        both = [threading.Thread(target=finish, args=(at,)) for at in (0, 1)]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join()
        assert said_to("estratega@zil.test") == ["2 guiones esperan tu aprobación"]

    def test_the_list_doesnt_ask_who_reviews_once_per_batch(self, two, cm, workspace, kfc):
        url = team_url(workspace, kfc.project)
        with CaptureQueriesContext(connection) as one:
            cm.get(url)
        Tab(workspace, kfc.project).fill(cm)
        with CaptureQueriesContext(connection) as more:
            cm.get(url)
        asked = [q for q in more.captured_queries if "zil_client_portals" in q["sql"]]
        assert len(asked) == len([q for q in one.captured_queries if "zil_client_portals" in q["sql"]])

    def test_the_email_is_for_what_is_left_and_the_client_does_not_negotiate(self, two, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"rounds": 1}}, format="json")
        fixed = post(agent, api(kfc.project, "knowledge/"), heard())
        liked = post(agent, api(kfc.project, "knowledge/"), heard(fixed=False, text="Prefieren el azul"))
        two.ask(cm)
        two.mark(agent, text="El logo va en blanco", knowledge=[fixed["id"]])
        two.mark(agent, text="Mejor azul", knowledge=[liked["id"]])
        two.mark(agent, at=1, text="La frase está trabada")
        # one email for all: not while something is still to be read
        assert two.done(agent)["mail"] is None
        mail = two.done(agent, at=1)["mail"]
        assert mail["to"] == ["cm@zil.test", "estratega@zil.test"]
        assert (mail["brand"], mail["batch"]) == ("KFC", "Diciembre")
        assert [(s["code"], [left["text"] for left in s["left"]]) for s in mail["scripts"]] == [
            ("01", ["El logo va en blanco"])
        ]
        assert mail["scripts"][0]["left"][0]["said"][0]["quote"] == fixed["quote"]

    def test_a_preference_sends_no_email(self, tab, cm, agent, kfc):
        cm.patch(settings_url(kfc.project), {"script_review": {"rounds": 1}}, format="json")
        liked = post(agent, api(kfc.project, "knowledge/"), heard(fixed=False))
        tab.ask(cm)
        tab.mark(agent, knowledge=[liked["id"]])
        assert tab.done(agent) == {"went": "on", "approver": "Valentina", "mail": None}

    def test_the_client_never_sees_any_of_it(self, tab, cm, boss, agent, cliente, kfc):
        tab.ask(cm)
        tab.mark(agent, text="SECRETO", suggestion="PROPUESTA")
        tab.done(agent)
        tab.answer(boss, "approved")
        assert post(cm, tab.url("send/"), {"scripts": tab.ids}, code=200)["sent"] == 1
        for path in ("", f"{tab.batch['id']}/"):
            said = str(cliente.get(portal_url(kfc.project, path)).data)
            assert not any(word in said for word in ("SECRETO", "PROPUESTA", "Bruno", "'check'"))


class TestTheSettings:
    @pytest.mark.parametrize(
        "change",
        [{"rounds": 0}, {"rounds": 6}, {"rounds": True}, {"agent": "si"}, {"approver": "x"}, {"approver": 3}, []],
    )
    def test_what_can_not_be(self, change, kfc, cm):
        assert cm.patch(settings_url(kfc.project), {"script_review": change}, format="json").status_code == 400

    def test_neither_the_client_nor_the_agent_approves(self, kfc, cm, bruno, cliente):
        for email in ("cliente@kfc.test", bruno.email):
            body = {"script_review": {"approver": str(User.objects.get(email=email).id)}}
            assert cm.patch(settings_url(kfc.project), body, format="json").status_code == 400

    def test_it_starts_off(self, kfc, cm):
        review = cm.get(settings_url(kfc.project)).data["script_review"]
        assert (review["agent"], review["rounds"], review["approver"]) == (None, 2, None)

    def test_only_those_who_can_are_offered(self, kfc, cm, bruno, cliente, boss):
        guest = User.objects.create(email="invitado@zil.test", username="invitado", display_name="Invitado")
        ProjectMember.objects.create(project=kfc.project, member=guest, role=5)
        people = cm.get(settings_url(kfc.project)).data["script_review"]["people"]
        names = [person["display_name"] for person in people]
        assert "Valentina" in names and not {"Invitado", "Bruno"} & set(names)
        for person in people:
            body = {"script_review": {"approver": person["id"]}}
            assert cm.patch(settings_url(kfc.project), body, format="json").status_code == 200


def test_the_history_is_the_same_with_a_review(tab, cm, boss):
    before = ZilScriptVersion.objects.count()
    tab.ask(cm, straight=True)
    tab.answer(boss, "approved")
    assert ZilScriptVersion.objects.count() == before
