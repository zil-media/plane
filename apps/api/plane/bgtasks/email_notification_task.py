# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The emails that go out in batches: the ones for each brand's client (plane.utils.zil_client_email), and what
a client asked to change in what goes out today or tomorrow (plane.utils.zil_client_changes)."""

# Python imports
import logging
from datetime import timedelta

# Third party imports
from celery import shared_task

# Django imports
from django.core.cache import cache
from django.utils import timezone

# Module imports
from plane.bgtasks.agent_pipeline_task import SUPPORT_MAIL_RETRIES, nothing_was_sent, support_message
from plane.db.models import EmailNotificationLog, User
from plane.utils.exception_logger import log_exception
from plane.utils.zil_client_changes import compose_changes, is_time, waiting
from plane.utils.zil_client_email import CLIENT, compose_client

logger = logging.getLogger("plane.worker")

LOCK_SECONDS = 5 * 60
# the team shares posts one by one, less than a minute apart: a batch ends when they stop for this long
CLIENT_WAIT = 10 * 60


@shared_task
def send_waiting_client_emails():
    """What no try got through before."""
    for user_id in _for_clients().order_by().values_list("receiver_id", flat=True).distinct():
        send_client_email.delay(str(user_id))


def _for_clients():
    return EmailNotificationLog.objects.filter(entity=CLIENT, processed_at__isnull=True)


@shared_task(bind=True, max_retries=SUPPORT_MAIL_RETRIES)
def send_client_email(self, user_id):
    """The batch the team just finished for a brand's client. Each thing they share asks for it, and only
    the last one finds them done."""
    # two at the same time would tell the same
    key = f"zil-client-email:{user_id}"
    if not cache.add(key, "1", timeout=LOCK_SECONDS):
        return
    try:
        user = User.objects.filter(pk=user_id, is_active=True, is_bot=False).first()
        logs = list(_for_clients().filter(receiver_id=user_id).order_by("created_at"))
        if user is None or not logs:
            return
        now = timezone.now()
        if now - logs[-1].created_at < timedelta(seconds=CLIENT_WAIT):
            return
        email = compose_client(user, logs)
        if email is not None:
            support_message(
                user.email,
                email["subject"],
                email["subject"],
                email["paragraphs"],
                email["button"],
                email["link"],
                email["signature"],
                email["reply_to"],
            ).send()
        EmailNotificationLog.objects.filter(pk__in=[log.pk for log in logs]).update(
            processed_at=now, sent_at=now if email is not None else None
        )
    except Exception as e:
        # the news stay unprocessed: if no try gets through, they go in the next email
        if nothing_was_sent(e) and self.request.retries < SUPPORT_MAIL_RETRIES:
            logger.warning("client email not sent (%s), will retry", e)
            raise self.retry(countdown=60 * (self.request.retries + 1))
        log_exception(e)
    finally:
        cache.delete(key)


@shared_task
def send_client_changes():
    """Each brand's batch of urgent changes whose client is done, one email per person."""
    # two rounds at the same time would tell the same
    key = "zil-client-changes"
    if not cache.add(key, "1", timeout=LOCK_SECONDS):
        return
    try:
        now = timezone.now()
        for logs in waiting().values():
            if is_time(logs, now):
                _send_changes(logs, now)
    finally:
        cache.delete(key)


def _send_changes(logs, now):
    user, email = logs[0].receiver, None
    try:
        email = compose_changes(user, logs, now) if user.is_active else None
        if email is not None:
            support_message(
                user.email, email["subject"], email["heading"], email["paragraphs"], email["button"], email["link"]
            ).send()
    except Exception as e:
        if nothing_was_sent(e):
            # the next round tries again
            logger.warning("client changes email not sent (%s), will retry", e)
            return
        log_exception(e)
        email = None
    EmailNotificationLog.objects.filter(pk__in=[log.pk for log in logs]).update(
        processed_at=now, sent_at=now if email is not None else None
    )
