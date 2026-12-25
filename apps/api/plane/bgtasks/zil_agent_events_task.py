# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Wake Zil AI agents (ZIL_AGENT bots) when a person mentions or assigns them, or a script needs them.

`dispatch_zil_agent_events` runs inside the `issue_activity` Celery task, after
the activity rows are saved. It detects *new* agent mentions (issue description
or comment) and *newly added* agent assignees, and queues one
`deliver_zil_agent_event` per (event, agent), which POSTs to the Zil Workspace
at {ZIL_BASE_URL}/api/agent/ai-agents/ops-events with X-Zil-Service-Key.
`dispatch_script_review` (a client reviewed scripts), `dispatch_script_reply` (a person answered an
agent, or named it, beside a script) and `dispatch_script_check` (the team wants scripts read before the client
gets them) do the same from the scripts, for the agents on that brand.
Actions performed by an agent bot are ignored so agents never wake each other.
"""

# Python imports
import logging
import os

# Third party imports
import requests
from bs4 import BeautifulSoup
from celery import shared_task

# Django imports
from django.conf import settings

# Module imports
from plane.bgtasks.notification_task import extract_comment_mentions, extract_mentions
from plane.db.models import Issue, User, ZilScriptComment
from plane.utils.exception_logger import log_exception
from plane.utils.uuid import is_valid_uuid
from plane.utils.zil_agents import is_agent, names_agent, project_agents

logger = logging.getLogger("plane.worker")

OPS_EVENTS_PATH = "/api/agent/ai-agents/ops-events"
MAX_TEXT_CHARS = 8000
DELIVERY_TIMEOUT_SECONDS = 10

_ISSUE_TYPES = ("issue.activity.created", "issue.activity.updated")
_COMMENT_TYPES = ("comment.activity.created", "comment.activity.updated")


def _zil_config():
    base = os.environ.get("ZIL_BASE_URL", "").rstrip("/")
    secret = os.environ.get("ZIL_SERVICE_SECRET", "")
    return (base, secret) if base and secret else (None, None)


def _html_to_text(html, names):
    """Plain text of an editor HTML value; user mentions become `@Name`."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("mention-component"):
        if tag.get("entity_name") == "user_mention":
            name = names.get(str(tag.get("entity_identifier")), "")
            tag.replace_with(f"@{name}" if name else "")
    return soup.get_text(" ", strip=True)[:MAX_TEXT_CHARS]


def _new_comment_mentions(new_html, old_html):
    old = set(extract_comment_mentions(old_html)) if old_html else set()
    return [m for m in extract_comment_mentions(new_html) if m not in old]


def _event(kind, source_id, agent, actor, issue, text, url, comment_id=None, **extra):
    """An ops-event as Zil Workspace reads it. `source_id` makes eventId unique per change."""
    return {
        "eventId": f"ops:{kind}:{source_id}:{agent.id}",
        "kind": kind,
        "agentEmail": agent.email,
        "actor": {"name": actor.display_name or actor.first_name or actor.email, "email": actor.email},
        "workspaceSlug": issue.workspace.slug,
        "projectId": str(issue.project_id),
        "projectIdentifier": issue.project.identifier,
        "issueId": str(issue.id),
        "issueSequence": issue.sequence_id,
        "issueName": issue.name,
        "commentId": str(comment_id) if comment_id else None,
        "text": text,
        "url": url,
        **extra,
    }


def dispatch_zil_agent_events(
    type, requested_data, current_instance, issue_id, project_id, actor_id, epoch, issue_activities, origin=None
):
    """Queue an ops-event for each agent newly mentioned/assigned by a non-agent actor."""
    if type not in _ISSUE_TYPES + _COMMENT_TYPES or not issue_id:
        return
    if not all(_zil_config()):
        return
    actor = User.objects.filter(pk=actor_id).first()
    if actor is None or is_agent(actor):
        return

    # (kind, agent_id, source_id, comment_id, html) — source_id makes eventId unique per change.
    candidates = []
    if type in _ISSUE_TYPES:
        previous = set(extract_mentions(current_instance))
        for agent_id in extract_mentions(requested_data):
            if agent_id not in previous:
                candidates.append(("mention", agent_id, f"issue:{issue_id}:{epoch}", None, None))
        for activity in issue_activities:
            if activity.field == "assignees" and activity.verb == "updated" and activity.new_identifier:
                candidates.append(("assigned", str(activity.new_identifier), f"activity:{activity.id}", None, None))
    else:
        for activity in issue_activities:
            if activity.field != "comment" or activity.verb not in ("created", "updated"):
                continue
            for agent_id in _new_comment_mentions(activity.new_value, activity.old_value):
                candidates.append(
                    (
                        "mention",
                        agent_id,
                        f"comment:{activity.issue_comment_id}:{activity.id}",
                        activity.issue_comment_id,
                        activity.new_value,
                    )
                )

    agent_ids = {c[1] for c in candidates if is_valid_uuid(c[1])}
    if not agent_ids:
        return
    agents = {str(u.id): u for u in project_agents(project_id).filter(pk__in=agent_ids)}
    if not agents:
        return

    issue = Issue.objects.select_related("project", "workspace").filter(pk=issue_id).first()
    if issue is None:
        return

    def mention_names(html):
        ids = [i for i in extract_comment_mentions(html) if is_valid_uuid(i)] if html else []
        return {str(u.id): u.display_name for u in User.objects.filter(pk__in=ids)}

    description_html = issue.description_html or ""
    description_text = _html_to_text(description_html, mention_names(description_html))
    web_base = (settings.WEB_URL or settings.APP_BASE_URL or origin or "").rstrip("/")
    issue_url = f"{web_base}/{issue.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}"

    for kind, agent_id, source_id, comment_id, html in candidates:
        agent = agents.get(agent_id)
        if agent is None:
            continue
        text = _html_to_text(html, mention_names(html)) if html is not None else description_text
        deliver_zil_agent_event.delay(
            _event(kind, source_id, agent, actor, issue, text, issue_url, comment_id=comment_id)
        )


