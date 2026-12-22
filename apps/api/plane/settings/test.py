# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Test Settings"""

from .common import *  # noqa

DEBUG = True

# Send it in a dummy outbox
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Tests provoke 5xx on purpose; don't file bug reports for them
AGENT_CAPTURE_SERVER_ERRORS = False

INSTALLED_APPS.append(  # noqa
    "plane.tests"
)

# Nearly every test creates a user, and the production hasher is slow on purpose
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
