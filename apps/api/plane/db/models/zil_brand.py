# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""One private project per Zil brand (Marca) in each Business Unit workspace that works it.

Zil Workspace owns brands and decides who works on each one; Ops only materialises that:
`plane.utils.zil_brand_projects` applies the roster Zil pushes to
POST /api/zil/sync/brand-projects/. The brand → project mapping lives here, never in
`Project.external_id` (that one belongs to the ERP entity links).
"""

# Python imports
import uuid

# Django imports
from django.conf import settings
from django.db import models

# Module imports
from .base import BaseModel


class ZilBrandProject(BaseModel):
    """A project Zil manages: a brand's project, or the private "Migración" project of a workspace.

    `identifier` is the work item key prefix allocated when the project was made; it never
    changes, since it is part of every work item key (`KFC-123`). `auto_name` is the last name the
    sync gave the project: a project renamed by hand keeps its name.

    What Ops itself keeps on the brand (CMs, líderes, Drive links) is in `ZilBrandOps`, one per
    brand and shared by every workspace that works it.
    """

    BRAND_KIND = "brand"
    MIGRATION_KIND = "migration"
    KIND_CHOICES = ((BRAND_KIND, "Brand"), (MIGRATION_KIND, "Migration"))

    ACTIVE = "active"
    ARCHIVED = "archived"

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="zil_brand_projects")
    project = models.OneToOneField("db.Project", on_delete=models.CASCADE, related_name="zil_brand")
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=BRAND_KIND)
    zil_brand_id = models.CharField(max_length=24, blank=True, default="")
    auto_name = models.CharField(max_length=255, blank=True, default="")
    identifier = models.CharField(max_length=12, blank=True, default="")
    logo_url = models.TextField(blank=True, default="")
    color = models.CharField(max_length=16, blank=True, default="")
    status = models.CharField(max_length=16, default=ACTIVE)
    synced_at = models.DateTimeField(null=True, blank=True)
    members_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Brand Project"
        verbose_name_plural = "Zil Brand Projects"
        db_table = "zil_brand_projects"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "zil_brand_id"],
                condition=models.Q(deleted_at__isnull=True, kind="brand"),
                name="zil_brand_project_unique_per_workspace",
            ),
            models.UniqueConstraint(
                fields=["workspace"],
                condition=models.Q(deleted_at__isnull=True, kind="migration"),
                name="zil_migration_project_unique_per_workspace",
            ),
        ]

    def __str__(self):
        return f"{self.zil_brand_id or self.kind} -> {self.project_id}"


class ZilBrandOps(BaseModel):
    """What Ops keeps on a brand, loaded from the "Marca" tab and never touched by the sync.

    One per Zil brand, not per workspace: a brand worked by several Business Units (Meraki, Zil,
    Marketwise) shows the same CMs and Drive links in each of their workspaces. Each unit's
    Responsable is its own (`ZilBrandResponsible`).
    """

    zil_brand_id = models.CharField(max_length=24)
    community_managers = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="zil_brand_ops_as_cm"
    )
    # [{"name": "Fotos", "url": "https://drive.google.com/…"}], in the order people loaded them
    materials_links = models.JSONField(default=list, blank=True)
    finals_links = models.JSONField(default=list, blank=True)
    # who approves, what to avoid, what is pending: read by whoever reviews a post before it is scheduled
    note = models.TextField(blank=True, default="")
    # someone unlinked its Metricool account: only people link it again (utils.zil_publications.link_brands)
    metricool_by_hand = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Zil Brand Ops"
        verbose_name_plural = "Zil Brand Ops"
        db_table = "zil_brand_ops"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["zil_brand_id"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_brand_ops_unique_brand",
            )
        ]

    def __str__(self):
        return self.zil_brand_id


class ZilBrandKnowledge(BaseModel):
    """Something a brand's client (or the team) already said, so nobody asks it or gets it wrong again.

    One per fact and per Zil brand, like `ZilBrandOps`: every workspace that works the brand reads and
    writes the same ones. An agent keeps them up to date and people correct them, under the rules of
    `plane.utils.zil_brand_knowledge`. Internal: neither the portal nor a project guest ever gets one.

    A fact that changed is a new row and the one it takes the place of points at it (`replaced_by`)."""

    TOPICS = ("business", "voice", "content", "visual", "limits", "process")

    CLIENT = "client"
    TEAM = "team"
    SIDES = (CLIENT, TEAM)

    SCRIPT = "script"
    PUBLICATION = "publication"
    WHATSAPP = "whatsapp"
    CALL = "call"
    FILE = "file"
    SOURCES = (SCRIPT, PUBLICATION, WHATSAPP, CALL, FILE, TEAM)

    CURRENT = "current"
    REPLACED = "replaced"
    RETIRED = "retired"

    zil_brand_id = models.CharField(max_length=24)
    topic = models.CharField(max_length=16)
    text = models.CharField(max_length=600)
    # a fact, a legal limit, something not negotiable; else a preference
    fixed = models.BooleanField(default=False)
    # who said it, when, and their literal words
    side = models.CharField(max_length=8, default=TEAM)
    said_by = models.CharField(max_length=255, blank=True, default="")
    said_on = models.DateField(null=True, blank=True)
    quote = models.TextField(blank=True, default="")
    # where: "comment:<uuid>", "script:<uuid>", "material:<id>", "call:<id>", "file:<id>" or "asset:<id>"
    # (a file of the brand, in Workspace or in Drive), and how people read it
    source = models.CharField(max_length=16, default=TEAM)
    source_ref = models.CharField(max_length=120, blank=True, default="")
    source_label = models.CharField(max_length=200, blank=True, default="")
    status = models.CharField(max_length=16, default=CURRENT)
    replaced_by = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replaces")
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    ended_reason = models.CharField(max_length=600, blank=True, default="")

    class Meta:
        verbose_name = "Zil Brand Knowledge"
        verbose_name_plural = "Zil Brand Knowledge"
        db_table = "zil_brand_knowledge"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["zil_brand_id", "status"], name="zil_brand_knowledge_idx")]

    def __str__(self):
        return f"{self.zil_brand_id} {self.topic}: {self.text[:40]} ({self.status})"


class ZilBrandPass(BaseModel):
    """How far the agent has read a brand: what came in after `read_until` is what it reads next."""

    zil_brand_id = models.CharField(max_length=24)
    read_until = models.DateTimeField()
    note = models.CharField(max_length=600, blank=True, default="")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        verbose_name = "Zil Brand Pass"
        verbose_name_plural = "Zil Brand Passes"
        db_table = "zil_brand_passes"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["zil_brand_id"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_brand_pass_unique_brand",
            )
        ]

    def __str__(self):
        return f"{self.zil_brand_id} until {self.read_until:%Y-%m-%d %H:%M}"


class ZilBrandResponsible(BaseModel):
    """Who answers for a brand in one Business Unit (workspace): one Responsable per unit.

    Loaded from the "Marca" tab and never touched by the sync, like `ZilBrandOps`.
    """

    zil_brand_id = models.CharField(max_length=24)
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="zil_brand_responsibles")
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_brand_responsible_of"
    )

    class Meta:
        verbose_name = "Zil Brand Responsible"
        verbose_name_plural = "Zil Brand Responsibles"
        db_table = "zil_brand_responsibles"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["zil_brand_id", "workspace"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_brand_responsible_unique_unit",
            )
        ]

    def __str__(self):
        return f"{self.zil_brand_id} @ {self.workspace_id}"


class ZilBrandMember(BaseModel):
    """Who Zil wants in a brand's project, by email.

    Kept even for people who never signed in to Ops (there is no Plane user to make a member
    of yet): their first sign-in applies it.
    """

    brand_project = models.ForeignKey(ZilBrandProject, on_delete=models.CASCADE, related_name="desired_members")
    email = models.CharField(max_length=255)
    role = models.PositiveSmallIntegerField(default=15)

    class Meta:
        verbose_name = "Zil Brand Member"
        verbose_name_plural = "Zil Brand Members"
        db_table = "zil_brand_members"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["brand_project", "email"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_brand_member_unique_email",
            )
        ]
        indexes = [models.Index(fields=["email"], name="zil_brand_member_email_idx")]

    def __str__(self):
        return f"{self.email} -> {self.brand_project_id}"


class ZilBrandClient(BaseModel):
    """A client contact of a brand: sees that brand's portal in this workspace, nothing of Ops.

    Zil pushes them in the brand roster with `role: "client"`. A client is never a project or
    workspace member, so the team's Ops stays closed to them whatever URL they open. `user` is their
    Ops account (made by the sync when they had none); it stays empty only for a deactivated one.
    """

    brand_project = models.ForeignKey(ZilBrandProject, on_delete=models.CASCADE, related_name="clients")
    email = models.CharField(max_length=255)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_brand_client_of"
    )
    # what they are to the brand: its client contact, or a production collaborator (filmmaker, editor,
    # creator) whom the team put on the brand in Zil. A collaborator signs in with their Zil account
    # (no invitation) and sees only the shoots ("tandas") they were put on, never the client's portal.
    CLIENT_KIND = "client"
    FILMMAKER_KIND = "filmmaker"
    EDITOR_KIND = "editor"
    CREATOR_KIND = "creator"
    COLLABORATOR_KINDS = (FILMMAKER_KIND, EDITOR_KIND, CREATOR_KIND)
    KIND_CHOICES = (
        (CLIENT_KIND, "Client"),
        (FILMMAKER_KIND, "Filmmaker"),
        (EDITOR_KIND, "Editor"),
        (CREATOR_KIND, "Creator"),
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=CLIENT_KIND)
    # the portal invitation (plane.utils.zil_client_portal): sha256 of the single-use link's token,
    # emptied once used; a new invitation replaces the old one
    invite_token_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    invited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Brand Client"
        verbose_name_plural = "Zil Brand Clients"
        db_table = "zil_brand_clients"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["brand_project", "email"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_brand_client_unique_email",
            )
        ]
        indexes = [models.Index(fields=["email"], name="zil_brand_client_email_idx")]

    def __str__(self):
        return f"{self.email} -> {self.brand_project_id} ({self.kind})"


class ZilClientPortal(BaseModel):
    """A brand project's client portal: its calendar and its "Cliente" pages folder, for its clients.

    Off until the team turns it on in the "Marca" tab. While the brand is archived (suspended or
    dropped in Zil) its clients are paused, whatever `enabled` says.
    """

    project = models.OneToOneField("db.Project", on_delete=models.CASCADE, related_name="zil_client_portal")
    enabled = models.BooleanField(default=False)
    pages_folder = models.ForeignKey(
        "db.Page", on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_client_portals"
    )
    # how many rounds of changes the client has per post, and how many business days (Monday to
    # Friday) from its first review to ask for them (0: no limit), set in the "Marca" tab
    change_rounds = models.PositiveSmallIntegerField(default=1)
    change_days = models.PositiveSmallIntegerField(default=7)
    # who reads the scripts before the client does: the brand's agent, up to `script_rounds` times each, and
    # then the person without whose approval none is sent (see ZilScriptCheck)
    script_agent = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    script_rounds = models.PositiveSmallIntegerField(default=2, db_default=2)
    script_approver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # the months whose calendar the clients were told of: {"2027-01": {"at": when, "posts": {id: print of
    # what they saw}}}, to say what changed the next time (plane.utils.zil_client_email)
    told_months = models.JSONField(default=dict, db_default=models.Value({}, models.JSONField()))

    class Meta:
        verbose_name = "Zil Client Portal"
        verbose_name_plural = "Zil Client Portals"
        db_table = "zil_client_portals"
        ordering = ("-created_at",)

    def __str__(self):
        return f"portal {self.project_id} ({'on' if self.enabled else 'off'})"


class ZilPageComment(BaseModel):
    """A comment on a page of a brand's "Cliente" folder: the client and the team talk about a document.

    Every one is seen by the brand's clients (the folder is what the portal shows), like an external
    comment on a work item. Plane has no page comments; these exist only for the client portal.
    """

    page = models.ForeignKey("db.Page", on_delete=models.CASCADE, related_name="zil_client_comments")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_page_comments")
    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="zil_page_comments")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_page_comments")
    comment_html = models.TextField(blank=True, default="<p></p>")
    comment_stripped = models.TextField(blank=True, default="")
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Page Comment"
        verbose_name_plural = "Zil Page Comments"
        db_table = "zil_page_comments"
        ordering = ("created_at",)
        indexes = [models.Index(fields=["page", "created_at"], name="zil_page_comment_page_idx")]

    def save(self, *args, **kwargs):
        from django.utils.html import strip_tags

        self.comment_stripped = strip_tags(self.comment_html or "").strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"comment on {self.page_id} by {self.actor_id}"


class ZilBrandRoster(BaseModel):
    """The `computed_at` of the last brand roster a workspace applied (the ordering stamp).

    A workspace that has one gets its brands as projects: its clients folder is gone, and the
    old client-folders push no longer applies to it.
    """

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="zil_brand_rosters")
    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Brand Roster"
        verbose_name_plural = "Zil Brand Rosters"
        db_table = "zil_brand_rosters"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["workspace"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_brand_roster_unique_per_workspace",
            )
        ]

    def __str__(self):
        return f"{self.workspace_id} @ {self.synced_at}"


class ZilCommentMoment(BaseModel):
    """The second of a post's video a client's comment points at ("at 0:42 of Reel.mp4").

    The comment itself is an ordinary external comment of the work item, so Ops, its notices and
    its emails show it; its text starts with `label_html` ("0:42 · Reel.mp4") for whoever reads it
    there. `media` is the portal's id of the video: an attachment's id, or "drive:<file id>".
    """

    comment = models.OneToOneField("db.IssueComment", on_delete=models.CASCADE, related_name="zil_moment")
    media = models.CharField(max_length=255)
    seconds = models.PositiveIntegerField()
    label_html = models.TextField()

    class Meta:
        verbose_name = "Zil Comment Moment"
        verbose_name_plural = "Zil Comment Moments"
        db_table = "zil_comment_moments"

    def __str__(self):
        return f"{self.comment_id} at {self.seconds}s of {self.media}"


class ZilPostReview(BaseModel):
    """What a client can still do on a post shared with them. Whether they see it is only the "Visible al
    cliente" label. The window for changes opens when it is shared and again each time the team asks for
    their approval (`started_at`), and lasts the brand's `change_days` business days; each "Enviar
    cambios" uses a round."""

    issue = models.OneToOneField("db.Issue", on_delete=models.CASCADE, related_name="zil_review")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_post_reviews")
    started_at = models.DateTimeField()
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_published_posts"
    )
    rounds_used = models.PositiveSmallIntegerField(default=0)
    # the client who approved it from the portal (it moved on to "Programado"); cleared by "Deshacer"
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_approved_posts"
    )
    # the state the post was in before the approval, to go back to on "Deshacer"
    approved_from = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Zil Post Review"
        verbose_name_plural = "Zil Post Reviews"
        db_table = "zil_post_reviews"

    def __str__(self):
        return f"review of {self.issue_id}: {self.rounds_used} rounds since {self.started_at:%Y-%m-%d}"


