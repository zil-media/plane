# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The portal's scripts: the batches the team sent, reviewed by the client one at a time.

Same guard as the rest of the portal (`portal_for`): a client of the brand, or a member of its
project previewing (who reads, never decides). Only scripts the team sent leave here, and of each
only what the client sees (`client_script`: no hidden box, no internal notes).
"""

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from plane.db.models import ZilScript, ZilScriptBatch, ZilScriptVerdict
from plane.utils.zil_client_portal import PortalDenied
from plane.utils.zil_scripts import (
    ScriptError,
    clean_verdict,
    client_script,
    client_scripts,
    client_verdicts,
    keep_late,
    preview_scripts,
    send_review,
    window,
)

from .zil_portal import PortalBaseEndpoint, _denied


def _bad(exc):
    return Response({"error": str(exc), "code": getattr(exc, "code", "")}, status=status.HTTP_400_BAD_REQUEST)


def _client_only():
    return Response({"error": "Only the brand's clients review scripts"}, status=status.HTTP_403_FORBIDDEN)


class PortalScriptBatchesEndpoint(PortalBaseEndpoint):
    """GET: the batches with scripts waiting for the client, as cards (how many, how many reviewed)."""

    def get(self, request, project_id):
        try:
            _, project, _, _ = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        scripts = list(client_scripts(project))
        mine = set(
            ZilScriptVerdict.objects.filter(script__in=scripts, actor=request.user)
            .exclude(decision="")
            .values_list("script_id", flat=True)
        )
        cards = {}
        for script in scripts:
            card = cards.setdefault(
                script.batch_id,
                {"batch": script.batch, "count": 0, "reviewed": 0, "waiting": 0},
            )
            card["count"] += 1
            if script.status == ZilScript.REVIEW:
                card["waiting"] += 1
                if script.id in mine:
                    card["reviewed"] += 1
            else:
                card["reviewed"] += 1
        batches = [
            {
                "id": str(card["batch"].id),
                "title": card["batch"].title,
                "count": card["count"],
                "reviewed": card["reviewed"],
            }
            for card in sorted(cards.values(), key=lambda c: c["batch"].created_at, reverse=True)
            if card["waiting"]
        ]
        return Response({"batches": batches})


class PortalScriptBatchEndpoint(PortalBaseEndpoint):
    """GET: a batch's sent scripts (the copy each client got), the client's unsent decisions, and each
    script's rounds and time left. A team member previewing sees every script of the batch, sent or
    not, with its current text, so the team checks it before sending."""

    def get(self, request, project_id, batch_id):
        try:
            portal, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        batch = ZilScriptBatch.objects.filter(project=project, pk=batch_id).first()
        if batch is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if is_client:
            scripts = list(client_scripts(project).filter(batch_id=batch_id))
            shown = [client_script(script, portal) for script in scripts]
        else:
            scripts = list(preview_scripts(project, batch_id))
            shown = [client_script(script, portal, live=script.status == ZilScript.DRAFT) for script in scripts]
        if not scripts:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        waiting = [script for script in scripts if script.status == ZilScript.REVIEW and script.sent_at]
        oldest = min(waiting, key=lambda script: script.sent_at) if waiting else None
        return Response(
            {
                "batch": {
                    "id": str(batch.id),
                    "title": batch.title,
                    "scripts": shown,
                    # kept for the header; each script carries its own window ("review")
                    "review": window(portal, oldest) if oldest else None,
                },
                "verdicts": client_verdicts(scripts, request.user) if is_client else {},
            }
        )


class PortalScriptVerdictEndpoint(PortalBaseEndpoint):
    """PUT {decision, comments, answers, reason, version}: keep the client's decision on one script (only
    they see it until they send the review). `version`: the copy they had in front; a decision on one that
    is no longer the latest is refused (409 `new_version`), they haven't read what it would count for; what
    they wrote with it is kept."""

    def put(self, request, project_id, batch_id, script_id):
        try:
            _, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        if not is_client:
            return _client_only()
        if not isinstance(request.data, dict):
            return Response({"error": "Invalid verdict"}, status=status.HTTP_400_BAD_REQUEST)
        script = client_scripts(project).filter(batch_id=batch_id, pk=script_id).first()
        if script is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        with transaction.atomic():
            # the team may be sending the next version right now: this waits for it, or it waits for this
            script = client_scripts(project).select_for_update(of=("self",)).get(pk=script.pk)
            if script.status != ZilScript.REVIEW:
                return Response(
                    {"error": "This script is not waiting for your review"}, status=status.HTTP_409_CONFLICT
                )
            verdict = ZilScriptVerdict.objects.select_for_update().filter(
                script=script, actor=request.user
            ).first() or ZilScriptVerdict(script=script, actor=request.user, created_by=request.user)
            if request.data.get("version") not in (None, script.version):
                keep_late(verdict, script, request.data)
                return Response(
                    {"error": "The team sent a new version of this script", "code": "new_version"},
                    status=status.HTTP_409_CONFLICT,
                )
            try:
                data = clean_verdict(script, request.data)
            except ScriptError as exc:
                return _bad(exc)
            verdict.decision = data["decision"]
            verdict.comments = data["comments"]
            verdict.answers = data["answers"]
            verdict.reactions = data["reactions"]
            verdict.reason = data["reason"]
            verdict.updated_by = request.user
            verdict.save()
        return Response(
            {
                "decision": verdict.decision or None,
                "comments": verdict.comments,
                "answers": verdict.answers,
                "reactions": verdict.reactions,
                "reason": verdict.reason,
            }
        )


class PortalScriptSendEndpoint(PortalBaseEndpoint):
    """POST {confirm: true}: send the client's review of the batch to the team, all at once."""

    def post(self, request, project_id, batch_id):
        try:
            portal, project, _, is_client = self.guard(request, project_id)
        except PortalDenied as exc:
            return _denied(exc)
        if not is_client:
            return _client_only()
        if request.data.get("confirm") is not True:
            return Response({"error": "Confirm the review"}, status=status.HTTP_400_BAD_REQUEST)
        batch = ZilScriptBatch.objects.filter(project=project, pk=batch_id).select_related("project").first()
        if batch is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            counts = send_review(portal, batch, request.user)
        except ScriptError as exc:
            return _bad(exc)
        return Response({"review": None, "counts": counts})
