/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Mirrors `Issue.name = models.CharField(max_length=255)`: longer titles are rejected by the API.
export const ISSUE_NAME_MAX_LENGTH = 255;
