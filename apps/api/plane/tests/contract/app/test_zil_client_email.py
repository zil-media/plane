# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One email a day per client, with everything new in all their brands; only what can't wait goes before."""

from datetime import datetime, timedelta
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
from plane.utils.zil_client_email import MAX_LISTED, cannot_wait, next_email_day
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


def morning():
    """What the daily job sends to the clients."""
    mail.outbox.clear()
    with (
        mock.patch("plane.bgtasks.email_notification_task.send_daily_email.delay"),
        mock.patch("plane.bgtasks.email_notification_task.send_client_email.delay", side_effect=send_client_email),
    ):
        send_daily_emails()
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
class TestOneADay:
    def test_a_whole_day_of_the_team_is_one_email(self, kfc, cliente, create_user, mailbox):  # noqa: F811
        first, second = post(kfc, "Reel 1"), post(kfc, "Reel 2")
        for issue in (first, second):  # one by one, as from each post's button
            share(kfc, create_user, issue)
        scripts(kfc, create_user, "Guion 1", "Guion 2")
        answer(first, create_user, "Listo, cambiamos la música")

        assert mail.outbox == [] and not mailbox.called
        [sent] = morning()
        assert sent.to == ["cliente@kfc.test"]
        assert sent.subject == "Tenés 2 publicaciones y 2 guiones para revisar en KFC, y 1 respuesta del equipo"
        for said in ("• Reel 1", "• Reel 2", "«Enero»", "• Guion 1", "«Reel 1»: Listo, cambiamos la música"):
            assert said in sent.body
        assert "1 ronda de cambios por publicación y tiempo hasta el" in sent.body
        assert "Equipo de KFC" in sent.alternatives[0][0]
        # told: nothing for tomorrow's, and the job running twice sends nothing
        assert morning() == []

    def test_a_client_of_two_brands_gets_one(self, workspace, kfc, cliente, create_user):  # noqa: F811
        push(workspace, [brand(KFC, "KFC", ["cliente@kfc.test"]), brand(WENDYS, "Wendys", ["cliente@kfc.test"])])
        turn_on(WENDYS)
        wendys = mapping_of(WENDYS)
        share(kfc, create_user, post(kfc, "De KFC"))
        share(wendys, create_user, post(wendys, "De Wendys"))
        [sent] = morning()
        assert sent.subject == "Tenés 2 publicaciones para revisar en KFC y Wendys"
        assert "De KFC" in sent.body and "De Wendys" in sent.body
        assert "/portal/" in sent.alternatives[0][0] and "?post=" not in sent.alternatives[0][0]

    def test_only_one_thing_opens_that_thing(self, kfc, cliente, create_user):  # noqa: F811
        issue = post(kfc, "Reel")
        share(kfc, create_user, issue)
        [sent] = morning()
        assert sent.subject == "Tenés 1 publicación para revisar en KFC"
        assert f"?post={issue.id}" in sent.alternatives[0][0]

        answer(issue, create_user, "Hola")
        [sent] = morning()
        assert sent.subject == "Te respondieron en KFC"

    def test_a_long_list_says_how_many_more(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, *[post(kfc, f"Reel {n:02}") for n in range(MAX_LISTED + 3)])
        [sent] = morning()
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

        assert morning() == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_who_lost_the_portal_hears_nothing(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "Reel"))
        ZilBrandClient.objects.filter(user=cliente).delete()
        assert morning() == []

        share(kfc, create_user, post(kfc, "Otro"))
        ZilClientPortal.objects.filter(project=kfc.project).update(enabled=False)
        assert morning() == []

    def test_the_teams_morning_email_leaves_the_clients_news_alone(self, kfc, cliente, create_user):  # noqa: F811
        share(kfc, create_user, post(kfc, "Reel"))
        send_daily_email(str(cliente.id))
        assert mail.outbox == []
        assert len(morning()) == 1


@pytest.mark.contract
@pytest.mark.django_db
class TestUrgent:
    def test_what_cannot_wait_leaves_in_minutes_once(self, kfc, cliente, create_user, mailbox):  # noqa: F811
        today = timezone.now().astimezone(TZ).date()
        share(kfc, create_user, post(kfc, "Tranquila"))
        assert not mailbox.called
        for name in ("Sale hoy", "Sale hoy también"):
            share(kfc, create_user, post(kfc, name, target_date=today))
        mailbox.assert_called_once_with(args=[str(cliente.id)], countdown=CLIENT_WAIT)

        send_client_email(str(cliente.id))
        [sent] = mail.outbox
        # everything that waited goes with it, so the morning has nothing left to say
        assert sent.subject == "Tenés 3 publicaciones para revisar en KFC"
        assert morning() == []

    def test_an_answer_or_a_post_already_out_is_never_urgent(self, kfc, cliente, create_user, mailbox):  # noqa: F811
        today = timezone.now().astimezone(TZ).date()
        share(kfc, create_user, post(kfc, "Salió", target_date=today, state_name="Publicado"))
        answer(item(kfc.project, "Reel", target_date=today), create_user, "Hola")
        assert not mailbox.called

    @pytest.mark.parametrize(
        ("now", "day"),
        [
            ("2026-12-29T08:59", "2026-12-29"),
            ("2026-12-29T09:00", "2026-12-30"),
            ("2027-01-01T18:00", "2027-01-04"),  # Friday: Monday's
            ("2027-01-03T08:00", "2027-01-04"),
        ],
    )
    def test_the_next_email(self, now, day):
        assert str(next_email_day(datetime.fromisoformat(now).replace(tzinfo=TZ))) == day

    def test_what_cannot_wait(self):
        friday = datetime(2027, 1, 1, 18, tzinfo=TZ)
        waits = {
            day: not cannot_wait(friday, target_date=(friday + timedelta(days=day)).date()) for day in (-1, 0, 3, 4)
        }
        assert waits == {-1: True, 0: False, 3: False, 4: True}
        assert cannot_wait(friday, deadline=(friday + timedelta(days=3)).isoformat())
        assert not cannot_wait(friday, deadline=(friday + timedelta(days=4)).isoformat())
        assert not cannot_wait(friday)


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
        with (
            mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=error),
            mock.patch.object(send_client_email, "retry", side_effect=self.Retried) as retry,
        ):
            try:
                send_client_email(str(cliente.id))
            except self.Retried:
                pass
        assert retry.called is again
        assert len(morning()) == 1
