from django.db import migrations
from django.utils import timezone


def open_windows(apps, schema_editor):
    """What the client sees is what is marked "Visible al cliente": the marked posts that were never
    "sent" get their window for changes from now, like any post shared today."""
    # (the models here have no custom managers: deleted rows are left out by hand)
    Issue = apps.get_model("db", "Issue")
    IssueLabel = apps.get_model("db", "IssueLabel")
    ZilClientPortal = apps.get_model("db", "ZilClientPortal")
    ZilPostReview = apps.get_model("db", "ZilPostReview")
    portals = ZilClientPortal._base_manager.filter(enabled=True, deleted_at__isnull=True)
    marked = IssueLabel._base_manager.filter(
        project_id__in=portals.values("project_id"),
        label__name__iexact="Visible al cliente",
        label__deleted_at__isnull=True,
        deleted_at__isnull=True,
    )
    now = timezone.now()
    issues = Issue._base_manager.filter(pk__in=marked.values("issue_id"), deleted_at__isnull=True).exclude(
        pk__in=ZilPostReview._base_manager.values("issue_id")
    )
    ZilPostReview._base_manager.bulk_create(
        [ZilPostReview(issue_id=issue.pk, project_id=issue.project_id, started_at=now) for issue in issues],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):
    dependencies = [("db", "0162_zil_script_checks")]

    operations = [migrations.RunPython(open_windows, migrations.RunPython.noop)]
