"""The scripts a client asked changes on before comments had a place of their own: what they asked for,
kept only on the copy they reviewed, becomes the comments the team has to take care of."""

from datetime import timedelta

from django.db import migrations
from django.utils.html import escape


def carry_client_comments(apps, schema_editor):
    ZilScript = apps.get_model("db", "ZilScript")
    ZilScriptVersion = apps.get_model("db", "ZilScriptVersion")
    ZilScriptComment = apps.get_model("db", "ZilScriptComment")
    IssueComment = apps.get_model("db", "IssueComment")

    for script in ZilScript.objects.filter(status="changes", deleted_at__isnull=True).iterator():
        sent = (
            ZilScriptVersion.objects.filter(script=script, kind="sent", deleted_at__isnull=True)
            .order_by("-number")
            .first()
        )
        feedback = (sent.feedback or {}) if sent else {}
        asked = [(c.get("part_id"), c.get("quote"), c.get("text")) for c in feedback.get("comments") or []]
        asked += [("", a.get("question"), a.get("answer")) for a in feedback.get("answers") or []]
        if not asked or ZilScriptComment.objects.filter(script=script, from_client=True).exists():
            continue
        # who sent that review, and when: the same review left its comments on the post, with these words
        _, quote, text = asked[0]
        first = next((line for line in (text or "").splitlines() if line.strip()), "")
        words = f"«{escape(quote)}»" if feedback.get("comments") and quote else escape(quote or first)
        said = (
            IssueComment.objects.filter(
                issue_id=script.issue_id,
                access="EXTERNAL",
                created_at__gte=sent.created_at,
                comment_html__contains=words,
            )
            .order_by("created_at")
            .first()
        )
        author_id = said.actor_id if said else None
        since = said.created_at if said else sent.updated_at
        for at, (part_id, quote, text) in enumerate(asked):
            row = ZilScriptComment.objects.create(
                script=script,
                author_id=author_id,
                created_by_id=author_id,
                from_client=True,
                version=sent.number,
                part_id=str(part_id or "")[:64],
                quote=quote or "",
                text=text or "",
            )
            # created_at is set on insert: this is when the client said it, in the order they did
            ZilScriptComment.objects.filter(pk=row.pk).update(created_at=since + timedelta(milliseconds=at))


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0159_zil_script_comments"),
    ]

    operations = [migrations.RunPython(carry_client_comments, migrations.RunPython.noop)]