class ZilChangeDraft(BaseModel):
    """A change a client is writing on a post, not sent yet: only they see it, until "Enviar cambios"
    turns their drafts into comments for the team (one round). Optionally at a second of a video."""

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="zil_change_drafts")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_change_drafts")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_change_drafts")
    text = models.TextField()
    media = models.CharField(max_length=255, blank=True, default="")
    seconds = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Change Draft"
        verbose_name_plural = "Zil Change Drafts"
        db_table = "zil_change_drafts"
        ordering = ("created_at",)
        indexes = [models.Index(fields=["issue", "actor"], name="zil_change_draft_issue_idx")]

    def __str__(self):
        return f"draft on {self.issue_id} by {self.actor_id}"


class ZilClientStatesTemplate(BaseModel):
    """The project whose states every brand (client) project of a workspace uses.

    Chosen by a workspace admin. Applying it gives every client its states, moving work items
    by state group (`plane.utils.zil_client_states`); new client projects are born with them.
    """

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="zil_client_states_templates")
    template_project = models.ForeignKey(
        "db.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_client_states_template_of"
    )
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Client States Template"
        verbose_name_plural = "Zil Client States Templates"
        db_table = "zil_client_states_templates"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["workspace"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_client_states_template_unique_per_workspace",
            )
        ]

    def __str__(self):
        return f"{self.workspace_id} <- {self.template_project_id}"


