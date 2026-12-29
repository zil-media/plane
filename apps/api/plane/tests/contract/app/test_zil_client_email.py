# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The client hears of a month's calendar in one email, and of scripts and answers in one per batch."""

from datetime import date, timedelta
from unittest import mock

import pytest
import requests
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from plane.bgtasks.email_notification_task import (
    CLIENT_WAIT,
    send_client_email,
    send_daily_email,
    send_daily_emails,
)
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueComment,
    IssueLabel,
    IssueLink,
    ProjectMember,
    State,
    User,
    ZilBrandClient,
    ZilClientPortal,
    ZilPostReview,
    ZilPublication,
    ZilScript,
    ZilScriptBatch,
)
from plane.utils.zil_client_email import MAX_LISTED
from plane.utils.zil_client_portal import notify_clients_reply, share_posts
from plane.utils.zil_publications import TZ
from plane.utils.zil_scripts import notify_clients_scripts

from .test_zil_client_portal import (  # noqa: F401
    KFC,
    WENDYS,
    as_user,
    brand,
    cliente,
    emails,
    item,
    kfc,
    mapping_of,
    push,
    service_key,
    turn_on,
)

CONFIG = ("smtp", "", "", "25", "0", "0", "ops@zil.global")
SOON = "plane.bgtasks.email_notification_task.send_client_email.apply_async"


@pytest.fixture(autouse=True)
def mailbox():
    cache.clear()
    with (
        mock.patch("plane.bgtasks.email_notification_task.day_of_each", return_value={}),
        mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG),
        mock.patch("plane.utils.zil_client_portal.assign_if_unassigned"),
        mock.patch("plane.utils.zil_client_portal._log_labels"),
        mock.patch(SOON) as soon,
    ):
        yield soon


def quiet(minutes=11):
    """The team stops for a while, and the tasks they left waiting run."""
    pending = EmailNotificationLog.objects.filter(processed_at__isnull=True)
    for log in pending:
        EmailNotificationLog.objects.filter(pk=log.pk).update(created_at=log.created_at - timedelta(minutes=minutes))
    mail.outbox.clear()
    for user_id in {str(log.receiver_id) for log in pending}:
        send_client_email(user_id)
    return list(mail.outbox)


def share(mapping, user, *issues):
    portal = ZilClientPortal.objects.select_related("project__workspace").get(project=mapping.project)
    return share_posts(portal, [issue.id for issue in issues], user)


def far():
    return timezone.now().astimezone(TZ).date() + timedelta(days=30)


def post(mapping, name, target_date=None, **fields):
    return item(mapping.project, name, visible=False, target_date=target_date or far(), **fields)


def answer(issue, user, text):
    comment = IssueComment.objects.create(
        issue=issue, project=issue.project, comment_html=f"<p>{text}</p>", actor=user, access="EXTERNAL"
    )
    notify_clients_reply(issue, comment)
    return comment


def scripts(mapping, user, *names, title="Enero"):
    batch = ZilScriptBatch.objects.create(project=mapping.project, title=title)
    made = [
        ZilScript.objects.create(
            batch=batch,
            project=mapping.project,
            issue=post(mapping, name),
            status=ZilScript.REVIEW,
            sent_at=timezone.now(),
        )
        for name in names
    ]
    notify_clients_scripts(mapping.project, made, user.id)
    return made


def month_url(mapping):
    project = mapping.project
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/zil-portal/publish/"


@pytest.fixture
def team(kfc, create_user):  # noqa: F811
    ProjectMember.objects.update_or_create(
        project=kfc.project, member=create_user, defaults={"workspace_id": kfc.project.workspace_id, "role": 15}
    )
    return as_user(create_user)


@pytest.fixture
def send(kfc, team, emails):  # noqa: F811
    """The calendar's "Compartir con el cliente", of January: what it answered and the emails that left."""
    emails.reset_mock()

    def _send(*issues, notify="2027-01"):
        emails.reset_mock()
        body = {"issue_ids": [str(issue.id) for issue in issues], "notify": notify}
        response = team.post(month_url(kfc), body, format="json")
        assert response.status_code == 200, response.data
        return response.json(), [call.args for call in emails.call_args_list]

    return _send


def january(mapping, name, day=10, **fields):
    return post(mapping, name, target_date=date(2027, 1, day), **fields)


