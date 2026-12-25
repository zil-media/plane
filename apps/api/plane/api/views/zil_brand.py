# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A brand for the agent that keeps its knowledge (Bruno): what it reads of it and the little it writes.

Only on the brands it is an active member of. It writes knowledge (never over a person's), comments beside
a script and how far it read; it can't resolve, edit, approve or send anything, and nothing here is ever
the client's to see. The rules are in `plane.utils.zil_brand_knowledge`."""

from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.response import Response

from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE, allow_permission
from plane.app.views.project.zil_brand_knowledge import item_response, on_brand
from plane.utils.zil_brand_agent import (
    calendar_of,
    calls_of,
    comment_script,
    find_script,
    my_brands,
    news_of,
    script_detail,
    scripts_of,
)
from plane.utils.zil_brand_files import files_of, open_file
from plane.utils.zil_brand_knowledge import (
    add,
    correct,
    knowledge_of,
    moment,
    move_pass,
    pass_json,
    replace,
    retire,
)
from plane.utils.zil_script_check import finish_reading, to_read
from plane.utils.zil_script_comments import comments_of
from plane.utils.zil_scripts import ScriptError


def _only_workspace(request):
    """The workspace this connection was granted for; None when it may use all of the person's."""
    return getattr(request, "api_key_only_workspace", None)


class AgentBrandAPIView(BaseAPIView):
    """What an agent may write of a brand: the rules on each thing are in the utils these call."""

    agent_brand_methods = ("POST", "PATCH")


class ApiZilBrandsEndpoint(BaseAPIView):
    """GET → the brands of the workspace the caller is on, and how much there is to read on each."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST], level="WORKSPACE")
    def get(self, request, slug):
        return Response(my_brands(slug, request.user, _only_workspace(request)))


class ApiBrandKnowledgeEndpoint(AgentBrandAPIView):
    """GET → what is known of the brand. POST {id, topic, text, fixed, side, said_by, said_on, quote, source,
    source_ref, source_label} → one more; the same id sent again answers with the one there is."""

    @on_brand
    def get(self, request, mapping):
        return Response(knowledge_of(mapping.zil_brand_id, request.user))

    @on_brand
    def post(self, request, mapping):
        row, created = add(mapping.zil_brand_id, request.data, request.user)
        return item_response(mapping, row, request.user, created)


class ApiBrandKnowledgeDetailEndpoint(AgentBrandAPIView):
    """PATCH {topic?, text?, fixed?} → corrects how it is written."""

    @on_brand
    def patch(self, request, mapping, pk):
        return item_response(mapping, correct(mapping.zil_brand_id, pk, request.data, request.user), request.user)


class ApiBrandKnowledgeReplaceEndpoint(AgentBrandAPIView):
    """POST, as a new one plus `reason?` → the new one, in place of this."""

    @on_brand
    def post(self, request, mapping, pk):
        row, created = replace(mapping.zil_brand_id, pk, request.data, request.user)
        return item_response(mapping, row, request.user, created)


class ApiBrandKnowledgeRetireEndpoint(AgentBrandAPIView):
    """POST {reason?} → it doesn't hold any more, and nothing takes its place."""

    @on_brand
    def post(self, request, mapping, pk):
        return item_response(mapping, retire(mapping.zil_brand_id, pk, request.data, request.user), request.user)


class ApiBrandScriptsEndpoint(AgentBrandAPIView):
    """GET ?scope=draft|open|history|all&updated_since=<iso> → {scripts}."""

    @on_brand
    def get(self, request, mapping):
        since = request.GET.get("updated_since")
        scripts = scripts_of(
            mapping.project,
            request.GET.get("scope") or "all",
            moment(since, "updated_since") if since else None,
        )
        return Response({"scripts": scripts})


def _no_script():
    return Response({"error": "Script not found", "code": "script_missing"}, status=status.HTTP_404_NOT_FOUND)


class ApiBrandScriptEndpoint(AgentBrandAPIView):
    """GET → the script as people read it, with its comments and its versions."""

    @on_brand
    def get(self, request, mapping, script_id):
        script = find_script(mapping.project, script_id)
        return _no_script() if script is None else Response(script_detail(script))


class ApiBrandScriptCommentsEndpoint(AgentBrandAPIView):
    """POST {id, quote, nth?, text, knowledge?, suggestion?} → a comment beside that passage, for the team; or
    {id, parent, text} → a reply. Answers {comments}: all of the script's."""

    @on_brand
    def post(self, request, mapping, script_id):
        script = find_script(mapping.project, script_id)
        if script is None:
            return _no_script()
        try:
            comment_script(script, mapping.zil_brand_id, request.data, request.user)
        except ScriptError as exc:
            return Response({"error": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"comments": comments_of([script]).get(script.id, [])}, status=status.HTTP_201_CREATED)


class ApiBrandReviewsEndpoint(AgentBrandAPIView):
    """GET → {scripts}: those the team handed to the caller to read before the client gets them."""

    @on_brand
    def get(self, request, mapping):
        return Response({"scripts": to_read(mapping.project, request.user, opening=True)})


class ApiBrandScriptReviewEndpoint(AgentBrandAPIView):
    """POST {standing?: [comment ids]} → the caller is done reading it → {went, approver, mail}."""

    @on_brand
    def post(self, request, mapping, script_id):
        script = find_script(mapping.project, script_id)
        if script is None:
            return _no_script()
        try:
            return Response(finish_reading(script, request.data, request.user))
        except ScriptError as exc:
            return Response({"error": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)


class ApiBrandCalendarEndpoint(AgentBrandAPIView):
    """GET ?month=YYYY-MM → {posts}: the posts of the month."""

    @on_brand
    def get(self, request, mapping):
        return Response({"posts": calendar_of(mapping.project, request.GET.get("month"))})


class ApiBrandCallsEndpoint(AgentBrandAPIView):
    """GET → {calls, unavailable}: the brand's calls, or that Workspace gave no answer."""

    @on_brand
    def get(self, request, mapping):
        return Response(calls_of(self.workspace_slug, mapping.zil_brand_id, request.user))


class ApiBrandFilesEndpoint(AgentBrandAPIView):
    """GET → {files, unavailable}: the files of the brand (its manual, its logo), or that Workspace gave no
    answer."""

    @on_brand
    def get(self, request, mapping):
        return Response(files_of(self.workspace_slug, mapping.zil_brand_id, request.user))


class ApiBrandFileEndpoint(AgentBrandAPIView):
    """GET → the file itself, a PDF or an image."""

    FAILED = {
        "unavailable": (status.HTTP_503_SERVICE_UNAVAILABLE, "The file can't be read now"),
        "missing": (status.HTTP_404_NOT_FOUND, "Not a file of this brand"),
        "no_access": (status.HTTP_422_UNPROCESSABLE_ENTITY, "Nobody on the brand's team can open it in Drive"),
        "not_readable": (status.HTTP_422_UNPROCESSABLE_ENTITY, "Only PDFs and images up to 60 MB are read"),
    }

    @on_brand
    def get(self, request, mapping, ref):
        chunks, kind = open_file(self.workspace_slug, mapping.zil_brand_id, request.user, ref)
        if chunks is None:
            code, message = self.FAILED[kind]
            return Response({"error": message, "code": f"file_{kind}"}, status=code)
        return StreamingHttpResponse(chunks, content_type=kind)


class ApiBrandNewsEndpoint(AgentBrandAPIView):
    """GET ?since=<iso> → what came in on the brand since then (by default, since it was last read). While
    `material_unavailable`, what clients said outside Ops is still to be read."""

    @on_brand
    def get(self, request, mapping):
        since = request.GET.get("since")
        return Response(
            news_of(
                self.workspace_slug,
                mapping.zil_brand_id,
                request.user,
                moment(since, "since") if since else None,
                _only_workspace(request),
            )
        )


class ApiBrandPassEndpoint(AgentBrandAPIView):
    """POST {read_until, note?} → how far the brand was read. It never goes back."""

    @on_brand
    def post(self, request, mapping):
        return Response(pass_json(move_pass(mapping.zil_brand_id, request.data, request.user)))
