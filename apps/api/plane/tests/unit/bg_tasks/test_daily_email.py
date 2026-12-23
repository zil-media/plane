# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One email a day per person: their tasks, what was left pending, their brands' posts and the news."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import pytest
import requests
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from plane.bgtasks.email_notification_task import (
    MENTION_WAIT,
    send_daily_email,
    send_daily_emails,
    send_mention_email,
)
from plane.bgtasks.notification_task import notifications, wants_email
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueAssignee,
    IssueComment,
    Project,
    ProjectMember,
    State,
    User,
    UserNotificationPreference,
    Workspace,
)
from plane.utils.zil_daily_email import MAX_NEWS, MAX_TASKS, WHERE_TO_CHOOSE
from plane.utils.zil_publications import TZ

DELAY = "plane.bgtasks.email_notification_task.send_daily_email.delay"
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
    project = Project.objects.create(name="Marca", identifier="MAR", workspace=workspace)
    ProjectMember.objects.create(project=project, workspace=workspace, member=ana, role=15)
    return project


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


def task(project, person, name="Reel", days=0, state="Producción", group="started", **fields):
    """A work item of theirs, due in `days`."""
    state, _ = State.objects.get_or_create(
        name=state, project=project, workspace=project.workspace, defaults={"group": group}
    )
    due = timezone.now().astimezone(TZ).date() + timedelta(days=days)
    issue = Issue.objects.create(
        name=name, project=project, workspace=project.workspace, state=state, target_date=due, **fields
    )
    IssueAssignee.objects.create(issue=issue, assignee=person, project=project, workspace=project.workspace)
    return issue


@pytest.fixture(autouse=True)
def morning():
    """No Metricool, a mailbox, and a new day in each test."""
    cache.clear()
    with (
        mock.patch("plane.bgtasks.email_notification_task.day_of_each", return_value={}) as posts,
        mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG),
    ):
        yield posts


def deliver():
    """What the job hands over, sent for real to the test mailbox."""
    with mock.patch(DELAY) as delay:
        send_daily_emails()
    for call in delay.call_args_list:
        send_daily_email(*call.args)
    return mail.outbox


def body(message):
    """Without the greeting and the last line, which are always there."""
    lines = message.body.split("\n")
    assert lines[0].startswith("Hola") and lines[-1] == WHERE_TO_CHOOSE
    return lines[1:-1]


@pytest.mark.unit
@pytest.mark.django_db
class TestTasks:
    def test_the_day_and_what_was_left_pending(self, project, ana):
        today, late = task(project, ana, "Reel  promo"), task(project, ana, "Historia", days=-2, state="Guion")
        task(project, ana, "Mañana", days=1)
        (message,) = deliver()
        assert message.to == ["ana@zil.global"]
        assert message.subject == "Tu día en Ops: 1 para hoy, 1 pendiente"
        assert body(message) == [
            "PARA HOY (1)",
            f"• MAR-{today.sequence_id} Reel promo · Marca · Producción",
            "QUEDÓ PENDIENTE (1)",
            f"• MAR-{late.sequence_id} Historia · Marca · Guion · era para el {late.target_date:%d/%m}",
        ]
        assert f"http://localhost:3000/taller/profile/{ana.id}/assigned/" in message.alternatives[0][0]

    def test_what_is_done_or_only_waiting_to_go_out_is_no_task(self, project, ana):
        task(project, ana, state="Publicado", group="completed")
        task(project, ana, state="Suspendido", group="cancelled", days=-1)
        task(project, ana, state="Programado")
        task(project, ana, archived_at=timezone.now().date())
        assert deliver() == []

    def test_what_is_not_theirs_any_more_is_no_task(self, project, ana, beto):
        task(project, beto)
        IssueAssignee.objects.filter(issue=task(project, ana)).first().delete()
        assert deliver() == []
        task(project, ana)
        ProjectMember.objects.filter(member=ana).update(is_active=False)
        assert deliver() == []

    def test_a_long_list_is_cut_and_says_how_many_there_are(self, project, ana):
        for number in range(MAX_TASKS + 3):
            task(project, ana, f"Pieza {number}", days=-1)
        lines = body(deliver()[0])
        assert lines[0] == f"QUEDÓ PENDIENTE ({MAX_TASKS + 3})"
        assert (len(lines), lines[-1]) == (MAX_TASKS + 2, "• y 3 más")

    def test_who_turned_their_tasks_off_gets_none(self, project, ana):
        UserNotificationPreference.objects.filter(user=ana).update(assigned=False)
        task(project, ana)
        assert deliver() == []


