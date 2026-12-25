# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# ruff: noqa: F811 (the fixtures imported from the scripts tests are the arguments)
"""On a brand's project an agent writes nothing through the public API but internal comments (its client reads
what comes out of there). People, and agents on any other project, write as always."""

import re
import uuid
from unittest import mock

import pytest
from django.urls import URLResolver

from plane.api.urls import urlpatterns
from plane.db.models import (
    FileAsset,
    Issue,
    IssueComment,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.tests.contract.app.test_zil_brand_knowledge import bruno, with_key  # noqa: F401
from plane.tests.contract.app.test_zil_scripts import activities, emails, kfc, service_key  # noqa: F401

WRITES = ("post", "put", "patch", "delete")
# they write on no project (the agent's own picture and notes, a new project, the workspace's invitations)
NO_PROJECT = (
    "assets/user-assets/",
    "workspaces/<slug>/invitations",
    "workspaces/<slug>/stickies",
)
# they name the project, or something of it, in the body or by the asset
NAMED = {"workspaces/<slug>/assets/", "workspaces/<slug>/assets/<asset_id>/"}
COMMENTS = re.compile(r"/(issues|work-items)/<issue_id>/comments/(<pk>/)?$")


def routes(patterns=urlpatterns, before=""):
    """(route, method) of every write of the public API."""
    for item in patterns:
        route = before + re.sub(r"\(\?P<(\w+)>[^)]*\)", r"<\1>", str(item.pattern)).replace("^", "").replace("$", "")
        route = re.sub(r"<\w+:(\w+)>", r"<\1>", route)
        if isinstance(item, URLResolver):
            yield from routes(item.url_patterns, route)
            continue
        view = item.callback
        allowed = getattr(view, "actions", None) or view.view_initkwargs.get("http_method_names") or WRITES
        for method in WRITES:
            if method in allowed and hasattr(view.cls, (getattr(view, "actions", None) or {}).get(method, method)):
                yield route, method


@pytest.fixture(autouse=True)
def no_rate_limit():
    with (
        mock.patch("plane.api.rate_limit.ApiAuthRateThrottle.allow_request", return_value=True),
        mock.patch("plane.api.rate_limit.ApiKeyRateThrottle.allow_request", return_value=True),
    ):
        yield


@pytest.fixture
def post_of_kfc(kfc):
    state = State.objects.filter(project=kfc.project).first()
    return Issue.objects.create(name="Post", project=kfc.project, state=state)


@pytest.fixture
def elsewhere(workspace, bruno, create_user):
    """A project that is no brand's, with the agent on it."""
    project = Project.objects.create(name="Interno", identifier="INT", workspace=workspace)
    for user, role in ((bruno, 15), (create_user, 20)):
        ProjectMember.objects.create(project=project, member=user, role=role)
    State.objects.create(name="Todo", project=project, group="unstarted", default=True)
    return project


def url(project, path=""):
    return f"/api/v1/workspaces/{project.workspace.slug}/projects/{project.id}/{path}"


def refused(response):
    assert response.status_code == 403 and response.data["code"] == "agent_on_brand", response.data
    assert "brand" in response.data["error"]


@pytest.mark.contract
@pytest.mark.django_db
class TestAgentOnBrand:
    def test_every_write_is_closed_unless_it_was_opened(self, workspace, kfc, bruno, post_of_kfc):
        # with the most a role gives, so it is never the role that refuses
        ProjectMember.objects.filter(member=bruno).update(role=20)
        WorkspaceMember.objects.filter(member=bruno).update(role=20)
        asset = FileAsset.objects.create(
            workspace=workspace, project=kfc.project, asset="x", size=1, attributes={}, created_by=bruno
        )
        ids = {"slug": workspace.slug, "project_id": kfc.project_id, "issue_id": post_of_kfc.id, "asset_id": asset.id}
        agent, closed = with_key(bruno), 0
        for route, method in routes():
            if "<project_id>" not in route and route != "workspaces/<slug>/projects/<pk>/" and route not in NAMED:
                # a new route without the project in its address has to be looked at
                assert route.startswith(NO_PROJECT) or route == "workspaces/<slug>/projects/", route
                continue
            if "/zil-brand/" in route or (COMMENTS.search(route) and method in ("post", "patch")):
                continue
            here = {**ids, "pk": kfc.project_id if route.endswith("projects/<pk>/") else uuid.uuid4()}
            address = re.sub(r"<(\w+)>", lambda found: str(here.get(found[1]) or uuid.uuid4()), route)
            response = getattr(agent, method)(f"/api/v1/{address}", {"project_id": str(kfc.project_id)}, format="json")
            assert response.status_code == 403, (route, method, response.data)
            assert response.data["code"] == "agent_on_brand", (route, method)
            closed += 1
        assert closed > 50
        post_of_kfc.refresh_from_db()
        assert post_of_kfc.name == "Post" and FileAsset.objects.count() == 1

    def test_it_reads_and_writes_internal_comments_and_edits_its_own(self, kfc, bruno, post_of_kfc, create_user):
        ProjectMember.objects.filter(member=bruno).update(role=20)
        agent, comments = with_key(bruno), url(kfc.project, f"work-items/{post_of_kfc.id}/comments/")
        assert agent.get(url(kfc.project, "work-items/")).status_code == 200
        made = agent.post(comments, {"comment_html": "<p>Ojo</p>"}, format="json")
        assert made.status_code == 201 and made.data["access"] == "INTERNAL"
        assert agent.post(comments, {"comment_html": "x", "access": "INTERNAL"}, format="json").status_code == 201
        for access in ("EXTERNAL", "external", None, ["EXTERNAL"]):
            refused(agent.post(comments, {"comment_html": "<p>Hola</p>", "access": access}, format="json"))
        refused(agent.post(comments, {"comment_html": "<p>Hola</p>", "access": "EXTERNAL"}))

        own = f"{comments}{made.data['id']}/"
        assert agent.patch(own, {"comment_html": "<p>Mejor</p>"}, format="json").status_code == 200
        refused(agent.patch(own, {"access": "EXTERNAL"}, format="json"))
        refused(agent.delete(own))
        kept = IssueComment.objects.get(pk=made.data["id"])
        assert (kept.access, kept.comment_html) == ("INTERNAL", "<p>Mejor</p>")

        theirs = with_key(create_user).post(comments, {"comment_html": "<p>De otro</p>"}, format="json").data["id"]
        refused(agent.patch(f"{comments}{theirs}/", {"comment_html": "<p>x</p>"}, format="json"))
        # one the client already reads isn't rewritten, though it is its own
        IssueComment.objects.filter(pk=made.data["id"]).update(access="EXTERNAL")
        refused(agent.patch(own, {"comment_html": "<p>x</p>"}, format="json"))

    def test_nor_does_it_reach_a_brand_from_another_project(self, kfc, bruno, elsewhere, post_of_kfc):
        agent, item = with_key(bruno), Issue.objects.create(name="Tarea", project=elsewhere)
        path = url(elsewhere, f"work-items/{item.id}/")
        body = {"relation_type": "blocking", "issues": [str(post_of_kfc.id)]}
        refused(agent.post(f"{path}relations/", body, format="json"))
        refused(agent.post(f"{path}relations/", body, format="multipart"))
        # what isn't an id is the route's to refuse
        assert agent.patch(path, {"parent": ["x"], "project_id": ["x"]}, format="json").status_code == 400
        refused(agent.patch(path, {"parent": str(post_of_kfc.id)}, format="json"))

    def test_on_another_project_it_writes_as_always(self, bruno, elsewhere):
        agent = with_key(bruno)
        made = agent.post(url(elsewhere, "work-items/"), {"name": "Tarea"}, format="json")
        assert made.status_code == 201, made.data
        path = url(elsewhere, f"work-items/{made.data['id']}/")
        assert agent.patch(path, {"name": "Otra"}, format="json").status_code == 200
        said = agent.post(f"{path}comments/", {"comment_html": "<p>x</p>", "access": "EXTERNAL"}, format="json")
        assert said.status_code == 201 and said.data["access"] == "EXTERNAL"
        assert agent.delete(f"{path}comments/{said.data['id']}/").status_code == 204

    def test_people_write_on_the_brand_as_always(self, kfc, post_of_kfc):
        person = with_key(User.objects.get(email="cm@zil.test"))
        path = url(kfc.project, f"work-items/{post_of_kfc.id}/")
        assert person.patch(path, {"name": "Otro"}, format="json").status_code == 200
        said = person.post(f"{path}comments/", {"comment_html": "<p>x</p>", "access": "EXTERNAL"}, format="json")
        assert said.status_code == 201 and said.data["access"] == "EXTERNAL"
