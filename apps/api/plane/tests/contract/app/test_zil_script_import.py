# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

""" "Importar guiones": a pasted or uploaded document becomes a tab of scripts."""

import io
import json
import zipfile
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status

from plane.db.models import IssueLabel, User, ZilScript, ZilScriptVersion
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

    def set(self, key, value, ex=None):
        self.data[key] = value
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
