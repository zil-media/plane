# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Importar guiones (plane.utils.zil_script_import): Claude sorts a pasted or uploaded document."""

# Third party imports
from celery import shared_task

# Module imports
from plane.utils.exception_logger import log_exception


@shared_task
def sort_script_document(job_id):
    from plane.utils.zil_script_import import fail_job, run_job

    try:
        run_job(job_id)
    except Exception as e:
        log_exception(e)
        # the panel is waiting on it: say it failed instead of leaving it "working" until it expires
        fail_job(job_id)