class ZilScriptBatch(BaseModel):
    """A batch of scripts the team writes straight in Ops ("Guiones de diciembre"), in the brand's
    "Guiones" tab. Each script is the first stage of a post (a work item) of the brand's calendar."""

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_script_batches")
    title = models.CharField(max_length=255)

    class Meta:
        verbose_name = "Zil Script Batch"
        verbose_name_plural = "Zil Script Batches"
        db_table = "zil_script_batches"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.title} ({self.project_id})"


class ZilScript(BaseModel):
    """A script of a batch, on its post: the post's name is the script's title and its target date
    the publish date. `content` keeps the document as the team wrote it (`body_html`) and what the
    client reads out of it: details, objective, parts (label, time, voice, screen, visual), questions
    and the copy / references / production boxes.

    `status` is where the client's review is: "draft" (not sent), "review" (sent, waiting),
    "approved", "changes" or "discarded". A script sent again after changes is a new `version`."""

    DRAFT = "draft"
    REVIEW = "review"
    APPROVED = "approved"
    CHANGES = "changes"
    DISCARDED = "discarded"
    STATUSES = (DRAFT, REVIEW, APPROVED, CHANGES, DISCARDED)

    batch = models.ForeignKey(ZilScriptBatch, on_delete=models.CASCADE, related_name="scripts")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_scripts")
    issue = models.OneToOneField("db.Issue", on_delete=models.CASCADE, related_name="zil_script")
    position = models.PositiveIntegerField(default=0)
    code = models.CharField(max_length=32, blank=True, default="")
    content = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default=DRAFT)
    version = models.PositiveIntegerField(default=1)
    # the first time it reached the client: its window for changes counts from here
    sent_at = models.DateTimeField(null=True, blank=True)
    rounds_used = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "Zil Script"
        verbose_name_plural = "Zil Scripts"
        db_table = "zil_scripts"
        ordering = ("position", "created_at")

    def __str__(self):
        return f"{self.code} {self.issue_id} ({self.status})"


