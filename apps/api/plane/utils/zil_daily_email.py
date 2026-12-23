# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The morning email: a person's tasks of the day, what was left pending, the posts that go out and what
happened since the last one in the work items they follow.

It is the only email of all that. There used to be one per work item every five minutes, a hundred and
fifty a day for a dozen people, and nobody could read them. Only a mention doesn't wait for the morning:
it is somebody asking for that person, and the one people did open.

An email is a dict: `subject`, `button`, `link` and what LETTER names, the content in order. Zil draws it
(leads, services/opsLetter.js); as_text() is the same in plain text, for who doesn't get the drawing.
"""

# Python imports
import re
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from uuid import UUID

# Third party imports
from bs4 import BeautifulSoup

# Django imports
from django.conf import settings

# Module imports
from plane.db.models import Issue, IssueActivity, IssueAssignee, User, UserNotificationPreference
from plane.utils.agent_pipeline import notify
from plane.utils.zil_client_portal import SCHEDULED_STATE
from plane.utils.zil_publications import TZ

# the rest is in Ops, one click away
MAX_ATTENTION = 8
MAX_TASKS = 10
MAX_NEWS = 10
# of one item or brand
MAX_SAID = 5
MAX_ALERTS = 8
EXCERPT = 160
WHERE_TO_CHOOSE = "Qué te llega por mail se elige en Ops, en Configuración › Notificaciones."

LETTER = ("title", "intro", "numbers", "sections", "settings")

GREETINGS = (
    "Buen lunes",
    "Buen martes",
    "Buen miércoles",
    "Buen jueves",
    "Buen viernes",
    "Buen sábado",
    "Buen domingo",
)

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


def _projects(user):
    """The ones they can open: they are still in the project and in its workspace, which Zil takes them
    out of on its own."""
    return user.member_project.filter(
        is_active=True, workspace_id__in=user.member_workspace.filter(is_active=True).values("workspace_id")
    ).values("project_id")


def _assigned(user):
    """What they are assigned to, in the projects they are still in."""
    return Issue.issue_objects.filter(
        pk__in=Issue.objects.filter(issue_assignee__assignee=user, issue_assignee__deleted_at__isnull=True).values(
            "pk"
        ),
        project_id__in=_projects(user),
    )


def _tasks(user):
    """What is theirs to do. A scheduled post is only waiting to go out."""
    return (
        _assigned(user)
        .exclude(state__group__in=("completed", "cancelled"))
        .exclude(state__name=SCHEDULED_STATE)
        .select_related("project", "workspace", "state")
    )


def _web(path):
    return f"{(settings.WEB_URL or '').rstrip('/')}/{path}"


def _settings():
    """Where what arrives is chosen: the last line of the text, and the link at the foot of the drawing."""
    return {"text": "Elegir qué me llega por mail", "url": _web("settings/profile/notifications/")}


def _code(issue):
    return f"{issue.project.identifier}-{issue.sequence_id}"


def _name_of(issue):
    return " ".join(issue.name.split())


def _item(issue, lines):
    return {
        "title": _name_of(issue),
        "url": _web(f"{issue.workspace.slug}/browse/{_code(issue)}/"),
        "lines": lines,
    }


def _section(title, items, most=None, where="", compact=False):
    """As a list, to leave it out when there is nothing in it."""
    if not items:
        return []
    section = {"title": title, "items": items[:most], "compact": compact}
    if most and len(items) > most:
        section["more"] = f"y {len(items) - most} más {where}".rstrip()
    return [section]


def _task_items(tasks, late=False):
    items = []
    for issue in tasks:
        parts = [_code(issue), issue.project.name, issue.state.name if issue.state else ""]
        if late:
            parts.append(f"era para el {issue.target_date:%d/%m}")
        items.append(_item(issue, [" · ".join(part for part in parts if part)]))
    return items


def _closed_since_last(user, today):
    """How many of their tasks were finished since the last morning email, which on Mondays was Friday's."""
    since = datetime.combine(today - timedelta(days=3 if today.weekday() == 0 else 1), time.min, tzinfo=TZ)
    until = datetime.combine(today, time.min, tzinfo=TZ)
    return _assigned(user).filter(state__group="completed", completed_at__gte=since, completed_at__lt=until).count()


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
    mentions them, since a mention in a description comes with the whole description; nothing if none
    does, since a new item's comes with another of its fields."""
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
    if around:
        return ""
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
            if verb != "deleted":
                what = "editó su comentario" if verb == "updated" else "comentó"
                # one that is only an image says nothing to quote
                found.append((COMMENT, f"{who} {what}: «{said}»" if said else f"{who} {what}"))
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


