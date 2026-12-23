# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One email per person and workspace, with everything new in it, and only of what they asked for."""

from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
import requests
from django.core import mail

from plane.bgtasks.email_notification_task import (
    MAX_ITEMS,
    WHERE_TO_CHOOSE,
    send_notifications_email,
    stack_email_notification,
)
from plane.bgtasks.notification_task import wants_email
from plane.db.models import EmailNotificationLog, Issue, Project, State, User, UserNotificationPreference, Workspace

DELAY = "plane.bgtasks.email_notification_task.send_notifications_email.delay"
CONFIG = ("smtp", "", "", "25", "0", "0", "ops@zil.global")


@pytest.fixture
def ana(db):
    return User.objects.create(email="ana@zil.global", username="ana", display_name="Ana")


@pytest.fixture
def beto(db):
    return User.objects.create(email="beto@zil.global", username="beto", display_name="Beto")


@pytest.fixture
def project(ana):
    workspace = Workspace.objects.create(name="Taller", slug="taller", owner=ana)
    return Project.objects.create(name="Marca", identifier="MAR", workspace=workspace)


def item(project, name="Historia"):
    return Issue.objects.create(name=name, project=project, workspace=project.workspace)


def log(issue, receiver, actor, field, new="None", old="None", verb="updated", to=None):
    return EmailNotificationLog.objects.create(
        receiver=receiver,
        triggered_by=actor,
        entity_identifier=issue.id,
        entity_name="issue",
        data={
            "issue_activity": {
                "field": field,
                "verb": verb,
                "new_value": new,
                "old_value": old,
                "new_identifier": str(to) if to else None,
            }
        },
    )


def deliver():
    """What the job hands over, sent for real to the test mailbox."""
    with mock.patch(DELAY) as delay:
        stack_email_notification()
    with mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG):
        for call in delay.call_args_list:
            send_notifications_email(*call.args)
    return mail.outbox


def body(message):
    return message.body.split("\n")


@pytest.mark.unit
@pytest.mark.django_db
class TestOneEmail:
    def test_many_items_are_one_email(self, project, ana, beto):
        first, second = item(project, "Uno"), item(project, "Dos")
        log(first, ana, beto, "assignees", new="Ana", to=ana.id)
        log(second, ana, beto, "state", old="Guion", new="Producción")
        log(first, ana, beto, "comment", new="<p>¿Lo ves  hoy?</p>", verb="created")

        (message,) = deliver()

        assert message.to == ["ana@zil.global"]
        assert message.subject == "Novedades en 2 elementos de Marca"
        assert body(message) == [
            f"MAR-{first.sequence_id} Uno: Beto te lo asignó. Beto comentó: «¿Lo ves hoy?».",
            f"MAR-{second.sequence_id} Dos: Beto lo pasó de «Guion» a «Producción».",
            WHERE_TO_CHOOSE,
        ]
        assert "http://localhost:3000/taller/notifications/" in message.alternatives[0][0]
        assert not EmailNotificationLog.objects.filter(sent_at__isnull=True).exists()
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_one_item_opens_that_item(self, project, ana, beto):
        issue = item(project, "Uno\nmás")
        log(issue, ana, beto, "assignees", new="Ana", to=ana.id)
        (message,) = deliver()
        assert message.subject == f"MAR-{issue.sequence_id} Uno más"
        assert body(message)[0] == "Beto te lo asignó."
        assert f"/taller/browse/MAR-{issue.sequence_id}/" in message.alternatives[0][0]

    def test_each_person_and_workspace_gets_its_own(self, project, ana, beto):
        other = Project.objects.create(
            name="Otra", identifier="OTR", workspace=Workspace.objects.create(name="Dos", slug="dos", owner=ana)
        )
        for issue in (item(project), item(other)):
            for person, actor in ((ana, beto), (beto, ana)):
                log(issue, person, actor, "state", old="A", new="B")
        assert sorted(message.to[0] for message in deliver()) == ["ana@zil.global"] * 2 + ["beto@zil.global"] * 2

    def test_a_state_that_came_back_and_a_deleted_comment_are_no_news(self, project, ana, beto):
        issue = item(project)
        log(issue, ana, beto, "state", old="A", new="B")
        log(issue, ana, beto, "state", old="B", new="A")
        log(issue, ana, beto, "comment", new="<p>Ups</p>", verb="deleted")
        assert deliver() == []

    def test_a_deleted_item_is_no_news(self, project, ana, beto):
        issue = item(project)
        log(issue, ana, beto, "state", old="A", new="B")
        issue.delete()
        assert deliver() == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_a_mention_in_a_long_description_shows_only_its_line(self, project, ana, beto):
        mention = f'<mention-component entity_identifier="{ana.id}" entity_name="user_mention"></mention-component>'
        log(item(project), ana, beto, "mention", new=f"<p>Todo el brief</p><p>{mention}, revisá el logo</p>")
        assert body(deliver()[0])[0] == "Beto te mencionó: «@Ana, revisá el logo»."

    def test_property_changes_are_one_line(self, project, ana, beto):
        issue = item(project)
        for field in ("target_date", "name", "target_date", "algo_nuevo"):
            log(issue, ana, beto, field, new="x")
        assert body(deliver()[0])[0] == "Beto cambió la fecha, el nombre y otros datos."

    def test_a_very_long_list_is_cut(self, project, ana, beto):
        for number in range(MAX_ITEMS + 3):
            log(item(project, f"Pieza {number}"), ana, beto, "state", old="A", new="B")
        lines = body(deliver()[0])
        assert len(lines) == MAX_ITEMS + 2
        assert lines[-2] == "Y 3 más en tus notificaciones."


