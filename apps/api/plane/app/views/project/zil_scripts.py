# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The "Guiones" tab of a brand's project: batches of scripts written straight in Ops."""

import re

from django.db import IntegrityError
from rest_framework import status
from rest_framework.response import Response

from plane.app.permissions import ROLE, allow_permission
from plane.db.models import ZilScript, ZilScriptBatch
from plane.utils.zil_scripts import (
    ScriptConflict,
    ScriptError,
    add_script,
    create_batch,
    create_batch_from,
    delete_script,
    history,
    imported_batch,
    rename_batch,
    restore_version,
    send_scripts,
    team_batch,
    team_script,
    update_script,
)

from plane.utils.zil_script_check import answer_review, ask_review, reviewers_of
from plane.utils.zil_script_comments import add_comment, comments_of, settle_comment
from plane.utils.zil_shoots import ShootError, shoot_from_batch

from plane.utils.video_cover import video_cover
from plane.utils.zil_script_import import ImportError_, load_job, public, start_import, template_text

from ..base import BaseAPIView
from .zil_brand import brand_mapping


def _not_brand():
    return Response({"error": "Not a brand project"}, status=status.HTTP_404_NOT_FOUND)


def _bad(exc):
    return Response({"error": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)


def _batch(project_id, batch_id):
    return ZilScriptBatch.objects.filter(project_id=project_id, pk=batch_id).select_related("project").first()


class ZilScriptBatchesEndpoint(BaseAPIView):
    """GET → the brand's batches with their scripts, newest first.
    POST {title, count} → a new batch: one post per script, in the "Guion" state.
    POST {title, scripts, import_id} → a new batch with the scripts of an import, filled. An import is
    saved once: asked again (a retry after a timeout that did save), it answers 200 with that batch and
    `already_saved`."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batches = ZilScriptBatch.objects.filter(project_id=project_id)[:50]
        who = reviewers_of(project_id)
        return Response({"batches": [team_batch(batch, who) for batch in batches]})

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return _not_brand()
        try:
            if "scripts" in request.data:
                # "Importar guiones": the scripts the team checked in the preview
                import_id = str(request.data.get("import_id") or "")[:64]
                saved = imported_batch(mapping.project, import_id) if import_id else None
                if saved is None:
                    try:
                        batch = create_batch_from(
                            mapping.project,
                            request.data.get("title"),
                            request.data.get("scripts"),
                            request.user,
                            import_id=import_id,
                        )
                    except IntegrityError:
                        # the same import was being saved at the same time, and that one got in
                        saved = imported_batch(mapping.project, import_id) if import_id else None
                        if saved is None:
                            raise
                if saved is not None:
                    return Response({**team_batch(saved), "already_saved": True})
            else:
                batch = create_batch(
                    mapping.project,
                    request.data.get("title"),
                    request.data.get("count"),
                    request.user,
                )
        except ScriptError as exc:
            return _bad(exc)
        return Response(team_batch(batch), status=status.HTTP_201_CREATED)


class ZilScriptBatchDetailEndpoint(BaseAPIView):
    """PATCH {title} → rename the tab."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id, batch_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batch = _batch(project_id, batch_id)
        if batch is None:
            return Response({"error": "Batch not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            rename_batch(batch, request.data.get("title"), request.user)
        except ScriptError as exc:
            return _bad(exc)
        return Response(team_batch(batch))


class ZilScriptByIssueEndpoint(BaseAPIView):
    """GET → {"script": the post's script as the team has it, or null}: the work item page reads it there."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, issue_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        script = (
            ZilScript.objects.filter(project_id=project_id, issue_id=issue_id, issue__deleted_at__isnull=True)
            .select_related("issue", "project__workspace")
            .first()
        )
        return Response({"script": team_script(script) if script is not None else None})


class ZilScriptBatchScriptsEndpoint(BaseAPIView):
    """POST → one more script at the end of the batch."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batch = _batch(project_id, batch_id)
        if batch is None:
            return Response({"error": "Batch not found"}, status=status.HTTP_404_NOT_FOUND)
        script = add_script(batch, request.user)
        return Response(team_script(script), status=status.HTTP_201_CREATED)


class ZilScriptDetailEndpoint(BaseAPIView):
    """PUT → save the script (and its post's name, date and network/format labels).
    DELETE → remove a script never sent to the client, and its post."""

    def _script(self, project_id, batch_id, script_id):
        return (
            ZilScript.objects.filter(
                project_id=project_id, batch_id=batch_id, pk=script_id, issue__deleted_at__isnull=True
            )
            .select_related("issue", "batch", "project__workspace")
            .first()
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def put(self, request, slug, project_id, batch_id, script_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        script = self._script(project_id, batch_id, script_id)
        if script is None:
            return Response({"error": "Script not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            update_script(script, request.data, request.user)
        except ScriptConflict:
            # someone else saved first: the panel reloads their text instead of overwriting it
            script.refresh_from_db()
            return Response(
                {"error": "Someone else changed this script", "code": "conflict", "script": team_script(script)},
                status=status.HTTP_409_CONFLICT,
            )
        except ScriptError as exc:
            return _bad(exc)
        # as of the save: a teammate's that lands while this answers is newer
        return Response(team_script(script, loaded_at=script.updated_at))

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def delete(self, request, slug, project_id, batch_id, script_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        script = self._script(project_id, batch_id, script_id)
        if script is None:
            return Response({"error": "Script not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            delete_script(script)
        except ScriptError as exc:
            return _bad(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ZilScriptBatchSendEndpoint(BaseAPIView):
    """POST {scripts: [ids], seen: {id: loaded_at}, window} → send those that are ready to the brand's clients
    (one email). Answers the batch with how many went (`sent`) and how many stayed, by reason: `to_fix` (the
    client still has something waiting on them), `changed` (their text changed after `seen`), `missing`
    (incomplete), `already` (the client has that same text) and `unapproved` (who approves the brand's scripts
    didn't approve it)."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batch = _batch(project_id, batch_id)
        if batch is None:
            return Response({"error": "Batch not found"}, status=status.HTTP_404_NOT_FOUND)
        ids = request.data.get("scripts")
        if not isinstance(ids, list):
            return Response({"scripts": "A list of script ids"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            seen = request.data.get("seen")
            sent, stayed = send_scripts(
                batch,
                ids,
                request.user,
                seen if isinstance(seen, dict) else None,
                str(request.data.get("window") or "")[:64],
            )
        except ScriptError as exc:
            return _bad(exc)
        return Response({**team_batch(batch), "sent": sent, **stayed})


class ZilScriptBatchReviewEndpoint(BaseAPIView):
    """POST {scripts: [ids], straight?} → hand them over for the review inside the team (`straight`: to who
    approves, without the agent). Answers the batch with how many went (`asked`)."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batch = _batch(project_id, batch_id)
        if batch is None:
            return Response({"error": "Batch not found"}, status=status.HTTP_404_NOT_FOUND)
        ids = request.data.get("scripts")
        if not isinstance(ids, list):
            return Response({"scripts": "A list of script ids"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            asked = ask_review(batch, ids, request.user, request.data.get("straight") is True)
        except ScriptError as exc:
            return _bad(exc)
        return Response({**team_batch(batch), "asked": asked})


class ZilScriptReviewEndpoint(BaseAPIView):
    """POST {answer: "approved" | "returned", loaded_at, window} → the answer of the person who approves the
    brand's scripts. Answers the batch."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id, script_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batch = _batch(project_id, batch_id)
        script = ZilScript.objects.filter(batch=batch, pk=script_id, issue__deleted_at__isnull=True).first()
        if batch is None or script is None:
            return Response({"error": "Script not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            answer_review(script, request.data, request.user)
        except ScriptConflict:
            return Response(
                {"error": "Someone else changed this script", "code": "conflict"}, status=status.HTTP_409_CONFLICT
            )
        except ScriptError as exc:
            return _bad(exc)
        return Response(team_batch(batch))


class ZilScriptBatchShootEndpoint(BaseAPIView):
    """POST → "Armar tanda": the batch's tanda takes the posts of its approved scripts (made the first
    time). Answers the batch, with its tanda."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        batch = _batch(project_id, batch_id)
        if batch is None:
            return Response({"error": "Batch not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            shoot_from_batch(batch, request.user)
        except ShootError as exc:
            return Response({"error": str(exc), "code": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(team_batch(batch))


class ZilScriptVersionsEndpoint(BaseAPIView):
    """GET → the script's history, newest first: the copies sent to the client (v1, v2…, with what the
    client asked for) and the team's stretches of work, each with its author and text.
    POST {version} → put that copy back as the text being edited (the current one stays in the history)."""

    def _script(self, project_id, batch_id, script_id):
        return (
            ZilScript.objects.filter(
                project_id=project_id, batch_id=batch_id, pk=script_id, issue__deleted_at__isnull=True
            )
            .select_related("issue", "batch", "project__workspace")
            .first()
        )

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, batch_id, script_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        script = self._script(project_id, batch_id, script_id)
        if script is None:
            return Response({"error": "Script not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"versions": history(script)})

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id, script_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        script = self._script(project_id, batch_id, script_id)
        if script is None:
            return Response({"error": "Script not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            restore_version(script, request.data.get("version"), request.user, request.data.get("window"))
        except ScriptError as exc:
            return _bad(exc)
        # as of the save: a teammate's that lands while this answers is newer
        return Response(team_script(script, loaded_at=script.updated_at))


class ZilScriptCommentsEndpoint(BaseAPIView):
    """The comments beside the script, internal to the team. Each call answers {comments}: all of them.
    POST {id, text, quote} → comment a passage; POST {id, text, parent} → reply to a comment.
    PATCH <comment> {resolved: true, quote} → it is taken care of, and how the passage reads now;
    {resolved: false} → open again."""

    def _script(self, slug, project_id, batch_id, script_id):
        if brand_mapping(slug, project_id) is None:
            return None
        return ZilScript.objects.filter(
            project_id=project_id, batch_id=batch_id, pk=script_id, issue__deleted_at__isnull=True
        ).first()

    def _answer(self, script, change):
        if script is None:
            return Response({"error": "Script not found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            change(script)
        except ScriptError as exc:
            return _bad(exc)
        return Response({"comments": comments_of([script]).get(script.id, [])})

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, batch_id, script_id):
        script = self._script(slug, project_id, batch_id, script_id)
        return self._answer(script, lambda it: add_comment(it, request.data, request.user))

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id, batch_id, script_id, comment_id):
        script = self._script(slug, project_id, batch_id, script_id)
        return self._answer(script, lambda it: settle_comment(it, comment_id, request.data, request.user))


class ZilScriptImportTemplateEndpoint(BaseAPIView):
    """GET → the instructions the team gives Claude: Ops' template, with this brand's options."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return _not_brand()
        name = re.sub(r"[^A-Za-z0-9]+", "-", mapping.project.name).strip("-").lower() or "marca"
        return Response({"text": template_text(mapping.project), "filename": f"guiones-{name}.md"})


class ZilScriptImportEndpoint(BaseAPIView):
    """POST {text} or a multipart `file` (.docx, .pdf, .txt, .md) → the import: done at once for Ops'
    template, else "working" while Claude sorts it (GET it by id until it's done). A file with text
    answers it as `text`, so the person keeps it whatever happens next.
    POST {text, plain: true} → done at once without Claude: each script with its text as it is."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id):
        mapping = brand_mapping(slug, project_id)
        if mapping is None:
            return _not_brand()
        upload = request.FILES.get("file")
        text = request.data.get("text") if upload is None else None
        if upload is None and not isinstance(text, str):
            return Response({"error": "Paste the document or upload a file", "code": "empty"}, status=400)
        try:
            job = start_import(
                mapping.project, request.user, text=text, upload=upload, plain=request.data.get("plain") is True
            )
        except ImportError_ as exc:
            return Response({"error": "Can't import this document", "code": exc.code}, status=400)
        read = {"text": job["read"]} if job.get("read") else {}
        return Response({**public(job), **read}, status=status.HTTP_201_CREATED)


class ZilScriptImportDetailEndpoint(BaseAPIView):
    """GET → where the import stands (only the person who started it, in this project)."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id, import_id):
        if brand_mapping(slug, project_id) is None:
            return _not_brand()
        job = load_job(import_id)
        if job is None or job["project_id"] != str(project_id) or job["user_id"] != str(request.user.id):
            return Response({"error": "Import not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(public(job))


class VideoCoverEndpoint(BaseAPIView):
    """GET ?url=<TikTok video> → {thumbnail_url}: the cover a reference card shows (any signed-in
    person, team or client; TikTok's own oEmbed no longer sends it)."""

    def get(self, request):
        return Response({"thumbnail_url": video_cover(request.query_params.get("url"))})
