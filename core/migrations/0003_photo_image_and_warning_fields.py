# Generated for Django 5.2.19

import core.photos
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_remove_warning_issued_at_remove_warning_note_and_more"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="photo",
            name="ck_photo_max_size",
        ),
        migrations.RenameField(
            model_name="photo",
            old_name="storage_path",
            new_name="image",
        ),
        migrations.AlterField(
            model_name="photo",
            name="image",
            field=models.ImageField(
                db_column="storage_path",
                max_length=500,
                unique=True,
                upload_to=core.photos.photo_upload_to,
            ),
        ),
        migrations.AddField(
            model_name="warning",
            name="issued_at",
            field=models.DateTimeField(
                auto_now_add=True,
                default=django.utils.timezone.now,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="warning",
            name="note",
            field=models.TextField(blank=True, null=True),
        ),
    ]