def _uuids(values):
    """Those that are ids: what comes in through the API can bring anything."""
    ids = set()
    for value in values:
        try:
            ids.add(UUID(str(value)))
        except ValueError:
            continue
    return ids


def _names(logs):
    ids = {str(log.triggered_by_id) for log in logs}
    for log in logs:
        value = ((log.data or {}).get("issue_activity") or {}).get("new_value") or ""
        if "<mention-component" in value:
            soup = BeautifulSoup(value, "html.parser")
            ids |= {mention.get("entity_identifier") for mention in soup.find_all("mention-component")}
    return {str(user.id): _name(user) for user in User.objects.filter(pk__in=_uuids(ids))}


def _still_so(user, logs):
    """Without what was undone since: a comment somebody deleted, an item that isn't theirs any more."""

    def activity(log):
        return (log.data or {}).get("issue_activity") or {}

    deleted = IssueActivity.objects.filter(
        pk__in=_uuids(activity(log).get("id") for log in logs), issue_comment__deleted_at__isnull=False
    ).values_list("pk", flat=True)
    deleted = {str(pk) for pk in deleted}
    theirs = set(
        IssueAssignee.objects.filter(
            assignee=user, issue_id__in=[log.entity_identifier for log in logs if log.entity_identifier]
        ).values_list("issue_id", flat=True)
    )
    return [
        log
        for log in logs
        if activity(log).get("id") not in deleted
        and not (
            activity(log).get("field") == "assignees"
            and activity(log).get("new_identifier") == str(user.id)
            and log.entity_identifier not in theirs
        )
    ]


def _first_said(found):
    """The sentences of an item. When they are too many, the ones that matter most, the last ones first."""
    kept = sorted(range(len(found)), key=lambda at: (found[at][0], -at))[:MAX_SAID]
    lines = [found[at][1] for at in sorted(kept)]
    return lines if len(found) == len(kept) else [*lines, f"Y {len(found) - len(kept)} más"]


def _news(user, logs):
    """[(item, sentences)] of what happened, what matters most first. An item somebody deleted since, or
    that they can't open any more, is no news."""
    logs = _still_so(user, logs)
    names = _names(logs)
    by_issue = defaultdict(list)
    for log in logs:
        by_issue[log.entity_identifier].append(log)
    issues = (
        Issue.objects.filter(pk__in=by_issue, project_id__in=_projects(user))
        .select_related("project", "workspace")
        .in_bulk()
    )
    news = []
    for issue_id, of_issue in by_issue.items():
        if issue_id in issues and (found := _news_of(of_issue, str(user.id), names)):
            news.append((min(rank for rank, _ in found), issues[issue_id], _first_said(found)))
    news.sort(key=lambda row: row[0])
    return [(issue, lines) for _, issue, lines in news]


def _news_items(news):
    """One per item, and only one for the items of a project where the same happened: somebody assigning
    twenty posts is one piece of news."""
    same = defaultdict(list)
    for issue, said in news:
        same[(issue.project_id, *said)].append(issue)
    items = []
    for (_, *said), issues in same.items():
        what = f"{'. '.join(said)}."
        if len(issues) > 2:
            codes = [_code(issue) for issue in issues]
            which = _and(codes) if len(codes) < 5 else f"{', '.join(codes[:3])} y {len(codes) - 3} más"
            items.append({"title": f"{len(issues)} elementos de {issues[0].project.name}", "lines": [what, which]})
        else:
            items += [_item(issue, [what, f"{_code(issue)} · {issue.project.name}"]) for issue in issues]
    return items


# ---------------------------------------------------------------------------
# The email
# ---------------------------------------------------------------------------


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _to(greeting, user):
    name = notify.first_name(user)
    return f"{greeting}, {name[0].upper()}{name[1:]}" if name else greeting


def _intro(today, due, late, attention, closed):
    """How the day comes, in a couple of short sentences."""
    said = [{0: "Arranca la semana.", 4: "Último tramo de la semana."}.get(today.weekday(), "")]
    if closed:
        since = "Desde el viernes" if today.weekday() == 0 else "Ayer"
        said.append(
            f"{since} se {'cerró 1 de tus tareas' if closed == 1 else f'cerraron {closed} de tus tareas'}. ¡Bien ahí!"
        )
    if attention:
        said.append("Antes que nada, hay algo para resolver.")
    elif due and late:
        said.append("Primero lo de hoy, y después lo que quedó atrás.")
    elif due:
        said.append("Estás al día: solo queda lo de hoy.")
    elif late:
        said.append("Hoy no vence nada: buen momento para ponerte al día.")
    return " ".join(sentence for sentence in said if sentence)