class ZilScriptVerdict(BaseModel):
    """What a client decided on a script, not sent yet: only they see it until "Enviar revisión".

    `decision` is "approved", "changes", "discarded" or empty; `comments` are their comments on a
    passage ([{id, part_id, quote, text}]), `answers` their answers to the questions ({id: text}) and
    `reactions` what they think of each reference video ({link: "fire" | "like" | "doubt" | "dislike"})."""

    script = models.ForeignKey(ZilScript, on_delete=models.CASCADE, related_name="verdicts")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_script_verdicts")
    decision = models.CharField(max_length=16, blank=True, default="")
    comments = models.JSONField(default=list)
    answers = models.JSONField(default=dict)
    reactions = models.JSONField(default=dict)
    reason = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "Zil Script Verdict"
        verbose_name_plural = "Zil Script Verdicts"
        db_table = "zil_script_verdicts"
        ordering = ("created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["script", "actor"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_script_verdict_unique_actor",
            )
        ]

    def __str__(self):
        return f"{self.actor_id} on {self.script_id}: {self.decision or '-'}"


class ZilScriptVersion(BaseModel):
    """A copy of a script in its history, like a doc's version history.

    "sent": the copy the client got (v1, v2… in `number`); the portal shows the latest one, never the
    text the team is still editing, and keeps what the client asked for on it (`feedback`).
    "edit": the team's own saves, one row per person and stretch of work (a person's saves within
    `EDIT_STRETCH` minutes of their last one update the same row), so any earlier text can be restored.
    "aside": what a person was writing when someone else's save got in first. It never was the script's text;
    it is kept so they can bring it back.
    """

    SENT = "sent"
    EDIT = "edit"
    ASIDE = "aside"
    EDIT_STRETCH = 10

    script = models.ForeignKey(ZilScript, on_delete=models.CASCADE, related_name="versions")
    kind = models.CharField(max_length=8, default=EDIT)
    number = models.PositiveIntegerField(null=True, blank=True)
    content = models.JSONField(default=dict)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_script_versions"
    )
    # what the client asked for on a sent copy: [{part_id, quote, text}] and {question text: answer}
    feedback = models.JSONField(default=dict)

    class Meta:
        verbose_name = "Zil Script Version"
        verbose_name_plural = "Zil Script Versions"
        db_table = "zil_script_versions"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["script", "kind"], name="zil_script_version_kind_idx")]

    def __str__(self):
        return f"{self.script_id} {self.kind} {self.number or ''}"


