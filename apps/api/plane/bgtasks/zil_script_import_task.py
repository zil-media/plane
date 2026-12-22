# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Importar guiones (plane.utils.zil_script_import): Claude sorts a pasted or uploaded document."""

# Third party imports
from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded

# Module imports
from plane.utils.exception_logger import log_exception


# Acknowledged once it's done: a deploy that restarts the worker mid-document hands it to the next one
# (run_job counts the tries). The time limits end it before the panel stops waiting (WAIT_LIMIT).
@shared_task(acks_late=True, reject_on_worker_lost=True, soft_time_limit=600, time_limit=660)
def sort_script_document(job_id):
    from plane.utils.zil_script_import import fail_job, run_job

    try:
        run_job(job_id)
    except SoftTimeLimitExceeded as e:
        log_exception(e)
        fail_job(job_id, "slow")
    except Exception as e:
        log_exception(e)
        # the panel is waiting on it: say it failed instead of leaving it "working" until it expires
        fail_job(job_id)
