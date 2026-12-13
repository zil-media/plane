from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0150_zil_portal_activity"),
    ]

    operations = [
        migrations.AddField(
            model_name="zilscriptverdict",
            name="reactions",
            field=models.JSONField(default=dict),
        ),
    ]