class ZilScriptComment(BaseModel):
    """A comment on a passage of a script, kept beside the document and not inside it: the text carries
    a mark with the comment's id, so the passage follows the edits.

    The client's (`from_client`) come from the review they sent on copy `version`: each has to be
    resolved before the script goes back to them. The team's are internal, and so is every reply: none
    of this ever reaches the portal. A resolved comment says who took care of it, when, and how the
    passage read then (`resolved_quote`, null when the passage was taken out)."""

    script = models.ForeignKey(ZilScript, on_delete=models.CASCADE, related_name="comments")
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="replies")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_script_comments"
    )
    from_client = models.BooleanField(default=False)
    version = models.PositiveIntegerField(null=True, blank=True)
    part_id = models.CharField(max_length=64, blank=True, default="")
    # the passage as it read when it was commented, and where: its block in the document and which one of
    # the times it reads there. The text's own mark says it better, but a save of someone who hadn't seen
    # the comment yet takes the mark away: this is what ties it again
    quote = models.TextField(blank=True, default="")
    block = models.CharField(max_length=64, blank=True, default="")
    nth = models.PositiveSmallIntegerField(default=0)
    text = models.TextField()
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="zil_script_comments_resolved",
    )
    resolved_quote = models.TextField(null=True, blank=True)
    # what the brand already said that backs it (an agent's comment always has some)
    knowledge = models.ManyToManyField(ZilBrandKnowledge, blank=True, related_name="script_comments")
    # what would read in place of the passage, ready to be accepted (an agent's)
    suggestion = models.TextField(blank=True, default="", db_default="")

    class Meta:
        verbose_name = "Zil Script Comment"
        verbose_name_plural = "Zil Script Comments"
        db_table = "zil_script_comments"
        ordering = ("created_at",)

    def __str__(self):
        return f"{self.script_id} {'client' if self.from_client else 'team'}: {self.text[:40]}"


class ZilScriptCheck(BaseModel):
    """One time a script was handed over for its review inside the team, before the client gets it. The last
    one says where the script is (`stage`): "agent" is reading it, it was "returned" to who writes it, it
    waits for the "approver", or it is "approved".

    `content` is the text as it was handed over: what the agent reads the next one against. Once it is
    approved it is the text they approved. `marks` are the comments it was returned for or, when the agent
    had no more rounds, those it leaves to the approver."""

    AGENT = "agent"
    RETURNED = "returned"
    APPROVER = "approver"
    APPROVED = "approved"

    script = models.ForeignKey(ZilScript, on_delete=models.CASCADE, related_name="checks")
    # the scripts handed over together: what comes out of them is told once
    asked = models.UUIDField(default=uuid.uuid4, db_index=True)
    asked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    stage = models.CharField(max_length=16)
    content = models.JSONField(default=dict)
    # the agent it was handed to (none when it went straight to the approver) and when it finished
    reader = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    read_at = models.DateTimeField(null=True, blank=True)
    # the person who returned or approved it
    answered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    answered_at = models.DateTimeField(null=True, blank=True)
    marks = models.JSONField(default=list)

    class Meta:
        verbose_name = "Zil Script Check"
        verbose_name_plural = "Zil Script Checks"
        db_table = "zil_script_checks"
        ordering = ("created_at",)

    def __str__(self):
        return f"{self.script_id} {self.stage}"


class ZilPortalVisit(BaseModel):
    """A client's stretch in their brand's portal, for the team ("Último ingreso" in the Marca tab).

    The portal says it's open when it loads and again on every post the client opens; one within
    `STRETCH` minutes of the client's last one extends that row instead of starting a new one. The
    team previewing the portal is never recorded."""

    STRETCH = 30

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_portal_visits")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_portal_visits")
    started_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()

    class Meta:
        verbose_name = "Zil Portal Visit"
        verbose_name_plural = "Zil Portal Visits"
        db_table = "zil_portal_visits"
        ordering = ("-last_seen_at",)
        indexes = [models.Index(fields=["project", "user", "-last_seen_at"], name="zil_portal_visit_last_idx")]

    def __str__(self):
        return f"{self.user_id} in {self.project_id} since {self.started_at:%Y-%m-%d %H:%M}"


class ZilPostView(BaseModel):
    """A client opening a post in the portal: when first and last, and how many times (openings
    within `STRETCH` minutes of the last one count once, so stepping back and forth isn't a visit)."""

    STRETCH = 10

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_post_views")
    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="zil_post_views")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_post_views")
    first_seen_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    views = models.PositiveIntegerField(default=1)

    class Meta:
        verbose_name = "Zil Post View"
        verbose_name_plural = "Zil Post Views"
        db_table = "zil_post_views"
        constraints = [
            models.UniqueConstraint(
                fields=["issue", "user"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_post_view_unique_user",
            )
        ]

    def __str__(self):
        return f"{self.user_id} saw {self.issue_id} {self.views}x"


class ZilVideoWatch(BaseModel):
    """How much of a post's video a client watched: the stretches of seconds they actually played
    (`seen`, merged [[start, end]], so replaying or jumping ahead doesn't add up) out of `duration`."""

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_video_watches")
    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="zil_video_watches")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_video_watches")
    # the portal's id of the video (an attachment's id or "drive:<file id>") and its name then
    media = models.CharField(max_length=128)
    name = models.CharField(max_length=255, blank=True, default="")
    seen = models.JSONField(default=list)
    watched = models.PositiveIntegerField(default=0)
    duration = models.PositiveIntegerField(default=0)
    last_watched_at = models.DateTimeField()

    class Meta:
        verbose_name = "Zil Video Watch"
        verbose_name_plural = "Zil Video Watches"
        db_table = "zil_video_watches"
        constraints = [
            models.UniqueConstraint(
                fields=["issue", "user", "media"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_video_watch_unique_media",
            )
        ]

    def __str__(self):
        return f"{self.user_id} watched {self.watched}/{self.duration}s of {self.media}"


class ZilShoot(BaseModel):
    """A shoot ("tanda"): one shooting day of a brand with all its pieces, edited together.

    The tanda is a work item whose sub-items are its pieces. Moving the tanda moves its pieces with
    it up to "Revisión interna" (plane.utils.zil_shoots); from there each piece moves on its own,
    because the client approves them one by one. The filmmaker is one of the brand's collaborators
    (a portal account, never a project member, so never a Plane assignee); the editor is the tanda's
    assignee, as anyone of the team.
    """

    issue = models.OneToOneField("db.Issue", on_delete=models.CASCADE, related_name="zil_shoot")
    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="zil_shoots")
    shoot_date = models.DateField(null=True, blank=True)
    location = models.CharField(max_length=255, blank=True, default="")
    filmmaker = models.ForeignKey(
        ZilBrandClient, on_delete=models.SET_NULL, null=True, blank=True, related_name="shoots"
    )
    # "Grabado": the filmmaker's link to the raw footage, and when and who pressed it
    recorded_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="zil_recorded_shoots"
    )
    recorded_link = models.URLField(max_length=2000, blank=True, default="")
    # the script batch it was built from ("Armar tanda" in the Guiones tab), so it takes the scripts
    # approved later too
    script_batch = models.ForeignKey(
        "db.ZilScriptBatch", on_delete=models.SET_NULL, null=True, blank=True, related_name="shoots"
    )
    # the filmmaker's email the day before the shoot, sent once per date
    reminded_for = models.DateField(null=True, blank=True)
    # the shoot's folder in the brand's Drive (JORNADAS/<date>), made by Zil Workspace when the date is set
    drive_folder_url = models.URLField(max_length=2000, blank=True, default="")
    drive_folder_date = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Shoot"
        verbose_name_plural = "Zil Shoots"
        db_table = "zil_shoots"
        ordering = ("shoot_date", "created_at")

    def __str__(self):
        return f"shoot {self.issue_id} on {self.shoot_date}"


