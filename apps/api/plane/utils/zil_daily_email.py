# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The morning email: a person's tasks of the day, what was left pending, the posts that go out and what
happened since the last one in the work items they follow.

It is the only email of all that. There used to be one per work item every five minutes, a hundred and
fifty a day for a dozen people, and nobody could read them. Only a mention doesn't wait for the morning:
it is somebody asking for that person, and the one people did open.
"""

# Python imports
import re
from collections import Counter, defaultdict

# Third party imports
from bs4 import BeautifulSoup

# Django imports
from django.conf import settings

# Module imports
from plane.db.models import Issue, User, UserNotificationPreference
from plane.utils.agent_pipeline import notify
from plane.utils.zil_client_portal import SCHEDULED_STATE

# the rest is in Ops, one click away
MAX_ATTENTION = 8
MAX_TASKS = 10
MAX_NEWS = 10
EXCERPT = 160
WHERE_TO_CHOOSE = "Qué te llega por mail se elige en Ops, en Configuración › Notificaciones."

# what is told first, when not everything fits
MENTION, COMMENT, ASSIGNED, STATE, OTHER = range(5)

CHANGED = {
    "name": "el nombre",
    "target_date": "la fecha",
    "start_date": "la fecha de inicio",
    "priority": "la prioridad",
    "labels": "las etiquetas",
    "assignees": "los asignados",
    "link": "los enlaces",
    "attachment": "los archivos",
    "parent": "el elemento padre",
    "cycles": "el ciclo",
    "modules": "el módulo",
}


# ---------------------------------------------------------------------------
# The tasks
# ---------------------------------------------------------------------------


def _tasks(user):
    """What is theirs to do, in the projects they are still in. A scheduled post is only waiting to go out."""
    return (
        Issue.issue_objects.filter(
            pk__in=Issue.objects.filter(issue_assignee__assignee=user, issue_assignee__deleted_at__isnull=True).values(
                "pk"
            ),
            project_id__in=user.member_project.filter(is_active=True).values("project_id"),
        )
        .exclude(state__group__in=("completed", "cancelled"))
        .exclude(state__name=SCHEDULED_STATE)
        .select_related("project", "workspace", "state")
    )


def _cut(lines, most, where=""):
    if len(lines) <= most:
        return lines
    return [*lines[:most], f"• y {len(lines) - most} más {where}".rstrip()]


def _title(issue):
    return f"{issue.project.identifier}-{issue.sequence_id} {' '.join(issue.name.split())}"


def _heading(text):
    # Zil's relay only carries text: capitals are what tells a heading from its lines
    return text.upper()


def _task_lines(heading, tasks, late=False):
    if not tasks:
        return []
    lines = []
    for issue in tasks:
        parts = [_title(issue), issue.project.name, issue.state.name if issue.state else ""]
        if late:
            parts.append(f"era para el {issue.target_date:%d/%m}")
        lines.append(f"• {' · '.join(part for part in parts if part)}")
    return [_heading(f"{heading} ({len(tasks)})"), *_cut(lines, MAX_TASKS)]


# ---------------------------------------------------------------------------
# The news
# ---------------------------------------------------------------------------


def _name(user):
    return (user.display_name or user.first_name or user.email).strip()


def _short(text):
    # joining the pieces of a text leaves a space before its commas
    text = re.sub(r" ([,.;:!?)])", r"\1", " ".join(text.split()))
    return text if len(text) <= EXCERPT else f"{text[:EXCERPT].rstrip()}…"


def _said(html, names, around=None):
    """What a comment says, with its mentions by name. `around` (a user id): only the block that
    mentions them, since a mention in a description comes with the whole description."""
    if not html or html == "None":
        return ""
    soup = BeautifulSoup(html, "html.parser")
    block = soup
    for mention in soup.find_all("mention-component"):
        who = mention.get("entity_identifier")
        if around and who == around:
            block = mention.parent
            around = None
        mention.replace_with(f"@{names.get(who, 'alguien')}")
    return _short(block.get_text(" "))


def _and(words):
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} y {words[-1]}"


def _news_of(logs, receiver_id, names):
    """What happened in one item, as (how much it matters, sentence). What ended as it was isn't told."""
    found, state, changed = [], None, defaultdict(list)
    for log in logs:
        activity = (log.data or {}).get("issue_activity") or {}
        field, verb = activity.get("field"), activity.get("verb")
        who = names.get(str(log.triggered_by_id), "Alguien")
        if field == "state":
            state = (who, state[1] if state else activity.get("old_value"), activity.get("new_value"))
        elif field == "mention":
            said = _said(activity.get("new_value"), names, around=receiver_id)
            found.append((MENTION, f"{who} te mencionó: «{said}»" if said else f"{who} te mencionó"))
        elif field == "comment":
            said = _said(activity.get("new_value"), names)
            if verb != "deleted" and said:
                what = "editó su comentario" if verb == "updated" else "comentó"
                found.append((COMMENT, f"{who} {what}: «{said}»"))
        elif field == "assignees" and activity.get("new_identifier") == receiver_id:
            found.append((ASSIGNED, f"{who} te lo asignó"))
        else:
            what = CHANGED.get(field, "otros datos")
            if what not in changed[who]:
                changed[who].append(what)
    if state and state[1] != state[2]:
        found.append((STATE, f"{state[0]} lo pasó de «{state[1]}» a «{state[2]}»"))
    found += [(OTHER, f"{who} cambió {_and(what)}") for who, what in changed.items()]
    # the same thing twice is one piece of news
    return list(dict.fromkeys(found))


