# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Scheduling from Ops against a fake Metricool that loses answers, changes what it is given, and where
people edit, delete and restore behind Ops' back."""

from datetime import datetime, time, timedelta
from unittest.mock import Mock

import pytest
from django.utils import timezone

from plane.app.views.project import zil_publication_sheets
from plane.db.models import (
    Issue,
    IssueLabel,
    Label,
    State,
    ZilClientPortal,
    ZilMetricoolPost,
    ZilPostReview,
    ZilPublication,
    ZilPublicationAlert as Alert,
    ZilPublicationTarget as Target,
)
from plane.utils.zil_cm_board import brand_board
from plane.utils import zil_metricool, zil_publication_media, zil_publication_send as send
from plane.utils import zil_publication_sheet as sheets, zil_publication_watch
from plane.utils.zil_metricool import MetricoolError
from plane.utils.zil_publication_guard import change_refusal
from plane.utils.zil_publication_rules import check
from plane.utils.zil_publications import TZ, watch

# ruff: noqa: F811 (the fixtures of the other file are used by their name)
from .test_zil_publications import account, cm, kfc, mails, metricool, own_cache, person  # noqa: F401

COPY = "Llegó la nueva promo de verano. Vení a probarla con amigos.\n\n#kfc #promo"
VIDEO = {
    "key": "asset:00000000-0000-0000-0000-000000000001",
    "name": "reel.mp4",
    "type": "video/mp4",
    "size": 9_000_000,
    "hash": "hash-reel",
    "width": 1080,
    "height": 1920,
    "seconds": 20.0,
    "codec": "h264",
    "hdr": False,
}


def picture(name, **extra):
    return {
        **VIDEO,
        "key": f"drive:{name}",
        "name": f"{name}.jpg",
        "type": "image/jpeg",
        "size": 900_000,
        "hash": f"hash-{name}",
        "height": 1350,
        "seconds": None,
        **extra,
    }


@pytest.fixture
def writes(metricool, monkeypatch):
    """The fake, now writable. `lose` drops the answer of a call that was done; `refuse` says no to one
    before it is done; `mangle` changes what is kept."""
    fake, state = metricool, {"id": 100}
    fake.lose, fake.refuse, fake.mangle, fake.uploads, fake.calls = set(), {}, {}, [], []

    def before(name):
        fake.calls.append(name)
        if name in fake.refuse:
            raise MetricoolError(fake.refuse[name], "no")

    def after(name):
        if name in fake.lose:
            raise MetricoolError("unknown")

    def keep(blog, uuid, body):
        state["id"] += 1
        post = {**body, "uuid": uuid, "id": state["id"], **fake.mangle}
        post["providers"] = [{"status": "PENDING", "detailedStatus": "", **row} for row in body["providers"]]
        if "youtubeData" in post:
            # the real one answers these in small letters
            youtube = post["youtubeData"]
            post["youtubeData"] = {**youtube, **{name: youtube[name].lower() for name in ("type", "privacy")}}
        fake.posts[blog][uuid] = post
        return dict(post)

    def create(blog, body):
        before("create")
        post = keep(blog, f"u{state['id'] + 1}", body)
        after("create")
        return post

    def replace(blog, post_id, body):
        before("replace")
        old = fake.get_post(blog, str(post_id))
        if old is None:
            raise MetricoolError("not_found")
        post = keep(blog, old["uuid"], {k: v for k, v in body.items() if k not in ("id", "uuid")})
        after("replace")
        return post

    def move(blog, post_id, moment):
        before("move")
        post = fake.get_post(blog, str(post_id))
        post["publicationDate"] = {
            "dateTime": moment.astimezone(TZ).strftime("%Y-%m-%dT%H:%M:%S"),
            "timezone": zil_metricool.TIMEZONE,
        }
        after("move")

    def delete(blog, post_id):
        before("delete")
        post = fake.get_post(blog, str(post_id))
        if post is None:
            raise MetricoolError("not_found")
        del fake.posts[blog][post["uuid"]]
        fake.deleted[blog].add(post["uuid"])
        after("delete")

    def upload(blog, path, content_type, extension, alive=lambda: None):
        before("upload")
        fake.uploads.append(path)
        return f"https://static.metricool.com/{path}.{extension}"

    for name, function in (
        ("create_post", create),
        ("replace_post", replace),
        ("move_post", move),
        ("delete_post", delete),
        ("upload_file", upload),
        ("tiktok_privacy", lambda blog: ["PUBLIC_TO_EVERYONE"]),
    ):
        monkeypatch.setattr(zil_metricool, name, function)
    monkeypatch.setenv("METRICOOL_SEND", "1")
    return fake


@pytest.fixture
def files(monkeypatch):
    """What the items have: {issue id: [files]}, without S3 or Drive."""
    have = {}

    def look(issue, file, fresh=False):
        found = {row["key"]: row for row in have.get(issue.id, [])}.get(file["key"])
        return found or {**file, "broken": True}

    def prepare(file, folder, alive=lambda: None, network=""):
        extension = "mp4" if file["type"].startswith("video/") else "jpg"
        facts = {name: file.get(name) for name in ("width", "height", "seconds", "codec", "hdr", "size")}
        return file["hash"], file["type"], extension, facts

    monkeypatch.setattr(zil_publication_media, "item_files", lambda issue, fresh=False: list(have.get(issue.id, [])))
    monkeypatch.setattr(zil_publication_media, "look_again", look)
    monkeypatch.setattr(zil_publication_media, "prepare", prepare)
    return have


@pytest.fixture
def tasks(monkeypatch):
    """The sends waiting for the worker; `run()` does them."""
    from plane.bgtasks import zil_publication_task as module

    class Queue(list):
        def run(self):
            while self:
                task, args = self.pop(0)
                task(*args)

    queue = Queue()
    for name, function in (
        ("send_publication", lambda target_id: send.send(target_id)),
        ("apply_publication_edit", lambda publication_id, over=False: send.apply_edit(publication_id, over)),
    ):
        task = getattr(module, name)
        monkeypatch.setattr(task, "delay", lambda *args, f=function: queue.append((f, args)))
        monkeypatch.setattr(task, "apply_async", lambda args, countdown=0, f=function: queue.append((f, args)))
    monkeypatch.setattr(send, "_enqueue", lambda task, *args: task.delay(*args))
    return queue


@pytest.fixture
def brand(account, writes, files, tasks, monkeypatch):
    # the posts go out some days after today: which day that is doesn't matter to a test
    monkeypatch.setattr("plane.utils.zil_publication_rules.holiday", lambda day: None)
    account.from_ops = True
    account.save()
    return sheets.mapping_of(account_project(account))


def account_project(row):
    from plane.db.models import ZilBrandProject

    return ZilBrandProject.objects.get(zil_brand_id=row.zil_brand_id).project_id


def day(days=10):
    return (timezone.now().astimezone(TZ) + timedelta(days=days)).date()


def make(project, files, *labels, name="Promo verano", html=None, at=time(12, 0), days=10, media=None):
    state = State.objects.get(project=project, name="Aprobado")
    issue = Issue.objects.create(
        project=project,
        workspace=project.workspace,
        name=name,
        description_html=html if html is not None else "".join(f"<p>{line}</p>" for line in COPY.split("\n")),
        target_date=day(days),
        target_time=at,
        state=state,
    )
    for label in labels or ("Reel", "Instagram"):
        IssueLabel.objects.create(
            issue=issue,
            label=Label.objects.get(project=project, name=label),
            project=project,
            workspace=project.workspace,
        )
    files[issue.id] = [VIDEO] if media is None else media
    return issue


def approve(issue, mapping, cover=None):
    """What "Está bien" does, with a cover chosen."""
    publication = sheets.sheet_of(issue, mapping)
    if publication.kind == "REEL":
        publication.cover = cover or {"ms": 1500}
    publication.reviewed_print = sheets.full_print(sheets.as_sheet(publication, issue))
    publication.save()
    return publication


def codes(issue, mapping):
    publication = sheets.sheet_of(issue, mapping)
    sheet = sheets.as_sheet(publication, issue)
    return {
        row["code"]
        for row in sheets.blocked(sheets.problems(publication, sheet, sheets.Context(mapping), issue, timezone.now()))
    }


@pytest.fixture
def reel(brand, files, cm):
    issue = make(brand.project, files)
    approve(issue, brand)
    return issue


@pytest.fixture
def scheduled(reel, brand, cm, tasks):
    assert send.schedule([reel], brand, cm) == {reel.id: {"networks": ["instagram"]}}
    tasks.run()
    reel.refresh_from_db()
    return Target.objects.get()


@pytest.fixture
def client_put(scheduled, reel, brand, cm, session_client):
    """Saves something of the scheduled post the way the page does."""
    session_client.force_authenticate(user=cm)
    url = f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}/zil-publications/posts/{reel.id}/"
    return lambda data: session_client.put(url, data, format="json").json()