class ZilBrandCover(BaseModel):
    """ "Cubre": someone who gets a brand's notices instead of a CM or Responsable who is away, from
    one day to another (both included). Loaded from the "Marca" tab, like `ZilBrandOps`."""

    zil_brand_id = models.CharField(max_length=24)
    member = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_brand_absences")
    cover = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zil_brand_covers")
    starts_on = models.DateField()
    ends_on = models.DateField()

    class Meta:
        verbose_name = "Zil Brand Cover"
        verbose_name_plural = "Zil Brand Covers"
        db_table = "zil_brand_covers"
        ordering = ("starts_on", "created_at")
        indexes = [models.Index(fields=["zil_brand_id", "ends_on"], name="zil_brand_cover_ends_idx")]

    def __str__(self):
        return f"{self.cover_id} covers {self.member_id} on {self.zil_brand_id}"


class ZilMetricoolAccount(BaseModel):
    """The Metricool account of a brand: one per brand, shared by every workspace that works it.

    Ops links by itself the brand that can only be one account; the rest, and any change, is a
    workspace admin's, since one key opens every client's account. No account goes to two brands.
    `handles` is what each network's user was when it was linked: another one there later means
    someone connected a different account.
    """

    zil_brand_id = models.CharField(max_length=24)
    blog_id = models.CharField(max_length=24)
    name = models.CharField(max_length=255, blank=True, default="")
    # {"instagram": "zil.latam", "tiktok": …}
    handles = models.JSONField(default=dict)
    linked_at = models.DateTimeField()
    # the last time everything ahead was read; None until the first time
    checked_at = models.DateTimeField(null=True, blank=True)
    # the last day the past weeks were read again (links that arrive late)
    refreshed_on = models.DateField(null=True, blank=True)
    # where the brand's posts are scheduled: from Ops, or still straight in Metricool
    from_ops = models.BooleanField(default=False)
    # "Pausar marca": nothing of the account goes out until a person resumes it
    paused_at = models.DateTimeField(null=True, blank=True)
    paused_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "Zil Metricool Account"
        verbose_name_plural = "Zil Metricool Accounts"
        db_table = "zil_metricool_accounts"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["zil_brand_id"], condition=models.Q(deleted_at__isnull=True), name="zil_metricool_unique_brand"
            ),
            models.UniqueConstraint(
                fields=["blog_id"], condition=models.Q(deleted_at__isnull=True), name="zil_metricool_unique_blog"
            ),
        ]

    def __str__(self):
        return f"{self.zil_brand_id} -> {self.blog_id}"


class ZilMetricoolPost(BaseModel):
    """A post as Metricool last had it (plane.utils.zil_publications reads it, nothing writes there).

    Followed by `post_uuid`: Metricool gives a post a new id every time it is edited, and only the
    uuid stays. A post is `removed_at` only once Metricool's list of deleted posts has it; one that
    is simply not in the answer is `missing_since`, because it may still go out.
    """

    account = models.ForeignKey(ZilMetricoolAccount, on_delete=models.CASCADE, related_name="posts")
    post_uuid = models.CharField(max_length=32)
    post_id = models.CharField(max_length=32)
    publish_at = models.DateTimeField()
    text = models.TextField(blank=True, default="")
    # Metricool's type ("POST", "REEL", "STORY", "TRIAL_REEL"), "" for a network without one
    kind = models.CharField(max_length=16, blank=True, default="")
    draft = models.BooleanField(default=False)
    # Metricool only reminds someone on their phone: a person publishes it
    manual = models.BooleanField(default=False)
    # [{"network", "status", "detail", "url", "id"}]
    networks = models.JSONField(default=list)
    thumbnail = models.TextField(blank=True, default="")
    files = models.PositiveSmallIntegerField(default=0)
    # what Ops compares to know whether someone changed it (plane.utils.zil_metricool.shape)
    shape = models.JSONField(default=dict)
    # stopped from Ops ("Pausar"), so being a draft is no surprise
    paused = models.BooleanField(default=False)
    missing_since = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Zil Metricool Post"
        verbose_name_plural = "Zil Metricool Posts"
        db_table = "zil_metricool_posts"
        ordering = ("publish_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["account", "post_uuid"],
                condition=models.Q(deleted_at__isnull=True),
                name="zil_metricool_post_unique_uuid",
            )
        ]
        indexes = [models.Index(fields=["account", "publish_at"], name="zil_metricool_post_date_idx")]

    def __str__(self):
        return f"{self.post_uuid} @ {self.publish_at:%Y-%m-%d %H:%M}"