def _names(logs):
    ids = {str(log.triggered_by_id) for log in logs}
    for log in logs:
        value = ((log.data or {}).get("issue_activity") or {}).get("new_value") or ""
        if "<mention-component" in value:
            soup = BeautifulSoup(value, "html.parser")
            ids |= {mention.get("entity_identifier") for mention in soup.find_all("mention-component")}
    return {str(user.id): _name(user) for user in User.objects.filter(pk__in=ids - {None, ""})}


def _news(user, logs):
    """[(item, sentences)] of what happened, what matters most first. An item somebody deleted since is
    no news any more."""
    names = _names(logs)
    by_issue = defaultdict(list)
    for log in logs:
        by_issue[log.entity_identifier].append(log)
    issues = Issue.objects.filter(pk__in=by_issue).select_related("project", "workspace").in_bulk()
    news = []
    for issue_id, of_issue in by_issue.items():
        if issue_id in issues and (found := _news_of(of_issue, str(user.id), names)):
            news.append((min(rank for rank, _ in found), issues[issue_id], [line for _, line in found]))
    news.sort(key=lambda row: row[0])
    return [(issue, lines) for _, issue, lines in news]


def _news_lines(news):
    """A line per item, and only one for the items of a project where the same happened: somebody
    assigning twenty posts is one piece of news."""
    same = defaultdict(list)
    for issue, said in news:
        same[(issue.project_id, *said)].append(issue)
    lines = []
    for (_, *said), issues in same.items():
        what = f"{'. '.join(said)}."
        if len(issues) > 2:
            codes = [f"{issue.project.identifier}-{issue.sequence_id}" for issue in issues]
            which = _and(codes) if len(codes) < 5 else f"{', '.join(codes[:3])} y {len(codes) - 3} más"
            lines.append(f"• {issues[0].project.name}, {len(issues)} elementos ({which}): {what}")
        else:
            lines += [f"• {_title(issue)}: {what}" for issue in issues]
    return _cut(lines, MAX_NEWS, "en tus notificaciones")


# ---------------------------------------------------------------------------
# The email
# ---------------------------------------------------------------------------


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _web(path):
    return f"{(settings.WEB_URL or '').rstrip('/')}/{path}"


def compose_mentions(user, logs):
    """(subject, paragraphs, button, link) of who just mentioned a person, or None if it was deleted since."""
    news = _news(user, logs)
    if not news:
        return None
    slug = news[0][0].workspace.slug
    if len(news) > 1:
        lines = _news_lines(news)
        subject = f"Te mencionaron en {len(news)} elementos"
        button, link = "Ver mis notificaciones", _web(f"{slug}/notifications/")
    else:
        ((issue, said),) = news
        lines = [f"{'. '.join(said)}."]
        subject = f"Te mencionaron en {_title(issue)}"
        button, link = "Abrir", _web(f"{slug}/browse/{issue.project.identifier}-{issue.sequence_id}/")
    return subject, [notify.greeting(user), *lines, WHERE_TO_CHOOSE], button, link


def compose(user, today, logs, posts=None):
    """(subject, paragraphs, button, link) of a person's morning, or None when there is nothing to tell.

    `posts`: their brands' posts of the day, from zil_publications.day_of_each."""
    preference = UserNotificationPreference.objects.filter(user=user, workspace=None, project=None).first()
    due, late = [], []
    if preference is not None and preference.assigned:
        due = list(_tasks(user).filter(target_date=today).order_by("target_time", "name"))
        late = list(_tasks(user).filter(target_date__lt=today).order_by("-target_date", "name"))
    news = _news(user, logs)
    if not (due or late or news or posts):
        return None

    attention = posts["attention"] if posts else []
    paragraphs = [
        notify.greeting(user),
        *([_heading("Necesita atención"), *_cut(attention, MAX_ATTENTION, "en tus marcas")] if attention else []),
        *_task_lines("Para hoy", due),
        *_task_lines("Quedó pendiente", late, late=True),
        *([_heading(posts["title"]), *posts["lines"]] if posts and posts["lines"] else []),
        *([_heading(f"Novedades ({len(news)})"), *_news_lines(news)] if news else []),
        WHERE_TO_CHOOSE,
    ]
    counts = [
        _count(len(attention), "alerta", "alertas") if attention else "",
        _count(len(due), "para hoy", "para hoy") if due else "",
        _count(len(late), "pendiente", "pendientes") if late else "",
        _count(len(news), "novedad", "novedades") if news else "",
    ]
    summary = ", ".join(count for count in counts if count)
    subject = f"Tu día en Ops: {summary}" if summary else "Tu día en Ops"

    slugs = Counter(issue.workspace.slug for issue in due + late) or Counter(issue.workspace.slug for issue, _ in news)
    slug = slugs.most_common(1)[0][0] if slugs else posts["slug"]
    if due or late:
        return subject, paragraphs, "Ver mis tareas", _web(f"{slug}/profile/{user.id}/assigned/")
    if news:
        return subject, paragraphs, "Ver mis notificaciones", _web(f"{slug}/notifications/")
    return subject, paragraphs, "Ver mis marcas", _web(f"{slug}/my-brands/")
