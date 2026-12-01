from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.common.private_storage import KEY_PATTERN, schedule_deletion, storage
from apps.resumes.models import Resume
from apps.voice.models import VoiceTurn


class Command(BaseCommand):
    help = "Find unreferenced upload objects older than 24 hours. Reports counts by default."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true", help="Queue eligible objects for deletion."
        )

    def handle(self, *args, **options):
        if not settings.PRIVATE_S3_BUCKET:
            raise CommandError("Private object storage is not configured.")
        cutoff = timezone.now() - timedelta(hours=24)
        for prefix, model, field in (
            ("resume/", Resume, "document_key"),
            ("voice/", VoiceTurn, "audio_key"),
        ):
            count = 0
            for page in (
                storage()
                .get_paginator("list_objects_v2")
                .paginate(Bucket=settings.PRIVATE_S3_BUCKET, Prefix=prefix)
            ):
                keys = {
                    item["Key"]
                    for item in page.get("Contents", ())
                    if item["LastModified"] < cutoff and KEY_PATTERN.fullmatch(item["Key"])
                }
                referenced = model.objects.filter(**{f"{field}__in": keys}).values_list(
                    field, flat=True
                )
                orphans = keys.difference(referenced)
                count += len(orphans)
                if options["apply"]:
                    for key in orphans:
                        schedule_deletion(key)
            self.stdout.write(f"{prefix.rstrip('/')}: {count} eligible unreferenced objects")