def only(writes):
    (post,) = writes.posts["1"].values()
    return post


def kinds():
    return sorted(Alert.objects.filter(resolved_at__isnull=True).values_list("kind", flat=True))


@pytest.mark.unit
class TestCopy:
    @pytest.mark.parametrize(
        "html,copy,sure",
        [
            ("<p>Hola a todos</p>", "Hola a todos", True),
            ("<p>Copy: Hola a todos</p><p>#kfc</p>", "Hola a todos\n#kfc", True),
            ("<p>Copy</p><p>Hola</p><p>Link: https://drive.google.com/file/d/1/view</p>", "Hola", True),
            ("<p>Hook: Mirá</p><p>Desarrollo: algo</p><p>Copy: Vení</p>", "Vení", True),
            ("<p>Hook: Mirá</p><p>Desarrollo: algo</p>", "", False),
            ("<p>Texto con <strong>negrita</strong><br>y otra línea</p>", "Texto con negrita\ny otra línea", True),
            ("<p>Copiá el código KFC10</p>", "Copiá el código KFC10", True),
            ("<p>El video: lo mejor del año</p>", "El video: lo mejor del año", True),
            ("<p>Copy - Hola</p><p>Portada - la foto 2</p>", "Hola", True),
            ("<p>Tres:</p><ul><li><p>uno</p></li><li><p>dos</p></li></ul>", "Tres:\n• uno\n• dos", True),
            ("<ol><li>uno<ul><li>a</li></ul></li><li>dos</li></ol>", "1. uno\n• a\n2. dos", True),
            ("<p>Uno</p><div>Dos</div><p></p><p>Tres</p>", "Uno\nDos\n\nTres", True),
            (
                '<p>Mirá <a href="https://kfc.com/promo">la promo</a> en <a href="https://kfc.com">kfc.com</a></p>',
                "Mirá la promo (https://kfc.com/promo) en kfc.com",
                True,
            ),
            ('<p>Gracias <mention-component entity_identifier="x"></mention-component>!</p>', "Gracias @[?]!", True),
        ],
    )
    def test_the_text_is_taken_without_labels_or_links(self, html, copy, sure):
        assert sheets.copy_from(html)[1:] == (copy, sure)


@pytest.mark.unit
class TestRules:
    NOW = datetime(2026, 12, 22, 12, 0, tzinfo=TZ)

    def stops(self, **changes):
        sheet = {
            "kind": "REEL",
            "networks": ["instagram"],
            "text": COPY,
            "texts": {},
            "files": [VIDEO],
            "cover": {"ms": 0},
            "date": self.NOW.date() + timedelta(days=1),
            "time": time(12, 0),
            "first_comment": "",
            "collaborators": [],
            "video_title": "",
            "by_hand": False,
            **changes,
        }
        at = None if None in (sheet["date"], sheet["time"]) else datetime.combine(sheet["date"], sheet["time"], TZ)
        return {row["code"] for row in check(sheet, at, self.NOW) if row["level"] == "block"}

    @pytest.mark.parametrize(
        "changes,code",
        [
            ({"cover": {}}, "no_cover"),
            ({"cover": {"file": picture("tapa")}, "networks": ["tiktok"]}, "cover_frame"),
            ({"cover": {"ms": 25_000}}, "cover_past_end"),
            ({"text": "  "}, "no_text"),
            ({"text": "a" * 2201}, "text_long"),
            ({"text": "Copy: " + COPY}, "leftovers"),
            ({"text": COPY + " [link en bio]"}, "leftovers"),
            ({"text": "hola " + "#a " * 31}, "hashtags_max"),
            ({"date": None}, "no_date"),
            ({"time": None}, "no_time"),
            ({"date": NOW.date() - timedelta(days=1)}, "past"),
            ({"date": NOW.date() - timedelta(days=1), "time": None}, "past"),
            ({"networks": []}, "no_network"),
            ({"kind": ""}, "no_kind"),
            ({"kind": "STORY", "networks": ["tiktok"]}, "network_kind"),
            ({"files": []}, "no_file"),
            ({"files": [{**VIDEO, "broken": True}]}, "file_unreadable"),
            ({"files": [VIDEO, picture("a")]}, "reel_files"),
            ({"kind": "CAROUSEL", "files": [picture("a"), picture("a", key="drive:b")]}, "file_twice"),
            ({"files": [{**VIDEO, "seconds": 2.0}]}, "video_short"),
            ({"files": [{**VIDEO, "seconds": 95.0}], "networks": ["facebook"]}, "video_long"),
            ({"kind": "POST", "files": [picture("a", height=2400)]}, "image_ratio"),
            ({"networks": ["youtube"]}, "no_title"),
        ],
    )
    def test_what_stops_a_post(self, changes, code):
        assert code in self.stops(**changes)

    @pytest.mark.parametrize(
        "text",
        ["Copy Instagram: Hola\nCopy Facebook: Chau", "COPY IG:\nHola", "Copy - Hola", "Portada - la foto", "@[Ana]"],
    )
    def test_what_isnt_copy_is_seen(self, text):
        assert self.stops(text=text) == {"leftovers"}

    @pytest.mark.parametrize("text", ["Copia el código", "Texto y más texto: así", "Portada nueva - mirala", "10 - 2"])
    def test_what_only_looks_like_it_passes(self, text):
        assert self.stops(text=text) == set()

    def test_a_complete_post_passes(self):
        assert self.stops() == set()

    def test_a_story_and_pictures_need_no_cover(self):
        assert self.stops(kind="STORY", cover={}, text="") == set()
        assert self.stops(kind="CAROUSEL", cover={}, files=[picture("a"), picture("b")]) == set()