@pytest.mark.contract
@pytest.mark.django_db
class TestTheMonth:
    def test_the_whole_calendar_is_one_email(self, kfc, cliente, send):  # noqa: F811
        answer_, [mail_] = send(*[january(kfc, f"Historia {n}", day=n) for n in range(1, 25)])
        to, subject, _, lines, button, link, signature = mail_
        assert (answer_["published"], answer_["notified"]) == (24, 1)
        assert to == ["cliente@kfc.test"]
        assert subject == "Ya tenés el calendario de enero de KFC listo para revisar"
        assert "24 publicaciones" in lines[1] and "1 ronda de cambios por publicación" in lines[2]
        assert (button, signature) == ("Ver el calendario", "Equipo de KFC")
        assert link.endswith(f"/portal/{kfc.project_id}?month=2027-01")
        assert not EmailNotificationLog.objects.filter(entity="client_portal").exists()

    def test_what_is_added_later_says_nothing_by_itself(self, kfc, cliente, send):  # noqa: F811
        send(january(kfc, "Primera"))
        assert send(january(kfc, "Sumada"), notify=None)[1] == []

    def test_notified_again_it_says_what_changed_since(self, kfc, cliente, create_user, send):  # noqa: F811
        same, renamed, moved, ficha, video = (
            january(kfc, name) for name in ("Igual", "Vieja", "Movida", "Con ficha", "Con video")
        )
        send(same, renamed, moved, ficha, video)
        Issue.objects.filter(pk=renamed.pk).update(name="Corregida")
        Issue.objects.filter(pk=moved.pk).update(target_date=date(2027, 1, 20))
        ZilPublication.objects.create(
            issue_id=ficha.id, project_id=kfc.project_id, zil_brand_id=KFC, text="Otro copy", source={"own": ["text"]}
        )
        IssueLink.objects.create(issue=video, project=kfc.project, url="https://drive.google.com/file/d/x/view")
        # a state isn't something they asked to change
        Issue.objects.filter(pk=same.pk).update(state=State.objects.get(project=kfc.project, name="Edición"))

        _, [mail_] = send(january(kfc, "Sumada"))
        assert mail_[1] == "Hay cambios en el calendario de enero de KFC"
        cut = mail_[3].index("Lo que sumamos:")
        assert set(mail_[3][2:cut]) == {"• Corregida", "• Movida", "• Con ficha", "• Con video"}
        assert mail_[3][cut + 1] == "• Sumada"

        # told: from now on, only what comes after counts
        _, [again] = send()
        assert again[1] == "Te esperamos en el calendario de enero de KFC"

    def test_each_month_has_its_own_first_time(self, kfc, cliente, send):  # noqa: F811
        send(january(kfc, "Enero"))
        _, [mail_] = send(post(kfc, "Febrero", target_date=date(2027, 2, 3)), notify="2027-02")
        assert mail_[1] == "Ya tenés el calendario de febrero de KFC listo para revisar"
        assert "1 publicación." in mail_[3][1]

    def test_nobody_to_tell_leaves_the_first_time_for_later(self, kfc, team, send):  # noqa: F811
        # the client never signed in
        answer_, sent = send(january(kfc, "Reel"))
        assert (answer_["notified"], sent) == (0, [])
        assert team.get(month_url(kfc)).json()["told"] == {}
        User.objects.filter(email="cliente@kfc.test").update(last_login_time=timezone.now())
        assert send()[1][0][1].startswith("Ya tenés")
        listed = team.get(month_url(kfc)).json()
        assert listed["clients"] == ["cliente@kfc.test"] and list(listed["told"]) == ["2027-01"]

    def test_an_empty_month_or_a_paused_brand_tells_nobody(self, kfc, cliente, send):  # noqa: F811
        assert send(notify="2027-03")[1] == []
        january_ = january(kfc, "Reel")
        with mock.patch("plane.utils.zil_client_portal.is_paused", return_value=True):
            assert send(january_)[1] == []

    def test_what_they_already_answered_has_no_terms(self, kfc, cliente, send):  # noqa: F811
        issue = january(kfc, "Reel")
        send(issue, notify=None)
        ZilPostReview.objects.filter(issue=issue).update(rounds_used=1)
        assert not any("ronda" in line for line in send()[1][0][3])


