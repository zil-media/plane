# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What a client asks to change in what goes out today or tomorrow is one email, for who answers for the brand."""

from datetime import timedelta
from unittest import mock

import pytest
import requests
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from plane.bgtasks.email_notification_task import send_client_changes
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueComment,
    ProjectMember,
    User,
    Workspace,
    ZilBrandOps,
    ZilBrandResponsible,
)
from plane.utils.zil_client_changes import tell_changes
from plane.utils.zil_client_portal import notify_team_of_client_round, reply_addresses
from plane.utils.zil_publications import TZ

from .test_zil_client_portal import KFC, cliente, emails, item, kfc, mapping_of, service_key  # noqa: F401

CONFIG = ("smtp", "", "", "25", "0", "0", "ops@zil.global")
# far from midnight, so today and tomorrow are the same for the whole test
NOON = timezone.now().astimezone(TZ).replace(hour=9, minute=0, second=0, microsecond=0)


@pytest.fixture(autouse=True)
def mailbox():
    cache.clear()
    with (
        mock.patch("plane.bgtasks.agent_pipeline_task.get_email_configuration", return_value=CONFIG),
        mock.patch("django.utils.timezone.now", return_value=NOON) as now,
    ):
        yield now


@pytest.fixture
def people(kfc, create_user):  # noqa: F811
    """The CM and the strategist of KFC, and somebody else of its project."""
    Workspace.objects.filter(pk=kfc.project.workspace_id).update(slug="meraki")
    made = []
    for name in ("cm", "estratega", "otro"):
        user = User.objects.create(email=f"{name}@zil.test", username=name, display_name=name)
        ProjectMember.objects.create(project=kfc.project, member=user, role=15, workspace_id=kfc.project.workspace_id)
        made.append(user)
    ZilBrandOps.objects.create(zil_brand_id=KFC).community_managers.add(made[0])
    ZilBrandResponsible.objects.create(zil_brand_id=KFC, workspace_id=kfc.project.workspace_id, member=made[1])
    return made


def due(kfc, name, days=0, **fields):  # noqa: F811
    return item(kfc.project, name, target_date=NOON.date() + timedelta(days=days), **fields)


def ask(issue, user, *texts):
    comments = [
        IssueComment.objects.create(
            issue=issue, project=issue.project, comment_html=f"<p>{text}</p>", actor=user, access="EXTERNAL"
        )
        for text in texts
    ]
    notify_team_of_client_round(issue, comments, user, 1)


def later(mailbox, minutes):
    mailbox.return_value = NOON + timedelta(minutes=minutes)
    mail.outbox.clear()
    send_client_changes()
    return list(mail.outbox)


@pytest.mark.contract
@pytest.mark.django_db
class TestClientChanges:
    def test_everything_they_ask_is_one_email_for_the_cm_and_the_strategist(self, kfc, cliente, people, mailbox):  # noqa: F811
        first, second, far = due(kfc, "Reel"), due(kfc, "Carrusel", 1, target_time="18:30"), due(kfc, "Lejos", 5)
        for issue in (first, second, far):
            ask(issue, cliente, f"Cambiar {issue.name}", "Y la música")
        assert later(mailbox, 9) == []  # they may still be at it
        assert later(mailbox, 59) == []
        sent = later(mailbox, 61)
        assert sorted(to for message in sent for to in message.to) == ["cm@zil.test", "estratega@zil.test"]
        assert "pidió cambios en 2 publicaciones que salen hoy o mañana" in sent[0].subject
        for said in ("«Reel», sale hoy:", "• Cambiar Reel", "• Y la música", "«Carrusel», sale mañana a las 18:30:"):
            assert said in sent[0].body
        assert "Lejos" not in sent[0].body
        assert "/meraki/notifications/" in sent[0].alternatives[0][0]
        assert later(mailbox, 200) == []

    def test_what_goes_out_in_a_while_does_not_wait_the_hour(self, kfc, cliente, people, mailbox):  # noqa: F811
        issue = due(kfc, "Reel", target_time="10:30")
        ask(issue, cliente, "El logo")
        assert later(mailbox, 9) == []
        sent = later(mailbox, 11)
        assert len(sent) == 2 and "«Reel», que sale hoy a las 10:30" in sent[0].subject
        assert f"-{issue.sequence_id}/" in sent[0].alternatives[0][0]

    def test_a_client_who_does_not_stop_does_not_hold_it(self, kfc, cliente, people, mailbox):  # noqa: F811
        issue = due(kfc, "Reel", target_time="20:00")
        for minutes in range(0, 200, 20):
            mailbox.return_value = NOON + timedelta(minutes=minutes)
            ask(issue, cliente, f"Cambio {minutes}")
        assert len(later(mailbox, 181)) == 2

    def test_what_the_team_already_moved_is_not_told(self, kfc, cliente, people, mailbox):  # noqa: F811
        issue = due(kfc, "Reel")
        ask(issue, cliente, "El logo")
        Issue.objects.filter(pk=issue.pk).update(target_date=NOON.date() + timedelta(days=9))
        assert later(mailbox, 61) == []
        assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()

    def test_taking_the_approval_back_is_a_change_too(self, kfc, cliente, people, mailbox):  # noqa: F811
        issue = due(kfc, "Reel")
        tell_changes(issue, cliente, undo=True)
        tell_changes(issue, cliente, undo=True)
        [sent, _] = later(mailbox, 61)
        assert sent.body.count("retirar su aprobación") == 1

    @pytest.mark.parametrize(
        ("error", "again"), [(requests.ConnectionError("down"), 2), (requests.ReadTimeout("slow"), 0)]
    )
    def test_what_fails_goes_again_only_when_nothing_left(self, kfc, cliente, people, mailbox, error, again):  # noqa: F811
        ask(due(kfc, "Reel"), cliente, "El logo")
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=error):
            later(mailbox, 61)
        assert len(later(mailbox, 71)) == again

    def test_a_client_answers_to_who_answers_for_the_brand(self, kfc, people):  # noqa: F811
        assert sorted(reply_addresses(mapping_of(KFC))) == ["cm@zil.test", "estratega@zil.test"]
