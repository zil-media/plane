# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The brands' posts in Metricool, against a fake Metricool that moves, drops and mislabels them."""

from datetime import datetime, timedelta
from unittest import mock

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status

from plane.db.models import (
    Issue,
    IssueComment,
    Label,
    IssueLabel,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
    ZilBrandClient,
    ZilBrandCover,
    ZilBrandOps,
    ZilBrandProject,
    ZilBrandResponsible,
    ZilJobBeat,
    ZilMetricoolAccount,
    ZilMetricoolPost,
    ZilPublicationAlert as Alert,
)
from plane.utils import zil_metricool, zil_publications
from plane.utils.zil_brand_projects import apply_brand_roster
from plane.utils.zil_metricool import MetricoolError
from plane.utils.zil_publications import TZ, day_of_each, error_cause, match_accounts, watch

KFC = "0123456789abcdef0123d001"
WENDYS = "0123456789abcdef0123d002"
# a Tuesday at noon in Argentina
NOON = datetime(2026, 12, 22, 12, 0, tzinfo=TZ)


class FakeMetricool:
    """The parts of Metricool Ops reads. `posts` and `deleted` are per account; `down` breaks a call."""

    def __init__(self):
        self.profiles = {
            "1": {"name": "KFC Metricool", "picture": "", "handles": {"instagram": "kfc", "tiktok": "kfc"}},
            "2": {"name": "Otra cuenta", "picture": "", "handles": {"instagram": "otra.cuenta"}},
        }
        self.posts = {"1": {}, "2": {}}
        self.deleted = {"1": set(), "2": set()}
        self.down = {}
        self.reads = []

    def _check(self, *names):
        for name in names:
            if name in self.down:
                raise MetricoolError(self.down[name])

    def list_accounts(self):
        self._check("accounts")
        return self.profiles

    def list_posts(self, blog_id, start, end):
        self._check("posts", f"posts:{blog_id}")
        self.reads.append((blog_id, start, end))
        return [
            post
            for post in self.posts[blog_id].values()
            if start <= datetime.fromisoformat(post["publicationDate"]["dateTime"]) <= end
        ]

    def get_post(self, blog_id, post_id):
        return next((post for post in self.posts[blog_id].values() if str(post["id"]) == str(post_id)), None)

    def deleted_uuids(self, blog_id):
        return self.deleted[blog_id]

    def add(self, uuid, at, blog="1", network="instagram", status="PENDING", **extra):
        row = {"network": network, "status": status, "detailedStatus": extra.pop("detail", "")}
        if status == "PUBLISHED":
            row |= {"id": extra.pop("provider_id", "x"), "publicUrl": extra.pop("url", "https://instagram.com/p/x")}
        post = {
            "uuid": uuid,
            "id": abs(hash(uuid)) % 10**8,
            "publicationDate": {
                "dateTime": at.astimezone(TZ).strftime("%Y-%m-%dT%H:%M:%S"),
                "timezone": zil_metricool.TIMEZONE,
            },
            "text": "Llegó la promo\n#kfc",
            "providers": [row],
            "media": ["https://static.metricool.com/a.jpg"],
            "autoPublish": True,
            "draft": False,
            "instagramData": {"type": "REEL", "autoPublish": True} if network == "instagram" else None,
            **extra,
        }
        self.posts[blog][uuid] = post
        return post


