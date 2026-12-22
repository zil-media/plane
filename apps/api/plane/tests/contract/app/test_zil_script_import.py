# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

""" "Importar guiones": a pasted or uploaded document becomes a tab of scripts."""

import io
import json
import threading
import time
import uuid
import zipfile
from datetime import timedelta
from unittest import mock

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.utils import timezone
from rest_framework import status

from plane.app.views.project import zil_scripts as zil_script_views
from plane.db.models import Issue, IssueLabel, User, ZilScript, ZilScriptBatch, ZilScriptVersion
from plane.tests.contract.app import test_zil_scripts as zil_scripts
from plane.tests.contract.app.test_zil_scripts import as_user, team_url
from plane.utils import zil_script_import

# the scripts tests' fixtures: KFC with its CM and client, the service key, no background tasks
activities = zil_scripts.activities
cliente = zil_scripts.cliente
cm = zil_scripts.cm
emails = zil_scripts.emails
kfc = zil_scripts.kfc
service_key = zil_scripts.service_key

HOOK = "Si comprás el cemento obra por obra, le estás regalando el 12 % del margen a tu proveedor."
BODY = (
    "En Atesa armamos un plan de entregas para toda la obra: te congelamos el precio de la bolsa por noventa "
    "días y te la llevamos en tandas, cuando la necesitás, sin que ocupe lugar en el obrador ni se te humedezca."
)
COPY = "¿Sabés cuánto margen perdés comprando obra por obra? 🧱\nMandanos tu cómputo 👉 link en bio\n#construcción"

TEMPLATE = f"""```markdown
Pestaña: Enero

=== GUION 01 ===
**Título:** El margen que se te escapa en cada obra
Fecha: 2027-01-08
Formato: Reel
Red: Instagram
Duración: 35 s
Tipo: Pauta
Quién habla: Martín, gerente comercial,
a cámara en el depósito
Objetivo: Que el constructor pida una cotización por volumen

--- Hook ---
Tiempo: 0–3 s
Se dice: {HOOK}
En pantalla: −12 % de margen
Se ve: Plano cerrado de Martín entre pallets de cemento.

--- Cuerpo ---
Se dice: {BODY}
Se ve: B-roll del camión descargando en Posadas.

--- CTA ---
Se dice: Mandanos el cómputo de tu próxima obra.
En pantalla: Cotizá por WhatsApp

--- Preguntas para el cliente ---
- ¿Confirmamos que el precio se congela 90 días y no 60?
- ¿Podemos nombrar la obra de Posadas?

--- Copy ---
{COPY}

--- Referencias ---
https://www.instagram.com/reel/C9xY2kLuP3a/
https://www.tiktok.com/@obras/video/7351234567890123456

--- Producción ---
Grabar en el depósito de Garupá a la mañana.

=== GUION 02 ===
Título: Porcelanato símil madera para la galería
Fecha: 15/01/2027
Formato: Reel | Post | Carrusel | Historia
Red:
Tipo: Orgánico

--- Hook ---
Se dice: ¿Madera en la galería que no se hincha con la lluvia? Existe.
```
"""


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.expires = {}

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.expires[key] = ex
        return True

    def get(self, key):
        return self.data.get(key)


@pytest.fixture(autouse=True)
def redis():
    fake = FakeRedis()
    with mock.patch("plane.utils.zil_script_import.redis_instance", return_value=fake):
        yield fake


@pytest.fixture
def queued():
    """The Claude jobs sent to the worker (their ids), instead of running them."""
    with mock.patch("plane.bgtasks.zil_script_import_task.sort_script_document.delay") as delay:
        yield delay


@pytest.fixture
def key():
    with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
        yield


SORTED = {
    "batch_title": "Diciembre B2B",
    "scripts": [
        {
            "title": "Atesa llega a tu obra",
            "publish_date": "2026-12-22",
            "format": "Reel",
            "network": "LinkedIn",
            "duration": "40 s",
            "kind": "paid",
            "speaker": "Gerente a cámara",
            "objective": "Que las constructoras pidan una visita",
            "parts": [
                {"label": "Hook", "time": "0–3 s", "voice": HOOK, "screen": "", "visual": "Obra en Posadas"},
                {"label": "Cuerpo", "time": "", "voice": BODY, "screen": "", "visual": ""},
                {"label": "Cierre", "time": "", "voice": "Pedí tu visita.", "screen": "", "visual": ""},
            ],
            "questions": ["¿Cuántas obras visitamos por semana?"],
            "copy": COPY,
            "references": "",
            "production": "ESTO ES GOD, usar el mismo sonido",
            "production_visible": False,
        }
    ],
}