@pytest.mark.unit
@pytest.mark.django_db
class TestNews:
    def test_everything_new_is_in_one_email_and_what_matters_goes_first(self, project, ana, beto):
        first, second = item(project, "Uno"), item(project, "Dos")
        log(first, ana, beto, "state", old="Guion", new="Producción")
        log(second, ana, beto, "assignees", new="Ana", to=ana.id)
        log(second, ana, beto, "comment", new="<p>¿Lo ves  hoy?</p>", verb="created")
        (message,) = deliver()
        assert message.subject == "Tu día en Ops: 2 novedades"
        assert body(message) == [
            "NOVEDADES (2)",
            f"• MAR-{second.sequence_id} Dos: Beto te lo asignó. Beto comentó: «¿Lo ves hoy?».",
            f"• MAR-{first.sequence_id} Uno: Beto lo pasó de «Guion» a «Producción».",
        ]
        assert "http://localhost:3000/taller/notifications/" in message.alternatives[0][0]
        assert not EmailNotificationLog.objects.filter(sent_at__isnull=True).exists()

    def test_what_ended_as_it_was_is_no_news(self, project, ana, beto):
        issue, deleted = item(project), item(project)
        log(issue, ana, beto, "state", old="A", new="B")
        log(issue, ana, beto, "state", old="B", new="A")
        log(issue, ana, beto, "comment", new="<p>Ups</p>", verb="deleted")
        log(deleted, ana, beto, "state", old="A", new="B")
        deleted.delete()
        assert deliver() == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_a_mention_in_a_long_description_shows_only_its_line(self, project, ana, beto):
        mention = f'<mention-component entity_identifier="{ana.id}" entity_name="user_mention"></mention-component>'
        log(item(project), ana, beto, "mention", new=f"<p>Todo el brief</p><p>{mention}, revisá el logo</p>")
        assert body(deliver()[0])[1].endswith(": Beto te mencionó: «@Ana, revisá el logo».")

    def test_property_changes_are_one_line(self, project, ana, beto):
        issue = item(project)
        for field in ("target_date", "name", "target_date", "algo_nuevo"):
            log(issue, ana, beto, field, new="x")
        assert body(deliver()[0])[1].endswith(": Beto cambió la fecha, el nombre y otros datos.")

    def test_a_long_list_is_cut(self, project, ana, beto):
        for number in range(MAX_NEWS + 3):
            log(item(project), ana, beto, "comment", new=f"<p>Vuelta {number}</p>", verb="created")
        lines = body(deliver()[0])
        assert (len(lines), lines[-1]) == (MAX_NEWS + 2, "• y 3 más en tus notificaciones")

    def test_the_same_in_many_items_is_one_line(self, project, ana, beto):
        issues = [item(project, f"Pieza {number}") for number in range(20)]
        for issue in issues:
            log(issue, ana, beto, "assignees", new="Ana", to=ana.id)
        first = ", ".join(f"MAR-{issue.sequence_id}" for issue in issues[:3])
        assert body(deliver()[0]) == [
            "NOVEDADES (20)",
            f"• Marca, 20 elementos ({first} y 17 más): Beto te lo asignó.",
        ]


@pytest.mark.unit
@pytest.mark.django_db
class TestMentions:
    def mention(self, issue, ana, beto, said="¿lo ves?"):
        tag = f'<mention-component entity_identifier="{ana.id}" entity_name="user_mention"></mention-component>'
        return log(issue, ana, beto, "mention", new=f"<p>{tag} {said}</p>")

    def test_a_mention_does_not_wait_for_the_morning_nor_is_told_again_in_it(self, project, ana, beto):
        issue = item(project, "Uno")
        self.mention(issue, ana, beto)
        log(issue, ana, beto, "state", old="A", new="B")
        send_mention_email(str(ana.id))
        (message,) = mail.outbox
        assert message.subject == f"Te mencionaron en MAR-{issue.sequence_id} Uno"
        assert body(message) == ["Beto te mencionó: «@Ana ¿lo ves?»."]
        assert f"http://localhost:3000/taller/browse/MAR-{issue.sequence_id}/" in message.alternatives[0][0]
        assert body(deliver()[1]) == ["NOVEDADES (1)", f"• MAR-{issue.sequence_id} Uno: Beto lo pasó de «A» a «B»."]

    def test_several_in_a_row_are_one_email(self, project, ana, beto):
        for name in ("Uno", "Dos", "Tres"):
            self.mention(item(project, name), ana, beto, f"¿va {name}?")
        for _ in range(3):
            send_mention_email(str(ana.id))
        (message,) = mail.outbox
        assert message.subject == "Te mencionaron en 3 elementos"
        assert len(body(message)) == 3

    def test_one_that_cannot_be_sent_goes_in_the_morning_email(self, project, ana, beto):
        self.mention(item(project), ana, beto)
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=requests.ConnectionError("down")):
            send_mention_email(str(ana.id))
        assert "Beto te mencionó" in body(deliver()[0])[1]

    def test_a_comment_that_mentions_someone_calls_for_their_email_and_a_plain_one_does_not(self, project, ana, beto):
        ProjectMember.objects.create(project=project, workspace=project.workspace, member=beto, role=15)
        issue = task(project, beto)
        tag = f'<mention-component entity_identifier="{ana.id}" entity_name="user_mention"></mention-component>'
        for html, called in ((f"<p>{tag} mirá</p>", True), ("<p>Listo</p>", False)):
            comment = IssueComment.objects.create(
                issue=issue, project=project, workspace=project.workspace, actor=beto, comment_html=html
            )
            activity = {
                "id": str(uuid4()),
                "verb": "created",
                "field": "comment",
                "actor_id": str(beto.id),
                "new_value": html,
                "old_value": "",
                "issue_comment": str(comment.id),
                "issue_detail": {"id": str(issue.id)},
            }
            with mock.patch("plane.bgtasks.notification_task.send_mention_email.apply_async") as send:
                notifications(
                    type="comment.activity.created",
                    issue_id=str(issue.id),
                    project_id=str(project.id),
                    actor_id=str(beto.id),
                    subscriber=True,
                    issue_activities_created=json.dumps([activity]),
                    requested_data=json.dumps({"comment_html": html}),
                    current_instance=None,
                )
            assert send.called is called
            if called:
                assert send.call_args.kwargs == {"args": [str(ana.id)], "countdown": MENTION_WAIT}


