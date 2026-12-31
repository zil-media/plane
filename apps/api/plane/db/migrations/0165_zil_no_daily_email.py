from django.db import migrations
from django.utils import timezone


def drop_daily_email(apps, schema_editor):
    """The scheduler keeps its jobs in the database by name and goes on running the ones the code dropped."""
    apps.get_model("django_celery_beat", "PeriodicTask").objects.filter(name="zil-daily-email").delete()
    # what a running scheduler looks at to read its jobs again
    apps.get_model("django_celery_beat", "PeriodicTasks").objects.update_or_create(
        ident=1, defaults={"last_update": timezone.now()}
    )
    # the news that waited for it: they are in each person's notifications
    apps.get_model("db", "EmailNotificationLog").objects.filter(processed_at__isnull=True).exclude(
        entity="client_portal"
    ).update(processed_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0164_zil_told_months"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [migrations.RunPython(drop_daily_email, migrations.RunPython.noop)]