class FakeClaude:
    """The Anthropic client's `beta.messages.stream(...)`: answers `answer` and keeps each request."""

    def __init__(self, answer=SORTED, stop_reason="end_turn", error=None):
        self.answer = answer
        self.stop_reason = stop_reason
        self.error = error
        self.requests = []
        self.beta = self
        self.messages = self

    def stream(self, **request):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        message = mock.Mock(
            stop_reason=self.stop_reason,
            content=[mock.Mock(type="text", text=json.dumps(self.answer))],
        )
        stream = mock.MagicMock()
        stream.__enter__.return_value.get_final_message.return_value = message
        return stream


def run_queued(queued, fake):
    with mock.patch("plane.utils.zil_script_import._client", return_value=fake):
        from plane.bgtasks.zil_script_import_task import sort_script_document

        sort_script_document(queued.call_args.args[0])


def docx(paragraphs, table=()):
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t xml:space='preserve'>{p}</w:t></w:r></w:p>" for p in paragraphs)
    if table:
        rows = "".join(
            "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>"
            for row in table
        )
        body += f"<w:tbl>{rows}</w:tbl>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("word/document.xml", f"<w:document xmlns:w='{w}'><w:body>{body}</w:body></w:document>")
    return out.getvalue()


@pytest.mark.contract
class TestTemplate:
    """Ops' template (what Claude writes with the instructions) is read at once and word for word."""

    @pytest.mark.django_db
    def test_the_template_is_read_at_once_into_its_boxes_without_claude(self, workspace, kfc, cm, queued):
        response = cm.post(team_url(workspace, kfc.project, "import/"), {"text": TEMPLATE}, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["status"] == "done" and response.data["batch_title"] == "Enero"
        queued.assert_not_called()
        first, second = response.data["scripts"]
        assert first["title"] == "El margen que se te escapa en cada obra"
        assert first["publish_date"] == "2027-01-08"
        assert first["details"] == {
            "format": "Reel",
            "network": "Instagram",
            "duration": "35 s",
            "kind": "paid",
            "speaker": "Martín, gerente comercial,\na cámara en el depósito",
        }
        assert [p["label"] for p in first["parts"]] == ["Hook", "Cuerpo", "CTA"]
        hook, body, cta = first["parts"]
        assert hook == {**hook, "time": "0–3 s", "voice": HOOK, "screen": "−12 % de margen"}
        assert body["voice"] == BODY and body["visual"] == "B-roll del camión descargando en Posadas."
        assert cta["screen"] == "Cotizá por WhatsApp"
        assert [q["text"] for q in first["questions"]] == [
            "¿Confirmamos que el precio se congela 90 días y no 60?",
            "¿Podemos nombrar la obra de Posadas?",
        ]
        assert first["boxes"]["copy"] == {"text": COPY, "client_visible": True}
        assert first["boxes"]["references"]["text"].count("https://") == 2
        assert first["boxes"]["production"]["text"] == "Grabar en el depósito de Garupá a la mañana."
        # a field left as the template lists its options wasn't filled; DD/MM/AAAA is a date too
        assert second["details"]["format"] == "" and second["details"]["kind"] == "organic"
        assert second["publish_date"] == "2027-01-15"
        # the code block Claude wrapped it in isn't part of the last script
        assert second["parts"][0]["voice"] == "¿Madera en la galería que no se hincha con la lluvia? Existe."

    @pytest.mark.django_db
    def test_the_bare_template_has_no_scripts(self, workspace, kfc, cm, queued):
        template = cm.get(team_url(workspace, kfc.project, "import/template/")).data

        response = cm.post(team_url(workspace, kfc.project, "import/"), {"text": template["text"]}, format="json")

        assert response.data["status"] == "failed" and response.data["error"] == "no_scripts"
        queued.assert_not_called()

    @pytest.mark.django_db
    def test_the_instructions_name_the_brand_and_the_options_ops_reads(self, workspace, kfc, cm):
        response = cm.get(team_url(workspace, kfc.project, "import/template/"))

        assert response.status_code == status.HTTP_200_OK
        assert "KFC" in response.data["text"] and "=== GUION 01 ===" in response.data["text"]
        assert "Reel | Post | Carrusel | Historia" in response.data["text"]
        assert response.data["filename"] == "guiones-kfc.md"

    def test_a_day_and_month_is_the_next_such_day(self):
        with mock.patch("plane.utils.zil_script_import.timezone.localdate") as today:
            from datetime import date

            today.return_value = date(2026, 12, 18)
            assert zil_script_import._date("5/1").isoformat() == "2027-01-05"
            assert zil_script_import._date("20/12").isoformat() == "2026-12-20"
            assert zil_script_import._date("31/02") is None and zil_script_import._date("pronto") is None


@pytest.mark.contract
class TestCreateFromImport:
    @pytest.mark.django_db
    def test_the_checked_scripts_become_a_tab_with_their_posts_dates_and_labels(self, workspace, kfc, cm, queued):
        scripts = cm.post(team_url(workspace, kfc.project, "import/"), {"text": TEMPLATE}, format="json").data[
            "scripts"
        ]

        response = cm.post(team_url(workspace, kfc.project), {"title": "Enero", "scripts": scripts}, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        batch = response.data
        assert batch["title"] == "Enero" and [s["code"] for s in batch["scripts"]] == ["01", "02"]
        first = ZilScript.objects.select_related("issue__state").get(pk=batch["scripts"][0]["id"])
        assert first.issue.name == "El margen que se te escapa en cada obra"
        assert first.issue.target_date.isoformat() == "2027-01-08" and first.issue.state.name == "Guion"
        labels = set(IssueLabel.objects.filter(issue=first.issue).values_list("label__name", flat=True))
        assert {"Reel", "Instagram"} <= labels
        assert first.content["parts"][0]["voice"] == HOOK and first.content["boxes"]["copy"]["text"] == COPY
        assert ZilScriptVersion.objects.filter(script=first, kind=ZilScriptVersion.EDIT).count() == 1
        assert batch["scripts"][0]["status"] == "draft"

    @pytest.mark.django_db
    def test_a_bad_date_or_no_scripts_creates_nothing(self, workspace, kfc, cm):
        bad = {"title": "Enero", "scripts": [{"title": "X", "parts": [], "publish_date": "mañana"}]}

        assert cm.post(team_url(workspace, kfc.project), bad, format="json").status_code == 400
        assert cm.post(team_url(workspace, kfc.project), {"title": "Enero", "scripts": []}, format="json").status_code
        assert not ZilScript.objects.exists()


@pytest.mark.contract
class TestClaude:
    """Any other document: Claude sorts it in the worker and the panel asks until it's done."""

    @pytest.mark.django_db
    def test_a_free_form_document_is_sorted_by_claude_word_for_word(self, workspace, kfc, cm, queued, key):
        doc = f"GUIONES DICIEMBRE B2B | ATESA\nV1 · Nivel 3 · Atesa llega a tu obra\nHOOK (0-3s): {HOOK}\n"
        doc += f"CUERPO: {BODY}"

        started = cm.post(team_url(workspace, kfc.project, "import/"), {"text": doc}, format="json")

        assert started.status_code == status.HTTP_201_CREATED and started.data["status"] == "working"
        url = team_url(workspace, kfc.project, f"import/{started.data['id']}/")
        assert cm.get(url).data["status"] == "working"
        fake = FakeClaude()
        run_queued(queued, fake)
        done = cm.get(url).data
        assert done["status"] == "done" and done["batch_title"] == "Diciembre B2B"
        (script,) = done["scripts"]
        assert script["parts"][1]["voice"] == BODY and script["publish_date"] == "2026-12-22"
        assert script["details"]["network"] == "LinkedIn" and script["details"]["kind"] == "paid"
        assert [q["text"] for q in script["questions"]] == ["¿Cuántas obras visitamos por semana?"]
        assert script["boxes"]["production"] == {"text": "ESTO ES GOD, usar el mismo sonido", "client_visible": False}
        (request,) = fake.requests
        assert request["model"] == "claude-opus-5-5" and HOOK in request["messages"][0]["content"]
        assert request["output_config"]["format"]["type"] == "json_schema"
        assert request["fallbacks"] == "default"
        # the document doesn't stay in Redis once it's sorted
        assert "source" not in json.loads(zil_script_import.redis_instance().get(f"zil_script_import:{done['id']}"))

    @pytest.mark.django_db
    def test_when_claude_fails_the_panel_hears_it(self, workspace, kfc, cm, queued, key):
        import anthropic
        import httpx2

        started = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "Guion 1: algo"}, format="json")
        run_queued(queued, FakeClaude(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))))

        failed = cm.get(team_url(workspace, kfc.project, f"import/{started.data['id']}/")).data
        assert failed["status"] == "failed" and failed["error"] == "claude"

    @pytest.mark.django_db
    def test_an_answer_cut_short_says_the_document_is_too_long(self, workspace, kfc, cm, queued, key):
        started = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "Guion 1: algo"}, format="json")
        run_queued(queued, FakeClaude(stop_reason="max_tokens"))

        failed = cm.get(team_url(workspace, kfc.project, f"import/{started.data['id']}/")).data
        assert failed["status"] == "failed" and failed["error"] == "too_long"

    @pytest.mark.django_db
    def test_an_unexpected_error_in_the_worker_still_ends_the_wait(self, workspace, kfc, cm, queued, key):
        started = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "Guion 1: algo"}, format="json")
        with mock.patch("plane.utils.zil_script_import.run_job", side_effect=RuntimeError("boom")):
            from plane.bgtasks.zil_script_import_task import sort_script_document

            sort_script_document(started.data["id"])

        assert cm.get(team_url(workspace, kfc.project, f"import/{started.data['id']}/")).data["status"] == "failed"

    @pytest.mark.django_db
    def test_without_a_key_a_free_form_document_is_refused_but_the_template_still_reads(
        self, workspace, kfc, cm, queued, monkeypatch
    ):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

        refused = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "Guion 1: algo"}, format="json")
        template = cm.post(team_url(workspace, kfc.project, "import/"), {"text": TEMPLATE}, format="json")

        assert refused.status_code == 400 and refused.data["code"] == "claude"
        assert template.data["status"] == "done"

    @pytest.mark.django_db
    def test_more_scripts_than_a_tab_holds_is_too_long(self, workspace, kfc, cm, queued, key):
        many = {"batch_title": "", "scripts": SORTED["scripts"] * 61}
        started = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "Guion 1: algo"}, format="json")
        run_queued(queued, FakeClaude(answer=many))

        assert cm.get(team_url(workspace, kfc.project, f"import/{started.data['id']}/")).data["error"] == "too_long"