class ZilPublicationAlert(BaseModel):
    """Something about a brand's posts a person has to look at. One open alert per problem (`key`):
    it closes by itself when Metricool shows it is over, or when a person says so.

    `evidence` is what the alert was opened for (the date of the post, the post that failed): once a
    person closed it, the same evidence doesn't open it again. Without an account it is about
    Metricool itself (the key stopped working, it doesn't answer).
    """

    CONNECTION = "connection"
    ACCOUNT_CHANGED = "account_changed"
    FAILED = "failed"
    LATE = "late"
    NOT_PUBLISHED = "not_published"
    DRAFT = "draft"
    MANUAL = "manual"
    UNCONFIRMED = "unconfirmed"
    SERVICE = "service"
    # about a post scheduled from Ops (it has `publication`)
    NOT_SENT = "not_sent"
    SEND_UNCONFIRMED = "send_unconfirmed"
    EDITED = "edited"
    REMOVED = "removed"
    RESTORED = "restored"
    DIFFERENT = "different"
    ORPHAN = "orphan"
    CLIENT_CHANGES = "client_changes"
    CLIENT_UNDO = "client_undo"
    REASON = "reason"
    BY_HAND = "by_hand"
    COLLABORATION = "collaboration"
    BRAND_STOPPED = "brand_stopped"

    account = models.ForeignKey(
        ZilMetricoolAccount, on_delete=models.CASCADE, null=True, blank=True, related_name="alerts"
    )
    post = models.ForeignKey(ZilMetricoolPost, on_delete=models.CASCADE, null=True, blank=True, related_name="alerts")
    publication = models.ForeignKey(
        "db.ZilPublication", on_delete=models.CASCADE, null=True, blank=True, related_name="alerts"
    )
    kind = models.CharField(max_length=24)
    network = models.CharField(max_length=24, blank=True, default="")
    key = models.CharField(max_length=128)
    evidence = models.CharField(max_length=128, blank=True, default="")
    # why, when it is known: "connection", "privacy", "file" or "unknown", and Metricool's own words
    cause = models.CharField(max_length=24, blank=True, default="")
    detail = models.TextField(blank=True, default="")
    # the posts still to go out that depend on it
    at_risk = models.PositiveIntegerField(default=0)
    opened_at = models.DateTimeField()
    # when the brand's people were told; empty until the email is really on its way
    told_at = models.DateTimeField(null=True, blank=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    escalated_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    # None when it closed by itself
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "Zil Publication Alert"
        verbose_name_plural = "Zil Publication Alerts"
        db_table = "zil_publication_alerts"
        ordering = ("opened_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["account", "key"],
                condition=models.Q(deleted_at__isnull=True, resolved_at__isnull=True),
                name="zil_publication_alert_unique_open",
            )
        ]
        indexes = [models.Index(fields=["account", "resolved_at"], name="zil_publication_alert_open_idx")]

    def __str__(self):
        return f"{self.key} ({'closed' if self.resolved_at else 'open'})"


class ZilJobBeat(BaseModel):
    """When a scheduled job last finished well, so whoever reads its work sees when it stopped."""

    name = models.CharField(max_length=64, unique=True)
    finished_at = models.DateTimeField()

    class Meta:
        verbose_name = "Zil Job Beat"
        verbose_name_plural = "Zil Job Beats"
        db_table = "zil_job_beats"

    def __str__(self):
        return f"{self.name} at {self.finished_at:%Y-%m-%d %H:%M}"


