# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The morning email of each person (plane.utils.zil_daily_email), Monday to Friday, and their mentions;
and the one of each brand's client (plane.utils.zil_client_email)."""

# Python imports
import logging

# Third party imports
from celery import shared_task

# Django imports
from django.core.cache import cache
from django.utils import timezone

# Module imports
from plane.bgtasks.agent_pipeline_task import SUPPORT_MAIL_RETRIES, nothing_was_sent, support_message
from plane.db.models import EmailNotificationLog, User
from plane.utils.exception_logger import log_exception
from plane.utils.zil_client_email import CLIENT, compose_client
from plane.utils.zil_daily_email import LETTER, as_text, compose, compose_mentions
from plane.utils.zil_publications import TZ, day_of_each

logger = logging.getLogger("plane.worker")

DAY_SECONDS = 24 * 60 * 60
# somebody mentioning a person in several items in a row is one email
MENTION_WAIT = 5 * 60
# the team shares posts one by one: what can't wait for the morning is one email too
CLIENT_WAIT = 10 * 60


def _send(user, email):
    message = support_message(
        user.email, email["subject"], email["title"], as_text(email), email["button"], email["link"], "Zil Ops"
    )
    # for Zil to draw it (plane.settings.zil_email_backend)
    message.zil_letter = {part: email[part] for part in LETTER}
    message.send()


@shared_task
def send_daily_emails():
    people = User.objects.filter(is_active=True, is_bot=False)
    # nobody is going to read what was for the rest
    EmailNotificationLog.objects.filter(processed_at__isnull=True).exclude(receiver__in=people).update(
        processed_at=timezone.now()
    )
    try:
        posts = day_of_each()
    except Exception as e:
        # Metricool's part failing doesn't leave anybody without their tasks
        log_exception(e)
        posts = {}
    for user_id in people.values_list("id", flat=True):
        send_daily_email.delay(str(user_id), posts.get(str(user_id)))
    for user_id in _for_clients().order_by().values_list("receiver_id", flat=True).distinct():
        send_client_email.delay(str(user_id))


def _for_clients():
    return EmailNotificationLog.objects.filter(entity=CLIENT, processed_at__isnull=True)


def send_client_email_soon(user_id):
    """In a few minutes, with whatever else is shared until then: one waiting is enough."""
    if cache.add(f"zil-client-email-soon:{user_id}", "1", timeout=CLIENT_WAIT):
        send_client_email.apply_async(args=[str(user_id)], countdown=CLIENT_WAIT)


@shared_task(bind=True, max_retries=SUPPORT_MAIL_RETRIES)
def send_client_email(self, user_id):
    """Everything new for a brand's client, so what leaves early isn't told again in the morning."""
    # the morning's and an urgent one at the same time would tell the same
    key = f"zil-client-email:{user_id}"
    if not cache.add(key, "1", timeout=MENTION_WAIT):
        return
    try:
        user = User.objects.filter(pk=user_id, is_active=True, is_bot=False).first()
        logs = list(_for_clients().filter(receiver_id=user_id).order_by("created_at"))
        if user is None or not logs:
            return
        now = timezone.now()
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


@shared_task(bind=True, max_retries=SUPPORT_MAIL_RETRIES)
def send_daily_email(self, user_id, posts=None):
    now = timezone.now()
    today = now.astimezone(TZ).date()
    # one a day, even if the job runs twice
    key = f"zil-daily-email:{user_id}:{today}"
    if not cache.add(key, "1", timeout=DAY_SECONDS):
        return
    try:
        user = User.objects.get(pk=user_id)
        logs = list(
            EmailNotificationLog.objects.filter(receiver=user, processed_at__isnull=True)
            .exclude(entity=CLIENT)
            .order_by("created_at")
        )
        email = compose(user, today, logs, posts)
        if email is not None:
            _send(user, email)
    except Exception as e:
        # the news stay unprocessed: if no try gets through, they go in the next morning's
        if nothing_was_sent(e) and self.request.retries < SUPPORT_MAIL_RETRIES:
            logger.warning("daily email not sent (%s), will retry", e)
            cache.delete(key)
            raise self.retry(countdown=60 * (self.request.retries + 1))
        log_exception(e)
        return
    EmailNotificationLog.objects.filter(pk__in=[log.pk for log in logs]).update(
        processed_at=now, sent_at=now if email is not None else None
    )


@shared_task
def send_mention_email(user_id):
    """Everything they were mentioned in and don't know yet. What can't be sent goes in the morning email."""
    # two that come due together would tell the same
    key = f"zil-mention-email:{user_id}"
    if not cache.add(key, "1", timeout=MENTION_WAIT):
        return
    try:
        user = User.objects.filter(pk=user_id, is_active=True, is_bot=False).first()
        logs = list(
            EmailNotificationLog.objects.filter(
                receiver_id=user_id, processed_at__isnull=True, data__issue_activity__field="mention"
            ).order_by("created_at")
        )
        if user is None or not logs:
            return
        now = timezone.now()
        email = compose_mentions(user, logs)
        if email is not None:
            _send(user, email)
        EmailNotificationLog.objects.filter(pk__in=[log.pk for log in logs]).update(
            processed_at=now, sent_at=now if email is not None else None
        )
    except Exception as e:
        log_exception(e)
    finally:
        cache.delete(key)
