# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One email a day per person: their tasks, what was left pending, their brands' posts and the news."""

import json
from datetime import date, datetime, timedelta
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
    IssueActivity,
    IssueAssignee,
    IssueComment,
    Project,
    ProjectMember,
    State,
    User,
    UserNotificationPreference,
    Workspace,
    WorkspaceMember,
)
from plane.utils.zil_daily_email import (
    GREETINGS,
    MAX_ALERTS,
    MAX_NEWS,
    MAX_SAID,
    MAX_TASKS,
    WHERE_TO_CHOOSE,
    _closed_since_last,
    _intro,
    compose,
)
from plane.settings.zil_email_backend import ZilEmailBackend
from plane.utils.zil_publications import TZ

DELAY = "plane.bgtasks.email_notification_task.send_daily_email.delay"
CONFIG = ("smtp", "", "", "25", "0", "0", "ops@zil.global")


@pytest.fixture(autouse=True)
def web_url(settings):
    """The links are asserted whole, so they can't depend on the WEB_URL of whoever runs the suite."""
    settings.WEB_URL = "http://localhost:3000"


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
    WorkspaceMember.objects.create(workspace=workspace, member=ana, role=15)
    ProjectMember.objects.create(project=project, workspace=workspace, member=ana, role=15)
    return project


def item(project, name="Historia"):
    return Issue.objects.create(name=name, project=project, workspace=project.workspace)