@pytest.mark.contract
class TestFiles:
    @pytest.mark.django_db
    def test_a_word_document_in_the_template_reads_at_once(self, workspace, kfc, cm, queued):
        upload = SimpleUploadedFile("guiones.docx", docx(TEMPLATE.split("\n")))

        response = cm.post(team_url(workspace, kfc.project, "import/"), {"file": upload}, format="multipart")

        assert response.data["status"] == "done" and len(response.data["scripts"]) == 2
        assert response.data["scripts"][0]["parts"][1]["voice"] == BODY

    @pytest.mark.django_db
    def test_a_word_document_with_a_table_goes_to_claude_with_its_cells(self, workspace, kfc, cm, queued, key):
        upload = SimpleUploadedFile(
            "habitat.docx", docx(["Reel 01 · Living luminoso"], table=[("Escena", "Voz"), ("1", HOOK)])
        )

        started = cm.post(team_url(workspace, kfc.project, "import/"), {"file": upload}, format="multipart")
        fake = FakeClaude()
        run_queued(queued, fake)

        assert started.data["status"] == "working"
        assert f"1 | {HOOK}" in fake.requests[0]["messages"][0]["content"]

    @pytest.mark.django_db
    def test_a_pdf_goes_to_claude_as_a_document(self, workspace, kfc, cm, queued, key):
        upload = SimpleUploadedFile("guiones.pdf", b"%PDF-1.4 fake", content_type="application/pdf")

        cm.post(team_url(workspace, kfc.project, "import/"), {"file": upload}, format="multipart")
        fake = FakeClaude()
        run_queued(queued, fake)

        document, text = fake.requests[0]["messages"][0]["content"]
        assert document["type"] == "document" and document["source"]["media_type"] == "application/pdf"
        assert "KFC" in text["text"]

    @pytest.mark.django_db
    def test_a_file_ops_cant_read_is_refused(self, workspace, kfc, cm):
        broken = SimpleUploadedFile("guiones.docx", b"not a zip")
        image = SimpleUploadedFile("foto.png", b"\x89PNG")

        for upload in (broken, image):
            response = cm.post(team_url(workspace, kfc.project, "import/"), {"file": upload}, format="multipart")
            assert response.status_code == 400 and response.data["code"] == "unreadable"

    @pytest.mark.django_db
    def test_nothing_pasted_is_refused(self, workspace, kfc, cm):
        response = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "   "}, format="json")

        assert response.status_code == 400 and response.data["code"] == "empty"