class ZilPublication(BaseModel):
    """The "ficha" of a post: exactly what goes out, apart from the work item's description.

    It holds the item's and the project's ids as plain values on purpose: when an item is deleted by a
    way nobody thought of, what was scheduled from it can still go out, and Ops must not lose its
    trace. The date and time are the item's; each send keeps its own copy.
    """

    issue_id = models.UUIDField()
    project_id = models.UUIDField(db_index=True)
    zil_brand_id = models.CharField(max_length=24)
    # the item's name when it was last saved here
    title = models.CharField(max_length=255, blank=True, default="")
    # "REEL", "POST", "CAROUSEL", "STORY", or "" while nobody chose one
    kind = models.CharField(max_length=16, blank=True, default="")
    networks = models.JSONField(default=list)
    text = models.TextField(blank=True, default="")
    # {"tiktok": "…"} only where a network has its own text
    texts = models.JSONField(default=dict)
    # in the order they go out: [{"key", "name", "type", "size", "hash", "width", "height", "seconds", "codec"}]
    files = models.JSONField(default=list)
    # {"ms": 1200} a frame of the video, {"file": {…}} an image, or both
    cover = models.JSONField(default=dict)
    # the chosen frame as the browser drew it (a small JPEG data URL), only to show it
    cover_preview = models.TextField(blank=True, default="")
    first_comment = models.TextField(blank=True, default="")
    collaborators = models.JSONField(default=list)
    # the video's title on YouTube, which has no post without one
    video_title = models.CharField(max_length=100, blank=True, default="")
    # a person publishes it from their phone (a story with a poll, a link or music), and why
    by_hand = models.BooleanField(default=False)
    by_hand_note = models.CharField(max_length=255, blank=True, default="")

    # what it was filled from the first time, to show the before and after and to notice when the
    # item's description or files changed since
    source = models.JSONField(default=dict)

    # the team's "Está bien": the print of what they looked at
    reviewed_print = models.CharField(max_length=64, blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # "Es una repetición a propósito", for exactly that print
    repeat_print = models.CharField(max_length=64, blank=True, default="")

    # what the client approved: its print and the fields themselves, to show what changed since
    approved_print = models.CharField(max_length=64, blank=True, default="")
    approved = models.JSONField(default=dict)
    # {"who", "when", "reason", "print", "by"}: approved outside the portal, or changed after it with a reason
    outside = models.JSONField(default=dict)

    # an edit of something already scheduled, until Metricool has it: Ops changes only after
    pending = models.JSONField(default=dict)
    pending_at = models.DateTimeField(null=True, blank=True)
    pending_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # {"client_changes": ISO, "client_undo": ISO, "reason": ISO}: waits for a person
    flags = models.JSONField(default=dict)

    class Meta:
        verbose_name = "Zil Publication"
        verbose_name_plural = "Zil Publications"
        db_table = "zil_publications"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["issue_id"], condition=models.Q(deleted_at__isnull=True), name="zil_publication_unique_issue"
            )
        ]
        indexes = [models.Index(fields=["zil_brand_id"], name="zil_publication_brand_idx")]

    def __str__(self):
        return f"{self.title} ({self.issue_id})"


class ZilPublicationTarget(BaseModel):
    """One network of a publication: one post of its own in Metricool, so each one is corrected,
    cancelled or tried again without touching the others.

    `state` is what Ops did with it; whether it went out is read from Metricool's copy
    (ZilMetricoolPost, by `post_uuid`).
    """

    SENDING = "sending"
    SCHEDULED = "scheduled"
    PAUSED = "paused"
    BY_HAND = "by_hand"
    UNCONFIRMED = "unconfirmed"
    FAILED = "failed"
    PUBLISHED = "published"
    CANCELLED = "cancelled"
    # it is, or may be, in Metricool waiting for its hour
    LIVE = (SENDING, SCHEDULED, PAUSED, BY_HAND, UNCONFIRMED)

    publication = models.ForeignKey(ZilPublication, on_delete=models.CASCADE, related_name="targets")
    account = models.ForeignKey(
        ZilMetricoolAccount, on_delete=models.SET_NULL, null=True, blank=True, related_name="targets"
    )
    network = models.CharField(max_length=24)
    # the network's user it was meant for: another one there later stops the send
    handle = models.CharField(max_length=255, blank=True, default="")
    state = models.CharField(max_length=16, default=SENDING)
    publish_at = models.DateTimeField()
    # {file hash or key: address in Metricool}: saved before creating, so trying again never uploads twice
    media = models.JSONField(default=dict)
    # what Metricool read back once it matched
    sent = models.JSONField(default=dict)
    post_uuid = models.CharField(max_length=32, blank=True, default="", db_index=True)
    post_id = models.CharField(max_length=32, blank=True, default="")
    # why it isn't in, as a code, and the other side's words
    cause = models.CharField(max_length=24, blank=True, default="")
    detail = models.TextField(blank=True, default="")
    # the last sign of life of the send, and when the post was asked for: from then on it may exist
    touched_at = models.DateTimeField(null=True, blank=True)
    created_there_at = models.DateTimeField(null=True, blank=True)
    # how many times it was looked for after an answer that never came
    searches = models.PositiveSmallIntegerField(default=0)
    url = models.TextField(blank=True, default="")
    published_at = models.DateTimeField(null=True, blank=True)
    # who sent it: the item's moves to Programado and Publicado are theirs
    scheduled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "Zil Publication Target"
        verbose_name_plural = "Zil Publication Targets"
        db_table = "zil_publication_targets"
        ordering = ("created_at",)
        constraints = [
            # two people or two clicks are one send
            models.UniqueConstraint(
                fields=["publication", "network"],
                condition=models.Q(deleted_at__isnull=True) & ~models.Q(state="cancelled"),
                name="zil_publication_target_unique",
            ),
            # and a post of Metricool is of one item only
            models.UniqueConstraint(
                fields=["post_uuid"],
                condition=models.Q(deleted_at__isnull=True) & ~models.Q(state="cancelled") & ~models.Q(post_uuid=""),
                name="zil_publication_target_unique_post",
            ),
        ]
        indexes = [models.Index(fields=["network", "handle", "publish_at"], name="zil_target_handle_idx")]

    def __str__(self):
        return f"{self.network} of {self.publication_id}: {self.state}"


class ZilPublicationEvent(BaseModel):
    """Who did what to a publication, and what came of it. `actor` is empty when it was Ops itself."""

    publication = models.ForeignKey(ZilPublication, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    network = models.CharField(max_length=24, blank=True, default="")
    kind = models.CharField(max_length=32)
    data = models.JSONField(default=dict)

    class Meta:
        verbose_name = "Zil Publication Event"
        verbose_name_plural = "Zil Publication Events"
        db_table = "zil_publication_events"
        ordering = ("created_at",)

    def __str__(self):
        return f"{self.kind} on {self.publication_id}"
