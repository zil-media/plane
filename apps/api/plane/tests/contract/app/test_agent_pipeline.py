# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import time
import uuid
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.agent_api.session_token import SESSION_TTL_MS, mint_session_token
from plane.db.models import (
    AgentFeatureFlag,
    AgentPipelineConfig,
    BugReport,
    FeatureRequest,
    User,
    Workspace,
    WorkspaceMember,
)
from plane.license.models import Instance, InstanceAdmin
from plane.utils.agent_pipeline.bugs import classify_urgency

BUG_KEY = "b" * 64
FEATURE_KEY = "f" * 64


@pytest.fixture(autouse=True)
def tasks():
    with (
        mock.patch("plane.bgtasks.agent_pipeline_task.fire_bug_routine_task.delay") as fire_bug,
        mock.patch("plane.bgtasks.agent_pipeline_task.fire_feature_routine_task.delay") as fire_feature,
        mock.patch("plane.bgtasks.agent_pipeline_task.send_support_email_task.delay") as email,
    ):
        yield {"fire_bug": fire_bug, "fire_feature": fire_feature, "email": email}


@pytest.fixture
def agent_user(db):
    return User.objects.create(email="agent@zil.global", username=uuid.uuid4().hex, is_active=True)


@pytest.fixture(autouse=True)
def agent_env(monkeypatch, agent_user):
    monkeypatch.setenv("OPS_BUG_AGENT_API_KEY", BUG_KEY)
    monkeypatch.setenv("OPS_FEATURE_AGENT_API_KEY", FEATURE_KEY)
    monkeypatch.setenv("AGENT_ADMIN_EMAIL", agent_user.email)


@pytest.fixture
def instance(db):
    return Instance.objects.create(
        instance_name="Test Instance",
        instance_id=str(uuid.uuid4()),
        current_version="1.0.0",
        domain="http://localhost:8000",
        last_checked_at=timezone.now(),
        is_setup_done=True,
    )


@pytest.fixture
def admin_client(instance):
    admin = User.objects.create(email="owner@zil.global", username=uuid.uuid4().hex, is_active=True)
    InstanceAdmin.objects.create(instance=instance, user=admin, role=20)
    client = APIClient()
    client.force_authenticate(user=admin)
    return client


@pytest.fixture
def bug_agent():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {BUG_KEY}")
    return client


@pytest.fixture
def feature_agent():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {FEATURE_KEY}")
    return client


@pytest.fixture
def feature_agent_enabled(db):
    config = AgentPipelineConfig.get()
    config.feature_agent_enabled = True
    config.save()
    return config


def report_bug(client, **data):
    response = client.post("/api/support/bug-reports/", {"description": "El botón no guarda", **data}, format="json")
    assert response.status_code == status.HTTP_201_CREATED, response.data
    return response.data