@pytest.mark.contract
class TestAccess:
    @pytest.mark.django_db
    def test_only_who_started_it_reads_the_import(self, workspace, kfc, cm, queued, key):
        started = cm.post(team_url(workspace, kfc.project, "import/"), {"text": "Guion 1: algo"}, format="json")
        other = User.objects.create(email="otra-cm@zil.test", username="otra-cm")
        from plane.db.models import ProjectMember, WorkspaceMember

        WorkspaceMember.objects.create(workspace=workspace, member=other, role=15)
        ProjectMember.objects.create(project=kfc.project, workspace=workspace, member=other, role=15)

        response = as_user(other).get(team_url(workspace, kfc.project, f"import/{started.data['id']}/"))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_the_client_cannot_import(self, workspace, kfc, cliente):
        response = cliente.post(team_url(workspace, kfc.project, "import/"), {"text": TEMPLATE}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN


def imported(cm, workspace, project, text=TEMPLATE, **extra):
    return cm.post(team_url(workspace, project, "import/"), {"text": text, **extra}, format="json")


@pytest.mark.contract
class TestSavedOnce:
    """An import becomes one tab, however many times it's asked to be saved."""

    @pytest.mark.django_db
    def test_a_retry_after_a_save_that_got_in_answers_the_same_tab(self, workspace, kfc, cm):
        job = imported(cm, workspace, kfc.project).data
        body = {"title": "Enero", "scripts": job["scripts"], "import_id": job["id"]}

        first = cm.post(team_url(workspace, kfc.project), body, format="json")
        again = cm.post(team_url(workspace, kfc.project), body, format="json")

        assert first.status_code == 201 and "already_saved" not in first.data
        assert again.status_code == 200 and again.data["already_saved"] is True
        assert again.data["id"] == first.data["id"] and len(again.data["scripts"]) == 2
        assert ZilScriptBatch.objects.count() == 1 and ZilScript.objects.count() == 2

    @pytest.mark.django_db
    def test_another_import_with_the_same_name_is_another_tab(self, workspace, kfc, cm):
        for _ in range(2):
            job = imported(cm, workspace, kfc.project).data
            body = {"title": "Enero", "scripts": job["scripts"], "import_id": job["id"]}
            assert cm.post(team_url(workspace, kfc.project), body, format="json").status_code == 201

        assert list(ZilScriptBatch.objects.values_list("title", flat=True)) == ["Enero", "Enero"]

    @pytest.mark.django_db
    def test_a_save_that_breaks_halfway_leaves_nothing_and_can_be_retried(self, workspace, kfc, cm):
        job = imported(cm, workspace, kfc.project).data
        body = {"title": "Enero", "scripts": job["scripts"], "import_id": job["id"]}
        posts = Issue.objects.count()
        cm.raise_request_exception = False
        with mock.patch("plane.utils.zil_scripts._sync_labels", side_effect=[None, RuntimeError("boom")]):
            broken = cm.post(team_url(workspace, kfc.project), body, format="json")

        assert broken.status_code == 500
        assert not ZilScriptBatch.objects.exists() and Issue.objects.count() == posts
        assert cm.post(team_url(workspace, kfc.project), body, format="json").status_code == 201

    @pytest.mark.django_db(transaction=True)
    def test_two_saves_at_the_same_moment_make_one_tab(self, workspace, kfc):
        user = User.objects.get(email="cm@zil.test")
        job = imported(as_user(user), workspace, kfc.project).data
        body = {"title": "Enero", "scripts": job["scripts"], "import_id": job["id"]}
        ready = threading.Barrier(2)
        answers = []
        look = zil_script_views.imported_batch
        asked = threading.local()

        def look_together(project, import_id):
            found = look(project, import_id)
            # both see that it isn't saved yet, and only then go on to save it
            if not getattr(asked, "once", False):
                asked.once = True
                ready.wait(timeout=20)
            return found

        def save():
            try:
                answers.append(as_user(user).post(team_url(workspace, kfc.project), body, format="json"))
            finally:
                connection.close()

        with mock.patch.object(zil_script_views, "imported_batch", look_together):
            threads = [threading.Thread(target=save) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        assert sorted(answer.status_code for answer in answers) == [200, 201]
        assert answers[0].data["id"] == answers[1].data["id"]
        assert ZilScriptBatch.objects.count() == 1 and ZilScript.objects.count() == 2


@pytest.mark.contract
class TestNothingIsCut:
    """What doesn't fit a box is placed somewhere else, never dropped."""

    @pytest.mark.django_db
    def test_long_texts_go_on_in_the_next_part_question_or_script(self, workspace, kfc, cm, queued, key):
        words = " ".join(f"palabra{at}" for at in range(1500))
        item = {
            **SORTED["scripts"][0],
            "title": "T" * 300,
            "parts": [{"label": f"P{at}", "time": "", "voice": words, "screen": "", "visual": ""} for at in range(12)],
            "questions": [f"¿Dato {at}?" for at in range(35)],
            "copy": words,
        }
        started = imported(cm, workspace, kfc.project, "Guion 1: algo")
        run_queued(queued, FakeClaude(answer={"batch_title": "Enero", "scripts": [item]}))
        done = cm.get(team_url(workspace, kfc.project, f"import/{started.data['id']}/")).data

        assert done["status"] == "done", done["error"]
        voices = " ".join(part["voice"] for script in done["scripts"] for part in script["parts"])
        assert voices.split() == " ".join([words] * 12).split()
        copies = " ".join(script["boxes"]["copy"]["text"] for script in done["scripts"])
        assert copies.split() == words.split()
        assert [q["text"] for s in done["scripts"] for q in s["questions"]] == item["questions"]
        assert "T" * 300 in done["scripts"][0]["boxes"]["production"]["text"]
        # and all of it is saved as it was shown
        body = {"title": "Enero", "scripts": done["scripts"], "import_id": done["id"]}
        saved = cm.post(team_url(workspace, kfc.project), body, format="json")
        assert saved.status_code == 201
        assert [s["parts"] for s in saved.data["scripts"]] == [s["parts"] for s in done["scripts"]]

    @pytest.mark.django_db
    def test_characters_the_database_refuses_dont_stop_the_save(self, workspace, kfc, cm):
        text = TEMPLATE.replace("Pestaña: Enero", "Pestaña: Ene\x00ro").replace("El margen", "El \x00margen")
        job = imported(cm, workspace, kfc.project, text).data
        job["scripts"][0]["title"] += "\ud83d"

        saved = cm.post(
            team_url(workspace, kfc.project),
            json.dumps({"title": "Ene\x00ro", "scripts": job["scripts"], "import_id": job["id"]}),
            content_type="application/json",
        )

        assert saved.status_code == 201, saved.data
        assert saved.data["title"] == "Enero"
        assert saved.data["scripts"][0]["title"] == "El margen que se te escapa en cada obra"


@pytest.mark.contract
class TestWithoutClaude:
    @pytest.mark.django_db
    def test_each_numbered_script_keeps_its_text_as_it_is(self, workspace, kfc, cm, queued, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        doc = f"Guiones de enero\nGuion 1: La obra\nHOOK: {HOOK}\n\nVIDEO 02 · El patio\n{BODY}\nvideo sin número"

        job = imported(cm, workspace, kfc.project, doc, plain=True).data

        assert job["status"] == "done" and job["plain"] is True
        first, second = job["scripts"]
        assert first["title"] == "Guion 1: La obra"
        assert first["parts"][0]["voice"] == f"Guiones de enero\nHOOK: {HOOK}"
        assert second["title"] == "VIDEO 02 · El patio"
        assert second["parts"][0]["voice"] == f"{BODY}\nvideo sin número"
        queued.assert_not_called()

    @pytest.mark.django_db
    def test_a_document_without_numbers_is_one_script_with_everything(self, workspace, kfc, cm):
        doc = "\n".join(f"Línea {at} del documento" for at in range(2000))

        job = imported(cm, workspace, kfc.project, doc, plain=True).data

        assert job["status"] == "done" and len(job["scripts"]) == 1
        assert "\n".join(part["voice"] for part in job["scripts"][0]["parts"]) == doc


@pytest.mark.contract
class TestTheWait:
    """The wait always ends, and a result isn't lost by looking late."""

    @pytest.mark.django_db
    def test_a_document_nobody_finished_sorting_says_so(self, workspace, kfc, cm, queued, key):
        started = imported(cm, workspace, kfc.project, "Guion 1: algo").data
        url = team_url(workspace, kfc.project, f"import/{started['id']}/")
        assert cm.get(url).data["status"] == "working"

        with mock.patch(
            "plane.utils.zil_script_import.timezone.now", return_value=timezone.now() + timedelta(minutes=16)
        ):
            late = cm.get(url).data
            # a worker that wakes up now doesn't spend on it
            fake = FakeClaude()
            run_queued(queued, fake)

        assert late["status"] == "failed" and late["error"] == "slow"
        assert fake.requests == []

    @pytest.mark.django_db
    def test_a_worker_restarted_halfway_sorts_it_again(self, workspace, kfc, cm, queued, key):
        from plane.bgtasks.zil_script_import_task import sort_script_document

        started = imported(cm, workspace, kfc.project, "Guion 1: algo").data
        # SIGKILL: nothing of our code runs after it, and the broker hands the task out again
        with pytest.raises(SystemExit):
            run_queued(queued, FakeClaude(error=SystemExit()))
        run_queued(queued, FakeClaude())

        done = cm.get(team_url(workspace, kfc.project, f"import/{started['id']}/")).data
        assert done["status"] == "done" and len(done["scripts"]) == 1
        assert sort_script_document.acks_late and sort_script_document.reject_on_worker_lost

    @pytest.mark.django_db
    def test_a_document_that_kills_the_worker_each_time_is_given_up(self, workspace, kfc, cm, queued, key):
        started = imported(cm, workspace, kfc.project, "Guion 1: algo").data
        for _ in range(zil_script_import.MAX_TRIES):
            with pytest.raises(SystemExit):
                run_queued(queued, FakeClaude(error=SystemExit()))
        fake = FakeClaude()
        run_queued(queued, fake)

        assert fake.requests == []
        assert cm.get(team_url(workspace, kfc.project, f"import/{started['id']}/")).data["status"] == "failed"

    @pytest.mark.django_db
    def test_claude_taking_too_long_says_it_was_that(self, workspace, kfc, cm, queued, key):
        started = imported(cm, workspace, kfc.project, "Guion 1: algo").data
        run_queued(queued, FakeClaude(error=SoftTimeLimitExceeded()))

        failed = cm.get(team_url(workspace, kfc.project, f"import/{started['id']}/")).data
        assert failed["status"] == "failed" and failed["error"] == "slow"

    @pytest.mark.django_db
    @pytest.mark.parametrize("answer, reason", [("not json {", "end_turn"), ("", "refusal")])
    def test_an_answer_that_cant_be_used_ends_as_failed(self, workspace, kfc, cm, queued, key, answer, reason):
        started = imported(cm, workspace, kfc.project, "Guion 1: algo").data
        message = mock.Mock(stop_reason=reason, content=[mock.Mock(type="text", text=answer)])
        fake = mock.MagicMock()
        fake.beta.messages.stream.return_value.__enter__.return_value.get_final_message.return_value = message
        run_queued(queued, fake)

        failed = cm.get(team_url(workspace, kfc.project, f"import/{started['id']}/")).data
        assert failed["status"] == "failed" and failed["error"] == "claude"

    @pytest.mark.django_db
    def test_the_sorted_scripts_wait_for_days_and_the_document_doesnt(self, workspace, kfc, cm, queued, key, redis):
        started = imported(cm, workspace, kfc.project, "Guion 1: algo").data
        name = f"zil_script_import:{started['id']}"
        assert redis.expires[name] == 60 * 60
        run_queued(queued, FakeClaude())

        assert redis.expires[name] == 7 * 24 * 60 * 60 and "source" not in json.loads(redis.data[name])

    @pytest.mark.django_db
    def test_an_import_that_expired_is_not_found(self, workspace, kfc, cm):
        assert cm.get(team_url(workspace, kfc.project, f"import/{uuid.uuid4().hex}/")).status_code == 404


@pytest.mark.contract
class TestHardFiles:
    def send(self, cm, workspace, project, name, data):
        return cm.post(
            team_url(workspace, project, "import/"), {"file": SimpleUploadedFile(name, data)}, format="multipart"
        )

    @pytest.mark.django_db
    def test_the_text_of_a_file_comes_back_so_it_is_kept(self, workspace, kfc, cm, queued, key):
        started = self.send(cm, workspace, kfc.project, "g.docx", docx(["Reel 01 · Living", HOOK]))

        assert started.data["status"] == "working" and started.data["text"] == f"Reel 01 · Living\n{HOOK}"
        assert "text" not in cm.get(team_url(workspace, kfc.project, f"import/{started.data['id']}/")).data

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "name, data, code",
        [
            ("g.docx", b"", "unreadable"),
            ("g.docx", b"\xd0\xcf\x11\xe0" + "EncryptedPackage".encode("utf-16-le"), "locked"),
            ("g.pdf", b"%PDF-1.7\ntrailer << /Encrypt 5 0 R >>", "locked"),
            ("g.pdf", b"<html>not a pdf</html>", "unreadable"),
            ("g.txt", b"\x00\x01\x02binary", "unreadable"),
            ("g.txt", b"   ", "unreadable"),
            ("g.doc", b"\xd0\xcf\x11\xe0", "unreadable"),
        ],
    )
    def test_a_file_that_cant_be_read_says_why(self, workspace, kfc, cm, key, name, data, code):
        response = self.send(cm, workspace, kfc.project, name, data)

        assert response.status_code == 400 and response.data["code"] == code

    @pytest.mark.django_db
    def test_a_cut_word_document_is_unreadable(self, workspace, kfc, cm):
        whole = docx(["Reel 01", HOOK * 50])
        broken = whole[:60] + bytes(len(whole[60:200])) + whole[200:]

        assert self.send(cm, workspace, kfc.project, "g.docx", broken).data["code"] == "unreadable"

    @pytest.mark.django_db
    def test_a_word_document_that_unzips_to_too_much_is_refused(self, workspace, kfc, cm):
        with mock.patch.object(zil_script_import, "MAX_DOCX_XML_BYTES", 1000):
            response = self.send(cm, workspace, kfc.project, "g.docx", docx(["a" * 5000]))

        assert response.status_code == 400 and response.data["code"] == "too_long"

    @pytest.mark.django_db
    def test_a_file_over_what_the_server_lets_in_says_its_size_is_the_problem(self, workspace, kfc, cm, settings):
        settings.FILE_SIZE_LIMIT = 100

        assert self.send(cm, workspace, kfc.project, "g.txt", b"a" * 101).data["code"] == "too_big"

    @pytest.mark.django_db
    @pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
    def test_a_text_file_from_windows_or_mac_reads(self, workspace, kfc, cm, queued, encoding):
        text = TEMPLATE.replace("🧱", "").replace("👉", "").replace("−", "-")

        response = self.send(cm, workspace, kfc.project, "g.txt", text.encode(encoding))

        assert response.data["status"] == "done"
        assert response.data["scripts"][0]["details"]["speaker"].startswith("Martín, gerente")

    def test_word_reads_nested_tables_content_controls_and_text_boxes_once(self):
        w = "xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'"
        mc = "xmlns:mc='http://schemas.openxmlformats.org/markup-compatibility/2006'"

        def p(text):
            return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"

        inner = f"<w:tbl><w:tr><w:tc>{p('adentro')}</w:tc><w:tc>{p('otra')}</w:tc></w:tr></w:tbl>"
        body = (
            f"<w:sdt><w:sdtContent>{p('en un control')}</w:sdtContent></w:sdt>"
            f"<w:tbl><w:tr><w:tc>{p('Hook')}</w:tc><w:tc>{inner}{p('después')}</w:tc></w:tr></w:tbl>"
            f"<w:p><w:r><mc:AlternateContent><mc:Choice><w:t>cuadro</w:t></mc:Choice>"
            f"<mc:Fallback><w:t>cuadro</w:t></mc:Fallback></mc:AlternateContent></w:r></w:p>"
        )
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr("word/document.xml", f"<w:document {w} {mc}><w:body>{body}</w:body></w:document>")

        assert zil_script_import._docx_text(out.getvalue()) == "en un control\nHook | adentro | otra después\ncuadro"

    def test_a_long_rule_of_dashes_doesnt_hang_the_reading(self):
        started = time.monotonic()
        text = "=== GUION 01 ===\nTítulo: A\n--- Hook ---\nSe dice: hola\n" + "-" * 50_000 + "x\n" + "-" * 40

        _, (draft,) = zil_script_import.parse_template(text)

        assert time.monotonic() - started < 1
        assert [part["label"] for part in draft["parts"]] == ["Hook"]
        assert draft["parts"][0]["voice"].endswith("x\n" + "-" * 40)
