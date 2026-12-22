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