@pytest.mark.contract
class TestBugReports:
    @pytest.mark.django_db
    def test_report_fires_the_fixer_after_commit(
        self, session_client, tasks, django_capture_on_commit_callbacks, instance
    ):
        with django_capture_on_commit_callbacks(execute=True):
            bug = report_bug(session_client, urgent=True, url="/ws/projects/")
        assert bug["status"] == "open"
        assert bug["severity"] == "bloqueante"
        tasks["fire_bug"].assert_called_once_with("nuevo reporte de un usuario", bug["id"], "high")

    @pytest.mark.django_db
    def test_mine_lists_only_my_manual_reports(self, session_client):
        report_bug(session_client)
        BugReport.objects.create(description="otro", source=BugReport.Source.AUTO)
        response = session_client.get("/api/support/bug-reports/mine/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1

    @pytest.mark.django_db
    def test_admin_list_is_admin_only(self, session_client, admin_client):
        assert session_client.get("/api/support/bug-reports/").status_code == status.HTTP_403_FORBIDDEN
        assert admin_client.get("/api/support/bug-reports/").status_code == status.HTTP_200_OK

    @pytest.mark.django_db
    def test_auto_reports_group_by_fingerprint(self, session_client):
        payload = {"fingerprint": "fe_abc123", "error_type": "TypeError", "message": "x is undefined"}
        first = session_client.post("/api/support/bug-reports/auto/", payload, format="json")
        second = session_client.post("/api/support/bug-reports/auto/", payload, format="json")
        assert first.status_code == second.status_code == status.HTTP_202_ACCEPTED
        assert first.data["id"] == second.data["id"]
        assert second.data["occurrences"] == 2


@pytest.mark.contract
class TestBugAgentApi:
    @pytest.mark.django_db
    def test_requires_the_bug_key(self, session_client):
        report_bug(session_client)
        assert APIClient().get("/api/agent/bugs/").status_code in (401, 403)
        wrong = APIClient()
        wrong.credentials(HTTP_AUTHORIZATION="Bearer nope")
        assert wrong.get("/api/agent/bugs/").status_code == status.HTTP_401_UNAUTHORIZED
        feature_key = APIClient()
        feature_key.credentials(HTTP_AUTHORIZATION=f"Bearer {FEATURE_KEY}")
        assert feature_key.get("/api/agent/bugs/").status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.django_db
    def test_a_session_token_opens_only_its_lane_until_it_expires(self, session_client):
        report_bug(session_client)
        token, _ = mint_session_token(BUG_KEY)
        session = APIClient()
        session.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert session.get("/api/agent/bugs/").status_code == status.HTTP_200_OK
        assert session.get("/api/agent/features/").status_code == status.HTTP_401_UNAUTHORIZED
        expired, _ = mint_session_token(BUG_KEY, now_ms=int(time.time() * 1000) - SESSION_TTL_MS - 1)
        old = APIClient()
        old.credentials(HTTP_AUTHORIZATION=f"Bearer {expired}")
        assert old.get("/api/agent/bugs/").status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.django_db
    def test_claim_progress_message_resolve(self, session_client, bug_agent, tasks):
        bug = report_bug(session_client)
        base = f"/api/agent/bugs/{bug['id']}"

        queue = bug_agent.get("/api/agent/bugs/")
        assert [b["id"] for b in queue.data] == [bug["id"]]

        assert bug_agent.put(f"{base}/progress/", {"phase": "investigando"}, format="json").status_code == 409
        assert bug_agent.put(f"{base}/claim/").data["status"] == "in_progress"
        assert bug_agent.put(f"{base}/progress/", {"phase": "investigando"}, format="json").status_code == 200

        bad = bug_agent.put(f"{base}/set-message/", {"category": "Inventada"}, format="json")
        assert bad.status_code == status.HTTP_400_BAD_REQUEST
        card = {"resolved_message": "Ya se guarda.", "display_title": "No se guardaba", "category": "Work items"}
        assert bug_agent.put(f"{base}/set-message/", card, format="json").status_code == 200

        resolved = bug_agent.put(f"{base}/resolve/", {"commit_hash": "abc1234"}, format="json")
        assert resolved.data["status"] == "resolved"
        bug_agent.put(f"{base}/resolve/", {}, format="json")
        # the reporter is emailed once, however many times CI retries the resolve (no instance admins here)
        assert tasks["email"].call_count == 1

    @pytest.mark.django_db
    def test_blocked_bug_leaves_the_queue(self, session_client, bug_agent, admin_client):
        bug = report_bug(session_client)
        bug_agent.put(f"/api/agent/bugs/{bug['id']}/claim/")
        bug_agent.put(f"/api/agent/bugs/{bug['id']}/blocked/", {"reason": "toca auth"}, format="json")
        assert bug_agent.get("/api/agent/bugs/").data == []
        assert bug_agent.put(f"/api/agent/bugs/{bug['id']}/claim/").status_code == 409

        admin_client.post("/api/support/bug-reports/bulk/", {"action": "unblock", "ids": [bug["id"]]}, format="json")
        assert len(bug_agent.get("/api/agent/bugs/").data) == 1

    @pytest.mark.django_db
    def test_mark_fixed_is_idempotent(self, session_client, bug_agent):
        bug = report_bug(session_client)
        url = f"/api/agent/bugs/{bug['id']}/mark-fixed/"
        assert bug_agent.put(url, {"commit_hash": "abc"}, format="json").data["status"] == "fixed"
        assert bug_agent.put(url, {}, format="json").data["status"] == "fixed"

    @pytest.mark.django_db
    def test_to_feature_files_the_suggestion_in_the_reporters_name(self, session_client, bug_agent, create_user):
        bug = report_bug(session_client)
        payload = {"title": "Exportar a CSV", "problem": "Necesito sacar la lista", "message": "Lo pasamos."}
        response = bug_agent.put(f"/api/agent/bugs/{bug['id']}/to-feature/", payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        feature = FeatureRequest.objects.get(id=response.data["feature_id"])
        assert feature.requested_by == create_user
        assert BugReport.objects.get(id=bug["id"]).derived_feature == feature

    @pytest.mark.django_db
    def test_pipeline_incident_is_a_blocking_bug(self, bug_agent, tasks):
        payload = {"kind": "batch-conflict", "branch": "claude/x"}
        first = bug_agent.post("/api/agent/bugs/pipeline-incident/", payload, format="json")
        second = bug_agent.post("/api/agent/bugs/pipeline-incident/", payload, format="json")
        assert first.data["id"] == second.data["id"]
        assert first.data["severity"] == "bloqueante"
        assert tasks["fire_bug"].call_args.args[2] == "urgent"

    @pytest.mark.django_db
    def test_green_pipeline_closes_a_blocked_incident_so_the_next_one_is_claimable(self, bug_agent):
        incident = "/api/agent/bugs/pipeline-incident/"
        first = bug_agent.post(incident, {"kind": "preview-red", "branch": "preview"}, format="json").data
        bug_agent.put(f"/api/agent/bugs/{first['id']}/blocked/", {"reason": "denylist"}, format="json")

        cleared = bug_agent.put(f"{incident}preview-red/clear/", {}, format="json")
        assert cleared.data == {"cleared": 1}
        closed = BugReport.objects.get(id=first["id"])
        assert closed.status == BugReport.Status.RESOLVED
        assert closed.blocked_at is None

        again = bug_agent.post(incident, {"kind": "preview-red", "branch": "preview"}, format="json").data
        assert again["id"] != first["id"]
        claim = bug_agent.put(f"/api/agent/bugs/{again['id']}/claim/", {}, format="json")
        assert claim.status_code == status.HTTP_200_OK
        assert bug_agent.put(f"{incident}preview-red/clear/", {}, format="json").data == {"cleared": 1}
        assert bug_agent.put(f"{incident}preview-red/clear/", {}, format="json").data == {"cleared": 0}


HANDOFF_ZIL_ENV = {"ZIL_BASE_URL": "http://zil.test", "ZIL_SERVICE_SECRET": "secret"}
DIAGNOSIS = "server/controllers/opsClientsController.js:58 filtra sólo por la BU dueña"


def zil_answers(status_code=200, body=None):
    resp = mock.Mock(status_code=status_code)
    resp.json.return_value = body if body is not None else {"id": "a" * 24, "trackingUrl": "http://ws.test/x"}
    return mock.patch("plane.utils.zil_client.requests.post", return_value=resp)


@pytest.fixture
def zil_env(monkeypatch):
    for key, value in HANDOFF_ZIL_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.mark.contract
class TestBugToWorkspace:
    @pytest.mark.django_db
    def test_closes_here_and_files_it_in_workspace_in_the_reporters_name(
        self, zil_env, session_client, bug_agent, create_user, tasks
    ):
        bug = report_bug(session_client)
        BugReport.objects.filter(id=bug["id"]).update(severity=BugReport.Severity.BLOQUEANTE)
        with zil_answers() as post:
            response = bug_agent.put(
                f"/api/agent/bugs/{bug['id']}/to-workspace/",
                {"diagnosis": DIAGNOSIS, "message": "Lo seguimos en Zil Workspace."},
                format="json",
            )
        assert response.status_code == status.HTTP_200_OK, response.data
        sent = post.call_args.kwargs["json"]
        assert sent["opsBugId"] == bug["id"]
        assert sent["reporterEmail"] == create_user.email
        assert sent["diagnosis"] == DIAGNOSIS
        assert sent["severity"] == "bloqueante"
        assert post.call_args.kwargs["headers"] == {"X-Zil-Service-Key": "secret"}

        saved = BugReport.objects.get(id=bug["id"])
        assert saved.status == BugReport.Status.DISMISSED
        assert (saved.workspace_bug_id, saved.workspace_bug_url) == ("a" * 24, "http://ws.test/x")
        assert response.data["workspace_bug_url"] == "http://ws.test/x"
        assert tasks["email"].called

    @pytest.mark.django_db
    def test_keeps_the_report_open_when_ops_needs_its_own_fix(self, zil_env, session_client, bug_agent):
        bug = report_bug(session_client)
        bug_agent.put(f"/api/agent/bugs/{bug['id']}/claim/")
        with zil_answers():
            response = bug_agent.put(
                f"/api/agent/bugs/{bug['id']}/to-workspace/", {"diagnosis": DIAGNOSIS, "close": False}, format="json"
            )
        assert response.status_code == status.HTTP_200_OK, response.data
        saved = BugReport.objects.get(id=bug["id"])
        assert saved.status == BugReport.Status.IN_PROGRESS
        assert saved.workspace_bug_id == "a" * 24

    @pytest.mark.django_db
    def test_zil_down_changes_nothing(self, zil_env, session_client, bug_agent):
        bug = report_bug(session_client)
        with zil_answers(status_code=500):
            response = bug_agent.put(
                f"/api/agent/bugs/{bug['id']}/to-workspace/", {"diagnosis": DIAGNOSIS, "message": "x"}, format="json"
            )
        assert response.status_code == status.HTTP_502_BAD_GATEWAY
        saved = BugReport.objects.get(id=bug["id"])
        assert (saved.status, saved.workspace_bug_id) == (BugReport.Status.OPEN, "")

    @pytest.mark.django_db
    def test_closing_needs_a_message_for_the_reporter(self, zil_env, session_client, bug_agent):
        bug = report_bug(session_client)
        with zil_answers() as post:
            response = bug_agent.put(
                f"/api/agent/bugs/{bug['id']}/to-workspace/", {"diagnosis": DIAGNOSIS}, format="json"
            )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not post.called

    @pytest.mark.django_db
    def test_the_reporter_cannot_reopen_it_here(self, zil_env, session_client, bug_agent):
        bug = report_bug(session_client)
        with zil_answers():
            bug_agent.put(
                f"/api/agent/bugs/{bug['id']}/to-workspace/", {"diagnosis": DIAGNOSIS, "message": "x"}, format="json"
            )
        response = session_client.post(
            f"/api/support/bug-reports/{bug['id']}/reopen/", {"comment": "sigue igual"}, format="json"
        )
        assert response.status_code == status.HTTP_409_CONFLICT


@pytest.mark.contract
class TestFeaturePipeline:
    def spec(self, **overrides):
        return {
            "summary": "Resumen",
            "approach": "Enfoque",
            "effort": "M",
            "blast_radius": "medium",
            "flag_key": "exportCsv",
            **overrides,
        }

    @pytest.mark.django_db
    def test_disabled_agent_leaves_the_request_submitted(self, session_client, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            response = session_client.post(
                "/api/support/feature-requests/",
                {"title": "Exportar a CSV", "problem": "Necesito sacar la lista de tareas a una planilla"},
                format="json",
            )
        assert response.data["status"] == "submitted"

    @pytest.mark.django_db
    def test_spec_approval_build_merge_and_flag(
        self,
        session_client,
        admin_client,
        feature_agent,
        feature_agent_enabled,
        tasks,
        django_capture_on_commit_callbacks,
    ):
        with django_capture_on_commit_callbacks(execute=True):
            created = session_client.post(
                "/api/support/feature-requests/",
                {"title": "Exportar a CSV", "problem": "Necesito sacar la lista de tareas a una planilla"},
                format="json",
            ).data
        feature_id = created["id"]
        assert FeatureRequest.objects.get(id=feature_id).status == "spec_running"
        assert tasks["fire_feature"].call_args.args[:2] == (feature_id, "SPEC")

        base = f"/api/agent/features/{feature_id}"
        with django_capture_on_commit_callbacks(execute=True):
            spec = feature_agent.put(f"{base}/spec/", self.spec(), format="json")
        # Nobody approves by hand: a clean spec approves itself and the build starts.
        assert spec.data["status"] == "approved"
        # the agent has no route to approve its own work
        assert feature_agent.put(f"{base}/approve/", {}, format="json").status_code == 404
        assert FeatureRequest.objects.get(id=feature_id).status == "building"
        assert tasks["fire_feature"].call_args.args[:2] == (feature_id, "BUILD")

        assert feature_agent.put(f"{base}/needs-info/", {"questions": ["?"]}, format="json").status_code == 409
        assert feature_agent.put(f"{base}/progress/", {"phase": "implementando"}, format="json").status_code == 200
        assert feature_agent.put(f"{base}/build-status/", {"state": "queued"}, format="json").data["status"] == "queued"
        assert feature_agent.put(f"{base}/merged/", {"commit_hash": "abc"}, format="json").data["status"] == "merged"

        # Merged is on: approving it already decided it ships. An admin can still turn it off.
        flag = AgentFeatureFlag.objects.get(key="exportCsv")
        assert flag.enabled is True and flag.enabled_at is not None
        assert session_client.get("/api/support/feature-flags/").data["enabled"] == ["exportCsv"]
        admin_client.post(f"/api/support/feature-requests/{feature_id}/flag/", {"enabled": False}, format="json")
        assert session_client.get("/api/support/feature-flags/").data["enabled"] == []

    @pytest.mark.django_db
    def test_low_impact_first_spec_approves_itself(
        self, session_client, feature_agent, feature_agent_enabled, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            created = session_client.post(
                "/api/support/feature-requests/",
                {"title": "Ver fecha de alta", "problem": "Quiero ver cuándo se creó cada proyecto en la lista"},
                format="json",
            ).data
        with django_capture_on_commit_callbacks(execute=True):
            response = feature_agent.put(
                f"/api/agent/features/{created['id']}/spec/", self.spec(blast_radius="low"), format="json"
            )
        assert response.data["status"] == "approved"
        assert FeatureRequest.objects.get(id=created["id"]).status == "building"

    def suggest(self, client, workspace_slug=None):
        payload = {"title": "Exportar a CSV", "problem": "Necesito sacar la lista de tareas a una planilla"}
        if workspace_slug:
            payload["workspace_slug"] = workspace_slug
        return client.post("/api/support/feature-requests/", payload, format="json").data

    @pytest.mark.django_db
    def test_medium_impact_from_the_bu_director_approves_itself(
        self, session_client, feature_agent, feature_agent_enabled, workspace, django_capture_on_commit_callbacks
    ):
        # `workspace` is owned by the requester: that is what makes them the BU's director.
        with django_capture_on_commit_callbacks(execute=True):
            created = self.suggest(session_client, workspace.slug)
        with django_capture_on_commit_callbacks(execute=True):
            response = feature_agent.put(
                f"/api/agent/features/{created['id']}/spec/", self.spec(blast_radius="medium"), format="json"
            )
        assert response.data["status"] == "approved"
        assert FeatureRequest.objects.get(id=created["id"]).status == "building"

    @pytest.mark.django_db
    def test_high_impact_approves_itself_too(
        self, session_client, feature_agent, feature_agent_enabled, workspace, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            created = self.suggest(session_client, workspace.slug)
        with django_capture_on_commit_callbacks(execute=True):
            response = feature_agent.put(
                f"/api/agent/features/{created['id']}/spec/", self.spec(blast_radius="high"), format="json"
            )
        assert response.data["status"] == "approved"

    @pytest.mark.django_db
    def test_medium_impact_from_a_plain_member_approves_itself(
        self, session_client, feature_agent, feature_agent_enabled, create_user, django_capture_on_commit_callbacks
    ):
        # Same membership, someone else's workspace: a member is not the director.
        director = User.objects.create(email="director@zil.global", username=uuid.uuid4().hex, is_active=True)
        others = Workspace.objects.create(name="Otra BU", owner=director, slug="otra-bu")
        WorkspaceMember.objects.create(workspace=others, member=create_user, role=15)
        with django_capture_on_commit_callbacks(execute=True):
            created = self.suggest(session_client, others.slug)
        with django_capture_on_commit_callbacks(execute=True):
            response = feature_agent.put(
                f"/api/agent/features/{created['id']}/spec/", self.spec(blast_radius="medium"), format="json"
            )
        assert response.data["status"] == "approved"

    @pytest.mark.django_db
    def test_an_open_question_goes_to_the_requester(
        self, session_client, feature_agent, feature_agent_enabled, workspace, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            created = self.suggest(session_client, workspace.slug)
        with django_capture_on_commit_callbacks(execute=True):
            response = feature_agent.put(
                f"/api/agent/features/{created['id']}/spec/",
                self.spec(blast_radius="medium", open_questions=["¿Quiénes deberían verlo?"]),
                format="json",
            )
        assert response.data["status"] == "needs_info"

    @pytest.mark.django_db
    def test_a_build_that_keeps_failing_waits_its_retry_date_instead_of_a_person(
        self, admin_client, feature_agent_enabled, tasks, django_capture_on_commit_callbacks
    ):
        from plane.utils.agent_pipeline import features as feature_ops
        from plane.utils.agent_pipeline.constants import MAX_BUILD_RUNS

        feature = FeatureRequest.objects.create(
            title="Algo nuevo",
            problem="p" * 30,
            status="approved",
            flag_key="algoNuevo",
            build={"runs": MAX_BUILD_RUNS},
        )
        # the sweep's automatic re-dispatch hits the ceiling: no session, a retry date instead of a hold
        assert feature_ops.request_build(feature, "barrido periódico") == (False, "build run limit: retries on its own")
        feature.refresh_from_db()
        assert feature.status == "approved" and feature.build["retry_at"]
        tasks["fire_feature"].assert_not_called()

        # an admin can still start it before its date: one more run
        with django_capture_on_commit_callbacks(execute=True):
            response = admin_client.post(f"/api/support/feature-requests/{feature.id}/rebuild/", {}, format="json")
        assert response.status_code == status.HTTP_200_OK
        feature.refresh_from_db()
        assert feature.status == "building"
        assert feature.build["runs"] == 1 and feature.build["retry_at"] is None
        assert feature.build["manual_retry"] is False
        assert tasks["fire_feature"].call_args.args[:2] == (str(feature.id), "BUILD")

    @pytest.mark.django_db
    def test_non_admin_cannot_decide(self, session_client):
        feature = FeatureRequest.objects.create(title="Algo nuevo", problem="p" * 30, status="spec_ready")
        response = session_client.post(f"/api/support/feature-requests/{feature.id}/approve/", {}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.unit
class TestUrgency:
    @pytest.mark.django_db
    def test_classification(self):
        assert classify_urgency(BugReport(description="ResizeObserver loop limit exceeded")) == "noise"
        assert classify_urgency(BugReport(description="x", occurrences=10)) == "urgent"
        assert classify_urgency(BugReport(description="x", affected_user_ids=["a", "b"])) == "high"
        assert classify_urgency(BugReport(description="x", severity="bloqueante")) == "high"
        assert classify_urgency(BugReport(description="x", severity="sugerencia")) == "low"
        assert classify_urgency(BugReport(description="x")) == "medium"