@pytest.fixture(autouse=True)
def own_cache(settings):
    """The locks and what was read a minute ago are of one test only."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "zil"}}
    cache.clear()


@pytest.fixture
def metricool(monkeypatch):
    fake = FakeMetricool()
    monkeypatch.setenv("METRICOOL_KEY", "key")
    monkeypatch.setenv("METRICOOL_USER_ID", "9")
    for name in ("list_accounts", "list_posts", "get_post", "deleted_uuids"):
        monkeypatch.setattr(zil_metricool, name, getattr(fake, name))
    monkeypatch.setattr("plane.app.views.project.zil_publications.list_accounts", fake.list_accounts)
    return fake


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "plane.utils.agent_pipeline.notify.send",
        lambda to, subject, heading, paragraphs, *args, **kwargs: sent.append((to, subject, "\n".join(paragraphs))),
    )
    return sent


def person(workspace, email, project=None, role=15):
    user = User.objects.create(email=email, username=email, display_name=email.split("@")[0], first_name="")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    if project:
        ProjectMember.objects.create(project=project, member=user, role=role, workspace=workspace)
    return user


@pytest.fixture
def kfc(workspace, create_user):
    apply_brand_roster(
        workspace.id, [{"brandId": KFC, "name": "KFC"}, {"brandId": WENDYS, "name": "Wendy's"}], authoritative=True
    )
    return ZilBrandProject.objects.get(zil_brand_id=KFC).project


@pytest.fixture
def cm(workspace, kfc):
    user = person(workspace, "cm@zil.test", kfc)
    ops, _ = ZilBrandOps.objects.get_or_create(zil_brand_id=KFC)
    ops.community_managers.add(user)
    return user


@pytest.fixture
def account(kfc, metricool):
    return ZilMetricoolAccount.objects.create(
        zil_brand_id=KFC,
        blog_id="1",
        handles={"instagram": "kfc", "tiktok": "kfc"},
        linked_at=NOON - timedelta(days=30),
    )


def open_kinds():
    return sorted(Alert.objects.filter(resolved_at__isnull=True).values_list("kind", flat=True))


@pytest.mark.unit
@pytest.mark.parametrize(
    "detail,cause",
    [
        ("Instagram was disconnected", "connection"),
        ("Error getting Page Access Token", "connection"),
        ("(#10) Application does not have permission for this action", "connection"),
        ("Auto publish failed. Tiktok refresh token unknown error (-1)", "connection"),
        ("Publish Tiktok video error: The account type does not allow the specified privacy options: X", "privacy"),
        ("Media container not created by unknown cause", "file"),
        ("The media with 18,647 cannot be found.", "file"),
        ("Fatal", "unknown"),
        ("", "unknown"),
    ],
)
def test_the_cause_of_a_failure_is_read_from_metricools_words(detail, cause):
    assert error_cause(detail) == cause


@pytest.mark.contract
@pytest.mark.django_db
class TestWatch:
    def test_without_a_key_nothing_runs(self, account, metricool, monkeypatch):
        monkeypatch.delenv("METRICOOL_KEY")
        assert watch(NOON) == 0
        assert not ZilJobBeat.objects.exists()

    def test_reads_everything_once_an_hour_and_what_is_near_every_time(self, account, metricool, mails):
        metricool.add("far", NOON + timedelta(days=5))
        watch(NOON)
        assert ZilMetricoolPost.objects.get().post_uuid == "far"
        watch(NOON + timedelta(minutes=5))
        assert len(metricool.reads) == 1
        metricool.add("near", NOON + timedelta(minutes=90))
        watch(NOON + timedelta(minutes=60))
        assert len(metricool.reads) == 2
        watch(NOON + timedelta(minutes=65))
        assert len(metricool.reads) == 3
        assert metricool.reads[2][2] - metricool.reads[2][1] < timedelta(hours=7)

    def test_a_reading_with_nothing_new_writes_nothing(self, account, metricool, mails):
        metricool.add("a", NOON + timedelta(days=1))
        watch(NOON)
        before = ZilMetricoolPost.objects.get().updated_at
        watch(NOON + timedelta(hours=1))
        assert ZilMetricoolPost.objects.get().updated_at == before

    def test_two_watches_never_overlap(self, account, metricool):
        cache.add(zil_publications.LOCK, "1")
        assert watch(NOON) == 0
        assert metricool.reads == []

    def test_an_edited_post_is_the_same_post(self, account, metricool, mails):
        post = metricool.add("a", NOON + timedelta(days=1))
        watch(NOON)
        post.update(id=777, text="Otro texto")
        watch(NOON + timedelta(hours=1))
        saved = ZilMetricoolPost.objects.get()
        assert (saved.post_id, saved.text) == ("777", "Otro texto")

    def test_a_deleted_post_goes_and_a_restored_one_comes_back(self, account, metricool, mails):
        post = metricool.add("a", NOON + timedelta(hours=1))
        watch(NOON)
        metricool.posts["1"].clear()
        metricool.deleted["1"].add("a")
        watch(NOON + timedelta(minutes=5))
        assert ZilMetricoolPost.objects.get().removed_at is not None
        assert open_kinds() == []
        metricool.posts["1"]["a"] = post
        watch(NOON + timedelta(hours=1))
        assert ZilMetricoolPost.objects.get().removed_at is None

    def test_a_post_edited_and_moved_out_of_the_near_window_is_found(self, account, metricool, mails):
        post = metricool.add("a", NOON + timedelta(hours=1))
        watch(NOON)
        post.update(id=778)
        post["publicationDate"]["dateTime"] = "2027-01-10T10:00:00"
        watch(NOON + timedelta(minutes=5))
        saved = ZilMetricoolPost.objects.get()
        assert saved.missing_since is None and saved.removed_at is None
        assert saved.publish_at.astimezone(TZ).date().isoformat() == "2027-01-10"

    def test_a_post_that_vanishes_is_not_taken_for_deleted(self, account, metricool, mails, cm):
        metricool.add("a", NOON + timedelta(hours=1))
        watch(NOON)
        metricool.posts["1"].clear()
        watch(NOON + timedelta(minutes=5))
        saved = ZilMetricoolPost.objects.get()
        assert saved.removed_at is None and saved.missing_since is not None
        assert open_kinds() == ["unconfirmed"]

    def test_everything_vanishing_at_once_is_metricool_failing(self, account, metricool, mails, cm):
        for index in range(zil_publications.MAX_LOST + 1):
            metricool.add(f"p{index}", NOON + timedelta(days=1, hours=index))
        watch(NOON)
        watch(NOON + timedelta(minutes=50))
        metricool.posts["1"].clear()
        watch(NOON + timedelta(hours=1))
        assert not ZilMetricoolPost.objects.exclude(removed_at=None, missing_since=None).exists()
        assert open_kinds() == [] and mails == []

    def test_an_answer_it_does_not_understand_changes_nothing(self, account, metricool, mails):
        post = metricool.add("a", NOON + timedelta(days=1))
        watch(NOON)
        post["publicationDate"] = "mañana"
        with mock.patch.object(metricool, "list_posts", return_value=[post]):
            zil_metricool.list_posts = metricool.list_posts
            watch(NOON + timedelta(hours=1))
        assert ZilMetricoolAccount.objects.get().checked_at == NOON

    def test_one_account_failing_does_not_stop_the_others(self, account, metricool, mails):
        ZilMetricoolAccount.objects.create(zil_brand_id=WENDYS, blog_id="2", linked_at=NOON)
        metricool.add("w", NOON + timedelta(days=1), blog="2")
        metricool.down["posts:1"] = "down"
        assert watch(NOON) == 1
        assert ZilMetricoolPost.objects.get().post_uuid == "w"

    def test_an_account_unreadable_for_hours_is_said(self, account, metricool, mails, cm):
        ZilMetricoolAccount.objects.create(zil_brand_id=WENDYS, blog_id="2", linked_at=NOON)
        watch(NOON)
        metricool.down["posts:1"] = "down"
        watch(NOON + timedelta(hours=1))
        assert open_kinds() == []
        watch(NOON + timedelta(hours=4))
        assert open_kinds() == ["service"]
        metricool.down.clear()
        watch(NOON + timedelta(hours=4, minutes=5))
        assert open_kinds() == []


@pytest.mark.contract
@pytest.mark.django_db
class TestAlerts:
    def test_a_failure_reaches_the_cm_once(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(NOON)
        watch(NOON + timedelta(minutes=5))
        assert open_kinds() == ["failed"]
        assert [to for to, *_ in mails] == ["cm@zil.test"]
        assert "KFC" in mails[0][1] and "Fatal" not in mails[0][1]

    def test_a_false_error_that_later_reads_published_closes_by_itself(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(NOON)
        metricool.add("a", NOON - timedelta(minutes=10), status="PUBLISHED")
        watch(NOON + timedelta(minutes=5))
        assert open_kinds() == []

    def test_a_connection_down_is_one_email_however_many_posts_it_takes(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(minutes=30), status="ERROR", detail="Instagram was disconnected")
        for day in range(1, 16):
            metricool.add(f"f{day}", NOON + timedelta(days=day))
        watch(NOON)
        connection = Alert.objects.get(kind="connection")
        assert connection.at_risk == 15
        assert len(mails) == 1 and "15 publicaciones programadas" in mails[0][2]
        metricool.add("f1", NOON + timedelta(days=1), status="ERROR", detail="Instagram was disconnected")
        watch(NOON + timedelta(days=1, minutes=5))
        assert len(Alert.objects.filter(kind="failed", resolved_at__isnull=True)) == 2
        watch(NOON + timedelta(days=1, hours=3))
        assert [subject for _, subject, _ in mails if "Nadie" not in subject] == [mails[0][1]]
        assert len([subject for _, subject, _ in mails if "Nadie" in subject]) == 1

    def test_the_connection_closes_when_something_goes_out_again(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(hours=3), status="ERROR", detail="Instagram was disconnected")
        watch(NOON)
        assert "connection" in open_kinds()
        metricool.add("b", NOON - timedelta(minutes=5), status="PUBLISHED")
        watch(NOON + timedelta(minutes=5))
        assert open_kinds() == ["failed"]

    def test_a_network_not_connected_any_more_is_seen_before_it_fails(self, account, metricool, mails, cm):
        metricool.add("a", NOON + timedelta(days=9), network="tiktok")
        del metricool.profiles["1"]["handles"]["tiktok"]
        watch(NOON)
        alert = Alert.objects.get()
        assert (alert.kind, alert.network, alert.at_risk) == ("connection", "tiktok", 1)

    def test_another_account_connected_is_seen(self, account, metricool, mails, cm):
        metricool.add("a", NOON + timedelta(days=2))
        metricool.profiles["1"]["handles"]["instagram"] = "otra"
        watch(NOON)
        alert = Alert.objects.get()
        assert (alert.kind, alert.detail) == ("account_changed", "kfc → otra")

    def test_late_then_not_published(self, account, metricool, mails, cm):
        metricool.add("a", NOON)
        watch(NOON + timedelta(minutes=20))
        assert open_kinds() == []
        watch(NOON + timedelta(minutes=31))
        assert open_kinds() == ["late"]
        watch(NOON + timedelta(hours=3, minutes=1))
        assert open_kinds() == ["not_published"]

    def test_a_reminder_is_not_a_publication(self, account, metricool, mails, cm):
        manual = {"autoPublish": False, "provider_id": "", "url": ""}
        metricool.add("a", NOON - timedelta(minutes=20), status="PUBLISHED", **manual)
        watch(NOON)
        assert open_kinds() == []
        watch(NOON + timedelta(minutes=15))
        assert open_kinds() == ["manual"]

    def test_published_without_a_link_is_fine(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(hours=2), network="tiktok", status="PUBLISHED", url="")
        watch(NOON)
        assert open_kinds() == []

    def test_a_draft_is_said_the_day_before(self, account, metricool, mails, cm):
        metricool.add("a", NOON + timedelta(days=2), draft=True)
        watch(NOON)
        assert open_kinds() == []
        watch(NOON + timedelta(days=1, minutes=5))
        assert open_kinds() == ["draft"]

    def test_what_a_person_closed_stays_closed_until_it_happens_again(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(NOON)
        Alert.objects.update(resolved_at=NOON, resolved_by=cm)
        watch(NOON + timedelta(minutes=5))
        assert open_kinds() == []
        metricool.add("a", NOON + timedelta(hours=1), status="ERROR", detail="Fatal")
        watch(NOON + timedelta(hours=1, minutes=5))
        assert open_kinds() == ["failed"]

    def test_the_failures_from_before_the_link_are_not_news(self, account, metricool, mails, cm):
        ZilMetricoolAccount.objects.update(linked_at=NOON)
        metricool.add("a", NOON - timedelta(days=3), status="ERROR", detail="Fatal")
        watch(NOON)
        assert open_kinds() == [] and mails == []

    def test_an_email_that_could_not_be_sent_is_tried_again(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        with mock.patch("plane.utils.agent_pipeline.notify.send", side_effect=RuntimeError):
            watch(NOON)
        assert mails == []
        watch(NOON + timedelta(minutes=5))
        assert len(mails) == 1

    def test_whoever_covers_hears_it_instead(self, workspace, kfc, account, metricool, mails, cm):
        other = person(workspace, "cubre@zil.test", kfc)
        ZilBrandCover.objects.create(
            zil_brand_id=KFC, member=cm, cover=other, starts_on=NOON.date(), ends_on=NOON.date()
        )
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(NOON)
        assert [to for to, *_ in mails] == ["cubre@zil.test"]

    def test_nobody_taking_it_goes_to_the_admins_once(self, account, metricool, mails, cm, create_user):
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(NOON)
        mails.clear()
        for minutes in (60, 125, 130):
            watch(NOON + timedelta(minutes=minutes))
        assert [to for to, *_ in mails] == [create_user.email]
        assert mails[0][1].startswith("Nadie lo tomó")

    def test_taken_does_not_go_up(self, account, metricool, mails, cm):
        metricool.add("a", NOON - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(NOON)
        Alert.objects.update(taken_at=NOON, taken_by=cm)
        mails.clear()
        watch(NOON + timedelta(hours=3))
        assert mails == []

    def test_out_of_hours_it_says_urgent(self, account, metricool, mails, cm):
        night = NOON.replace(hour=22)
        metricool.add("a", night - timedelta(minutes=10), status="ERROR", detail="Fatal")
        watch(night)
        assert mails[0][1].startswith("Urgente.")

    def test_a_refused_key_is_told_to_the_admins_once(self, account, metricool, mails, cm, create_user):
        metricool.down["accounts"] = "auth"
        watch(NOON)
        watch(NOON + timedelta(minutes=5))
        assert [to for to, *_ in mails] == [create_user.email]
        assert not ZilJobBeat.objects.exists()
        metricool.down.clear()
        watch(NOON + timedelta(minutes=10))
        assert open_kinds() == []
        assert ZilJobBeat.objects.get().finished_at == NOON + timedelta(minutes=10)

    def test_a_short_outage_is_not_news(self, account, metricool, mails, cm):
        watch(NOON)
        metricool.down["accounts"] = "down"
        watch(NOON + timedelta(minutes=10))
        assert open_kinds() == []
        watch(NOON + timedelta(minutes=25))
        assert open_kinds() == ["service"]


@pytest.mark.contract
@pytest.mark.django_db
class TestDayOfEach:
    """What the morning email of each person says of their brands' posts."""

    def test_each_person_has_their_day_and_the_rest_are_not_there(self, account, metricool, mails, cm, workspace):
        person(workspace, "otro@zil.test")
        metricool.add("a", NOON + timedelta(hours=1))
        metricool.add("b", NOON + timedelta(days=1))
        watch(NOON)
        days = day_of_each(NOON)
        assert list(days) == [str(cm.id)]
        assert (days[str(cm.id)]["title"], days[str(cm.id)]["slug"]) == ("Lo que sale hoy", workspace.slug)
        (brand,) = days[str(cm.id)]["brands"]
        assert (brand["title"], brand["lines"]) == ("KFC", ["13:00 Reel"])
        assert brand["url"].endswith("/publications")
        assert days[str(cm.id)]["attention"] == []

    def test_on_friday_it_looks_through_monday(self, account, metricool, mails, cm):
        friday = datetime(2026, 12, 18, 9, 0, tzinfo=TZ)
        for days in (0, 3, 4):
            metricool.add(f"d{days}", friday + timedelta(days=days, hours=1))
        watch(friday)
        day = day_of_each(friday)[str(cm.id)]
        assert day["title"] == "Lo que sale hasta el lunes"
        assert day["brands"][0]["lines"] == ["18/12 10:00 Reel, 21/12 10:00 Reel. Guardia: sin Responsable asignado"]

    def test_on_friday_it_says_who_is_on_duty(self, account, metricool, mails, cm, workspace, kfc):
        friday = datetime(2026, 12, 18, 9, 0, tzinfo=TZ)
        head, cover = person(workspace, "resp@zil.test", kfc), person(workspace, "cubre@zil.test", kfc)
        ZilBrandResponsible.objects.create(zil_brand_id=KFC, workspace=workspace, member=head)
        sunday = friday.date() + timedelta(days=2)
        ZilBrandCover.objects.create(
            zil_brand_id=KFC, member=head, cover=cover, starts_on=sunday, ends_on=sunday + timedelta(days=5)
        )
        metricool.add("a", friday + timedelta(hours=1))
        watch(friday)
        assert day_of_each(friday)[str(cm.id)]["brands"][0]["lines"][0].endswith(". Guardia: resp, cubre")

    def test_what_needs_them_goes_apart_and_also_without_posts(self, account, metricool, mails, cm):
        watch(NOON)
        Alert.objects.create(account=account, kind=Alert.CONNECTION, network="instagram", opened_at=NOON)
        day = day_of_each(NOON)[str(cm.id)]
        assert day["brands"] == []
        (brand,) = day["attention"]
        assert (brand["title"], brand["lines"]) == (
            "KFC",
            ["Instagram está desconectado de Metricool o perdió un permiso."],
        )

    def test_it_says_when_metricool_could_not_be_read(self, account, metricool, mails, cm):
        metricool.add("a", NOON + timedelta(hours=5))
        watch(NOON)
        day = day_of_each(NOON + timedelta(hours=3))[str(cm.id)]
        assert day["attention"][0]["title"] == "Metricool"


