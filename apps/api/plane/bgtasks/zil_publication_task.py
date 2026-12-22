# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The brands' posts in Metricool (plane.utils.zil_publications): the watch and the morning summary."""

# Third party imports
from celery import shared_task

# Module imports
from plane.utils.exception_logger import log_exception


@shared_task
def watch_publications():
    from plane.utils.zil_publications import watch

    try:
        return watch()
    except Exception as e:
        log_exception(e)
        return 0


@shared_task
def send_publications_summary():
    from plane.utils.zil_publications import send_summaries

    try:
        return send_summaries()
    except Exception as e:
        log_exception(e)
        return 0


# These four write in Metricool. They aren't retried: one that stops halfway is settled by the watch,
# which looks for what may exist there instead of sending it again.


@shared_task
def send_publication(target_id):
    from plane.utils.zil_publication_send import send

    try:
        send(target_id)
    except Exception as e:
        log_exception(e)


@shared_task
def apply_publication_edit(publication_id, over=False):
    from plane.utils.zil_publication_send import apply_edit

    try:
        apply_edit(publication_id, over)
    except Exception as e:
        log_exception(e)


@shared_task
def stop_brand(account_id, user_id):
    from plane.db.models import User, ZilMetricoolAccount
    from plane.utils.zil_publication_send import pause_brand

    try:
        pause_brand(ZilMetricoolAccount.objects.get(pk=account_id), User.objects.filter(pk=user_id).first())
    except Exception as e:
        log_exception(e)


@shared_task
def restart_brand(account_id, user_id):
    from plane.db.models import User, ZilMetricoolAccount
    from plane.utils.zil_publication_send import resume_brand

    try:
        resume_brand(ZilMetricoolAccount.objects.get(pk=account_id), User.objects.filter(pk=user_id).first())
    except Exception as e:
        log_exception(e)
