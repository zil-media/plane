# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Tandas (plane.utils.zil_shoots): the filmmaker's email the day before the shoot."""

# Third party imports
from celery import shared_task

# Module imports
from plane.utils.exception_logger import log_exception


@shared_task
def remind_shoot_filmmakers():
    from plane.utils.zil_shoots import remind_filmmakers

    try:
        return remind_filmmakers()
    except Exception as e:
        log_exception(e)
        return 0