def _script_issue(script):
    return Issue.objects.select_related("project", "workspace").get(pk=script.issue_id)


def _script_event(kind, source_id, agent, actor, script, issue, text, comment_id=None):
    from plane.utils.zil_scripts import script_title, scripts_url

    return _event(
        kind,
        source_id,
        agent,
        actor,
        issue,
        text if len(text) <= MAX_TEXT_CHARS else f"{text[: MAX_TEXT_CHARS - 1]}…",
        scripts_url(issue.project, script),
        scriptId=str(script.id),
        scriptTitle=script_title(script),
        scriptCommentId=str(comment_id) if comment_id else None,
    )


def dispatch_script_review(author, script, version_id, text):
    """A client sent a review with something to read: one event per agent on the brand for the whole of it.
    `script` is the first that needs work and `version_id` its copy they reviewed, which is reviewed once."""
    if not text or not all(_zil_config()) or is_agent(author):
        return
    agents = list(project_agents(script.project_id))
    if not agents:
        return
    issue = _script_issue(script)
    for agent in agents:
        deliver_zil_agent_event.delay(
            _script_event("script_review", f"version:{version_id}", agent, author, script, issue, text)
        )


def dispatch_script_reply(comment):
    """A person answered on a thread where an agent wrote, or named one in a comment beside a script."""
    author = comment.author
    if author is None or comment.from_client or is_agent(author) or not all(_zil_config()):
        return
    script = comment.script
    agents = list(project_agents(script.project_id))
    if not agents:
        return
    thread = set()
    if comment.parent_id:
        thread = {
            comment.parent.author_id,
            *ZilScriptComment.objects.filter(parent_id=comment.parent_id).values_list("author_id", flat=True),
        }
    issue = _script_issue(script)
    for agent in agents:
        if agent.id in thread or names_agent(agent, comment.text):
            deliver_zil_agent_event.delay(
                _script_event(
                    "script_reply",
                    f"comment:{comment.id}",
                    agent,
                    author,
                    script,
                    issue,
                    comment.text,
                    comment_id=comment.id,
                )
            )


def dispatch_script_check(author, batch, scripts, agent, asked):
    """The team handed these scripts to the agent to read before the client does: one event for all of them."""
    from plane.utils.zil_scripts import script_title

    if not scripts or not all(_zil_config()):
        return
    text = "\n".join([f"«{batch.title}»", *(f"{script.code} · {script_title(script)}" for script in scripts)])
    deliver_zil_agent_event.delay(
        _script_event("script_check", f"check:{asked}", agent, author, scripts[0], _script_issue(scripts[0]), text)
    )


@shared_task(bind=True, max_retries=4)
def deliver_zil_agent_event(self, payload):
    """POST one ops-event to the Zil Workspace; 5xx/429/network errors are retried, then logged."""
    base, secret = _zil_config()
    if not base:
        return
    try:
        resp = requests.post(
            f"{base}{OPS_EVENTS_PATH}",
            json=payload,
            headers={"X-Zil-Service-Key": secret},
            timeout=DELIVERY_TIMEOUT_SECONDS,
        )
        if resp.status_code >= 500 or resp.status_code == 429:
            raise requests.HTTPError(f"ops-event {payload.get('eventId')} got HTTP {resp.status_code}")
        if resp.status_code >= 400:
            logger.warning("Zil ops-event %s rejected: HTTP %s", payload.get("eventId"), resp.status_code)
    except requests.RequestException as e:
        if self.request.retries >= self.max_retries:
            logger.error("Zil ops-event %s dropped after %s retries: %s", payload.get("eventId"), self.max_retries, e)
            log_exception(e, warning=True)
            return
        raise self.retry(exc=e, countdown=30 * (2**self.request.retries))
