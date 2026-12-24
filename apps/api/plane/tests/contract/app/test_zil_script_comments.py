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
    IssueComment,
    ProjectMember,
    User,
    WorkspaceMember,
    ZilScript,
    ZilScriptComment,
    ZilScriptVersion,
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
    sent_batch,
    service_key,
    team_url,
    versions,
    write,
)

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