@pytest.mark.unit
class TestMatchAccounts:
    def match(self, brands, *accounts):
        profiles = {
            str(number): {"name": name, "picture": "", "handles": {"instagram": user, "facebook": "277440675627319"}}
            for number, (name, user) in enumerate(accounts)
        }
        return match_accounts({name: {name} for name in brands}, profiles)

    @pytest.mark.parametrize(
        "brand,account",
        [
            ("Wendy's", ("WENDY///'S", "wendys_ar")),
            ("Almacén Sur", ("ALMACEN SUR", "")),
            ("KFC", ("Pollo", "kfc")),
            ("Girasol", ("girasol.ar", "girasol.ar")),
            ("Acme Hogar", ("LINEA BY ACME HOGAR", "lineabyacmehogar")),
            ("Girasol Panadería", ("girasol", "")),
        ],
    )
    def test_the_same_name_or_one_inside_the_other(self, brand, account):
        assert self.match([brand, "Nadie"], account, ("Ajena", "ajena")) == {brand: "0"}

    def test_a_short_name_inside_another_says_nothing(self):
        assert self.match(["KFC", "Gelato"], ("kfcfans", "kfcfans"), ("Gel", "gel")) == {}

    def test_a_doubt_is_a_persons(self):
        assert self.match(["Girasol"], ("Girasol Este", ""), ("Girasol Oeste", "")) == {}
        assert self.match(["Norte", "Norte Bar"], ("nortebardepizzas", "")) == {}
        assert self.match(["Norte"], ("Norte", ""), ("NORTE", "")) == {}

    def test_the_same_name_wins_over_a_similar_one(self):
        found = self.match(["Acme", "Acme Alimentos"], ("Acme Alimentos", ""), ("Acme", ""))
        assert found == {"Acme Alimentos": "0", "Acme": "1"}


