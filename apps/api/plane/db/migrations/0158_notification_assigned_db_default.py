from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0157_zil_notification_emails"),
    ]

    operations = [
        migrations.AlterField(
            model_name="usernotificationpreference",
            name="assigned",
            field=models.BooleanField(db_default=True, default=True),
        ),
    ]
