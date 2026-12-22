# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The brands' posts in Metricool, watched until they are out.

Metricool never calls anyone, so Ops asks: `watch` runs every five minutes, reads what is about to go
out or just did, and once an hour everything ahead. It keeps a copy (ZilMetricoolPost), works out what
is wrong from that copy (`_problems`) and opens, updates or closes the alerts to match, so an alert is
always a fact of the last reading. Each new problem reaches people once; an answer that is missing or
strange changes nothing.
"""

# Python imports
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from functools import partial
from zoneinfo import ZoneInfo

# Django imports
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

# Module imports
from plane.app.permissions import ROLE
from plane.db.models import (
    WorkspaceMember,
    ZilBrandCover,
    ZilBrandOps,
    ZilBrandProject,
    ZilBrandResponsible,
    ZilJobBeat,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPublicationAlert as Alert,
    ZilPublicationTarget as Target,
)
from plane.utils import zil_metricool
from plane.utils.zil_metricool import MetricoolError

logger = logging.getLogger("plane.worker")

TZ = ZoneInfo(zil_metricool.TIMEZONE)
LOCK = "zil-metricool-watch"
LOCK_SECONDS = 15 * 60
BEAT = "zil-metricool-watch"
READERS = 4

# what each reading covers
NEAR_PAST = timedelta(hours=4)
NEAR_FUTURE = timedelta(hours=2)
FULL_EVERY = timedelta(minutes=55)
FULL_PAST = timedelta(days=4)
FULL_FUTURE = timedelta(days=400)
REFRESH_PAST = timedelta(days=35)
FIRST_PAST = timedelta(days=190)
# this many posts gone at once, none of them deleted, is Metricool failing
MAX_LOST = 20

# up to half an hour late is normal; Metricool stops trying after three hours
LATE = timedelta(minutes=30)
GIVEN_UP = timedelta(hours=3)
# how far back a problem still matters, and how far before the link was made
PROBLEM_DAYS = timedelta(days=14)
BEFORE_LINK = timedelta(hours=24)
SOON = timedelta(hours=24)

STALE = timedelta(minutes=20)
UNREADABLE = timedelta(hours=3)
ESCALATE_AFTER = timedelta(hours=2)

# where an account's user is a name (Facebook, YouTube and LinkedIn give a number)
NAMED_NETWORKS = ("instagram", "tiktok")
# shorter than this, a name is inside too many others
MIN_SIMILAR = 5

NETWORK_NAMES = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "linkedin": "LinkedIn",
    "twitter": "X",
    "threads": "Threads",
    "pinterest": "Pinterest",
}
KIND_NAMES = {"STORY": "Historia", "REEL": "Reel", "TRIAL_REEL": "Reel de prueba", "POST": "Post"}

CONNECTION_WORDS = ("disconnected", "access token", "refresh token", "does not have permission", "reconnect")
FILE_WORDS = ("media", "container", "video", "image")


def error_cause(detail):
    """Why a post failed, from Metricool's words: "connection", "privacy", "file" or "unknown"."""
    text = (detail or "").lower()
    if any(word in text for word in CONNECTION_WORDS):
        return "connection"
    if "privacy" in text:
        return "privacy"
    if any(word in text for word in FILE_WORDS):
        return "file"
    return "unknown"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _parse(raw):
    """A post of Metricool as the fields Ops keeps. One it can't read raises: an answer Ops doesn't
    understand must not pass for a post that is fine."""
    try:
        date = raw["publicationDate"]
        publish_at = datetime.fromisoformat(date["dateTime"]).replace(
            tzinfo=ZoneInfo(date.get("timezone") or zil_metricool.TIMEZONE)
        )
        uuid, post_id = str(raw["uuid"]), str(raw["id"])
        networks = [
            {
                "network": str(row["network"]),
                "status": str(row["status"]),
                "detail": str(row.get("detailedStatus") or ""),
                "url": str(row.get("publicUrl") or ""),
                "id": str(row.get("id") or ""),
            }
            for row in raw["providers"]
        ]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise MetricoolError("down") from None
    instagram = raw.get("instagramData") or {}
    on_instagram = any(row["network"] == "instagram" for row in networks)
    media = [url for url in raw.get("media") or [] if isinstance(url, str)]
    images = [url for url in media if url.split("?")[0].lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    return {
        "post_uuid": uuid,
        "post_id": post_id,
        "publish_at": publish_at,
        "text": raw.get("text") or "",
        "kind": str((instagram if on_instagram else raw.get("facebookData") or {}).get("type") or "")[:16],
        "draft": bool(raw.get("draft")),
        "manual": raw.get("autoPublish") is False or (on_instagram and instagram.get("autoPublish") is False),
        "networks": networks,
        "thumbnail": raw.get("videoThumbnailUrl") or (images[0] if images else ""),
        "files": min(len(media), 32767),
        "shape": zil_metricool.shape(raw),
    }


def _window(account, full, now):
    if not full:
        return now - NEAR_PAST, now + NEAR_FUTURE
    if account.checked_at is None:
        return account.linked_at - FIRST_PAST, now + FULL_FUTURE
    if account.refreshed_on != now.astimezone(TZ).date():
        return now - REFRESH_PAST, now + FULL_FUTURE
    return now - FULL_PAST, now + FULL_FUTURE


def _fetch(account, window):
    start, end = window
    rows = zil_metricool.list_posts(
        account.blog_id, start.astimezone(TZ).replace(tzinfo=None), end.astimezone(TZ).replace(tzinfo=None)
    )
    return [_parse(row) for row in rows]


def _save_posts(account, posts):
    """Write the posts that are new or not as they were: most don't change from one reading to the next."""
    saved = {
        post.post_uuid: post
        for post in ZilMetricoolPost.objects.filter(
            account=account, post_uuid__in=[fields["post_uuid"] for fields in posts]
        )
    }
    for fields in posts:
        fields = {**fields, "missing_since": None, "removed_at": None}
        post = saved.get(fields["post_uuid"])
        if post is None:
            saved[fields["post_uuid"]] = ZilMetricoolPost.objects.create(account=account, **fields)
        elif any(getattr(post, name) != value for name, value in fields.items()):
            for name, value in fields.items():
                setattr(post, name, value)
            post.save()


def _store(account, posts, window, full, now):
    """Bring the copy up to what Metricool answered. A post that isn't in the answer is looked for
    before anything is said about it: deleted, moved to another date, or not known."""
    seen = {post["post_uuid"] for post in posts}
    absent = [
        post
        for post in ZilMetricoolPost.objects.filter(account=account, removed_at__isnull=True, publish_at__range=window)
        if post.post_uuid not in seen
    ]
    removed, moved, lost = [], [], []
    if absent:
        deleted = zil_metricool.deleted_uuids(account.blog_id)
        removed = [post for post in absent if post.post_uuid in deleted]
        rest = [post for post in absent if post.post_uuid not in deleted]
        if len(rest) > MAX_LOST:
            raise MetricoolError("down")
        for post in rest:
            found = zil_metricool.get_post(account.blog_id, post.post_id)
            fields = _parse(found) if found else None
            if fields and fields["post_uuid"] == post.post_uuid:
                moved.append(fields)
            else:
                lost.append(post)
        if lost and not full:
            # edited and moved out of the short window: it has another id by now
            window = _window(account, True, now)
            return _store(account, _fetch(account, window), window, True, now)
    with transaction.atomic():
        _save_posts(account, [*posts, *moved])
        ZilMetricoolPost.objects.filter(pk__in=[post.pk for post in removed]).update(
            removed_at=now, missing_since=None, updated_at=now
        )
        ZilMetricoolPost.objects.filter(pk__in=[post.pk for post in lost], missing_since__isnull=True).update(
            missing_since=now, updated_at=now
        )
        if full:
            account.checked_at = now
            account.refreshed_on = now.astimezone(TZ).date()
            account.save(update_fields=["checked_at", "refreshed_on", "updated_at"])


# ---------------------------------------------------------------------------
# What state a post is in, and what is wrong
# ---------------------------------------------------------------------------


def network_state(post, row, now):
    """The state of a post on one network, as Ops names it."""
    status = row["status"]
    if status == "PUBLISHED":
        # Metricool also says "published" when it only reminded someone: then there is no post id
        if not row["id"]:
            return "manual"
        return "published" if row["url"] else "published_no_link"
    if status == "ERROR":
        return "failed"
    if post.missing_since is not None:
        return "unconfirmed"
    if post.draft or status == "DRAFT":
        return "draft"
    if post.manual or status == "AWAITING_CONFIRMATION":
        return "manual"
    if status == "PUBLISHING":
        return "publishing" if now < post.publish_at + GIVEN_UP else "not_published"
    if status == "PENDING":
        if now < post.publish_at:
            return "scheduled"
        if now < post.publish_at + LATE:
            return "publishing"
        return "late" if now < post.publish_at + GIVEN_UP else "not_published"
    return "unconfirmed"


def _connection_problems(account, posts, handles, now):
    """The networks whose account doesn't let Metricool publish: the last post that finished there
    failed for that, or the network isn't connected any more and something is scheduled on it."""
    last, ahead = {}, defaultdict(int)
    for post in posts:
        for row in post.networks:
            network = row["network"]
            if post.publish_at > now and not post.draft and row["status"] not in ("PUBLISHED", "ERROR"):
                ahead[network] += 1
            elif row["status"] == "ERROR" or (row["status"] == "PUBLISHED" and row["id"]):
                last[network] = (post, row)
    since = max(now - PROBLEM_DAYS, account.linked_at - BEFORE_LINK)
    out = {}
    for network in {*last, *ahead}:
        post, row = last.get(network, (None, None))
        failed = row is not None and row["status"] == "ERROR" and error_cause(row["detail"]) == "connection"
        problem = {"kind": Alert.CONNECTION, "network": network, "cause": "connection", "at_risk": ahead[network]}
        if ahead[network] and network in zil_metricool.NETWORK_FIELDS and network not in handles:
            out[f"connection:{network}"] = {**problem, "evidence": "not connected"}
        elif failed and (ahead[network] or post.publish_at >= since):
            evidence = f"{post.post_uuid} {post.publish_at.isoformat()}"
            out[f"connection:{network}"] = {**problem, "evidence": evidence, "detail": row["detail"], "post": post}
        was, is_now = account.handles.get(network), handles.get(network)
        if was and is_now and was != is_now:
            out[f"account:{network}"] = {
                "kind": Alert.ACCOUNT_CHANGED,
                "network": network,
                "evidence": is_now,
                "detail": f"{was} → {is_now}",
                "at_risk": ahead[network],
            }
    return out


OURS = {
    Alert.NOT_SENT,
    Alert.SEND_UNCONFIRMED,
    Alert.EDITED,
    Alert.REMOVED,
    Alert.RESTORED,
    Alert.DIFFERENT,
    Alert.ORPHAN,
    Alert.CLIENT_CHANGES,
    Alert.CLIENT_UNDO,
    Alert.REASON,
    Alert.BY_HAND,
    Alert.COLLABORATION,
    Alert.BRAND_STOPPED,
}

POST_PROBLEMS = {
    "failed": Alert.FAILED,
    "late": Alert.LATE,
    "not_published": Alert.NOT_PUBLISHED,
    "manual": Alert.MANUAL,
    "draft": Alert.DRAFT,
    "unconfirmed": Alert.UNCONFIRMED,
}


def _problems(account, handles, now):
    """{key: fields} of everything wrong in the account's copy right now."""
    posts = list(
        ZilMetricoolPost.objects.filter(
            account=account, removed_at__isnull=True, publish_at__gte=now - PROBLEM_DAYS
        ).order_by("publish_at")
    )
    problems = _connection_problems(account, posts, handles, now)
    since = max(now - PROBLEM_DAYS, account.linked_at - BEFORE_LINK)
    for post in posts:
        if post.publish_at < since:
            continue
        for row in post.networks:
            state = network_state(post, row, now)
            kind = POST_PROBLEMS.get(state)
            if kind is None:
                continue
            # a draft or a lost post matters from the day before; one to publish by hand, once it's late
            if state in ("draft", "unconfirmed") and post.publish_at > now + SOON:
                continue
            # stopped from Ops: whoever did it knows
            if state == "draft" and post.paused:
                continue
            if state == "manual" and now < post.publish_at + LATE:
                continue
            problems[f"{state}:{post.post_uuid}:{row['network']}"] = {
                "kind": kind,
                "network": row["network"],
                "evidence": post.publish_at.isoformat(),
                "cause": error_cause(row["detail"]) if state == "failed" else "",
                "detail": row["detail"] if state == "failed" else "",
                "post": post,
            }
    return problems


def refresh_alerts(zil_brand_id, now=None):
    """The alerts of what was scheduled from Ops, as they are now, without reading Metricool."""
    from plane.utils import zil_publication_watch as ours

    now = now or timezone.now()
    account = ZilMetricoolAccount.objects.filter(zil_brand_id=zil_brand_id).first()
    if account is not None:
        _reconcile(account, lambda: ours.problems(account, now), now, OURS)


def _reconcile(account, find, now, kinds=None):
    """Open, update and close the account's alerts (or only those of some kinds) so they are exactly
    the problems `find` gives. What a person closed stays closed for the same evidence, except a
    connection: a day later it counts again."""
    with transaction.atomic():
        # one at a time: two sends of the same post end together
        ZilMetricoolAccount.objects.select_for_update().get(pk=account.pk)
        _settle_alerts(account, find(), now, kinds)


def _settle_alerts(account, problems, now, kinds):
    open_now = Alert.objects.filter(account=account, resolved_at__isnull=True)
    if kinds is not None:
        open_now = open_now.filter(kind__in=kinds)
    is_open = {alert.key: alert for alert in open_now}
    closed_by_hand = set(
        Alert.objects.filter(account=account, resolved_by__isnull=False, key__in=problems)
        .exclude(kind=Alert.CONNECTION, resolved_at__lt=now - SOON)
        .values_list("key", "evidence")
    )
    for key, alert in is_open.items():
        if key not in problems:
            alert.resolved_at = now
            alert.save(update_fields=["resolved_at", "updated_at"])
    for key, fields in problems.items():
        if key in is_open:
            Alert.objects.filter(pk=is_open[key].pk).update(**{**fields, "updated_at": now})
        elif (key, fields["evidence"]) not in closed_by_hand:
            Alert.objects.create(account=account, key=key, opened_at=now, **fields)


# ---------------------------------------------------------------------------
# Who hears about it
# ---------------------------------------------------------------------------


def _web(path):
    return f"{(settings.WEB_URL or settings.APP_BASE_URL or '').rstrip('/')}/{path}"


def brand_mappings(zil_brand_id):
    """The brand's projects, one per workspace that works it; the archived ones only when none is live
    (what is scheduled goes out all the same)."""
    from plane.app.views.project.zil_brand import brand_units

    live = list(brand_units(zil_brand_id).select_related("project__workspace", "workspace"))
    return live or list(
        ZilBrandProject.objects.filter(
            zil_brand_id=zil_brand_id,
            kind=ZilBrandProject.BRAND_KIND,
            project__deleted_at__isnull=True,
            workspace__deleted_at__isnull=True,
        ).select_related("project__workspace", "workspace")
    )


def covers_today(zil_brand_id, now):
    """{who is away: who covers them} today, only with people still on the brand's team."""
    from plane.app.views.project.zil_brand import brand_team

    today = now.astimezone(TZ).date()
    covers = ZilBrandCover.objects.filter(
        zil_brand_id=zil_brand_id, starts_on__lte=today, ends_on__gte=today
    ).select_related("cover")
    team = set(brand_team(zil_brand_id).values_list("member_id", flat=True)) if covers else set()
    return {row.member_id: row.cover for row in covers if row.cover_id in team}


def brand_people(zil_brand_id, now):
    """[(user, mapping)]: the CMs and Responsables of the brand in every unit, or who covers them."""
    from plane.utils.zil_client_portal import _team_to_notify

    covers = covers_today(zil_brand_id, now)
    people = {}
    for mapping in brand_mappings(zil_brand_id):
        for user in _team_to_notify(mapping):
            user = covers.get(user.id, user)
            people.setdefault(user.id, (user, mapping))
    return list(people.values())


def weekend_duty(zil_brand_id, friday):
    """Who answers for the brand on Saturday and Sunday: its Responsables, or who covers them that day."""
    responsibles = ZilBrandResponsible.objects.filter(zil_brand_id=zil_brand_id, member__is_active=True).select_related(
        "member"
    )
    names = []
    for days in (1, 2):
        covers = covers_today(zil_brand_id, friday + timedelta(days=days))
        for row in responsibles:
            user = covers.get(row.member_id, row.member)
            name = (user.display_name or user.first_name or user.email).strip()
            if name not in names:
                names.append(name)
    return names


def _admins(mappings):
    """[(user, mapping)] of the admins of the workspaces these projects are in."""
    people = {}
    for mapping in mappings:
        for membership in WorkspaceMember.objects.filter(
            workspace_id=mapping.workspace_id,
            role=ROLE.ADMIN.value,
            is_active=True,
            member__is_active=True,
            member__is_bot=False,
        ).select_related("member"):
            people.setdefault(membership.member_id, (membership.member, mapping))
    return list(people.values())


def post_title(post):
    """A post in a few words: its first line, or what it is when it has no text."""
    line = next((line.strip() for line in (post.text or "").splitlines() if line.strip()), "")
    name = KIND_NAMES.get(post.kind, "Publicación")
    if not line:
        return name
    return f"{name} «{line if len(line) <= 60 else line[:59].rstrip() + '…'}»"


def _when(moment):
    return moment.astimezone(TZ).strftime("%d/%m a las %H:%M")


SEND_CAUSES = {
    "file_unreadable": "no se pudo leer el archivo",
    "file_hdr": "el video es HDR y hay que exportarlo en SDR",
    "file_convert": "no se pudo convertir el archivo",
    "not_connected": "la red no está conectada",
    "other_account": "en Metricool hay otra cuenta conectada",
    "brand_paused": "la marca está pausada",
    "past": "se pasó la hora mientras se cargaba",
    "mismatch": "Metricool la guardó distinta y Ops la frenó",
    "metricool_auth": "la clave de Metricool dejó de funcionar",
    "metricool_down": "Metricool no respondía",
    "metricool_busy": "Metricool recibió demasiados pedidos",
    "metricool_rejected": "Metricool la rechazó",
    "metricool_off": "la programación desde Ops está apagada",
    "not_sent": "la carga se cortó antes de llegar a Metricool",
}


def _our_lines(alert):
    """(what happened, what to do) of a post scheduled from Ops."""
    if alert.kind == Alert.BRAND_STOPPED:
        left = f" Todavía hay {alert.at_risk} sin frenar en Metricool." if alert.at_risk else ""
        return (f"La marca está pausada: no sale nada.{left}", "Cuando corresponda, reanudala en Programación.")
    network = NETWORK_NAMES.get(alert.network, alert.network)
    title = f"«{alert.publication.title}»"
    if alert.evidence and alert.network:
        title = f"{title} ({network})"
    return {
        Alert.NOT_SENT: (
            f"No quedó programada: {title}. Motivo: {SEND_CAUSES.get(alert.cause, 'un dato no pasó el control')}.",
            "Corregila y programala de nuevo desde Ops.",
        ),
        Alert.SEND_UNCONFIRMED: (
            f"No se sabe si quedó programada: {title}. Metricool no contestó y no aparece.",
            "Fijate en Metricool antes de volver a cargarla, para que no salga dos veces.",
        ),
        Alert.EDITED: (
            f"Alguien la cambió directo en Metricool: {title}.",
            "Elegí en Ops si queda ese cambio o vuelve a lo que estaba.",
        ),
        Alert.REMOVED: (
            f"Alguien la eliminó directo en Metricool: {title}. No va a salir.",
            "Si fue a propósito, cancelala en Ops; si no, programala de nuevo.",
        ),
        Alert.RESTORED: (
            f"Estaba cancelada y volvió a aparecer en Metricool: {title}. Va a salir.",
            "Elegí en Ops si se queda o se cancela.",
        ),
        Alert.DIFFERENT: (
            f"Lo programado en Metricool no coincide con Ops: {title}.",
            "Abrila en Ops para mandar los cambios o descartarlos.",
        ),
        Alert.ORPHAN: (
            f"Se eliminó, archivó o descartó en Ops y sigue programada en Metricool: {title}.",
            "Cancelala o recuperá la tarea.",
        ),
        Alert.CLIENT_CHANGES: (
            f"El cliente pidió cambios y ya está programada: {title}.",
            "Pausala o corregila antes de que salga.",
        ),
        Alert.CLIENT_UNDO: (
            f"El cliente quiso retirar su aprobación y ya está programada: {title}.",
            "Pausala y hablalo con el cliente.",
        ),
        Alert.REASON: (
            f"Se cambió después de que la aprobara el cliente: {title}.",
            "Anotá en Ops quién autorizó el cambio.",
        ),
        Alert.BY_HAND: (
            f"Hay que publicarla ahora a mano desde el celular: {title}.",
            "Cuando esté publicada, marcala como hecha en Ops.",
        ),
        Alert.COLLABORATION: (
            f"Salió hace un día con colaboración ({alert.detail}): {title}.",
            "Fijate que la hayan aceptado: si no, no aparece en ese perfil.",
        ),
    }[alert.kind]


def alert_lines(alert):
    """(what happened, what to do) for the email."""
    network = NETWORK_NAMES.get(alert.network, alert.network)
    post = f"{post_title(alert.post)} del {_when(alert.post.publish_at)}" if alert.post else ""
    risk = (
        f" Hay {alert.at_risk} {'publicación programada' if alert.at_risk == 1 else 'publicaciones programadas'} ahí."
        if alert.at_risk
        else ""
    )
    if alert.kind == Alert.CONNECTION:
        return (
            f"{network} está desconectado de Metricool o perdió un permiso.{risk}",
            "Hay que volver a conectar la cuenta. En Ops está el mensaje listo para mandarle al cliente.",
        )
    if alert.kind == Alert.ACCOUNT_CHANGED:
        return (
            f"En Metricool hay otra cuenta de {network}: {alert.detail}.{risk}",
            "Si no es la de la marca, lo programado sale en la cuenta equivocada. Revisalo en Metricool.",
        )
    if alert.kind == Alert.FAILED:
        why = {
            "connection": "la cuenta está desconectada o le falta un permiso",
            "privacy": "la cuenta no permite publicar como «público»",
            "file": "la red no pudo procesar el archivo",
        }.get(alert.cause, "la red no explicó por qué")
        return (
            f"Falló en {network}: {post}. Motivo: {why}.",
            "Antes de volver a programarla, fijate en la cuenta si salió igual: a veces el error es falso.",
        )
    if alert.kind == Alert.LATE:
        return (f"Todavía no salió en {network}: {post}.", "Metricool lo sigue intentando hasta 3 horas después.")
    if alert.kind == Alert.NOT_PUBLISHED:
        return (
            f"No salió en {network}: {post}.",
            "Metricool ya no la va a publicar. Fijate que no esté en la cuenta y programala de nuevo.",
        )
    if alert.kind == Alert.DRAFT:
        return (f"Está en borrador y así no sale en {network}: {post}.", "Programala o borrala en Metricool.")
    if alert.kind == Alert.MANUAL:
        return (
            f"Hay que publicarla a mano desde el celular en {network}: {post}.",
            "Cuando esté publicada, marcala como resuelta en Ops.",
        )
    if alert.kind == Alert.UNCONFIRMED:
        return (
            f"No aparece en Metricool ni figura como eliminada, en {network}: {post}.",
            "Revisá en Metricool si sigue programada.",
        )
    if alert.kind in OURS:
        return _our_lines(alert)
    if alert.cause == "auth":
        return (
            "La clave de Metricool dejó de funcionar o cambió el plan.",
            "Ops no puede ver qué sale hasta que se corrija. Lo programado depende de Metricool y puede salir igual.",
        )
    return (
        "Ops no puede leer Metricool.",
        f"Puede ser una caída. En las próximas horas hay {alert.at_risk} publicaciones programadas: "
        "revisalas en Metricool.",
    )


def _out_of_hours(now):
    local = now.astimezone(TZ)
    return local.weekday() >= 5 or not 9 <= local.hour < 18


def _mail_alerts(people, brand_name, alerts, now, escalated=False):
    """One email per person with every alert of the brand that is new to them."""
    from plane.utils.agent_pipeline import notify

    if not alerts:
        return
    count = len(alerts)
    subject = (
        f"{brand_name}: {count} publicaciones o cuentas necesitan atención"
        if count > 1
        else f"{brand_name}: {alert_lines(alerts[0])[0]}"
    )
    if escalated:
        subject = f"Nadie lo tomó todavía. {subject}"
    elif _out_of_hours(now):
        subject = f"Urgente. {subject}"
    lines = [f"• {what} {todo}" for what, todo in map(alert_lines, alerts[:15])]
    if count > 15:
        lines.append(f"Y {count - 15} más, en Ops.")
    for user, mapping in people:
        notify.send(
            user.email,
            subject[:200],
            f"Publicaciones de {brand_name}",
            [notify.greeting(user), *lines],
            "Ver en Programación",
            _web(f"{mapping.workspace.slug}/projects/{mapping.project_id}/publications"),
        )


def _tell(account, now):
    """Tell the brand's people of what they haven't heard yet. The posts that keep failing because of a
    connection everyone already heard about go in the list, not in another email."""
    untold = list(
        Alert.objects.filter(account=account, resolved_at__isnull=True, told_at__isnull=True).select_related(
            "post", "publication"
        )
    )
    if not untold:
        return
    known = set(
        Alert.objects.filter(
            account=account, kind=Alert.CONNECTION, resolved_at__isnull=True, told_at__isnull=False
        ).values_list("network", flat=True)
    )
    covered = {
        alert.pk
        for alert in untold
        if alert.kind == Alert.FAILED and alert.cause == "connection" and alert.network in known
    }
    news = [alert for alert in untold if alert.pk not in covered]
    if news:
        _mail_alerts(brand_people(account.zil_brand_id, now), brand_name(account), news, now)
    Alert.objects.filter(pk__in=[alert.pk for alert in untold]).update(told_at=now, updated_at=now)
    # nor to the admins later on: the connection is what goes up
    Alert.objects.filter(pk__in=covered).update(escalated_at=now, updated_at=now)


def brand_name(account):
    mappings = brand_mappings(account.zil_brand_id)
    return mappings[0].project.name if mappings else account.name


def escalate(now):
    """What nobody took in two hours, or is about to be due, goes to the workspace's admins, once."""
    waiting = defaultdict(list)
    for alert in (
        Alert.objects.filter(
            account__isnull=False, resolved_at__isnull=True, taken_at__isnull=True, escalated_at__isnull=True
        )
        .filter(
            Q(opened_at__lte=now - ESCALATE_AFTER)
            | Q(
                opened_at__lte=now - timedelta(minutes=10),
                post__publish_at__gt=now,
                post__publish_at__lte=now + timedelta(minutes=30),
            )
        )
        .select_related("account", "post", "publication")
    ):
        waiting[alert.account].append(alert)
    for account, alerts in waiting.items():
        _mail_alerts(_admins(brand_mappings(account.zil_brand_id)), brand_name(account), alerts, now, escalated=True)
        Alert.objects.filter(pk__in=[alert.pk for alert in alerts]).update(escalated_at=now, updated_at=now)


# ---------------------------------------------------------------------------
# The watch
# ---------------------------------------------------------------------------


def last_beat():
    beat = ZilJobBeat.objects.filter(name=BEAT).first()
    return beat.finished_at if beat else None


def _service_problem(code, now):
    """Metricool doesn't answer, or refuses the key: the admins hear it once, whatever the brand. A
    short outage is not news until the readings are late."""
    beat = last_beat()
    if code != "auth" and beat is not None and now - beat < STALE:
        return
    if Alert.objects.filter(account__isnull=True, resolved_at__isnull=True, cause=code).exists():
        return
    at_risk = ZilMetricoolPost.objects.filter(
        removed_at__isnull=True, draft=False, publish_at__range=(now - STALE, now + GIVEN_UP)
    ).count()
    Alert.objects.create(kind=Alert.SERVICE, key=f"service:{code}", cause=code, at_risk=at_risk, opened_at=now)


def _tell_service(now):
    """Metricool's own trouble goes to the admins of every workspace with a linked brand."""
    untold = list(Alert.objects.filter(account__isnull=True, resolved_at__isnull=True, told_at__isnull=True))
    if not untold:
        return
    brands = ZilMetricoolAccount.objects.values_list("zil_brand_id", flat=True)
    mappings = [mapping for brand in brands for mapping in brand_mappings(brand)]
    _mail_alerts(_admins(mappings), "Metricool", untold, now)
    Alert.objects.filter(pk__in=[alert.pk for alert in untold]).update(told_at=now, updated_at=now)


def _notify(now):
    """Every email of the round. One that can't be handed over leaves its alerts untold, so the next
    round tries again, and doesn't stop the others."""
    accounts = ZilMetricoolAccount.objects.filter(
        alerts__resolved_at__isnull=True, alerts__told_at__isnull=True, alerts__isnull=False
    ).distinct()
    for tell in [_tell_service, *(partial(_tell, account) for account in accounts), escalate]:
        try:
            tell(now)
        except Exception:
            logger.exception("metricool alert not sent")


def _read(account, full, now):
    """What Metricool has for the account, or the error it gave (in a thread: no database here)."""
    window = _window(account, full, now)
    try:
        return _fetch(account, window), window, None
    except MetricoolError as exc:
        return None, window, exc


def _apply(account, posts, window, full, handles, now):
    from plane.utils import zil_publication_watch as ours

    _store(account, posts, window, full, now)
    ours.settle(account, now)
    _reconcile(account, lambda: {**_problems(account, handles, now), **ours.problems(account, now)}, now)


def _unreadable(account, now):
    """An account that can't be read for hours while the rest can is a problem of its own."""
    since = account.checked_at or account.linked_at
    if now - since < UNREADABLE:
        return
    if not Alert.objects.filter(account=account, key="service", resolved_at__isnull=True).exists():
        ahead = ZilMetricoolPost.objects.filter(
            account=account, removed_at__isnull=True, draft=False, publish_at__range=(now, now + SOON)
        ).count()
        Alert.objects.create(
            account=account, kind=Alert.SERVICE, key="service", cause="down", at_risk=ahead, opened_at=now
        )


def watch(now=None):
    """Read Metricool and settle the alerts. Returns how many accounts were read."""
    if not zil_metricool.metricool_enabled():
        return 0
    if not cache.add(LOCK, "1", timeout=LOCK_SECONDS):
        return 0
    try:
        return _watch(now or timezone.now())
    finally:
        cache.delete(LOCK)


def _watch(now):
    from plane.utils.zil_publication_watch import needing

    try:
        profiles = zil_metricool.list_accounts()
    except MetricoolError as exc:
        _service_problem(exc.code, now)
        _notify(now)
        return 0
    link_brands(profiles, now)
    accounts = list(ZilMetricoolAccount.objects.all())
    if not accounts:
        return 0
    near = set(
        ZilMetricoolPost.objects.filter(
            removed_at__isnull=True, publish_at__range=(now - NEAR_PAST, now + NEAR_FUTURE)
        ).values_list("account_id", flat=True)
    ) | needing(now)
    due = []
    for account in accounts:
        full = account.checked_at is None or account.checked_at <= now - FULL_EVERY
        if account.blog_id not in profiles:
            # gone from the key's accounts: nothing can be said about its posts
            _unreadable(account, now)
        elif full or account.pk in near:
            due.append((account, full))
    with ThreadPoolExecutor(READERS) as pool:
        readings = list(pool.map(lambda item: _read(*item, now), due))
    done = 0
    for (account, full), (posts, window, error) in zip(due, readings):
        try:
            if error is not None:
                raise error
            _apply(account, posts, window, full, profiles[account.blog_id]["handles"], now)
            done += 1
        except MetricoolError as exc:
            logger.warning("metricool account not read", extra={"blog": account.blog_id, "code": exc.code})
            _unreadable(account, now)
        except Exception:
            # one account's trouble doesn't leave the others unwatched
            logger.exception("metricool account not settled", extra={"blog": account.blog_id})
            _unreadable(account, now)
    if due and not done:
        _service_problem("down", now)
    else:
        Alert.objects.filter(account__isnull=True, resolved_at__isnull=True).update(resolved_at=now, updated_at=now)
        ZilJobBeat.objects.update_or_create(name=BEAT, defaults={"finished_at": now})
    _notify(now)
    return done


def link_account(zil_brand_id, blog_id, profile, now=None):
    """Tie a brand to its Metricool account and read it for the first time. Changing the account
    starts over: the copy and alerts of the other one go."""
    now = now or timezone.now()
    with transaction.atomic():
        unlink_account(zil_brand_id)
        return _new_account(zil_brand_id, blog_id, profile, now)


def _new_account(zil_brand_id, blog_id, profile, now):
    return ZilMetricoolAccount.objects.create(
        zil_brand_id=zil_brand_id,
        blog_id=blog_id,
        name=profile["name"][:255],
        handles=profile["handles"],
        linked_at=now,
    )


def _plain(name):
    """ "WENDY///'S" and "wendys" are the same name."""
    letters = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", letters)


def match_accounts(brands, profiles):
    """{brand id: blog id} of the brands (`{id: names}`) that can only be one account: the account's name,
    or its user on a network, is the brand's name or has it inside ("acme.ar", "LINEA BY ACME").

    With two accounts for a brand, or two brands for an account, there is no telling which: neither is
    matched and a person chooses. The same name wins over a similar one.
    """
    brand_names = {brand_id: {_plain(name) for name in names} - {""} for brand_id, names in brands.items()}
    same, similar = [], []
    for blog_id, profile in profiles.items():
        users = [profile["handles"].get(network) or "" for network in NAMED_NETWORKS]
        account_names = {_plain(name) for name in (profile["name"], *users)} - {""}
        for brand_id, names in brand_names.items():
            if names & account_names:
                same.append((brand_id, blog_id))
            elif any(
                min(len(ours), len(theirs)) >= MIN_SIMILAR and (ours in theirs or theirs in ours)
                for ours in names
                for theirs in account_names
            ):
                similar.append((brand_id, blog_id))
    known_brands, known_accounts = {brand for brand, _ in same}, {blog for _, blog in same}
    similar = [pair for pair in similar if pair[0] not in known_brands and pair[1] not in known_accounts]
    matches = {}
    for pairs in (same, similar):
        accounts_of, brands_of = Counter(brand for brand, _ in pairs), Counter(blog for _, blog in pairs)
        matches |= {brand: blog for brand, blog in pairs if accounts_of[brand] == 1 and brands_of[blog] == 1}
    return matches


def link_brands(profiles, now):
    """Link by itself every live brand without an account that can only be one of these. It is read and
    watched from then on; scheduling from Ops stays off until an admin turns it on.

    A brand someone unlinked is left to people, and an account with no network connected waits: its
    users are what tells later that somebody connected another one.
    """
    # in this order: unlinking a brand takes its account and leaves the mark at once
    linked = list(ZilMetricoolAccount.objects.values_list("zil_brand_id", "blog_id"))
    by_hand = set(ZilBrandOps.objects.filter(metricool_by_hand=True).values_list("zil_brand_id", flat=True))
    brands, live = defaultdict(set), set()
    for mapping in ZilBrandProject.objects.filter(
        kind=ZilBrandProject.BRAND_KIND, project__deleted_at__isnull=True, workspace__deleted_at__isnull=True
    ).select_related("project"):
        # an archived brand isn't linked, but its name still makes another one's account doubtful
        brands[mapping.zil_brand_id] |= {mapping.project.name, mapping.auto_name}
        if mapping.project.archived_at is None:
            live.add(mapping.zil_brand_id)
    free = live - by_hand - {brand_id for brand_id, _ in linked}
    taken = {blog_id for _, blog_id in linked}
    for brand_id, blog_id in match_accounts(brands, profiles).items():
        if brand_id not in free or blog_id in taken or not profiles[blog_id]["handles"]:
            continue
        try:
            with transaction.atomic():
                _new_account(brand_id, blog_id, profiles[blog_id], now)
        except IntegrityError:
            # an admin linked one of the two in the meantime: theirs stays
            logger.info("metricool account already linked", extra={"blog": blog_id})


class AccountInUse(Exception):
    """Something scheduled from Ops is still on its way in the account."""


def account_in_use(zil_brand_id):
    return Target.objects.filter(account__zil_brand_id=zil_brand_id, state__in=Target.LIVE).exists()


def unlink_account(zil_brand_id):
    if account_in_use(zil_brand_id):
        raise AccountInUse()
    for account in ZilMetricoolAccount.objects.filter(zil_brand_id=zil_brand_id):
        account.delete(soft=False)


# ---------------------------------------------------------------------------
# The morning summary
# ---------------------------------------------------------------------------


def _summary_end(today):
    """Until when the summary looks: the day, or through Monday on a Friday."""
    days = 4 if today.weekday() == 4 else 1
    return datetime.combine(today + timedelta(days=days), time.min, tzinfo=TZ)


def send_summaries(now=None):
    """Each person's posts of the day, brand by brand, with what needs them. On Fridays, through
    Monday and with who is on duty. Nobody gets an empty one, and an address that fails doesn't leave
    the rest without theirs. Returns how many people it was sent to."""
    from plane.utils.agent_pipeline import notify

    now = now or timezone.now()
    if not zil_metricool.metricool_enabled():
        return 0
    today = now.astimezone(TZ).date()
    start, end = datetime.combine(today, time.min, tzinfo=TZ), _summary_end(today)
    friday = today.weekday() == 4
    per_person = defaultdict(list)
    for account in ZilMetricoolAccount.objects.all():
        posts = list(
            ZilMetricoolPost.objects.filter(
                account=account, removed_at__isnull=True, publish_at__gte=start, publish_at__lt=end
            ).order_by("publish_at")
        )
        alerts = list(
            Alert.objects.filter(account=account, resolved_at__isnull=True)
            .select_related("post", "publication")
            .order_by("opened_at")
        )
        if not posts and not alerts:
            continue
        name = brand_name(account)
        lines = [f"{name}: {len(posts)} {'publicación' if len(posts) == 1 else 'publicaciones'}"]
        for post in posts[:12]:
            networks = ", ".join(NETWORK_NAMES.get(row["network"], row["network"]) for row in post.networks)
            hour = post.publish_at.astimezone(TZ).strftime("%d/%m %H:%M" if friday else "%H:%M")
            lines.append(f"• {hour} · {post_title(post)} · {networks}")
        if len(posts) > 12:
            lines.append(f"• y {len(posts) - 12} más")
        lines += [f"Atención: {alert_lines(alert)[0]}" for alert in alerts[:8]]
        if friday:
            lines.append(f"Guardia: {', '.join(weekend_duty(account.zil_brand_id, now)) or 'sin Responsable asignado'}")
        for user, mapping in brand_people(account.zil_brand_id, now):
            per_person[user].append((mapping, lines))
    beat = last_beat()
    late = beat is None or now - beat > STALE
    sent = 0
    for user, brands in per_person.items():
        lines = [line for _, brand_lines in brands for line in brand_lines]
        if late:
            lines.insert(0, "Ojo: Ops no está pudiendo leer Metricool, así que esto puede estar desactualizado.")
        title = "Lo que sale hasta el lunes" if friday else "Lo que sale hoy"
        try:
            notify.send(
                user.email,
                title,
                title,
                [notify.greeting(user), *lines],
                "Ver mis marcas",
                _web(f"{brands[0][0].workspace.slug}/my-brands"),
            )
        except Exception:
            logger.exception("metricool summary not sent")
            continue
        sent += 1
    return sent