def as_text(email):
    """The paragraphs of an email, without its title."""
    paragraphs = [email["intro"]]
    for section in email["sections"]:
        paragraphs.append(section["title"].upper())
        paragraphs += [f"• {item['title']}: {' '.join(item['lines'])}" for item in section["items"]]
        paragraphs.append(f"• {section['more']}" if section.get("more") else "")
    return [paragraph for paragraph in (*paragraphs, WHERE_TO_CHOOSE) if paragraph]


def compose_mentions(user, logs):
    """The email of who just mentioned a person, or None if it was deleted since."""
    news = _news(user, logs)
    if not news:
        return None
    told = {issue.id for issue, _ in news}
    who = list(dict.fromkeys(_name(log.triggered_by) for log in logs if log.entity_identifier in told))
    issue = news[0][0]
    where = f"{_code(issue)} {_name_of(issue)}" if len(news) == 1 else f"{len(news)} elementos"
    slug = issue.workspace.slug
    return {
        "subject": f"{who[0]} te mencionó en {where}" if len(who) == 1 else f"Te mencionaron en {where}",
        "title": _to("Te están buscando", user),
        "intro": "",
        "numbers": [],
        "sections": _section("", _news_items(news), MAX_NEWS, "en tus notificaciones"),
        "settings": _settings(),
        "button": "Abrir" if len(news) == 1 else "Ver mis notificaciones",
        "link": _web(f"{slug}/browse/{_code(issue)}/" if len(news) == 1 else f"{slug}/notifications/"),
    }


def compose(user, today, logs, posts=None):
    """The email of a person's morning, or None when there is nothing to tell.

    `posts`: their brands' posts of the day, from zil_publications.day_of_each."""
    preference = UserNotificationPreference.objects.filter(user=user, workspace=None, project=None).first()
    due, late, closed = [], [], 0
    if preference is not None and preference.assigned:
        due = list(_tasks(user).filter(target_date=today).order_by("target_time", "name"))
        late = list(_tasks(user).filter(target_date__lt=today).order_by("-target_date", "name"))
        closed = _closed_since_last(user, today)
    news = _news(user, logs)
    if not (due or late or news or posts):
        return None

    posts = posts or {"attention": [], "title": "", "brands": [], "slug": ""}
    alerts = sum(len(item["lines"]) for item in posts["attention"])
    attention = [
        {**item, "lines": [*item["lines"][:MAX_ALERTS], f"Y {len(item['lines']) - MAX_ALERTS} más"]}
        if len(item["lines"]) > MAX_ALERTS
        else item
        for item in posts["attention"]
    ]
    counts = [
        (alerts, "alerta", "alertas"),
        (len(due), "para hoy", "para hoy"),
        (len(late), "pendiente", "pendientes"),
        (len(news), "novedad", "novedades"),
    ]
    counts = [count for count in counts if count[0]]
    greeting = _to(GREETINGS[today.weekday()], user)
    # the subject is what they have to do; the news, only when there is nothing else
    first = [_count(*count) for count in counts if count[1] != "novedad"] or [_count(*count) for count in counts]
    if not first:
        first = [_count(len(posts["brands"]), "marca con publicaciones", "marcas con publicaciones")]

    slugs = Counter(issue.workspace.slug for issue in due + late) or Counter(issue.workspace.slug for issue, _ in news)
    slug = slugs.most_common(1)[0][0] if slugs else posts["slug"]
    if due or late:
        button, link = "Ver mis tareas", _web(f"{slug}/profile/{user.id}/assigned/")
    elif news:
        button, link = "Ver mis notificaciones", _web(f"{slug}/notifications/")
    else:
        button, link = "Ver mis marcas", _web(f"{slug}/my-brands/")
    return {
        "subject": f"{greeting}: {_and(first)}",
        "title": greeting,
        "intro": _intro(today, due, late, attention, closed),
        "numbers": [
            {"value": number, "label": one if number == 1 else many, "alert": one == "alerta"}
            for number, one, many in counts
        ],
        "sections": [
            *_section("Ojo con esto", attention, MAX_ATTENTION, "en tus marcas"),
            *_section("Para hoy", _task_items(due), MAX_TASKS),
            *_section("Quedó pendiente", _task_items(late, late=True), MAX_TASKS),
            *_section(posts["title"], posts["brands"], compact=True),
            *_section("Lo que se movió", _news_items(news), MAX_NEWS, "en tus notificaciones"),
        ],
        "settings": _settings(),
        "button": button,
        "link": link,
    }