@pytest.mark.contract
@pytest.mark.django_db
class TestLinkBrands:
    @pytest.fixture(autouse=True)
    def wendys(self, kfc, metricool, mails):
        metricool.profiles["2"] = {"name": "wendys.ar", "picture": "", "handles": {"instagram": "wendys.ar"}}

    def linked(self):
        return dict(ZilMetricoolAccount.objects.values_list("zil_brand_id", "blog_id"))

    def test_every_brand_is_linked_and_read_with_scheduling_off(self, metricool):
        assert watch(NOON) == 2
        assert self.linked() == {KFC: "1", WENDYS: "2"}
        assert not ZilMetricoolAccount.objects.filter(from_ops=True).exists()
        assert ZilMetricoolAccount.objects.get(blog_id="2").handles == {"instagram": "wendys.ar"}
        watch(NOON + timedelta(minutes=5))
        assert ZilMetricoolAccount.objects.count() == 2

    def test_a_brand_that_arrives_later_is_linked_then(self, metricool, workspace):
        metricool.profiles["3"] = {"name": "Girasol", "picture": "", "handles": {"instagram": "girasol.ar"}}
        metricool.posts["3"], metricool.deleted["3"] = {}, set()
        watch(NOON)
        apply_brand_roster(
            workspace.id, [{"brandId": "0123456789abcdef0123d003", "name": "Girasol"}], authoritative=False
        )
        watch(NOON + timedelta(minutes=5))
        assert self.linked()["0123456789abcdef0123d003"] == "3"

    def test_what_a_person_unlinked_stays_unlinked(self, api):
        client, _, project = api
        watch(NOON)
        assert client.delete(f"{project}/zil-metricool/").status_code == status.HTTP_204_NO_CONTENT
        watch(NOON + timedelta(minutes=5))
        assert self.linked() == {WENDYS: "2"}

    def test_what_a_person_linked_is_kept(self, metricool):
        ZilMetricoolAccount.objects.create(zil_brand_id=KFC, blog_id="2", linked_at=NOON)
        watch(NOON)
        assert self.linked() == {KFC: "2"}

    def test_neither_an_archived_brand_nor_an_account_with_nothing_connected(self, metricool, kfc):
        kfc.archived_at = NOON.date()
        kfc.save()
        metricool.profiles["2"]["handles"] = {}
        assert watch(NOON) == 0
        assert self.linked() == {}
        metricool.profiles["2"]["handles"] = {"instagram": "wendys.ar"}
        watch(NOON + timedelta(minutes=5))
        assert self.linked() == {WENDYS: "2"}


