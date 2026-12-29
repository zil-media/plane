# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One email per batch of the team to each client, with everything in it."""

from datetime import timedelta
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
    IssueComment,
    IssueLabel,
    ZilBrandClient,
    ZilClientPortal,
    ZilPostReview,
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


@pytest.mark.contract
@pytest.mark.django_db
class TestOnePerBatch:
    def test_a_batch_of_the_team_is_one_email(self, kfc, cliente, create_user, mailbox):  # noqa: F811
        first, second = post(kfc, "Reel 1"), post(kfc, "Reel 2")
        for issue in (first, second):  # one by one, as from each post's button
            share(kfc, create_user, issue)
        scripts(kfc, create_user, "Guion 1", "Guion 2")
        answer(first, create_user, "Listo, cambiamos la música")

        # each asks for the email, and none leaves while they are at it
        assert mailbox.call_args_list == [mock.call(args=[str(cliente.id)], countdown=CLIENT_WAIT)] * 4
        send_client_email(str(cliente.id))
        assert mail.outbox == []
        [sent] = quiet()
        assert sent.to == ["cliente@kfc.test"]
        assert sent.subject == "Tenés 2 publicaciones y 2 guiones para revisar en KFC, y 1 respuesta del equipo"
        for said in ("• Reel 1", "• Reel 2", "«Enero»", "• Guion 1", "«Reel 1»: Listo, cambiamos la música"):
            assert said in sent.body
        assert "1 ronda de cambios por publicación y tiempo hasta el" in sent.body
        assert "Equipo de KFC" in sent.alternatives[0][0]
        # told once, however many tasks were waiting
        assert quiet() == []

    def test_a_client_of_two_brands_gets_one(self, workspace, kfc, cliente, create_user):  # noqa: F811
        push(workspace, [brand(KFC, "KFC", ["cliente@kfc.test"]), brand(WENDYS, "Wendys", ["cliente@kfc.test"])])
        turn_on(WENDYS)
        wendys = mapping_of(WENDYS)
        share(kfc, create_user, post(kfc, "De KFC"))
        share(wendys, create_user, post(wendys, "De Wendys"))
        [sent] = quiet()
        assert sent.subject == "Tenés 2 publicaciones para revisar en KFC y Wendys"
        assert "De KFC" in sent.body and "De Wendys" in sent.body
        assert "/portal/" in sent.alternatives[0][0] and "?post=" not in sent.alternatives[0][0]

    def test_only_one_thing_opens_that_thing(self, kfc, cliente, create_user):  # noqa: F811
        issue = post(kfc, "Reel")
        share(kfc, create_user, issue)
        [sent] = quiet()
        assert sent.subject == "Tenés 1 publicación para revisar en KFC"
        assert f"?post={issue.id}" in sent.alternatives[0][0]

        answer(issue, create_user, "Hola")
        [sent] = quiet()
        assert sent.subject == "Te respondieron en KFC"

    def test_a_long_list_says_how_many_more(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, *[post(kfc, f"Reel {n:02}") for n in range(MAX_LISTED + 3)])
        [sent] = quiet()
        assert "Y 3 más." in sent.body and f"Reel {MAX_LISTED + 1:02}" not in sent.body

    def test_what_changed_since_is_not_told(self, kfc, cliente, create_user):  # noqa: F811
        hidden, approved, deleted, out = (post(kfc, name) for name in ("Oculta", "Aprobada", "Borrada", "Salió"))
        share(kfc, create_user, hidden, approved, deleted, out)
        IssueLabel.objects.filter(issue=hidden).delete()
        ZilPostReview.objects.filter(issue=approved).update(approved_at=timezone.now())
        out.state = kfc.project.project_state.get(name="Publicado")
        out.save()
        deleted.delete()
        answer(approved, create_user, "borrado").delete()
        [script] = scripts(kfc, create_user, "Ya revisado")
        ZilScript.objects.filter(pk=script.pk).update(status=ZilScript.APPROVED)

        assert quiet() == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_who_lost_the_portal_hears_nothing(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "Reel"))
        ZilBrandClient.objects.filter(user=cliente).delete()
        assert quiet() == []

        share(kfc, create_user, post(kfc, "Otro"))
        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=False)
        assert quiet() == []

    def test_the_teams_morning_email_leaves_the_clients_news_alone(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "Reel"))
        send_daily_email(str(cliente.id))
        assert mail.outbox == []
        assert len(quiet()) == 1


@pytest.mark.contract
@pytest.mark.django_db
class TestBatches:
    def test_two_batches_in_a_day_are_two_emails(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "De la mañana"))
        [first] = quiet()
        share(kfc, create_user, post(kfc, "De la tarde"))
        [second] = quiet()
        assert "De la mañana" in first.body and "De la mañana" not in second.body
        assert "De la tarde" in second.body

    def test_the_batch_ends_with_its_last_one(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "Primera"))
        EmailNotificationLog.objects.update(created_at=timezone.now() - timedelta(minutes=9))
        share(kfc, create_user, post(kfc, "Última"))
        # the first one's task: they shared another a moment ago
        assert quiet(minutes=2) == []
        [sent] = quiet()
        assert "Primera" in sent.body and "Última" in sent.body

    def test_the_morning_job_sends_what_got_stuck(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "Reel"))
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
        share(kfc, create_user, post(kfc, "Reel"))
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