@pytest.mark.contract
@pytest.mark.django_db
class TestOnePerBatch:
    def test_a_batch_of_the_team_is_one_email(self, kfc, cliente, create_user, mailbox):  # noqa: F811
        issue = post(kfc, "Reel 1")
        share(kfc, create_user, issue)
        assert not mailbox.called  # a post alone never is an email
        scripts(kfc, create_user, "Guion 1", "Guion 2")
        answer(issue, create_user, "Listo, cambiamos la música")
        answer(issue, create_user, "Y el título")

        # each asks for the email, and none leaves while they are at it
        assert mailbox.call_args_list == [mock.call(args=[str(cliente.id)], countdown=CLIENT_WAIT)] * 3
        send_client_email(str(cliente.id))
        assert mail.outbox == []
        [sent] = quiet()
        assert sent.to == ["cliente@kfc.test"]
        assert sent.subject == "Tenés 2 guiones para revisar en KFC, y 2 respuestas del equipo"
        for said in ("«Enero»", "• Guion 1", "«Reel 1»: Listo, cambiamos la música", "«Reel 1»: Y el título"):
            assert said in sent.body
        assert "1 ronda de cambios por guion y tiempo hasta el" in sent.body
        assert "Equipo de KFC" in sent.alternatives[0][0]
        # told once, however many tasks were waiting
        assert quiet() == []

    def test_a_client_of_two_brands_gets_one(self, workspace, kfc, cliente, create_user):  # noqa: F811
        push(workspace, [brand(KFC, "KFC", ["cliente@kfc.test"]), brand(WENDYS, "Wendys", ["cliente@kfc.test"])])
        turn_on(WENDYS)
        scripts(kfc, create_user, "De KFC")
        scripts(mapping_of(WENDYS), create_user, "De Wendys")
        [sent] = quiet()
        assert sent.subject == "Tenés 2 guiones para revisar en KFC y Wendys"
        assert "De KFC" in sent.body and "De Wendys" in sent.body
        assert "?scripts=" not in sent.alternatives[0][0]

    def test_only_one_thing_opens_that_thing(self, kfc, cliente, create_user):  # noqa: F811
        issue = item(kfc.project, "Reel")
        answer(issue, create_user, "Hola")
        [sent] = quiet()
        assert sent.subject == "Te respondieron en KFC"
        assert f"?post={issue.id}" in sent.alternatives[0][0]

    def test_a_long_list_says_how_many_more(self, kfc, cliente, create_user):  # noqa: F811
        scripts(kfc, create_user, *[f"Guion {n:02}" for n in range(MAX_LISTED + 3)])
        [sent] = quiet()
        assert "Y 3 más." in sent.body

    def test_what_changed_since_is_not_told(self, kfc, cliente, create_user):  # noqa: F811
        hidden, shown = item(kfc.project, "Oculta"), item(kfc.project, "Visible")
        answer(hidden, create_user, "Hola")
        IssueLabel.objects.filter(issue=hidden).delete()
        answer(shown, create_user, "borrado").delete()
        [script] = scripts(kfc, create_user, "Ya revisado")
        ZilScript.objects.filter(pk=script.pk).update(status=ZilScript.APPROVED)

        assert quiet() == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_who_lost_the_portal_hears_nothing(self, kfc, cliente, create_user):  # noqa: F811
        scripts(kfc, create_user, "Uno")
        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=False)
        assert quiet() == []

        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=True)
        scripts(kfc, create_user, "Otro")
        ZilBrandClient.objects.filter(user=cliente).delete()
        assert quiet() == []

    def test_the_teams_morning_email_leaves_the_clients_news_alone(self, kfc, cliente, create_user):  # noqa: F811
        scripts(kfc, create_user, "Guion")
        send_daily_email(str(cliente.id))
        assert mail.outbox == []
        assert len(quiet()) == 1

    def test_two_batches_in_a_day_are_two_emails(self, kfc, cliente, create_user):  # noqa: F811
        scripts(kfc, create_user, "De la mañana")
        [first] = quiet()
        scripts(kfc, create_user, "De la tarde")
        [second] = quiet()
        assert "De la mañana" in first.body and "De la mañana" not in second.body
        assert "De la tarde" in second.body

    def test_the_batch_ends_with_its_last_one(self, kfc, cliente, create_user):  # noqa: F811
        scripts(kfc, create_user, "Primera")
        EmailNotificationLog.objects.update(created_at=timezone.now() - timedelta(minutes=9))
        scripts(kfc, create_user, "Última")
        # the first one's task: they sent another a moment ago
        assert quiet(minutes=2) == []
        [sent] = quiet()
        assert "Primera" in sent.body and "Última" in sent.body

    def test_the_morning_job_sends_what_got_stuck(self, kfc, cliente, create_user):  # noqa: F811
        scripts(kfc, create_user, "Guion")
        EmailNotificationLog.objects.update(created_at=timezone.now() - timedelta(hours=5))
        delay = "plane.bgtasks.email_notification_task.{}.delay"
        with mock.patch(delay.format("send_daily_email")), mock.patch(delay.format("send_client_email")) as client:
            send_daily_emails()
        client.assert_called_once_with(str(cliente.id))


@pytest.mark.contract
@pytest.mark.django_db
class TestDelivery:
    class Retried(Exception):
        pass

    @pytest.mark.parametrize(
        ("error", "again"), [(requests.ConnectionError("down"), True), (requests.ReadTimeout("slow"), False)]
    )
    def test_what_fails_is_not_lost(self, kfc, cliente, create_user, error, again):  # noqa: F811
        scripts(kfc, create_user, "Guion")
        EmailNotificationLog.objects.update(created_at=timezone.now() - timedelta(minutes=11))
        with (
            mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=error),
            mock.patch.object(send_client_email, "retry", side_effect=self.Retried) as retry,
        ):
            try:
                send_client_email(str(cliente.id))
            except self.Retried:
                pass
        assert retry.called is again
        assert len(quiet()) == 1