@pytest.mark.contract
@pytest.mark.django_db
class TestSchedule:
    def test_a_reviewed_post_goes_in_as_it_was_reviewed(self, scheduled, writes, reel):
        post = only(writes)
        assert post["text"] == COPY
        assert post["media"] == ["https://static.metricool.com/hash-reel.mp4"]
        assert post["mediaAltText"] == [None]
        assert post["videoCoverMilliseconds"] == 1500
        assert post["instagramData"] == {"type": "REEL", "autoPublish": True, "showReelOnFeed": True}
        assert post["publicationDate"]["dateTime"] == f"{day()}T12:00:00"
        assert scheduled.state == Target.SCHEDULED
        assert scheduled.post_uuid == post["uuid"]
        assert reel.state.name == "Programado"

    def test_nothing_goes_without_a_review_of_exactly_that(self, reel, brand, cm, writes):
        ZilPublication.objects.update(text="Otra cosa distinta", source={"own": ["text"]})
        assert send.schedule([reel], brand, cm)[reel.id] == {"error": "not_reviewed"}
        assert writes.calls == []

    def test_without_a_cover_it_never_goes(self, reel, brand, cm):
        publication = ZilPublication.objects.get()
        publication.cover = {}
        publication.reviewed_print = sheets.full_print(sheets.as_sheet(publication, reel))
        publication.save()
        result = send.schedule([reel], brand, cm)[reel.id]
        assert [row["code"] for row in result["problems"]] == ["no_cover"]

    def test_the_general_switch_stops_everything(self, reel, brand, cm, monkeypatch):
        monkeypatch.setenv("METRICOOL_SEND", "0")
        assert send.schedule([reel], brand, cm)[reel.id] == {"error": "off"}
        assert not Target.objects.exists()

    def test_two_clicks_are_one_post(self, reel, brand, cm, tasks, writes):
        send.schedule([reel], brand, cm)
        assert send.schedule([reel], brand, cm)[reel.id] == {"networks": []}
        target = Target.objects.get()
        tasks.append((send.send, (target.pk,)))
        tasks.run()
        assert writes.calls.count("create") == 1

    def test_each_network_is_a_post_of_its_own(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        networks = [post["providers"][0]["network"] for post in writes.posts["1"].values()]
        assert sorted(networks) == ["instagram", "tiktok"]
        tiktok = next(p for p in writes.posts["1"].values() if p["providers"][0]["network"] == "tiktok")
        assert tiktok["tiktokData"]["privacyOption"] == "PUBLIC_TO_EVERYONE"
        assert writes.uploads == ["hash-reel", "hash-reel"]

    def test_one_network_failing_doesnt_stop_the_other_nor_repeat_it(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks[1:], later = [], tasks[1:]
        tasks.run()
        writes.refuse["create"] = "rejected"
        tasks += later
        tasks.run()
        states = dict(Target.objects.values_list("network", "state"))
        assert states == {"instagram": "scheduled", "tiktok": "failed"}
        issue.refresh_from_db()
        assert issue.state.name == "Aprobado"
        writes.refuse.clear()
        assert send.schedule([issue], brand, cm)[issue.id] == {"networks": ["tiktok"]}
        tasks.run()
        assert len(writes.posts["1"]) == 2

    def test_youtube_goes_in(self, brand, account, files, cm, tasks, writes):
        writes.profiles["1"]["handles"]["youtube"] = account.handles["youtube"] = "UC1"
        account.save()
        issue = make(brand.project, files, "Reel", "YouTube")
        sheets.sheet_of(issue, brand)
        ZilPublication.objects.update(video_title="Tres formas de usarlo")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        target = Target.objects.get()
        assert (target.state, target.detail) == (Target.SCHEDULED, "")

    def test_a_retry_that_fails_again_leaves_the_item_where_it_was(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks[1:], later = [], tasks[1:]
        tasks.run()
        writes.refuse["create"] = "rejected"
        tasks += later
        tasks.run()
        send.schedule([issue], brand, cm)
        issue.refresh_from_db()
        assert issue.state.name == "Aprobado"
        tasks.run()
        issue.refresh_from_db()
        assert issue.state.name == "Aprobado"

    def test_the_item_says_who_scheduled_it(self, scheduled, reel, cm):
        assert (reel.state.name, reel.updated_by_id) == ("Programado", cm.id)

    def test_what_needs_attention_is_up_to_date_without_waiting_for_the_watch(
        self, reel, brand, cm, tasks, writes, django_capture_on_commit_callbacks
    ):
        writes.refuse["create"] = "rejected"
        send.schedule([reel], brand, cm)
        with django_capture_on_commit_callbacks(execute=True):
            tasks.run()
        assert kinds() == ["not_sent"]
        writes.refuse.clear()
        send.schedule([reel], brand, cm)
        with django_capture_on_commit_callbacks(execute=True):
            tasks.run()
        assert kinds() == []

    def test_an_answer_that_never_came_is_looked_for_and_not_repeated(self, reel, brand, cm, tasks, writes):
        writes.lose.add("create")
        send.schedule([reel], brand, cm)
        tasks.run()
        target = Target.objects.get()
        assert target.state == Target.UNCONFIRMED
        assert send.look_for(target).state == Target.SCHEDULED
        assert len(writes.posts["1"]) == 1

    def test_what_was_never_found_waits_for_a_person(self, reel, brand, cm, tasks, writes, mails):
        writes.lose.add("create")
        send.schedule([reel], brand, cm)
        tasks.run()
        writes.posts["1"].clear()
        for minutes in (6, 12):
            watch(timezone.now() + timedelta(minutes=minutes))
        target = Target.objects.get()
        assert (target.state, target.searches) == (Target.UNCONFIRMED, 2)
        assert kinds() == ["send_unconfirmed"]
        assert writes.calls.count("create") == 1

    def test_what_metricool_changes_is_stopped(self, reel, brand, cm, tasks, writes):
        writes.mangle["text"] = "otra cosa"
        send.schedule([reel], brand, cm)
        tasks.run()
        target = Target.objects.get()
        assert (target.state, target.cause, target.detail) == (Target.FAILED, "mismatch", "text")
        assert only(writes)["draft"] is True

    def test_trying_a_changed_one_again_removes_what_it_left(self, reel, brand, cm, tasks, writes):
        writes.mangle["text"] = "otra cosa"
        send.schedule([reel], brand, cm)
        tasks.run()
        writes.mangle.clear()
        send.schedule([reel], brand, cm)
        tasks.run()
        assert only(writes)["text"] == COPY
        assert Target.objects.exclude(state=Target.CANCELLED).get().state == Target.SCHEDULED

    def test_looking_again_right_away_isnt_another_look(self, reel, brand, cm, tasks, writes):
        writes.lose.add("create")
        send.schedule([reel], brand, cm)
        tasks.run()
        late = dict(writes.posts["1"])
        writes.posts["1"].clear()
        for _ in range(3):
            assert send.look_for(Target.objects.get()).searches == 0
        assert send.look_for(Target.objects.get(), timezone.now() + timedelta(minutes=5)).searches == 1
        assert late

    def test_one_given_up_on_that_appears_late_is_told(self, reel, brand, cm, tasks, writes, mails):
        writes.lose.add("create")
        send.schedule([reel], brand, cm)
        tasks.run()
        late = dict(writes.posts["1"])
        writes.posts["1"].clear()
        Target.objects.update(searches=2)
        send.cancel(Target.objects.get(), cm)
        writes.lose.clear()
        send.schedule([reel], brand, cm)
        tasks.run()
        writes.posts["1"].update(late)
        for hours in (1, 2):
            watch(timezone.now() + timedelta(hours=hours))
        alert = Alert.objects.get(resolved_at__isnull=True)
        assert (alert.kind, alert.detail) == ("restored", "twice")

    def test_one_asked_for_never_passes_for_not_sent(self, reel, brand, cm, tasks, writes, files):
        writes.lose.add("create")
        send.schedule([reel], brand, cm)
        tasks.run()
        files[reel.id] = [{**VIDEO, "hash": "hash-de-otro"}]
        sheets.sheet_of(reel, brand, fresh=True)
        assert send.look_for(Target.objects.get()).state == Target.SCHEDULED
        assert len(writes.posts["1"]) == 1

    def test_a_file_replaced_after_the_review_doesnt_go_in(self, reel, brand, cm, tasks, writes, files):
        send.schedule([reel], brand, cm)
        files[reel.id] = [{**VIDEO, "hash": "hash-de-otro"}]
        tasks.run()
        target = Target.objects.get()
        assert (target.state, target.cause) == (Target.FAILED, "changed_meanwhile")
        assert writes.posts["1"] == {}
        assert send.schedule([reel], brand, cm) == {reel.id: {"error": "not_reviewed"}}

    def test_a_video_alone_is_a_reel_for_instagram(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Post", "Instagram")
        publication = approve(issue, brand)
        publication.cover = {"ms": 1500}
        publication.reviewed_print = sheets.full_print(sheets.as_sheet(publication, issue))
        publication.save()
        send.schedule([issue], brand, cm)
        tasks.run()
        assert only(writes)["instagramData"]["type"] == "REEL"
        assert Target.objects.get().state == Target.SCHEDULED

    def test_a_worker_that_died_before_creating_says_it_failed(self, reel, brand, cm, tasks, writes, mails):
        send.schedule([reel], brand, cm)
        tasks.clear()
        Target.objects.update(cause="working")
        watch(timezone.now() + timedelta(minutes=6))
        target = Target.objects.get()
        assert (target.state, target.cause) == (Target.FAILED, "not_sent")
        assert kinds() == ["not_sent"]

    def test_a_worker_that_died_after_asking_finds_it(self, reel, brand, cm, tasks, writes, monkeypatch, mails):
        send.schedule([reel], brand, cm)
        monkeypatch.setattr(send, "_settle_created", lambda *args: (_ for _ in ()).throw(SystemExit))
        with pytest.raises(SystemExit):
            tasks.run()
        monkeypatch.undo()
        target = Target.objects.get()
        assert target.state == Target.SENDING and target.created_there_at

    def test_another_account_in_the_network_stops_it(self, reel, brand, cm, tasks, writes):
        send.schedule([reel], brand, cm)
        writes.profiles["1"]["handles"]["instagram"] = "otra"
        tasks.run()
        assert Target.objects.get().cause == "other_account"
        assert "create" not in writes.calls

    def test_a_network_that_disconnected_stops_the_review(self, reel, brand, writes):
        del writes.profiles["1"]["handles"]["instagram"]
        assert codes(reel, brand) == {"not_connected"}

    def test_a_brand_still_loaded_in_metricool_is_not_scheduled_from_ops(self, reel, brand, account):
        account.from_ops = False
        account.save()
        assert codes(reel, brand) == {"elsewhere"}

    def test_the_same_video_twice_is_a_repetition(self, scheduled, brand, files):
        twin = make(
            brand.project, files, name="Copia", html="<p>Un texto que no se parece en nada al otro.</p>", days=20
        )
        publication = approve(twin, brand)
        assert codes(twin, brand) == {"repeated"}
        publication.refresh_from_db()
        publication.repeat_print = sheets.full_print(sheets.as_sheet(publication, twin))
        publication.save()
        assert codes(twin, brand) == set()

    def test_the_same_text_loaded_straight_in_metricool_is_too(self, reel, brand, writes, mails):
        writes.add("theirs", timezone.now() + timedelta(days=3), text=COPY)
        watch()
        assert codes(reel, brand) == {"repeated"}

    def test_a_story_goes_without_text_or_cover(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Historia", "Instagram", html="<p></p>", media=[picture("a")])
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        assert only(writes)["instagramData"]["type"] == "STORY"

    def test_an_image_cover_is_uploaded_and_tiktok_gets_the_frame(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        cover = picture("tapa", width=1080, height=1920)
        files[issue.id].append(cover)
        publication = sheets.sheet_of(issue, brand)
        publication.source = {**publication.source, "own": ["files"]}
        publication.files = [VIDEO]
        publication.save()
        approve(issue, brand, {"ms": 900, "file": cover})
        send.schedule([issue], brand, cm)
        tasks.run()
        by = {post["providers"][0]["network"]: post for post in writes.posts["1"].values()}
        assert by["instagram"]["videoThumbnailUrl"].endswith("hash-tapa.jpg")
        assert "videoCoverMilliseconds" not in by["instagram"]
        assert by["tiktok"]["videoCoverMilliseconds"] == 900
        assert "videoThumbnailUrl" not in by["tiktok"]


@pytest.mark.contract
@pytest.mark.django_db
class TestAfter:
    def test_it_is_published_with_its_link(self, scheduled, writes, reel, mails):
        post = only(writes)
        post["providers"][0] |= {"status": "PUBLISHED", "id": "x", "publicUrl": "https://instagram.com/p/x"}
        watch(scheduled.publish_at + timedelta(minutes=5))
        scheduled.refresh_from_db()
        reel.refresh_from_db()
        assert (scheduled.state, scheduled.url) == (Target.PUBLISHED, "https://instagram.com/p/x")
        assert reel.state.name == "Publicado"

    def test_the_network_refused_it(self, scheduled, writes, reel, mails):
        only(writes)["providers"][0] |= {"status": "ERROR", "detailedStatus": "Media container"}
        watch(scheduled.publish_at + timedelta(minutes=5))
        scheduled.refresh_from_db()
        assert (scheduled.state, scheduled.cause) == (Target.FAILED, "network")
        assert kinds() == ["failed"]

    def test_moving_only_the_date_keeps_the_post(self, scheduled, writes, reel, brand, cm):
        publication, before = scheduled.publication, only(writes)["id"]
        sheet = {**sheets.as_sheet(publication, reel), "date": day(12)}
        assert send.edit(publication, sheet, cm)["results"] == {"instagram": {"ok": True}}
        assert only(writes)["publicationDate"]["dateTime"] == f"{day(12)}T12:00:00"
        assert only(writes)["id"] == before
        reel.refresh_from_db()
        assert reel.target_date == day(12)

    def test_moving_keeps_the_file_that_was_reviewed(self, client_put, writes, files, reel, tasks):
        files[reel.id] = [{**VIDEO, "hash": "hash-de-otro"}]
        media = only(writes)["media"]
        answer = client_put({"time": "15:00"})
        tasks.run()
        assert answer["result"]["results"] == {"instagram": {"ok": True}}
        assert only(writes)["media"] == media
        assert writes.uploads == ["hash-reel"]
        # even when a network is added
        client_put({"networks": ["instagram", "tiktok"]})
        tasks.run()
        assert {tuple(post["media"]) for post in writes.posts["1"].values()} == {tuple(media)}

    def test_a_move_whose_answer_was_lost_is_checked(self, client_put, writes, reel):
        writes.lose.add("move")
        assert client_put({"time": "15:00"})["result"]["results"] == {"instagram": {"ok": True}}
        reel.refresh_from_db()
        assert reel.target_time == time(15, 0)

    def test_an_edit_keeps_what_ops_doesnt_know_about(self, scheduled, writes, reel, cm):
        only(writes)["smartLinkData"] = {"ids": [1]}
        sheet = {**sheets.as_sheet(scheduled.publication, reel), "text": "Un texto nuevo y completo."}
        send.edit(scheduled.publication, sheet, cm)
        assert only(writes)["text"] == "Un texto nuevo y completo."
        assert only(writes)["smartLinkData"] == {"ids": [1]}
        assert writes.uploads == ["hash-reel"]
        assert ZilPublication.objects.get().text == "Un texto nuevo y completo."

    def test_an_edit_metricool_refuses_changes_nothing_in_ops(self, scheduled, writes, reel, cm):
        writes.refuse["replace"] = "rejected"
        sheet = {**sheets.as_sheet(scheduled.publication, reel), "text": "Un texto nuevo y completo."}
        assert send.edit(scheduled.publication, sheet, cm)["results"]["instagram"]["error"] == "metricool_rejected"
        publication = ZilPublication.objects.get()
        assert (publication.text, publication.pending) == (COPY, {})

    def test_an_edit_whose_answer_was_lost_is_checked(self, scheduled, writes, reel, cm):
        writes.lose.add("replace")
        sheet = {**sheets.as_sheet(scheduled.publication, reel), "text": "Un texto nuevo y completo."}
        assert send.edit(scheduled.publication, sheet, cm)["results"] == {"instagram": {"ok": True}}

    def test_someones_change_in_metricool_isnt_overwritten(self, scheduled, writes, reel, cm):
        only(writes)["text"] = "Lo cambié en Metricool."
        sheet = {**sheets.as_sheet(scheduled.publication, reel), "date": day(12)}
        assert send.edit(scheduled.publication, sheet, cm)["results"]["instagram"]["error"] == "edited_there"
        reel.refresh_from_db()
        assert reel.target_date == day(10)
        # what it says there is on hand before anyone writes over it
        assert ZilMetricoolPost.objects.get().text == "Lo cambié en Metricool."
        assert send.edit(scheduled.publication, sheet, cm, over=True)["results"] == {"instagram": {"ok": True}}
        assert only(writes)["text"] == COPY

    def test_a_post_about_to_go_out_isnt_touched(self, scheduled, writes, reel, cm):
        Target.objects.update(publish_at=timezone.now() + timedelta(minutes=3))
        sheet = {**sheets.as_sheet(scheduled.publication, reel), "date": day(12)}
        assert send.edit(scheduled.publication, sheet, cm)["results"]["instagram"]["error"] == "too_late"

    def test_a_new_video_goes_through_the_worker(self, scheduled, writes, reel, files, tasks, cm):
        other = {**VIDEO, "key": "drive:otro", "hash": "hash-otro"}
        files[reel.id] = [other]
        sheet = {**sheets.as_sheet(scheduled.publication, reel), "files": [other]}
        assert send.edit(scheduled.publication, sheet, cm)["pending"] is True
        with pytest.raises(send.SendError, match="being_edited"):
            send.edit(ZilPublication.objects.get(), sheet, cm)
        tasks.run()
        assert only(writes)["media"] == ["https://static.metricool.com/hash-otro.mp4"]

    def test_cancelling_takes_it_out_and_says_so_only_then(self, scheduled, writes, reel, cm):
        assert send.cancel(scheduled, cm).state == Target.CANCELLED
        assert writes.posts["1"] == {}
        reel.refresh_from_db()
        assert reel.state.name == "Aprobado"

    def test_a_cancellation_metricool_refuses_leaves_it_scheduled(self, scheduled, writes, cm):
        writes.refuse["delete"] = "down"
        with pytest.raises(MetricoolError):
            send.cancel(scheduled, cm)
        scheduled.refresh_from_db()
        assert scheduled.state == Target.SCHEDULED

    def test_a_lost_answer_to_a_cancellation_is_checked(self, scheduled, writes, cm):
        writes.lose.add("delete")
        assert send.cancel(scheduled, cm).state == Target.CANCELLED

    def test_what_already_went_out_isnt_cancelled(self, scheduled, writes, cm):
        only(writes)["providers"][0]["status"] = "PUBLISHED"
        with pytest.raises(send.SendError, match="already_out"):
            send.cancel(scheduled, cm)

    def test_paused_it_stays_there_and_goes_on_again(self, scheduled, writes, reel, cm, mails):
        send.pause(scheduled, cm)
        assert only(writes)["draft"] is True
        watch(scheduled.publish_at - timedelta(hours=3))
        assert kinds() == []
        send.resume(Target.objects.get(), cm)
        assert only(writes)["draft"] is False
        assert Target.objects.get().state == Target.SCHEDULED

    def test_a_paused_one_whose_hour_passed_doesnt_go_out_on_the_spot(self, scheduled, writes, cm):
        send.pause(scheduled, cm)
        Target.objects.update(publish_at=timezone.now() - timedelta(minutes=1))
        with pytest.raises(send.SendError, match="past"):
            send.resume(Target.objects.get(), cm)
        assert only(writes)["draft"] is True

    def test_pausing_the_brand_stops_what_was_loaded_there_too(self, scheduled, writes, account, cm, mails):
        writes.add("theirs", timezone.now() + timedelta(days=3))
        watch()
        assert send.pause_brand(account, cm) == {"stopped": 2, "failed": []}
        assert all(post["draft"] for post in writes.posts["1"].values())
        watch(timezone.now() + timedelta(hours=1))
        assert kinds() == ["brand_stopped"]
        assert send.resume_brand(account, cm) == {"resumed": 2, "late": 0, "failed": []}
        watch(timezone.now() + timedelta(hours=2))
        assert kinds() == []

    def test_a_paused_brand_takes_nothing_new(self, reel, brand, account, cm, tasks, writes):
        send.schedule([reel], brand, cm)
        account.paused_at = timezone.now()
        account.save()
        tasks.run()
        assert Target.objects.get().cause == "brand_paused"
        assert "create" not in writes.calls


@pytest.mark.contract
@pytest.mark.django_db
class TestDeviations:
    def later(self, hours=1):
        watch(timezone.now() + timedelta(hours=hours))

    def test_a_scheduled_post_that_matches_raises_nothing(self, scheduled, writes, mails):
        self.later()
        assert kinds() == []

    def test_edited_there(self, scheduled, writes, reel, cm, mails):
        only(writes)["text"] = "Lo cambié en Metricool."
        self.later()
        assert kinds() == ["edited"]
        send.bring(Target.objects.get(), cm)
        assert ZilPublication.objects.get().text == "Lo cambié en Metricool."
        self.later(2)
        assert kinds() == []

    def test_removed_there_and_restored(self, scheduled, writes, reel, cm, mails):
        post = only(writes)
        zil_metricool.delete_post("1", post["id"])
        self.later()
        assert kinds() == ["removed"]
        send.cancel(Target.objects.get(), cm)
        self.later(2)
        assert kinds() == []
        writes.deleted["1"].clear()
        writes.posts["1"][post["uuid"]] = post
        self.later(3)
        assert kinds() == ["restored"]
        send.keep(Target.objects.get(), cm)
        self.later(4)
        assert kinds() == []
        assert Target.objects.get().state == Target.SCHEDULED

    def test_an_item_moved_behind_the_guard(self, scheduled, reel, writes, mails):
        Issue.objects.filter(pk=reel.pk).update(target_date=day(15))
        self.later()
        assert kinds() == ["different"]

    @pytest.mark.parametrize("change", ["deleted_at", "archived_at"])
    def test_an_item_gone_behind_the_guard(self, scheduled, reel, writes, mails, change):
        Issue.objects.filter(pk=reel.pk).update(**{change: timezone.now()})
        self.later()
        assert kinds() == ["orphan"]

    def test_a_post_loaded_there_becomes_an_item_s(self, brand, files, cm, writes, mails):
        writes.add("theirs", timezone.now() + timedelta(days=3), text=COPY, firstCommentText="")
        watch()
        issue = make(brand.project, files, media=[])
        send.adopt(ZilMetricoolPost.objects.get(), issue, brand, cm)
        issue.refresh_from_db()
        assert issue.state.name == "Programado"
        assert issue.target_date == (timezone.now() + timedelta(days=3)).astimezone(TZ).date()
        self.later()
        assert kinds() == []
        with pytest.raises(send.SendError, match="taken"):
            send.adopt(ZilMetricoolPost.objects.get(), make(brand.project, files, name="Otro"), brand, cm)

    def test_a_post_by_hand_is_asked_for_at_its_hour(self, brand, files, cm, writes, mails):
        issue = make(brand.project, files, "Historia", "Instagram")
        publication = sheets.sheet_of(issue, brand)
        publication.by_hand = True
        publication.reviewed_print = sheets.full_print(sheets.as_sheet(publication, issue))
        publication.save()
        send.schedule([issue], brand, cm)
        assert writes.calls == []
        target = Target.objects.get()
        watch(target.publish_at + timedelta(minutes=1))
        assert kinds() == ["by_hand"]
        assert any("a mano" in text for _, _, text in mails)


@pytest.mark.contract
@pytest.mark.django_db
class TestApproval:
    @pytest.fixture
    def portal(self, brand, cm):
        portal, _ = ZilClientPortal.objects.get_or_create(project=brand.project)
        ZilClientPortal.objects.filter(pk=portal.pk).update(enabled=True)
        return portal

    def test_a_brand_with_portal_waits_for_the_client(self, portal, reel, brand, cm):
        assert codes(reel, brand) == {"not_approved"}
        ZilPostReview.objects.create(
            issue=reel, project=brand.project, started_at=timezone.now(), approved_at=timezone.now(), approved_by=cm
        )
        sheets.record_approval(reel)
        assert codes(reel, brand) == set()
        reel.target_time = time(19, 0)
        reel.save()
        assert codes(reel, brand) == {"changed_since"}
        publication = ZilPublication.objects.get()
        approval = sheets.approval_of(
            publication, sheets.as_sheet(publication, reel), sheets.Context(brand).portal, reel.zil_review
        )
        assert approval["changes"] == [{"field": "time", "network": "", "before": "12:00", "after": "19:00"}]
        # in the brands' time, as every other hour of the page
        assert approval["at"].endswith("-03:00")

    @pytest.fixture
    def vouched(self, portal, reel, brand, cm, tasks):
        ZilPostReview.objects.create(
            issue=reel, project=brand.project, started_at=timezone.now(), approved_at=timezone.now(), approved_by=cm
        )
        sheets.record_approval(reel)
        send.schedule([reel], brand, cm)
        tasks.run()
        return reel

    def test_what_the_client_asks_after_their_yes_stops_it(self, portal, reel, brand, cm, session_client):
        ZilPostReview.objects.create(
            issue=reel, project=brand.project, started_at=timezone.now(), approved_at=timezone.now(), approved_by=cm
        )
        sheets.record_approval(reel)
        zil_publication_watch.flag(reel.id, "client_changes")
        zil_publication_watch.flag(reel.id, "client_undo")
        assert codes(reel, brand) == {"client_changes", "client_undo"}
        assert send.schedule([reel], brand, cm)[reel.id].get("networks") is None
        # each one is dealt with on its own
        session_client.force_authenticate(user=cm)
        url = f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}/zil-publications/posts/{reel.id}"
        assert session_client.post(f"{url}/action/", {"action": "unflag"}, format="json").status_code == 400
        done = session_client.post(f"{url}/action/", {"action": "unflag", "flag": "client_undo"}, format="json")
        assert done.status_code == 200
        assert codes(reel, brand) == {"client_changes"}

    def test_nothing_waits_for_the_client_once_it_is_cancelled(self, vouched, cm, mails):
        zil_publication_watch.flag(vouched.id, "client_changes")
        watch(timezone.now() + timedelta(hours=1))
        assert kinds() == ["client_changes"]
        send.cancel(Target.objects.get(), cm)
        watch(timezone.now() + timedelta(hours=2))
        assert kinds() == []

    def test_back_to_what_was_approved_there_is_nothing_to_explain(self, vouched, client_put_of, tasks):
        client_put_of(vouched, {"time": "19:00"})
        tasks.run()
        assert list(ZilPublication.objects.get().flags) == ["reason"]
        client_put_of(vouched, {"time": "12:00"})
        tasks.run()
        assert ZilPublication.objects.get().flags == {}

    def test_what_was_brought_from_there_asks_who_approved_it(self, vouched, writes, cm, mails):
        only(writes)["text"] = "Lo cambié en Metricool."
        watch(timezone.now() + timedelta(hours=1))
        send.bring(Target.objects.get(), cm)
        assert list(ZilPublication.objects.get().flags) == ["reason"]

    def test_the_calendar_says_what_needs_someone(self, vouched, writes, brand, cm, session_client, mails):
        session_client.force_authenticate(user=cm)
        url = f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}/zil-publications/states/"
        assert session_client.get(url).json()[str(vouched.id)]["alert"] is None
        only(writes)["text"] = "Lo cambié en Metricool."
        watch(timezone.now() + timedelta(hours=1))
        assert session_client.get(url).json()[str(vouched.id)]["alert"] == {"kind": "edited", "network": "instagram"}

    @pytest.fixture
    def client_put_of(self, brand, cm, session_client):
        session_client.force_authenticate(user=cm)
        base = f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}/zil-publications/posts"

        def put(issue, data):
            answer = session_client.put(f"{base}/{issue.id}/", data, format="json")
            assert answer.status_code == 200, answer.json()
            return answer.json()

        return put


@pytest.mark.contract
@pytest.mark.django_db
class TestEndpoints:
    @pytest.fixture
    def url(self, brand):
        return f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}"

    @pytest.fixture
    def client(self, session_client, cm):
        session_client.force_authenticate(user=cm)
        return session_client

    def test_what_the_team_published_by_hand_has_nothing_to_correct(self, client, url, brand, files, tasks):
        issue = make(brand.project, files)
        Issue.objects.filter(pk=issue.pk).update(
            state=State.objects.get(project=brand.project, name="Publicado"), target_time=None
        )
        plan = client.get(f"{url}/zil-publications/plan/?month={day():%Y-%m}").json()
        assert [post["group"] for post in plan["posts"]] == ["done"]

    def test_from_the_plan_to_metricool(self, client, url, brand, files, tasks, writes):
        issue = make(brand.project, files)
        base = f"{url}/zil-publications"
        plan = client.get(f"{base}/plan/?month={day():%Y-%m}").json()
        assert [(post["issue"]["id"], post["group"]) for post in plan["posts"]] == [(str(issue.id), "fix")]
        sheet = f"{base}/posts/{issue.id}/"
        found = client.get(sheet).json()
        assert [row["code"] for row in found["problems"]] == ["no_cover"]
        assert client.post(f"{sheet}review/", {"print": found["print"]}, format="json").json()["code"] == "blocked"
        found = client.put(sheet, {"seen": found["print"], "cover": {"ms": 700}}, format="json").json()
        assert (found["group"], found["cover"]["ms"]) == ("review", 700)
        assert client.post(f"{sheet}review/", {"print": "otro"}, format="json").json()["code"] == "changed_meanwhile"
        assert client.post(f"{sheet}review/", {"print": found["print"]}, format="json").status_code == 200
        assert client.get(sheet).json()["group"] == "ready"
        answer = client.post(f"{base}/send/", {"issues": [str(issue.id)]}, format="json").json()
        assert answer["results"] == {str(issue.id): {"networks": ["instagram"]}}
        tasks.run()
        found = client.get(sheet).json()
        assert (found["state"], found["group"], found["problems"]) == ("scheduled", "done", [])
        assert client.get(f"{base}/states/").json()[str(issue.id)]["live"] is True

    def test_two_people_editing_dont_overwrite_each_other(self, client, url, reel):
        sheet = f"{url}/zil-publications/posts/{reel.id}/"
        seen = client.get(sheet).json()["print"]
        assert client.put(sheet, {"seen": seen, "text": "Un texto nuevo y completo."}, format="json").status_code == 200
        answer = client.put(sheet, {"seen": seen, "text": "El mío, que llega después."}, format="json")
        assert (answer.status_code, answer.json()["code"]) == (409, "changed_meanwhile")

    @pytest.mark.parametrize("place", ["cover", "files", "added"])
    def test_a_file_just_uploaded_goes_where_it_was_put(self, client, url, brand, files, place):
        issue = make(brand.project, files, "Post" if place == "added" else "Reel", "Instagram")
        sheet = f"{url}/zil-publications/posts/{issue.id}/"
        seen = client.get(sheet).json()["print"]
        new = picture("nueva") if place != "files" else {**VIDEO, "key": "drive:otro", "hash": "hash-otro"}
        # the upload leaves it in the item before the ficha says what it is for
        files[issue.id] = [VIDEO, new]
        change = {
            "cover": {"cover": {"file": new["key"]}},
            "files": {"files": [new["key"]]},
            "added": {"files": [VIDEO["key"], new["key"]]},
        }[place]
        answer = client.put(sheet, {"seen": seen, **change}, format="json")
        assert answer.status_code == 200, answer.json()
        found = answer.json()
        wanted = {"cover": [VIDEO["key"]], "files": [new["key"]], "added": [VIDEO["key"], new["key"]]}[place]
        assert [file["key"] for file in found["files"]] == wanted
        if place == "cover":
            assert found["cover"]["file"]["key"] == new["key"]
        assert "item_files" not in {row["code"] for row in found["problems"]}

    def test_a_cover_no_network_took_isnt_shown(self, client, url, scheduled, reel, writes):
        only(writes)["text"] = "Lo cambié en Metricool."
        sheet = f"{url}/zil-publications/posts/{reel.id}/"
        change = {"cover": {"ms": 7000}, "cover_preview": "data:image/jpeg;base64,AAAA"}
        found = client.put(sheet, change, format="json").json()
        assert found["result"]["results"]["instagram"]["error"] == "edited_there"
        assert (found["cover"]["ms"], found["cover_preview"]) == (1500, "")
        assert found["deviations"][0]["there"]["text"] == "Lo cambié en Metricool."
        found = client.put(sheet, {**change, "over": True}, format="json").json()
        assert (found["cover"]["ms"], found["cover_preview"]) == (7000, change["cover_preview"])

    def test_the_month_counts_publications_and_not_their_networks(self, client, brand, files, cm, tasks, writes, reel):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok", days=10)
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        watch()
        month = day().replace(day=1)
        row = brand_board(brand, month, (month + timedelta(days=32)).replace(day=1))
        assert row["metricool"] == {"scheduled": 1, "published": 0, "failed": 0}
        # the other one approved for the same day is still to be scheduled
        assert row["unscheduled"] == 1

    def test_changing_the_video_drops_the_frame_of_the_other(self, client, url, reel, files):
        other = {**VIDEO, "key": "drive:otro", "hash": "hash-otro"}
        files[reel.id] = [VIDEO, other]
        sheet = f"{url}/zil-publications/posts/{reel.id}/"
        found = client.put(sheet, {"files": [other["key"]]}, format="json").json()
        assert found["cover"]["ms"] is None
        assert "no_cover" in {row["code"] for row in found["problems"]}

    def test_a_scheduled_item_cant_change_behind_metricools_back(
        self, client, url, scheduled, reel, session_client, create_user
    ):
        issue = f"{url}/issues/{reel.id}/"
        answer = client.patch(issue, {"target_date": str(day(12))}, format="json")
        assert (answer.status_code, answer.json()["code"]) == (400, ["publication_scheduled"])
        assert "target_time" in change_refusal(reel, {"target_time": time(18, 0)})
        other = State.objects.get(project=reel.project, name="Idea")
        assert client.patch(issue, {"state_id": str(other.id)}, format="json").status_code == 400
        assert client.patch(issue, {"name": "Otro nombre"}, format="json").status_code == 204
        dates = {"updates": [{"id": str(reel.id), "target_date": str(day(12))}]}
        assert client.post(f"{url}/issue-dates/", dates, format="json").status_code == 409
        session_client.force_authenticate(user=create_user)
        assert session_client.delete(issue).json()["code"] == "publication_scheduled"
        ids = {"issue_ids": [str(reel.id)]}
        assert session_client.delete(f"{url}/bulk-delete-issues/", ids, format="json").status_code == 409
        reel.refresh_from_db()
        assert reel.deleted_at is None

    def test_a_scheduled_post_isnt_sent_back_to_the_client(self, client, url, brand, scheduled, reel):
        portal, _ = ZilClientPortal.objects.get_or_create(project=brand.project)
        ZilClientPortal.objects.filter(pk=portal.pk).update(enabled=True)
        to_client = f"{url}/zil-portal/posts/{reel.id}/send/"
        answer = client.post(to_client, format="json")
        assert (answer.status_code, answer.json()["code"]) == (409, "publication_scheduled")
        reel.refresh_from_db()
        assert reel.state.name == "Programado"
        assert not ZilPostReview.objects.filter(issue=reel).exists()
        client.post(f"{url}/zil-publications/posts/{reel.id}/action/", {"action": "cancel"}, format="json")
        assert client.post(to_client, format="json").status_code == 200

    def test_cancelled_first_it_can_be_deleted(self, client, url, scheduled, reel, writes, session_client, create_user):
        action = f"{url}/zil-publications/posts/{reel.id}/action/"
        assert client.post(action, {"action": "cancel"}, format="json").json()["results"] == {"instagram": {"ok": True}}
        assert writes.posts["1"] == {}
        session_client.force_authenticate(user=create_user)
        assert session_client.delete(f"{url}/issues/{reel.id}/").status_code == 204

    def test_what_was_cancelled_isnt_ready_to_go_again(self, client, url, scheduled, reel, writes):
        post = f"{url}/zil-publications/posts/{reel.id}/"
        client.post(f"{post}action/", {"action": "cancel"}, format="json")
        found = client.get(post).json()
        assert (found["group"], found["networks"], found["reviewed"]) == ("review", ["instagram"], None)

    def test_one_network_cancelled_leaves_the_post(self, client, url, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        post = f"{url}/zil-publications/posts/{issue.id}/"
        body = {"action": "cancel", "target": str(Target.objects.get(network="tiktok").id)}
        assert client.post(f"{post}action/", body, format="json").json()["results"] == {"tiktok": {"ok": True}}
        found = client.get(post).json()
        assert (found["group"], found["networks"]) == ("done", ["instagram"])
        assert ZilPublication.objects.get(issue_id=issue.id).reviewed_print == found["print"]
        assert set(issue.labels.values_list("name", flat=True)) == {"Reel", "Instagram"}
        assert only(writes)["providers"][0]["network"] == "instagram"

    def test_one_deleted_there_isnt_shown_as_scheduled(self, client, url, scheduled, reel, writes):
        base = f"{url}/zil-publications"
        assert client.get(f"{base}/states/").json()[str(reel.id)]["removed"] == []
        ZilMetricoolPost.objects.filter(post_uuid=scheduled.post_uuid).update(removed_at=timezone.now())
        assert client.get(f"{base}/states/").json()[str(reel.id)]["removed"] == ["instagram"]
        assert client.get(f"{base}/posts/{reel.id}/").json()["targets"][0]["removed"] is True

    def test_the_client_isnt_told_it_is_scheduled_once_deleted_there(self, client, url, brand, scheduled, reel):
        portal, _ = ZilClientPortal.objects.get_or_create(project=brand.project)
        ZilClientPortal.objects.filter(pk=portal.pk).update(enabled=True)
        label, _ = Label.objects.get_or_create(
            project=brand.project, name="Visible al cliente", defaults={"workspace_id": brand.workspace_id}
        )
        IssueLabel.objects.get_or_create(
            issue=reel, label=label, defaults={"project": brand.project, "workspace_id": brand.workspace_id}
        )
        ZilPostReview.objects.get_or_create(
            issue=reel, defaults={"project": brand.project, "started_at": timezone.now()}
        )
        base = f"/api/public/portal/{brand.project_id}/posts/"

        def shown():
            found = client.get(base).json()["posts"][0]
            one = client.get(f"{base}{reel.id}/").json()
            assert (one["status"], one["status_color"]) == (found["status"], found["status_color"])
            return found["status"], found["status_color"]

        colors = dict(State.objects.filter(project=brand.project).values_list("name", "color"))
        assert shown() == ("scheduled", colors["Programado"])
        copy = ZilMetricoolPost.objects.filter(post_uuid=scheduled.post_uuid)
        copy.update(removed_at=timezone.now())
        assert shown() == ("approved", colors["Aprobado"])
        # restored there: it goes out again
        copy.update(removed_at=None)
        assert shown() == ("scheduled", colors["Programado"])

    def test_one_network_deleted_there_leaves_the_other_scheduled(self, brand, files, cm, tasks, writes):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        copies = ZilMetricoolPost.objects.filter(
            post_uuid__in=Target.objects.filter(publication__issue_id=issue.id).values("post_uuid")
        )
        assert copies.count() == 2
        copies.filter(pk=copies.first().pk).update(removed_at=timezone.now())
        assert sheets.dropped([issue.id]) == set()
        copies.update(removed_at=timezone.now())
        assert sheets.dropped([issue.id]) == {issue.id}

    def test_a_picture_comes_whole_and_a_video_in_pieces(self, client, url, reel, files, monkeypatch):
        files[reel.id] = [VIDEO, picture("foto", key="asset:00000000-0000-0000-0000-000000000002")]
        asked = []

        def stream(address, headers, **_):
            asked.append(headers)
            answer = Mock(status_code=206 if headers else 200, headers={"Content-Length": "3"})
            answer.iter_content.return_value = [b"abc"]
            return answer

        monkeypatch.setattr(zil_publication_sheets.requests, "get", stream)
        monkeypatch.setattr(zil_publication_sheets.FileAsset.objects, "filter", lambda **_: Mock())
        monkeypatch.setattr(zil_publication_sheets, "S3Storage", Mock())
        media = f"{url}/zil-publications/posts/{reel.id}/media/"
        for file in files[reel.id]:
            answer = client.get(media, {"key": file["key"]}, HTTP_RANGE="bytes=0-9")
            assert b"".join(answer.streaming_content) == b"abc"
            assert answer["Content-Type"] == file["type"]
        assert asked == [{"Range": "bytes=0-9"}, {}]
        assert client.get(media, {"key": "asset:de-otro"}).status_code == 404

    def test_a_date_saved_in_the_ficha_goes_to_metricool(self, client, url, scheduled, reel, writes):
        sheet = f"{url}/zil-publications/posts/{reel.id}/"
        found = client.put(sheet, {"date": str(day(12)), "time": "18:30"}, format="json").json()
        assert found["result"]["results"] == {"instagram": {"ok": True}}
        assert only(writes)["publicationDate"]["dateTime"] == f"{day(12)}T18:30:00"
        assert (found["issue"]["date"], found["issue"]["time"]) == (str(day(12)), "18:30")

    def test_a_week_moves_together(self, client, url, scheduled, reel, brand, files, writes, tasks):
        loose = make(brand.project, files, name="Sin programar", media=[])
        body = {"issues": [str(reel.id), str(loose.id)], "days": 7}
        results = client.post(f"{url}/zil-publications/move/", body, format="json").json()["results"]
        assert results == {str(reel.id): {"pending": True}, str(loose.id): {"ok": True}}
        tasks.run()
        assert only(writes)["publicationDate"]["dateTime"] == f"{day(17)}T12:00:00"
        loose.refresh_from_db()
        assert loose.target_date == day(17)

    def test_a_days_stories_at_once(self, client, url, brand):
        body = {
            "date": str(day()),
            "networks": ["instagram"],
            "stories": [{"name": "Buen día", "time": "09:00"}, {"name": "Promo", "time": "13:00"}],
        }
        made = client.post(f"{url}/zil-publications/stories/", body, format="json").json()["issues"]
        issues = [Issue.objects.get(pk=pk) for pk in made]
        assert [issue.name for issue in issues] == ["Buen día", "Promo"]
        assert {label.name for label in issues[0].labels.all()} == {"Historia", "Instagram"}

    def test_a_network_that_refused_goes_again_only_after_looking(
        self, client, url, scheduled, reel, writes, mails, tasks
    ):
        only(writes)["providers"][0] |= {"status": "ERROR", "detailedStatus": "x"}
        watch(scheduled.publish_at + timedelta(minutes=5))
        send_url = f"{url}/zil-publications/send/"
        body = {"issues": [str(reel.id)]}
        assert client.post(send_url, body, format="json").json()["results"][str(reel.id)] == {"error": "look_first"}

    def test_the_account_cant_be_unlinked_with_posts_on_their_way(self, url, scheduled, session_client, create_user):
        session_client.force_authenticate(user=create_user)
        assert session_client.delete(f"{url}/zil-metricool/").json()["code"] == "in_use"

    def test_someone_outside_the_brand_reads_nothing(self, session_client, url, reel, workspace):
        session_client.force_authenticate(user=person(workspace, "otro@zil.test"))
        assert session_client.get(f"{url}/zil-publications/posts/{reel.id}/").status_code == 403

    def test_who_reads_the_drive_file_never_reaches_the_browser(self, client, url, reel, files):
        files[reel.id] = [{**VIDEO, "by": "alguien@zil.test"}]
        assert "alguien@zil.test" not in client.get(f"{url}/zil-publications/posts/{reel.id}/").content.decode()


@pytest.mark.contract
@pytest.mark.django_db
class TestAtTheSameTime:
    """Two people, or a person and the worker, on the same post."""

    @pytest.fixture
    def base(self, brand, cm, session_client):
        session_client.force_authenticate(user=cm)
        return f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}"

    @pytest.fixture
    def both(self, brand, files, cm, tasks):
        issue = make(brand.project, files, "Reel", "Instagram", "TikTok")
        approve(issue, brand)
        send.schedule([issue], brand, cm)
        tasks.run()
        assert Target.objects.filter(state=Target.SCHEDULED).count() == 2
        return issue

    def act(self, client, base, issue, action, **data):
        url = f"{base}/zil-publications/posts/{issue.id}/action/"
        return client.post(url, {"action": action, **data}, format="json")

    def test_cancelling_waits_for_the_change_on_its_way(self, base, session_client, both, files, tasks, writes, cm):
        files[both.id] = [{**VIDEO, "key": "drive:new", "hash": "hash-new"}]
        sheet = {**sheets.as_sheet(ZilPublication.objects.get(), both), "files": files[both.id]}
        assert send.edit(ZilPublication.objects.get(), sheet, cm)["pending"]
        answer = self.act(session_client, base, both, "cancel")
        assert (answer.status_code, answer.json()["code"]) == (409, "being_edited")
        tasks.run()
        assert self.act(session_client, base, both, "cancel").status_code == 200
        tasks.run()
        assert writes.posts["1"] == {}

    def test_a_change_never_brings_back_a_cancelled_network(self, both, files, tasks, writes, cm):
        files[both.id] = [{**VIDEO, "key": "drive:new", "hash": "hash-new"}]
        sheet = {**sheets.as_sheet(ZilPublication.objects.get(), both), "files": files[both.id]}
        send.edit(ZilPublication.objects.get(), sheet, cm)
        send.cancel(Target.objects.get(network="instagram"), cm)
        tasks.run()
        (left,) = writes.posts["1"].values()
        assert left["providers"][0]["network"] == "tiktok"

    @pytest.mark.parametrize("change", ["text", "date"])
    def test_what_changes_after_programar_doesnt_go_in_unseen(self, change, reel, brand, cm, tasks, writes):
        send.schedule([reel], brand, cm)
        if change == "text":
            ZilPublication.objects.update(text="Lo que nadie revisó", source={"own": ["text"]})
        else:
            Issue.objects.filter(pk=reel.pk).update(target_date=day(20))
        tasks.run()
        target = Target.objects.get()
        assert (target.state, target.cause, writes.posts["1"]) == (Target.FAILED, "changed_meanwhile", {})

    def test_a_change_on_the_same_post_waits_its_turn(self, reel, monkeypatch):
        monkeypatch.setattr(send, "ITS_TURN", 0)
        publication = ZilPublication.objects.get()
        with send.alone(publication.pk):
            with pytest.raises(send.SendError, match="being_edited"), send.alone(publication.pk, wait=0):
                pass
        with send.alone(publication.pk, wait=0):
            pass

    def test_what_was_seen_is_compared_once_it_is_ones_turn(self, client_put, reel, brand, monkeypatch, writes):
        """The other person's correction lands while this one waits: it isn't written over."""
        from contextlib import contextmanager

        seen, alone = sheets.full_print(sheets.as_sheet(ZilPublication.objects.get(), reel)), send.alone

        @contextmanager
        def after_another(publication_id):
            ZilPublication.objects.update(text="La corrección de otra persona")
            with alone(publication_id):
                yield

        monkeypatch.setattr(send, "alone", after_another)
        assert client_put({"first_comment": "hola", "seen": seen})["code"] == "changed_meanwhile"
        assert ZilPublication.objects.get().text == "La corrección de otra persona"

    def test_an_old_screen_doesnt_cancel_what_was_put_back(self, base, session_client, both, tasks, writes, cm):
        old = Target.objects.get(network="instagram")
        self.act(session_client, base, both, "cancel", target=str(old.pk))
        url = f"{base}/zil-publications/posts/{both.id}/"
        session_client.put(url, {"networks": ["instagram", "tiktok"]}, format="json")
        tasks.run()
        assert len(writes.posts["1"]) == 2
        answer = self.act(session_client, base, both, "cancel", target=str(old.pk)).json()
        assert answer["results"]["instagram"]["error"] == "changed_meanwhile"
        assert set(ZilPublication.objects.get().networks) == {"instagram", "tiktok"}

    def test_a_post_of_metricool_is_of_one_item(self, scheduled, brand, files):
        from django.db import IntegrityError, transaction

        other = make(brand.project, files, name="Otra")
        with pytest.raises(IntegrityError), transaction.atomic():
            Target.objects.create(
                publication=sheets.sheet_of(other, brand),
                account=scheduled.account,
                network="instagram",
                publish_at=scheduled.publish_at,
                post_uuid=scheduled.post_uuid,
            )

    def test_pausing_doesnt_hide_what_was_changed_there(self, scheduled, writes, cm, mails):
        only(writes)["media"] = ["https://static.metricool.com/otra.mp4"]
        watch(timezone.now() + timedelta(hours=1))
        assert kinds() == ["edited"]
        send.pause(scheduled, cm)
        send.resume(Target.objects.get(), cm)
        watch(timezone.now() + timedelta(hours=2))
        assert kinds() == ["edited"]

    def test_a_brand_paused_while_a_change_goes_stops_it_after(self, both, files, account, tasks, writes, cm, mails):
        files[both.id] = [{**VIDEO, "key": "drive:new", "hash": "hash-new"}]
        sheet = {**sheets.as_sheet(ZilPublication.objects.get(), both), "files": files[both.id]}
        send.edit(ZilPublication.objects.get(), sheet, cm)
        send.pause_brand(account, cm)
        tasks.run()
        assert [post["draft"] for post in writes.posts["1"].values()] == [True, True]


@pytest.mark.contract
@pytest.mark.django_db
class TestGuard:
    """What is scheduled isn't changed behind Metricool's back by any other door."""

    @pytest.fixture
    def base(self, brand, session_client, create_user):
        session_client.force_authenticate(user=create_user)
        return f"/api/workspaces/{brand.workspace.slug}/projects/{brand.project_id}"

    def test_the_item_it_hangs_from(self, base, session_client, scheduled, reel, brand, files):
        above, top = make(brand.project, files, name="Tanda"), make(brand.project, files, name="Mes")
        Issue.objects.filter(pk=reel.pk).update(parent=above)
        Issue.objects.filter(pk=above.pk).update(parent=top)
        answer = session_client.delete(f"{base}/issues/{top.id}/")
        assert (answer.status_code, answer.json()["issues"]) == (409, [str(reel.id)])
        assert Issue.objects.filter(pk=reel.pk).exists()

    def test_the_intake(self, base, session_client, scheduled, reel, brand):
        from plane.db.models import Intake, IntakeIssue

        same = {"project_id": brand.project_id, "workspace_id": brand.workspace_id}
        intake = Intake.objects.create(name="Intake", **same)
        IntakeIssue.objects.create(intake=intake, issue=reel, status=-1, **same)
        assert session_client.delete(f"{base}/inbox-issues/{reel.id}/").status_code == 409
        assert Issue.objects.filter(pk=reel.pk).exists()

    def test_its_files(self, base, session_client, scheduled, reel, brand, create_user):
        from plane.db.models import FileAsset

        def attach(pk=None):
            return FileAsset.objects.create(
                **({"id": pk} if pk else {}),
                asset="a.mp4",
                size=1,
                issue=reel,
                project_id=brand.project_id,
                workspace_id=brand.workspace_id,
                created_by=create_user,
                entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
                is_uploaded=True,
            )

        used, other = attach(VIDEO["key"].split(":")[1]), attach()
        url = f"/api/assets/v2/workspaces/{brand.workspace.slug}/projects/{brand.project_id}/issues/{reel.id}"
        assert session_client.delete(f"{url}/attachments/{used.id}/").status_code == 409
        assert session_client.delete(f"{url}/attachments/{other.id}/").status_code == 204
        used.refresh_from_db()
        assert used.is_deleted is False

    def test_its_drive_link(self, base, session_client, scheduled, reel, brand, monkeypatch):
        from plane.db.models import IssueLink

        link = IssueLink.objects.create(
            issue=reel, project_id=brand.project_id, workspace_id=brand.workspace_id, url="https://drive.google.com/x"
        )
        monkeypatch.setattr(zil_publication_media, "link_keys", lambda link: {VIDEO["key"]})
        url = f"{base}/issues/{reel.id}/issue-links/{link.id}/"
        assert session_client.delete(url).status_code == 409
        assert session_client.patch(url, {"url": "https://kfc.com"}, format="json").status_code == 409
        monkeypatch.setattr(zil_publication_media, "link_keys", lambda link: set())
        assert session_client.delete(url).status_code == 204

    def test_leaving_it_without_a_state(self, scheduled, reel):
        reel.refresh_from_db()
        assert change_refusal(reel, {"state": None}) is not None
        assert change_refusal(reel, {"state": reel.state}) is None

    def test_what_changed_in_the_item_is_told(self, base, session_client, scheduled, reel, brand):
        def told():
            url = f"{base}/zil-publications/posts/{reel.id}/"
            return [row["code"] for row in session_client.get(url).json()["problems"]]

        assert told() == []
        Issue.objects.filter(pk=reel.pk).update(description_html="<p>Otro texto</p>")
        IssueLabel.objects.create(
            issue=reel,
            label=Label.objects.get(project=brand.project, name="TikTok"),
            project=brand.project,
            workspace=brand.workspace,
        )
        assert told() == ["item_text", "item_labels"]
        assert only_text() == COPY

    @pytest.mark.parametrize(
        "path,body",
        [
            ("posts/{id}/", [1]),
            ("posts/{id}/", "x"),
            ("posts/{id}/", {"networks": [{}]}),
            ("posts/{id}/", {"files": [["a"]]}),
            ("posts/{id}/", {"cover": {"file": [1]}}),
            ("posts/{id}/", {"cover_preview": 5}),
            ("posts/{id}/", {"collaborators": 5}),
            ("posts/{id}/", {"follow": [{}]}),
            ("posts/{id}/", {"date": "0001-01-01"}),
            ("posts/{id}/", {"kind": []}),
        ],
    )
    def test_what_makes_no_sense_is_refused(self, base, session_client, reel, path, body):
        answer = session_client.put(f"{base}/zil-publications/{path.format(id=reel.id)}", body, format="json")
        assert (answer.status_code, answer.json()["code"]) == (400, "invalid")

    def test_characters_the_database_doesnt_take_are_left_out(self, base, session_client, reel):
        url = f"{base}/zil-publications/posts/{reel.id}/"
        body = r'{"text": "Ho\u0000la \ud83d", "outside": {"who": "A\u0000na", "reason": "mail"}}'
        assert session_client.put(url, body, content_type="application/json").status_code == 200
        publication = ZilPublication.objects.get()
        assert (publication.text, publication.outside["who"]) == ("Hola ", "Ana")


def only_text():
    return ZilPublication.objects.get().text