@pytest.mark.unit
@pytest.mark.django_db
class TestDelivery:
    class Retried(Exception):
        pass

    def _send(self, project, ana, beto, error):
        entry = log(item(project), ana, beto, "state", old="A", new="B")
        with (
            mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG),
            mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=error),
            mock.patch.object(send_notifications_email, "retry", side_effect=self.Retried) as retry,
        ):
            try:
                send_notifications_email(str(ana.id), [str(entry.id)])
            except self.Retried:
                pass
        entry.refresh_from_db()
        assert entry.sent_at is None
        return retry

    def test_what_never_left_is_tried_again(self, project, ana, beto):
        assert self._send(project, ana, beto, requests.ConnectionError("down")).called

    def test_what_may_have_left_is_not(self, project, ana, beto):
        assert not self._send(project, ana, beto, requests.ReadTimeout("slow")).called

    def test_the_same_job_twice_sends_once(self, project, ana, beto):
        entry = log(item(project), ana, beto, "state", old="A", new="B")
        with mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG):
            for _ in range(2):
                send_notifications_email(str(ana.id), [str(entry.id)])
        assert len(mail.outbox) == 1


@pytest.mark.unit
@pytest.mark.django_db
class TestWhatIsWorthAnEmail:
    def test_by_default_only_what_is_for_that_person(self, project, ana):
        preference = UserNotificationPreference.objects.get(user=ana)
        wanted = {
            field: wants_email(preference, {"field": field, "new_identifier": str(to)}, ana.id, project.id)
            for field, to in (("comment", ""), ("state", uuid4()), ("target_date", ""), ("name", ""), ("labels", ""))
        }
        assert wanted == {"comment": True, "state": True, "target_date": False, "name": False, "labels": False}
        for who, expected in ((ana.id, True), (uuid4(), False)):
            change = {"field": "assignees", "new_identifier": str(who)}
            assert wants_email(preference, change, ana.id, project.id) is expected

    def test_a_switch_turns_off_its_own_kind_whatever_the_others_say(self, project, ana):
        done = State.objects.create(name="Listo", group="completed", project=project, workspace=project.workspace)
        off = {"state_change": False, "comment": False, "assigned": False, "issue_completed": False}
        preference = SimpleNamespace(property_change=True, **off)
        for field, to in (("state", done.id), ("comment", ""), ("assignees", ana.id)):
            assert not wants_email(preference, {"field": field, "new_identifier": str(to)}, ana.id, project.id)
        preference.issue_completed = True
        assert wants_email(preference, {"field": "state", "new_identifier": str(done.id)}, ana.id, project.id)