@pytest.mark.unit
@pytest.mark.django_db
class TestPosts:
    def test_their_brands_posts_go_in_the_same_email(self, project, ana, morning):
        task(project, ana)
        morning.return_value = {
            str(ana.id): {
                "attention": ["• Marca: Instagram está desconectado."],
                "title": "Lo que sale hoy",
                "lines": ["• Marca: 10:00 Reel"],
                "slug": "taller",
            }
        }
        (message,) = deliver()
        lines = body(message)
        assert message.subject == "Tu día en Ops: 1 alerta, 1 para hoy"
        assert lines[:3] == ["NECESITA ATENCIÓN", "• Marca: Instagram está desconectado.", "PARA HOY (1)"]
        assert lines[-2:] == ["LO QUE SALE HOY", "• Marca: 10:00 Reel"]

    def test_with_nothing_else_it_opens_their_brands(self, project, ana, morning):
        morning.return_value = {
            str(ana.id): {"attention": [], "title": "Lo que sale hoy", "lines": ["• Marca"], "slug": "taller"}
        }
        (message,) = deliver()
        assert message.subject == "Tu día en Ops"
        assert "http://localhost:3000/taller/my-brands/" in message.alternatives[0][0]

    def test_metricool_failing_leaves_nobody_without_their_tasks(self, project, ana, morning):
        task(project, ana)
        morning.side_effect = RuntimeError("metricool")
        assert len(deliver()) == 1


@pytest.mark.unit
@pytest.mark.django_db
class TestDelivery:
    class Retried(Exception):
        pass

    def test_one_a_day_even_if_the_job_runs_twice(self, project, ana, beto):
        task(project, ana)
        deliver()
        log(item(project), ana, beto, "state", old="A", new="B")
        assert len(deliver()) == 1
        # what came later waits for tomorrow's
        assert EmailNotificationLog.objects.filter(processed_at__isnull=True).count() == 1

    def _fail(self, project, ana, beto, error):
        entry = log(item(project), ana, beto, "state", old="A", new="B")
        with (
            mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=error),
            mock.patch.object(send_daily_email, "retry", side_effect=self.Retried) as retry,
        ):
            try:
                send_daily_email(str(ana.id))
            except self.Retried:
                pass
        entry.refresh_from_db()
        assert entry.processed_at is None
        return retry

    def test_what_never_left_is_tried_again(self, project, ana, beto):
        assert self._fail(project, ana, beto, requests.ConnectionError("down")).called
        send_daily_email(str(ana.id))
        assert len(mail.outbox) == 1

    def test_what_may_have_left_is_not_sent_again_today(self, project, ana, beto):
        assert not self._fail(project, ana, beto, requests.ReadTimeout("slow")).called
        send_daily_email(str(ana.id))
        assert mail.outbox == []

    def test_a_bot_or_someone_who_left_gets_none(self, project, ana, beto):
        log(item(project), beto, ana, "state", old="A", new="B")
        task(project, ana)
        User.objects.filter(pk=beto.pk).update(is_active=False)
        User.objects.filter(pk=ana.pk).update(is_bot=True)
        assert deliver() == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()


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
