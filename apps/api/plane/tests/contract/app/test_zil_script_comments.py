# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.


# ruff: noqa: F811 (the fixtures imported from the scripts tests are the arguments)
"""A script written as a document: its text, the comments beside it and what the client's review leaves."""

import importlib
import json
import uuid
from unittest import mock

import pytest
from django.apps import apps
from rest_framework import status

from plane.db.models import (
    Issue,
    IssueComment,
    ProjectMember,
    User,
    WorkspaceMember,
    ZilScript,
    ZilScriptComment,
    ZilScriptVersion,
    ZilPublication,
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
    resolve_all,
    save,
    sent_batch,
    service_key,
    team_url,
    versions,
    write,
)
from plane.utils.zil_client_portal import post_gaps
from plane.utils.zil_publication_sheet import client_copy, record_approval, sheet_of
from plane.utils.zil_scripts import ScriptError, delete_script

MARK = '<span data-comment-id="{}">{}</span>'


def comments_url(workspace, project, batch, script, comment=None):
    tail = f"{comment}/" if comment else ""
    return team_url(workspace, project, f"{batch['id']}/scripts/{script['id']}/comments/{tail}")


def listed(cm, workspace, project):
    return cm.get(team_url(workspace, project)).data["batches"][0]["scripts"][0]


def send(cm, workspace, project, batch, script):
    return cm.post(team_url(workspace, project, f"{batch['id']}/send/"), {"scripts": [script["id"]]}, format="json")


def ask_changes(cliente, project, batch, script, quote="Hook", text="Más directo", **verdict):
    base = portal_url(project, f"{batch['id']}/")
    comment = {"id": "c1", "part_id": script["parts"][0]["id"], "quote": quote, "text": text}
    body = {"decision": "changes", "comments": [comment], **verdict}
    assert cliente.put(f"{base}{script['id']}/verdict/", body, format="json").status_code == 200
    assert cliente.post(f"{base}send/", {"confirm": True}, format="json").status_code == 200