def log(issue, receiver, actor, field, new="None", old="None", verb="updated", to=None, activity=None):
    return EmailNotificationLog.objects.create(
        receiver=receiver,
        triggered_by=actor,
        entity_identifier=issue.id,
        entity_name="issue",
        data={
            "issue_activity": {
                "id": str(activity),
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
def morning(settings):
    """No Metricool, a mailbox, and a new day in each test. The links don't depend on the machine's WEB_URL."""
    settings.WEB_URL = "http://localhost:3000"
    cache.clear()
    with (
        mock.patch("plane.bgtasks.email_notification_task.day_of_each", return_value={}) as posts,
        mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG),
    ):
        yield posts


def hello():
    """Today's greeting."""
    return GREETINGS[timezone.now().astimezone(TZ).weekday()]


def deliver():
    """What the job hands over, sent for real to the test mailbox."""
    with mock.patch(DELAY) as delay:
        send_daily_emails()
    for call in delay.call_args_list:
        send_daily_email(*call.args)
    return mail.outbox


def body(message):
    """The text without the greeting, how the day comes and the last line."""
    letter = message.zil_letter
    lines = message.body.split("\n")
    assert (lines[0], lines[-1]) == (letter["title"], WHERE_TO_CHOOSE)
    return lines[2 if letter["intro"] else 1 : -1]


@pytest.mark.unit
@pytest.mark.django_db
class TestTasks:
    def test_the_day_and_what_was_left_pending(self, project, ana):
        today, late = task(project, ana, "Reel  promo"), task(project, ana, "Historia", days=-2, state="Guion")
        task(project, ana, "Mañana", days=1)
        (message,) = deliver()
        assert message.to == ["ana@zil.global"]
        assert message.subject == f"{hello()}, Ana: 1 para hoy y 1 pendiente"
        assert body(message) == [
            "PARA HOY",
            f"• Reel promo: MAR-{today.sequence_id} · Marca · Producción",
            "QUEDÓ PENDIENTE",
            f"• Historia: MAR-{late.sequence_id} · Marca · Guion · era para el {late.target_date:%d/%m}",
        ]
        letter = message.zil_letter
        assert letter["numbers"] == [
            {"value": 1, "label": "para hoy", "alert": False},
            {"value": 1, "label": "pendiente", "alert": False},
        ]
        assert (
            letter["sections"][0]["items"][0]["url"] == f"http://localhost:3000/taller/browse/MAR-{today.sequence_id}/"
        )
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
        assert lines[0] == "QUEDÓ PENDIENTE"
        assert mail.outbox[0].subject == f"{hello()}, Ana: {MAX_TASKS + 3} pendientes"
        assert (len(lines), lines[-1]) == (MAX_TASKS + 2, "• y 3 más")

    def test_what_was_closed_since_the_last_email_is_told(self, project, ana):
        tuesday = date(2026, 12, 22)
        task(project, ana, days=5)
        for closed_at in (datetime(2026, 12, 21, 18, tzinfo=TZ), datetime(2026, 12, 19, 18, tzinfo=TZ)):
            done = task(project, ana, state="Publicado", group="completed")
            Issue.objects.filter(pk=done.pk).update(completed_at=closed_at)
        assert _closed_since_last(ana, tuesday) == 1
        # Monday's looks back to Friday
        assert _closed_since_last(ana, tuesday - timedelta(days=1)) == 1

    def test_who_turned_their_tasks_off_gets_none(self, project, ana):
        UserNotificationPreference.objects.filter(user=ana).update(assigned=False)
        task(project, ana)
        assert deliver() == []


@pytest.mark.unit
class TestHowTheDayComes:
    MONDAY = date(2026, 12, 21)
    TUESDAY = date(2026, 12, 22)

    @pytest.mark.parametrize(
        "day, due, late, attention, closed, said",
        [
            (TUESDAY, [1], [], [], 0, "Estás al día: solo queda lo de hoy."),
            (
                TUESDAY,
                [],
                [1],
                [],
                1,
                "Ayer se cerró 1 de tus tareas. ¡Bien ahí! Hoy no vence nada: buen momento para ponerte al día.",
            ),
            (TUESDAY, [1], [1], [1], 0, "Antes que nada, hay algo para resolver."),
            (
                MONDAY,
                [1],
                [1],
                [],
                4,
                "Arranca la semana. Desde el viernes se cerraron 4 de tus tareas. ¡Bien ahí! "
                "Primero lo de hoy, y después lo que quedó atrás.",
            ),
            (TUESDAY, [], [], [], 0, ""),
        ],
    )
    def test_it_says_only_what_is_so(self, day, due, late, attention, closed, said):
        assert _intro(day, due, late, attention, closed) == said

    @pytest.mark.parametrize("day, greeting", [(MONDAY, "Buen lunes, Ana"), (TUESDAY, "Buen martes, Ana")])
    def test_the_greeting_is_of_the_day(self, project, ana, day, greeting):
        task(project, ana, days=-400)
        email = compose(ana, day, [])
        assert (email["title"], email["subject"]) == (greeting, f"{greeting}: 1 pendiente")


@pytest.mark.unit
@pytest.mark.django_db
class TestNews:
    def test_everything_new_is_in_one_email_and_what_matters_goes_first(self, project, ana, beto):
        first, second = item(project, "Uno"), task(project, ana, "Dos", group="completed")
        log(first, ana, beto, "state", old="Guion", new="Producción")
        log(second, ana, beto, "assignees", new="Ana", to=ana.id)
        log(second, ana, beto, "comment", new="<p>¿Lo ves  hoy?</p>", verb="created")
        (message,) = deliver()
        assert message.subject == f"{hello()}, Ana: 2 novedades"
        assert body(message) == [
            "LO QUE SE MOVIÓ",
            f"• Dos: Beto te lo asignó. Beto comentó: «¿Lo ves hoy?». MAR-{second.sequence_id} · Marca",
            f"• Uno: Beto lo pasó de «Guion» a «Producción». MAR-{first.sequence_id} · Marca",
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
        assert body(deliver()[0])[1].startswith("• Historia: Beto te mencionó: «@Ana, revisá el logo».")

    def test_property_changes_are_one_line(self, project, ana, beto):
        issue = item(project)
        for field in ("target_date", "name", "target_date", "algo_nuevo"):
            log(issue, ana, beto, field, new="x")
        assert body(deliver()[0])[1].startswith("• Historia: Beto cambió la fecha, el nombre y otros datos.")

    def test_a_long_list_is_cut(self, project, ana, beto):
        for number in range(MAX_NEWS + 3):
            log(item(project), ana, beto, "comment", new=f"<p>Vuelta {number}</p>", verb="created")
        lines = body(deliver()[0])
        assert (len(lines), lines[-1]) == (MAX_NEWS + 2, "• y 3 más en tus notificaciones")

    def test_an_item_with_a_lot_going_on_tells_what_matters_and_the_last_of_it(self, project, ana, beto):
        issue = item(project)
        tag = f'<mention-component entity_identifier="{ana.id}" entity_name="user_mention"></mention-component>'
        log(issue, ana, beto, "mention", new=f"<p>{tag} ¿va?</p>")
        for number in range(40):
            log(issue, ana, beto, "comment", new=f"<p>Vuelta {number} {'x' * 300}</p>", verb="created")
        (message,) = deliver()
        told = message.zil_letter["sections"][0]["items"][0]["lines"][0]
        assert told.startswith("Beto te mencionó: «@Ana ¿va?». Beto comentó: «Vuelta 36 ")
        assert told.count("comentó") == MAX_SAID - 1
        assert told.endswith("…». Y 36 más.")
        # what Zil takes in a line
        assert len(told) < 2000

    def test_a_comment_that_is_only_an_image_is_told(self, project, ana, beto):
        log(item(project), ana, beto, "comment", new='<image-component src="x"></image-component>', verb="created")
        assert body(deliver()[0])[1].startswith("• Historia: Beto comentó. MAR-")

    def test_what_was_undone_since_is_not_told(self, project, ana, beto):
        issue = item(project)
        for said, deleted in (("Sin querer", True), ("Queda", False)):
            comment = IssueComment.objects.create(
                issue=issue, project=project, workspace=project.workspace, actor=beto, comment_html=f"<p>{said}</p>"
            )
            activity = IssueActivity.objects.create(
                issue=issue, project=project, workspace=project.workspace, field="comment", issue_comment=comment
            )
            log(issue, ana, beto, "comment", new=f"<p>{said}</p>", verb="created", activity=activity.id)
            if deleted:
                comment.delete()
        log(issue, ana, beto, "assignees", new="Ana", to=ana.id)
        assert body(deliver()[0])[1].startswith("• Historia: Beto comentó: «Queda». MAR-")

    def test_a_mention_on_a_new_item_does_not_quote_another_of_its_fields(self, project, ana, beto):
        log(item(project), ana, beto, "mention", new="Beto")
        assert body(deliver()[0])[1].startswith("• Historia: Beto te mencionó. MAR-")

    def test_a_mention_of_nobody_written_through_the_api_stops_nothing(self, project, ana, beto):
        tag = '<mention-component entity_identifier="todos"></mention-component>'
        log(item(project), ana, beto, "comment", new=f"<p>{tag} miren</p>", verb="created")
        assert "Beto comentó: «@alguien miren»" in body(deliver()[0])[1]

    @pytest.mark.parametrize("left", [ProjectMember, WorkspaceMember])
    def test_who_left_the_project_or_its_workspace_hears_no_more_of_it(self, project, ana, beto, left):
        task(project, ana)
        log(item(project), ana, beto, "comment", new="<p>Interno</p>", verb="created")
        left.objects.filter(member=ana).update(is_active=False)
        assert deliver() == []

    def test_the_same_in_many_items_is_one_line(self, project, ana, beto):
        issues = [task(project, ana, f"Pieza {number}", group="completed") for number in range(20)]
        for issue in issues:
            log(issue, ana, beto, "assignees", new="Ana", to=ana.id)
        first = ", ".join(f"MAR-{issue.sequence_id}" for issue in issues[:3])
        assert body(deliver()[0]) == [
            "LO QUE SE MOVIÓ",
            f"• 20 elementos de Marca: Beto te lo asignó. {first} y 17 más",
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
        assert message.subject == f"Beto te mencionó en MAR-{issue.sequence_id} Uno"
        assert message.zil_letter["title"] == "Te están buscando, Ana"
        assert body(message) == [f"• Uno: Beto te mencionó: «@Ana ¿lo ves?». MAR-{issue.sequence_id} · Marca"]
        assert f"http://localhost:3000/taller/browse/MAR-{issue.sequence_id}/" in message.alternatives[0][0]
        assert body(deliver()[1]) == [
            "LO QUE SE MOVIÓ",
            f"• Uno: Beto lo pasó de «A» a «B». MAR-{issue.sequence_id} · Marca",
        ]

    def test_several_in_a_row_are_one_email(self, project, ana, beto):
        for name in ("Uno", "Dos", "Tres"):
            self.mention(item(project, name), ana, beto, f"¿va {name}?")
        for _ in range(3):
            send_mention_email(str(ana.id))
        (message,) = mail.outbox
        assert message.subject == "Beto te mencionó en 3 elementos"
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
                "attention": [{"title": "Marca", "lines": ["Instagram está desconectado."]}],
                "title": "Lo que sale hoy",
                "brands": [{"title": "Marca", "lines": ["10:00 Reel"]}],
                "slug": "taller",
            }
        }
        (message,) = deliver()
        lines = body(message)
        assert message.subject == f"{hello()}, Ana: 1 alerta y 1 para hoy"
        assert lines[:3] == ["OJO CON ESTO", "• Marca: Instagram está desconectado.", "PARA HOY"]
        assert lines[-2:] == ["LO QUE SALE HOY", "• Marca: 10:00 Reel"]

    def test_a_brand_with_too_many_alerts_shows_the_first_ones_and_counts_them_all(self, project, ana, morning):
        alerts = [f"Falló {number}." for number in range(60)]
        morning.return_value = {
            str(ana.id): {
                "attention": [{"title": "Marca", "lines": alerts}],
                "title": "Lo que sale hoy",
                "brands": [],
                "slug": "taller",
            }
        }
        (message,) = deliver()
        assert message.subject == f"{hello()}, Ana: 60 alertas"
        assert message.zil_letter["sections"][0]["items"][0]["lines"] == [*alerts[:MAX_ALERTS], "Y 52 más"]

    def test_with_nothing_else_it_opens_their_brands(self, project, ana, morning):
        morning.return_value = {
            str(ana.id): {
                "attention": [],
                "title": "Lo que sale hoy",
                "brands": [{"title": "Marca", "lines": ["10:00 Reel"]}],
                "slug": "taller",
            }
        }
        (message,) = deliver()
        assert message.subject == f"{hello()}, Ana: 1 marca con publicaciones"
        assert "http://localhost:3000/taller/my-brands/" in message.alternatives[0][0]

    def test_metricool_failing_leaves_nobody_without_their_tasks(self, project, ana, morning):
        task(project, ana)
        morning.side_effect = RuntimeError("metricool")
        assert len(deliver()) == 1


@pytest.mark.unit
class TestRelay:
    def test_zil_gets_the_content_in_order_and_the_rest_of_the_emails_go_as_always(self, monkeypatch):
        monkeypatch.setenv("ZIL_BASE_URL", "https://zil.test")
        monkeypatch.setenv("ZIL_SERVICE_SECRET", "x")
        plain, drawn = (
            mail.EmailMultiAlternatives("Hola", "texto", "ops@zil.test", ["ana@zil.test"]) for _ in range(2)
        )
        drawn.zil_letter = {"title": "Buen día, Ana"}
        with mock.patch("plane.settings.zil_email_backend.requests.post") as post:
            ZilEmailBackend().send_messages([plain, drawn])
        first, second = (call.kwargs["json"] for call in post.call_args_list)
        assert "letter" not in first
        assert (second["letter"], second["text"]) == ({"title": "Buen día, Ana"}, "texto")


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
