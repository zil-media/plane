# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from django.conf import settings

from plane.celery import app


@pytest.mark.unit
def test_every_scheduled_zil_task_is_registered_in_the_worker():
    """A task the beat sends but the worker never imported is dropped with only a log line."""
    scheduled = {entry["task"].rsplit(".", 1)[0] for entry in app.conf.beat_schedule.values()}
    zil = {module for module in scheduled if ".zil_" in module}
    assert zil
    assert zil <= set(settings.CELERY_IMPORTS)