@pytest.mark.contract
class TestDocument:
    @pytest.mark.django_db
    def test_the_document_comes_back_with_its_format_and_the_marks_of_its_comments(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        mark = MARK.format(uuid.uuid4(), "pantalla dividida")
        body = f'<h2 data-id="p1">Hook · 0–5 s</h2><p data-id="x">Hola <strong>ya</strong>, {mark}</p>'

        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], body_html=body))

        assert listed(cm, workspace, kfc.project)["body_html"] == body

    @pytest.mark.django_db
    def test_the_document_carries_nothing_that_runs(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        body = '<p onclick="x()">Hola<script>alert(1)</script><a href="javascript:x()">ver</a></p>'

        saved = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], body_html=body))

        assert "script" not in saved["body_html"] and "onclick" not in saved["body_html"]
        assert "javascript" not in saved["body_html"] and "Hola" in saved["body_html"]

    @pytest.mark.django_db
    def test_a_document_too_long_is_refused_and_a_long_part_is_not_cut(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        url = team_url(workspace, kfc.project, f"{batch['id']}/scripts/{script['id']}/")

        refused = cm.put(url, write(script, body_html="<p>" + "x" * 500_001 + "</p>"), format="json")

        assert refused.status_code == status.HTTP_400_BAD_REQUEST and refused.data["code"] == "too_long"
        voice = "palabra " * 1500
        saved = save(cm, workspace, kfc.project, batch, {**script, "parts": [{**script["parts"][0], "voice": voice}]})
        assert saved["parts"][0]["voice"] == voice.strip()

    @pytest.mark.django_db
    def test_each_version_keeps_its_document_and_restoring_brings_it_back(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = write(batch["scripts"][0])
        save(cm, workspace, kfc.project, batch, {**script, "body_html": "<h2>Hook</h2><p>Primero</p>"})
        assert send(cm, workspace, kfc.project, batch, script).status_code == 200
        save(cm, workspace, kfc.project, batch, {**script, "title": "Otro", "body_html": "<h2>Hook</h2><p>Dos</p>"})

        rows = versions(cm, workspace, kfc.project, batch, script)
        v1 = next(row for row in rows if row["kind"] == "sent")
        restored = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/scripts/{script['id']}/versions/"),
            {"version": v1["id"]},
            format="json",
        )

        assert v1["content"]["body_html"] == "<h2>Hook</h2><p>Primero</p>"
        assert restored.data["body_html"] == "<h2>Hook</h2><p>Primero</p>"
        kept = [row["content"]["body_html"] for row in versions(cm, workspace, kfc.project, batch, script)]
        assert "<h2>Hook</h2><p>Dos</p>" in kept

    @pytest.mark.django_db
    def test_commenting_is_not_a_new_text_for_the_history_nor_for_who_is_writing(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        plain = "<h2>Hook</h2><p>Uno dos tres</p>"
        script = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], body_html=plain))
        other = as_user(User.objects.get(email="cm@zil.test"))
        before = len(versions(cm, workspace, kfc.project, batch, script))
        ZilScriptVersion.objects.filter(script_id=script["id"]).update(author=None, updated_at=script["loaded_at"])

        marked = plain.replace("dos", MARK.format(uuid.uuid4(), "dos"))
        save(other, workspace, kfc.project, batch, {**script, "body_html": marked})

        assert len(versions(cm, workspace, kfc.project, batch, script)) == before
        assert listed(cm, workspace, kfc.project)["body_html"] == marked
        # a word more is a new text
        save(other, workspace, kfc.project, batch, {**script, "body_html": marked.replace("tres", "tres cuatro")})
        assert len(versions(cm, workspace, kfc.project, batch, script)) == before + 1

    @pytest.mark.django_db
    def test_the_first_comment_on_a_script_written_in_boxes_is_not_a_new_text(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        before = len(versions(cm, workspace, kfc.project, batch, script))
        ZilScriptVersion.objects.filter(script_id=script["id"]).update(author=None, updated_at=script["loaded_at"])

        before_document = ZilScript.objects.get(pk=script["id"]).content
        laid_out = f"<h2 data-id='p1'>Hook</h2><p>{MARK.format(uuid.uuid4(), 'Uno')}</p>"
        save(cm, workspace, kfc.project, batch, {**script, "body_html": laid_out})
        assert len(versions(cm, workspace, kfc.project, batch, script)) == before
        # a bold word, even with nothing else changed, is
        ZilScript.objects.filter(pk=script["id"]).update(content=before_document)
        save(cm, workspace, kfc.project, batch, {**script, "body_html": laid_out.replace("Hook", "<strong>H</strong>")})
        assert len(versions(cm, workspace, kfc.project, batch, script)) == before + 1

    @pytest.mark.django_db
    def test_a_part_that_was_cut_and_pasted_is_not_new_for_the_client(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        hook, *rest = script["parts"]
        assert hook["label"] not in [part["label"] for part in rest]
        moved = [*rest, {**hook, "id": "pasted"}, {**hook, "id": "other", "voice": "Otra"}]
        save(cm, workspace, kfc.project, batch, {**script, "parts": moved})
        send(cm, workspace, kfc.project, batch, script)
        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"][0]
        assert seen["changes"] == {"other": {"new": True}}

    @pytest.mark.django_db
    def test_a_decision_on_a_version_that_is_not_the_last_does_not_count(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        url = portal_url(kfc.project, f"{batch['id']}/{script['id']}/verdict/")
        assert cliente.put(url, {"decision": "approved", "version": 1}, format="json").status_code == 200
        save(cm, workspace, kfc.project, batch, {**script, "title": "Otro"})
        assert send(cm, workspace, kfc.project, batch, script).status_code == 200

        late = cliente.put(url, {"decision": "approved", "version": 1}, format="json")
        assert late.status_code == 409 and late.data["code"] == "new_version"
        assert cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["verdicts"] == {}
        assert cliente.put(url, {"decision": "approved", "version": 2}, format="json").status_code == 200


def panel(cm, workspace, project, batch, script, **changes):
    """A save the way the panel sends it, from the script as it was loaded."""
    url = team_url(workspace, project, f"{batch['id']}/scripts/{script['id']}/")
    return cm.put(url, {**script, **changes}, format="json")


@pytest.fixture
def lauti(kfc):
    """A second person of KFC's team."""
    user = User.objects.create(email="lauti@zil.test", username="lauti", display_name="Lauti")
    workspace_id = kfc.project.workspace_id
    WorkspaceMember.objects.create(workspace_id=workspace_id, member=user, role=15)
    ProjectMember.objects.create(project=kfc.project, workspace_id=workspace_id, member=user, role=15)
    return as_user(user)


@pytest.mark.contract
class TestTwoPeople:
    """Whatever one saved, the other never takes back without knowing."""

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "change",
        [
            {"publish_date": "2027-04-15"},
            {"code": "77"},
            {"body_html": "<h2>Hook</h2><p><strong>Con formato</strong></p>"},
        ],
    )
    def test_a_change_the_text_does_not_show_is_a_conflict_too(self, workspace, kfc, cm, lauti, change):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        both = listed(cm, workspace, kfc.project)
        assert panel(cm, workspace, kfc.project, batch, both, **change).status_code == 200

        late = panel(lauti, workspace, kfc.project, batch, both, title="De Lauti")

        assert late.status_code == 409
        now = listed(cm, workspace, kfc.project)
        assert {key: now[key] for key in change} == change and now["title"] == script["title"]
        # what Lauti was writing is in the history, and bringing it back is no conflict
        aside = next(row for row in versions(cm, workspace, kfc.project, batch, script) if row["kind"] == "aside")
        assert aside["author"] == "Lauti" and aside["content"]["title"] == "De Lauti"
        assert panel(cm, workspace, kfc.project, batch, now, title="De Caro").status_code == 200

    @pytest.mark.django_db
    def test_what_goes_on_being_written_over_the_same_text_is_one_row_aside(self, workspace, kfc, cm, lauti):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        both = listed(cm, workspace, kfc.project)
        assert panel(cm, workspace, kfc.project, batch, both, title="De Caro").status_code == 200
        for title in ("Uno", "Uno y más"):
            assert panel(lauti, workspace, kfc.project, batch, both, title=title).status_code == 409

        rows = versions(cm, workspace, kfc.project, batch, both)
        assert [row["content"]["title"] for row in rows if row["kind"] == "aside"] == ["Uno y más"]

    @pytest.mark.django_db
    def test_each_text_that_lost_its_turn_is_kept(self, workspace, kfc, cm, lauti):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        both = listed(cm, workspace, kfc.project)
        mine = panel(cm, workspace, kfc.project, batch, both, title="De Caro").data
        theirs = panel(lauti, workspace, kfc.project, batch, both, title="Uno").data["script"]
        # Caro goes on in the same row of the history, and Lauti loses again over the text that came in
        assert panel(cm, workspace, kfc.project, batch, mine, title="De Caro, más").status_code == 200
        assert panel(lauti, workspace, kfc.project, batch, theirs, title="Dos").status_code == 409

        rows = versions(cm, workspace, kfc.project, batch, both)
        assert [row["content"]["title"] for row in rows if row["kind"] == "aside"] == ["Dos", "Uno"]

    @pytest.mark.django_db
    def test_one_person_in_two_windows_does_not_write_over_themselves(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        both = listed(cm, workspace, kfc.project)
        here = panel(cm, workspace, kfc.project, batch, both, title="Acá", window="a")
        assert here.status_code == 200
        # a save whose answer never came back is tried again from the same window
        assert panel(cm, workspace, kfc.project, batch, both, title="Acá sí", window="a").status_code == 200

        there = panel(cm, workspace, kfc.project, batch, both, title="Allá", window="b")
        assert there.status_code == 409 and there.data["script"]["title"] == "Acá sí"
        rows = versions(cm, workspace, kfc.project, batch, both)
        assert [row["content"]["title"] for row in rows if row["kind"] == "aside"] == ["Allá"]
        after = panel(cm, workspace, kfc.project, batch, there.data["script"], title="Allá otra vez", window="b")
        assert after.status_code == 200

    @pytest.mark.django_db
    def test_a_script_that_was_just_sent_is_not_deleted(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = ZilScript.objects.select_related("issue").get(pk=batch["scripts"][0]["id"])
        ZilScript.objects.filter(pk=script.pk).update(status=ZilScript.REVIEW)
        with pytest.raises(ScriptError):
            delete_script(script)
        assert ZilScript.objects.filter(pk=script.pk).exists()

    @pytest.mark.django_db
    def test_the_history_follows_who_wrote_after_whom(self, workspace, kfc, cm, lauti):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        for who, title in ((cm, "Uno"), (cm, "Uno bis"), (lauti, "Dos"), (cm, "Tres")):
            save(who, workspace, kfc.project, batch, write(listed(cm, workspace, kfc.project), title=title))

        rows = versions(cm, workspace, kfc.project, batch, script)
        assert [row["content"]["title"] for row in rows if row["kind"] == "edit"] == ["Tres", "Dos", "Uno bis"]

    @pytest.mark.django_db
    def test_a_save_that_lands_while_another_waits_for_claude_is_seen(self, workspace, kfc, cm, lauti):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        both = listed(cm, workspace, kfc.project)

        def meanwhile(script, content):
            with mock.patch("plane.utils.zil_scripts.refresh_auto_title"):
                assert panel(lauti, workspace, kfc.project, batch, both, title="De Lauti").status_code == 200

        with mock.patch("plane.utils.zil_scripts.refresh_auto_title", side_effect=meanwhile):
            slow = panel(cm, workspace, kfc.project, batch, both, title="De Caro")

        assert slow.status_code == 409 and slow.data["script"]["title"] == "De Lauti"


@pytest.mark.contract
class TestPanelFromBeforeTheDocument:
    BODY = "<h2>Hook</h2><p>Uno <strong>dos</strong></p>"

    @pytest.mark.django_db
    def test_it_keeps_the_document_unless_it_changes_the_text(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = save(cm, workspace, kfc.project, batch, write(batch["scripts"][0], body_html=self.BODY))
        old = {key: value for key, value in script.items() if key not in ("body_html", "comments")}

        # loaded before the deploy: it sends no document
        assert save(cm, workspace, kfc.project, batch, {**old, "objective": "Vender"})["body_html"] == self.BODY
        parts = [{**script["parts"][0], "voice": "Otra cosa"}, *script["parts"][1:]]
        assert save(cm, workspace, kfc.project, batch, {**old, "parts": parts})["body_html"] == ""

        # refreshed after it: it sends it back as it came, beside the text it changed
        script = save(cm, workspace, kfc.project, batch, {**script, "body_html": self.BODY})
        stale = save(cm, workspace, kfc.project, batch, {**script, "parts": parts})
        assert stale["body_html"] == "" and stale["parts"][0]["voice"] == "Otra cosa"

    @pytest.mark.django_db
    def test_a_ready_script_goes_even_when_another_waits_for_fixes(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=2)
        one, two = batch["scripts"]
        ask_changes(cliente, kfc.project, batch, one)
        save(cm, workspace, kfc.project, batch, {**one, "title": "Tocado"})
        save(cm, workspace, kfc.project, batch, {**two, "title": "Tocado también"})

        both = cm.post(
            team_url(workspace, kfc.project, f"{batch['id']}/send/"),
            {"scripts": [one["id"], two["id"]]},
            format="json",
        )

        assert both.status_code == 200 and both.data["to_fix"] == 1
        assert [s["version"] for s in both.data["scripts"]] == [1, 2]


@pytest.mark.contract
class TestTeamComments:
    @pytest.mark.django_db
    def test_a_comment_a_reply_and_its_ending_are_kept(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        url = comments_url(workspace, kfc.project, batch, script)
        pk = str(uuid.uuid4())

        cm.post(url, {"id": pk, "text": "¿Animado?", "quote": "un calendario"}, format="json")
        # the same one again (a retry) is one
        cm.post(url, {"id": pk, "text": "¿Animado?", "quote": "un calendario"}, format="json")
        cm.post(url, {"id": str(uuid.uuid4()), "text": "Sí", "parent": pk}, format="json")
        answer = cm.patch(
            comments_url(workspace, kfc.project, batch, script, pk),
            {"resolved": True, "quote": "un calendario animado"},
            format="json",
        )

        assert answer.status_code == 200
        (comment,) = listed(cm, workspace, kfc.project)["comments"]
        assert comment["from"] == "team" and comment["quote"] == "un calendario" and comment["author"]
        assert [reply["text"] for reply in comment["replies"]] == ["Sí"]
        assert comment["resolved"]["quote"] == "un calendario animado" and comment["resolved"]["by"]

        reopened = cm.patch(comments_url(workspace, kfc.project, batch, script, pk), {"resolved": False}, format="json")
        assert reopened.data["comments"][0]["resolved"] is None

    @pytest.mark.django_db
    def test_bad_comments_are_refused(self, workspace, kfc, cm):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        one, two = batch["scripts"]
        url = comments_url(workspace, kfc.project, batch, one)
        pk = str(uuid.uuid4())
        assert cm.post(url, {"id": pk, "text": "  "}, format="json").status_code == 400
        assert cm.post(url, [1], format="json").status_code == 400
        assert cm.post(url, {"id": pk, "text": "x" * 5001}, format="json").data["code"] == "comment_too_long"
        assert cm.post(url, {"id": "nope", "text": "x"}, format="json").status_code == 400
        assert cm.post(url, {"id": pk, "text": "x"}, format="json").status_code == 200
        # another script's comment is out of reach, whatever the call
        other = comments_url(workspace, kfc.project, batch, two)
        assert cm.post(other, {"id": pk, "text": "x"}, format="json").status_code == 400
        assert cm.post(other, {"id": str(uuid.uuid4()), "text": "x", "parent": pk}, format="json").status_code == 400
        assert cm.patch(f"{other}{pk}/", {"resolved": True}, format="json").status_code == 400
        assert cm.patch(f"{url}{pk}/", {"resolved": "yes"}, format="json").status_code == 400

    @pytest.mark.django_db
    def test_the_client_never_reads_nor_writes_them(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        url = comments_url(workspace, kfc.project, batch, script)
        cm.post(url, {"id": str(uuid.uuid4()), "text": "Interno: el dueño es difícil"}, format="json")

        assert cliente.post(url, {"id": str(uuid.uuid4()), "text": "x"}, format="json").status_code == 403
        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data
        assert "Interno" not in json.dumps(seen, default=str) and "body_html" in seen["batch"]["scripts"][0]


@pytest.mark.contract
class TestClientComments:
    @pytest.mark.django_db
    def test_what_the_client_asked_has_to_be_resolved_before_it_goes_back(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        ask_changes(cliente, kfc.project, batch, script)

        (comment,) = listed(cm, workspace, kfc.project)["comments"]
        assert comment["from"] == "client" and comment["version"] == 1 and comment["resolved"] is None
        assert (comment["quote"], comment["text"]) == ("Hook", "Más directo")
        assert comment["part_id"] == script["parts"][0]["id"] and comment["author"]

        save(cm, workspace, kfc.project, batch, {**script, "title": "Corregido"})
        refused = send(cm, workspace, kfc.project, batch, script)
        assert refused.status_code == 400 and refused.data["code"] == "comments_open"
        assert ZilScript.objects.get(pk=script["id"]).version == 1

        cm.patch(
            comments_url(workspace, kfc.project, batch, script, comment["id"]),
            {"resolved": True, "quote": "Gancho"},
            format="json",
        )
        assert send(cm, workspace, kfc.project, batch, script).status_code == 200
        again = listed(cm, workspace, kfc.project)
        assert again["version"] == 2 and again["status"] == "review"
        # what was asked on v1 and how it ended stays
        assert again["comments"][0]["resolved"]["quote"] == "Gancho"

        ask_changes(cliente, kfc.project, batch, script, quote="", text="Otra vuelta")
        rounds = [(c["version"], bool(c["resolved"])) for c in listed(cm, workspace, kfc.project)["comments"]]
        assert rounds == [(1, True), (2, False)]

    @pytest.mark.django_db
    def test_one_opened_again_holds_the_script_whatever_its_status(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        ask_changes(cliente, kfc.project, batch, script)
        (comment,) = listed(cm, workspace, kfc.project)["comments"]
        url = comments_url(workspace, kfc.project, batch, script, comment["id"])
        cm.patch(url, {"resolved": True, "quote": "x"}, format="json")
        save(cm, workspace, kfc.project, batch, {**script, "title": "Dos"})
        assert send(cm, workspace, kfc.project, batch, script).status_code == 200

        cm.patch(url, {"resolved": False}, format="json")
        save(cm, workspace, kfc.project, batch, {**script, "title": "Tres"})
        assert send(cm, workspace, kfc.project, batch, script).data["code"] == "comments_open"

    @pytest.mark.django_db
    def test_commenting_a_script_the_client_has_is_not_a_new_version(self, workspace, kfc, cm):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = listed(cm, workspace, kfc.project)
        ZilScript.objects.filter(pk=script["id"]).update(
            content={**ZilScript.objects.get(pk=script["id"]).content, "details": {**script["details"], "duration": ""}}
        )
        ZilScriptVersion.objects.filter(script_id=script["id"], kind="sent").update(
            content=ZilScript.objects.get(pk=script["id"]).content
        )
        script = listed(cm, workspace, kfc.project)

        body = f"<h2>Hook</h2><p>{MARK.format(uuid.uuid4(), 'Hola')}</p>"
        assert panel(cm, workspace, kfc.project, batch, script, body_html=body).data["unsent_changes"] is False

    @pytest.mark.django_db
    def test_an_answer_to_a_question_is_a_comment_on_it(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        save(cm, workspace, kfc.project, batch, {**script, "questions": [{"id": "q1", "text": "¿Qué modelos hay?"}]})
        send(cm, workspace, kfc.project, batch, script)

        ask_changes(cliente, kfc.project, batch, script, answers={"q1": "Dogo 180"})

        said = [(c["quote"], c["text"]) for c in listed(cm, workspace, kfc.project)["comments"]]
        assert said == [("Hook", "Más directo"), ("¿Qué modelos hay?", "Dogo 180")]

    @pytest.mark.django_db
    def test_an_approval_leaves_nothing_to_resolve(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        base = portal_url(kfc.project, f"{batch['id']}/")
        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "approved"}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        assert listed(cm, workspace, kfc.project)["comments"] == []

    @pytest.mark.django_db
    def test_a_review_from_before_the_comments_is_carried_over_once(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        ask_changes(cliente, kfc.project, batch, script)
        before = listed(cm, workspace, kfc.project)["comments"][0]
        ZilScriptComment.objects.all().delete(soft=False)
        # someone else wrote on the post first: they didn't send that review
        row = IssueComment.objects.filter(access="EXTERNAL").first()
        other = User.objects.create(email="filmmaker@zil.test", username="filmmaker", display_name="Otra")
        note = IssueComment.objects.create(
            issue_id=row.issue_id,
            project_id=row.project_id,
            workspace_id=row.workspace_id,
            actor=other,
            access="EXTERNAL",
            comment_html="<p>Ya lo filmé</p>",
        )
        IssueComment.objects.filter(pk=note.pk).update(created_at=ZilScriptVersion.objects.get(kind="sent").created_at)
        carry = importlib.import_module("plane.db.migrations.0160_zil_script_client_comments").carry_client_comments

        carry(apps, None)
        carry(apps, None)

        (after,) = listed(cm, workspace, kfc.project)["comments"]
        same = ("from", "author", "quote", "text", "part_id", "version", "resolved")
        assert {key: after[key] for key in same} == {key: before[key] for key in same}


@pytest.mark.contract
class TestRoundTrip:
    """What the client writes always gets to the team, whatever is sent meanwhile."""

    @pytest.mark.django_db
    def test_what_the_client_was_writing_goes_on_with_the_next_version(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        hook, *rest = script["parts"]
        base = portal_url(kfc.project, f"{batch['id']}/")
        url = f"{base}{script['id']}/verdict/"

        def said(pk, quote, part=hook):
            return {"id": pk, "part_id": part["id"], "quote": quote, "text": f"Sobre {pk}"}

        first = [said("a", hook["voice"]), said("b", rest[-1]["voice"], rest[-1])]
        body = {"decision": "approved", "comments": first, "version": 1}
        assert cliente.put(url, body, format="json").status_code == 200
        parts = [{**hook, "voice": "Todo distinto"}, *rest]
        save(cm, workspace, kfc.project, batch, {**script, "parts": parts})
        assert send(cm, workspace, kfc.project, batch, script).status_code == 200

        # their page still has v1: what they add there is kept too, and is no decision on v2
        late = {**body, "comments": [*first, said("c", rest[-1]["voice"], rest[-1])]}
        assert cliente.put(url, late, format="json").data["code"] == "new_version"
        verdict = cliente.get(base).data["verdicts"][script["id"]]
        assert verdict["decision"] is None
        assert [(c["id"], c["quote"]) for c in verdict["comments"]] == [
            ("a", ""),
            ("b", rest[-1]["voice"]),
            ("c", rest[-1]["voice"]),
        ]

    @pytest.mark.django_db
    def test_what_came_in_late_is_the_newest(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        asks = {"questions": [{"id": "q1", "text": "¿Usamos la pantalla real?"}]}
        save(cm, workspace, kfc.project, batch, {**write(batch["scripts"][0]), **asks})
        script = listed(cm, workspace, kfc.project)
        send(cm, workspace, kfc.project, batch, script)
        base = portal_url(kfc.project, f"{batch['id']}/")
        url = f"{base}{script['id']}/verdict/"
        cliente.put(url, {"decision": "", "answers": {"q1": "Sí, pero"}, "version": 1}, format="json")
        save(cm, workspace, kfc.project, batch, {**script, "title": "Otro"})
        send(cm, workspace, kfc.project, batch, script)
        odd = {"id": {}, "part_id": {}, "quote": [], "text": "Suelto"}
        late = {"decision": "discarded", "reason": "No va", "answers": {"q1": "Sí, pero con la real"}}
        assert cliente.put(url, {**late, "comments": [odd], "version": 1}, format="json").status_code == 409
        verdict = cliente.get(base).data["verdicts"][script["id"]]
        assert verdict["decision"] is None and verdict["reason"] == "No va"
        assert verdict["answers"] == {"q1": "Sí, pero con la real"}
        # one on no part of the script is no comment
        assert verdict["comments"] == []
        # what they answered on the last version, another page still on the first doesn't take back
        more = {"questions": [*asks["questions"], {"id": "q2", "text": "¿Con logo?"}], "title": "Tres"}
        save(cm, workspace, kfc.project, batch, {**script, **more})
        send(cm, workspace, kfc.project, batch, script)
        cliente.put(url, {"decision": "", "answers": {"q2": "Con logo"}, "version": 3}, format="json")
        cliente.put(url, {**late, "comments": [], "version": 1}, format="json")
        assert cliente.get(base).data["verdicts"][script["id"]]["answers"]["q2"] == "Con logo"

    @pytest.mark.django_db
    def test_a_comment_on_an_approved_script_gets_to_the_team(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        ask_changes(cliente, kfc.project, batch, script, text="Ojo con el logo", decision="approved")
        now = listed(cm, workspace, kfc.project)
        assert now["status"] == "approved"
        assert [comment["text"] for comment in now["comments"]] == ["Ojo con el logo"]
        assert IssueComment.objects.filter(issue_id=now["issue_id"], comment_html__contains="Ojo con el logo").exists()

    @pytest.mark.django_db
    def test_a_version_they_never_reviewed_hides_no_change(self, workspace, kfc, cm, cliente):
        batch = sent_batch(cm, workspace, kfc.project, count=1)
        script = batch["scripts"][0]
        hook, body, *rest = script["parts"]
        ask_changes(cliente, kfc.project, batch, script)
        resolve_all(cm, workspace, kfc.project, batch, script)
        save(cm, workspace, kfc.project, batch, {**script, "parts": [{**hook, "voice": "Dos"}, body, *rest]})
        send(cm, workspace, kfc.project, batch, script)
        both = [{**hook, "voice": "Dos"}, {**body, "voice": "Tres"}, *rest]
        save(cm, workspace, kfc.project, batch, {**script, "parts": both})
        send(cm, workspace, kfc.project, batch, script)
        seen = cliente.get(portal_url(kfc.project, f"{batch['id']}/")).data["batch"]["scripts"][0]
        assert seen["version"] == 3 and set(seen["changes"]) == {hook["id"], body["id"]}
        assert seen["previous_feedback"]["version"] == 1

    @pytest.mark.django_db
    def test_nobody_sends_a_text_they_did_not_see(self, workspace, kfc, cm, lauti, emails):
        batch = new_batch(cm, workspace, kfc.project, count=2)
        for item in batch["scripts"]:
            save(cm, workspace, kfc.project, batch, write(item))
        ready, empty = cm.get(team_url(workspace, kfc.project)).data["batches"][0]["scripts"]
        assert panel(lauti, workspace, kfc.project, batch, ready, title="Frase a med").status_code == 200
        ZilScript.objects.filter(pk=empty["id"]).update(content={})
        url = team_url(workspace, kfc.project, f"{batch['id']}/send/")
        body = {"scripts": [ready["id"], empty["id"]], "seen": {ready["id"]: ready["loaded_at"]}}
        answer = cm.post(url, body, format="json").data
        assert (answer["sent"], answer["changed"], answer["missing"]) == (0, 1, 1)
        now = next(item for item in answer["scripts"] if item["id"] == ready["id"])
        again = cm.post(url, {**body, "seen": {ready["id"]: now["loaded_at"]}}, format="json").data
        assert (again["sent"], again["changed"]) == (1, 0)

    @pytest.mark.django_db
    def test_only_commenting_over_a_newer_text_leaves_nothing_aside(self, workspace, kfc, cm, lauti):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        save(cm, workspace, kfc.project, batch, write(batch["scripts"][0]))
        both = listed(cm, workspace, kfc.project)
        assert panel(cm, workspace, kfc.project, batch, both, title="De Caro").status_code == 200
        assert panel(lauti, workspace, kfc.project, batch, both, only_marks=True).status_code == 409
        assert not ZilScriptVersion.objects.filter(kind=ZilScriptVersion.ASIDE).exists()

    @pytest.mark.django_db
    def test_what_goes_on_follows_its_words_and_its_question(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        first = write(batch["scripts"][0])
        hook, body, *rest = first["parts"]
        hook, body = {**hook, "voice": "La firma vale"}, {**body, "voice": "Mirá el precio"}
        rest[0] = {**rest[0], "voice": "Cierre 🔥 total"}
        asks = [{"id": "q1", "text": "¿Grabamos el lunes?"}, {"id": "q2", "text": "¿Con logo?"}]
        save(cm, workspace, kfc.project, batch, {**first, "parts": [hook, body, *rest], "questions": asks})
        script = listed(cm, workspace, kfc.project)
        send(cm, workspace, kfc.project, batch, script)
        base = portal_url(kfc.project, f"{batch['id']}/")
        said = [
            {"id": "a", "part_id": hook["id"], "quote": "La firma vale", "text": "Uno"},
            {"id": "b", "part_id": body["id"], "quote": "el precio", "text": "Dos"},
            {"id": "c", "part_id": rest[0]["id"], "quote": "erre 🔥", "text": "Tres"},
        ]
        answer = {"decision": "", "comments": said, "answers": {"q1": "Sí", "q2": "No"}, "version": 1}
        assert cliente.put(f"{base}{script['id']}/verdict/", answer, format="json").status_code == 200
        # words that are gone don't look for others like them, and half a word or an emoji is still there
        close = {**rest[0], "voice": "Cierre 🔥 total: el precio"}
        parts = [{**body, "voice": "Confirmamos"}, close, {**hook, "id": "pasted"}]
        asks = [{"id": "q1", "text": "¿Bajamos el precio?"}, asks[1]]
        save(cm, workspace, kfc.project, batch, {**script, "parts": parts, "questions": asks})
        send(cm, workspace, kfc.project, batch, script)

        verdict = cliente.get(base).data["verdicts"][script["id"]]
        assert verdict["answers"] == {"q2": "No"}
        assert [(c["part_id"], c["quote"]) for c in verdict["comments"]] == [
            ("pasted", "La firma vale"),
            (body["id"], ""),
            (rest[0]["id"], "erre 🔥"),
        ]
        cliente.put(
            f"{base}{script['id']}/verdict/", {"decision": "discarded", "reason": "No va", "version": 2}, format="json"
        )
        cliente.put(
            f"{base}{script['id']}/verdict/", {"decision": "approved", "reason": "No va", "version": 2}, format="json"
        )
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        sent = next(v for v in versions(cm, workspace, kfc.project, batch, script) if v["number"] == 2)
        assert sent["feedback"]["decision"] == "approved" and sent["feedback"]["reason"] == ""

    @pytest.mark.django_db
    def test_the_client_comments_on_the_copy_and_reads_it_on_the_post(self, workspace, kfc, cm, cliente):
        batch = new_batch(cm, workspace, kfc.project, count=1)
        first = write(batch["scripts"][0])
        boxes = {**first["boxes"], "copy": {"text": "Vení hoy a KFC", "client_visible": True}}
        save(cm, workspace, kfc.project, batch, {**first, "boxes": boxes})
        script = listed(cm, workspace, kfc.project)
        send(cm, workspace, kfc.project, batch, script)
        base = portal_url(kfc.project, f"{batch['id']}/")

        def reviewed():
            return cliente.get(base).data["batch"]["scripts"][0]

        assert next(s for s in reviewed()["sections"] if s["kind"] == "copy")["text"] == "Vení hoy a KFC"
        comment = {"id": "c1", "part_id": "copy", "quote": "Vení hoy", "text": "Sin fecha"}
        ask = {"decision": "changes", "comments": [comment], "version": 1}
        assert cliente.put(f"{base}{script['id']}/verdict/", ask, format="json").status_code == 200
        assert cliente.post(f"{base}send/", {"confirm": True}, format="json").status_code == 200
        now = listed(cm, workspace, kfc.project)
        assert [(c["part_id"], c["quote"], c["text"]) for c in now["comments"]] == [("copy", "Vení hoy", "Sin fecha")]

        resolve_all(cm, workspace, kfc.project, batch, script)
        boxes["copy"] = {"text": "Vení a KFC", "client_visible": True}
        save(cm, workspace, kfc.project, batch, {**now, "boxes": boxes})
        send(cm, workspace, kfc.project, batch, script)
        assert reviewed()["changes"] == {"copy": {"voice": "Vení hoy a KFC"}}

        cliente.put(f"{base}{script['id']}/verdict/", {"decision": "approved", "version": 2}, format="json")
        cliente.post(f"{base}send/", {"confirm": True}, format="json")
        # what the team goes on writing is not what they approved: they read, and approve, the same text
        boxes["copy"] = {"text": "Nunca enviado", "client_visible": True}
        save(cm, workspace, kfc.project, batch, {**now, "boxes": boxes})
        issue = Issue.objects.get(pk=now["issue_id"])
        assert "copy" not in post_gaps(issue)
        # one they haven't approved is still the team's: they read the description, and approve that
        ZilScript.objects.filter(issue=issue).update(status=ZilScript.CHANGES)
        assert "copy" in post_gaps(issue) and client_copy(issue) is None
        own = {"networks": ["instagram"], "source": {"own": ["networks"]}}
        ZilPublication.objects.filter(pk=sheet_of(issue).pk).update(**own)
        issue.description_html = "<p>La descripción</p>"
        record_approval(issue)
        sheet = sheet_of(issue)
        assert sheet.approved["texts"] == {"instagram": "La descripción"} and sheet.text == "Nunca enviado"
        ZilScript.objects.filter(issue=issue).update(status=ZilScript.APPROVED)
        assert client_copy(issue) == [{"networks": [], "text": "Vení a KFC"}]
        record_approval(issue)
        assert sheet_of(issue).text == "Vení a KFC"