@pytest.fixture
def api(session_client, workspace, kfc):
    base = f"/api/workspaces/{workspace.slug}"
    return session_client, base, f"{base}/projects/{kfc.id}"


@pytest.mark.contract
@pytest.mark.django_db
class TestEndpoints:
    def test_an_admin_links_the_account_and_it_is_read(self, api, metricool, mails):
        client, _, project = api
        options = client.get(f"{project}/zil-metricool/?options=1").data
        assert options["can_link"] and [o["blog_id"] for o in options["options"]] == ["1", "2"]
        with mock.patch("plane.bgtasks.zil_publication_task.watch_publications.delay") as run:
            response = client.put(f"{project}/zil-metricool/", {"blog_id": "1"}, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["account"]["handles"]["instagram"] == "kfc"
        run.assert_called_once()

    def test_an_account_belongs_to_one_brand(self, api, metricool):
        client, _, project = api
        ZilMetricoolAccount.objects.create(zil_brand_id=WENDYS, blog_id="1", linked_at=timezone.now())
        response = client.put(f"{project}/zil-metricool/", {"blog_id": "1"}, format="json")
        assert response.status_code == status.HTTP_409_CONFLICT
        taken = {o["blog_id"]: o["taken_by"] for o in client.get(f"{project}/zil-metricool/?options=1").data["options"]}
        assert taken == {"1": "Wendy's", "2": None}

    def test_a_member_sees_it_but_neither_links_nor_lists_the_accounts(self, api, account, metricool, cm):
        client, _, project = api
        client.force_authenticate(user=cm)
        data = client.get(f"{project}/zil-metricool/?options=1").data
        assert data["account"]["blog_id"] == "1" and not data["can_link"] and "options" not in data
        assert client.put(f"{project}/zil-metricool/", {"blog_id": "2"}, format="json").status_code == 403
        assert client.delete(f"{project}/zil-metricool/").status_code == 403

    def test_a_guest_sees_nothing(self, api, account, metricool, workspace, kfc):
        client, _, project = api
        client.force_authenticate(user=person(workspace, "guest@zil.test", kfc, role=5))
        assert client.get(f"{project}/zil-publications/?month=2026-12").status_code == 403

    def test_the_month_with_its_states_and_alerts(self, api, account, metricool, mails):
        client, _, project = api
        now = timezone.now()
        metricool.add("bad", now - timedelta(minutes=5), status="ERROR", detail="Instagram was disconnected")
        metricool.add("next", now + timedelta(days=60))
        watch(now)
        month = now.astimezone(TZ).strftime("%Y-%m")
        data = client.get(f"{project}/zil-publications/?month={month}").data
        assert [p["networks"][0]["state"] for p in data["posts"]] == ["failed"]
        assert [a["kind"] for a in data["alerts"]] == ["connection", "failed"]
        assert "@kfc" in data["alerts"][0]["client_message"]
        assert data["watch"]["stale"] is False
        ZilMetricoolAccount.objects.update(checked_at=now - timedelta(minutes=95))
        assert client.get(f"{project}/zil-publications/?month={month}").data["watch"]["stale"] is True
        assert client.get(f"{project}/zil-publications/?month=nope").status_code == 400

    def test_taking_and_closing_an_alert(self, api, account, metricool, mails, create_user):
        client, _, project = api
        now = timezone.now()
        metricool.add("bad", now - timedelta(minutes=5), status="ERROR", detail="Fatal")
        watch(now)
        url = f"{project}/zil-publications/alerts/{Alert.objects.get().id}/"
        assert client.post(url, {"action": "take"}, format="json").data["taken_by"]["id"] == str(create_user.id)
        assert client.post(url, {"action": "release"}, format="json").data["taken_by"] is None
        assert client.post(url, {"action": "nope"}, format="json").status_code == 400
        assert client.post(url, {"action": "resolve"}, format="json").status_code == 200
        assert client.post(url, {"action": "resolve"}, format="json").status_code == 404

    def test_accepting_another_account_makes_it_the_brands(self, api, account, metricool, mails):
        client, _, project = api
        now = timezone.now()
        metricool.add("a", now + timedelta(days=1))
        metricool.profiles["1"]["handles"]["instagram"] = "kfc.ar"
        watch(now)
        client.post(
            f"{project}/zil-publications/alerts/{Alert.objects.get().id}/", {"action": "resolve"}, format="json"
        )
        watch(now + timedelta(hours=1))
        assert open_kinds() == []
        assert ZilMetricoolAccount.objects.get().handles["instagram"] == "kfc.ar"

    def test_an_alert_of_another_brand_is_not_reachable(self, api, account, metricool, mails):
        client, _, project = api
        other = ZilMetricoolAccount.objects.create(zil_brand_id=WENDYS, blog_id="2", linked_at=NOON)
        alert = Alert.objects.create(account=other, kind="failed", key="k", opened_at=NOON)
        response = client.post(f"{project}/zil-publications/alerts/{alert.id}/", {"action": "resolve"}, format="json")
        assert response.status_code == 404

    def test_covers_are_saved_with_the_brand(self, api, workspace, kfc, cm):
        client, _, project = api
        other = person(workspace, "cubre@zil.test", kfc)
        today = timezone.localdate(timezone=TZ)
        cover = {
            "member_id": str(cm.id),
            "cover_id": str(other.id),
            "starts_on": today.isoformat(),
            "ends_on": (today + timedelta(days=3)).isoformat(),
        }
        response = client.patch(f"{project}/zil-brand/", {"covers": [cover]}, format="json")
        assert response.data["ops"]["covers"] == [cover]
        for bad in (
            {**cover, "cover_id": str(cm.id)},
            {**cover, "ends_on": (today - timedelta(days=1)).isoformat()},
            {**cover, "starts_on": "2026-13-40"},
            {**cover, "cover_id": "nobody"},
            {**cover, "cover_id": None},
        ):
            assert client.patch(f"{project}/zil-brand/", {"covers": [bad]}, format="json").status_code == 400
        assert ZilBrandCover.objects.count() == 1


@pytest.mark.contract
@pytest.mark.django_db
class TestBoard:
    def _post(self, project, state, day, label=None):
        issue = Issue.objects.create(
            name="Post", project=project, workspace=project.workspace, target_date=day, state=state
        )
        if label:
            tag, _ = Label.objects.get_or_create(name=label, project=project, workspace=project.workspace)
            IssueLabel.objects.create(issue=issue, label=tag, project=project, workspace=project.workspace)
        return issue

    def test_the_month_in_numbers(self, api, account, metricool, mails, workspace, kfc, cm):
        client, base, _ = api
        now = timezone.now()
        month = (now.astimezone(TZ).date().replace(day=1) + timedelta(days=32)).replace(day=10)
        states = {s.name: s for s in State.objects.filter(project=kfc)}
        review = states["Aprobación cliente"]
        scheduled = states["Programado"]
        self._post(kfc, states["Guion"], month)
        asked = self._post(kfc, review, month)
        self._post(kfc, scheduled, month)
        self._post(kfc, scheduled, month)
        self._post(kfc, scheduled, month, label="Historia")
        guest = User.objects.create(email="cliente@kfc.test", username="cliente", display_name="cliente")
        ZilBrandClient.objects.create(
            brand_project=ZilBrandProject.objects.get(project=kfc), email=guest.email, user=guest
        )
        IssueComment.objects.create(
            issue=asked, project=kfc, workspace=workspace, actor=guest, access="EXTERNAL", comment_html="<p>?</p>"
        )
        at = datetime(month.year, month.month, month.day, 10, tzinfo=TZ)
        metricool.add("one", at)
        metricool.add("story", at, instagramData={"type": "STORY", "autoPublish": True})
        watch(now)
        data = client.get(f"{base}/zil-brands/board/?month={month:%Y-%m}").data
        row = next(b for b in data["brands"] if b["brand_id"] == KFC)
        assert row["calendar"] == {"unsent": 1, "waiting": 1, "changes": 0, "approved": 3, "missing_media": 4}
        assert row["metricool"] == {"scheduled": 2, "published": 0, "failed": 0}
        assert (row["unscheduled"], row["unanswered_comments"], row["cms"]) == (1, 1, ["cm"])
        assert row["paused"] is False
        ZilMetricoolAccount.objects.filter(zil_brand_id=KFC).update(paused_at=now)
        data = client.get(f"{base}/zil-brands/board/?month={month:%Y-%m}").data
        assert next(b for b in data["brands"] if b["brand_id"] == KFC)["paused"] is True
        other = next(b for b in data["brands"] if b["brand_id"] == WENDYS)
        assert row["attention"] == other["attention"] == 0
        assert other["metricool"] is None and other["last_client_visit_days"] is None

    def test_a_failure_someone_dealt_with_is_not_pending(self, api, account, metricool, mails, cm):
        client, base, _ = api
        now = timezone.now()
        metricool.add("bad", now - timedelta(minutes=5), status="ERROR", detail="Fatal")
        watch(now)
        url = f"{base}/zil-brands/board/?month={now.astimezone(TZ):%Y-%m}"

        def row():
            return next(b for b in client.get(url).data["brands"] if b["brand_id"] == KFC)

        assert (row()["attention"], row()["metricool"]["failed"]) == (1, 1)
        Alert.objects.update(resolved_at=now, resolved_by=cm)
        assert (row()["attention"], row()["metricool"]["failed"]) == (0, 1)

    def test_only_the_brands_the_person_works_on(self, api, account, metricool, cm):
        client, base, _ = api
        client.force_authenticate(user=cm)
        assert [b["brand_id"] for b in client.get(f"{base}/zil-brands/board/?month=2026-12").data["brands"]] == [KFC]


@pytest.mark.unit
class TestClient:
    def _answer(self, code, body=None):
        response = mock.Mock(status_code=code, text="", content=b"x")
        response.json.return_value = body
        return mock.patch("plane.utils.zil_metricool.requests.request", return_value=response)

    @pytest.mark.parametrize("code,error", [(401, "auth"), (403, "auth"), (429, "busy"), (500, "down")])
    def test_errors(self, code, error):
        with self._answer(code), pytest.raises(MetricoolError) as raised:
            zil_metricool.list_accounts()
        assert raised.value.code == error

    @pytest.mark.parametrize("body", [{}, {"data": None}, {"data": "x"}, {"error": "x"}, []])
    def test_an_odd_answer_is_never_an_empty_calendar(self, body):
        with self._answer(200, body), pytest.raises(MetricoolError):
            zil_metricool.list_posts("1", NOON, NOON)

    def test_a_missing_post_is_none(self):
        with self._answer(404):
            assert zil_metricool.get_post("1", "2") is None

    @pytest.mark.parametrize("code,error", [(400, "rejected"), (404, "not_found"), (429, "busy"), (502, "unknown")])
    def test_a_write_without_a_clear_no_may_have_been_done(self, code, error):
        with self._answer(code), pytest.raises(MetricoolError) as raised:
            zil_metricool.replace_post("1", "2", {})
        assert raised.value.code == error

    def test_the_key_is_not_in_the_error(self, monkeypatch):
        import requests

        monkeypatch.setenv("METRICOOL_KEY", "s3cret")
        with mock.patch("plane.utils.zil_metricool.requests.request", side_effect=requests.ConnectionError("s3cret")):
            with pytest.raises(MetricoolError) as raised:
                zil_metricool.list_accounts()
        assert raised.value.__cause__ is None and "s3cret" not in str(raised.value)
