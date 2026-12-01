from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import AuthEmailDelivery, AuthToken, User
from apps.accounts.services import clear_preparation
from apps.common.erasure_journal import JournalUnavailable, read_events
from apps.interviews.models import InterviewSession
from apps.jobs.models import JobDescription, SkillGap
from apps.learning.services import mark_refresh
from apps.resumes.models import Resume
from apps.voice.models import VoiceTurn
from apps.voice.services import clear_recording

BACKUP_FORMAT = "%Y%m%dT%H%M%SZ"


def apply_event(event):
    owner = User.objects.filter(pk=event.owner, created_at__lte=event.cutoff).first()
    if not owner:
        return
    if event.operation == "account":
        owner.delete()
    elif event.operation == "personal_data":
        clear_preparation(owner, event.cutoff)
    elif event.operation == "recording":
        turn = VoiceTurn.objects.filter(pk=event.target, question__session__owner=owner).first()
        if turn:
            clear_recording(turn)
    else:
        model, owner_field = {
            "resume": (Resume, "owner"),
            "job": (JobDescription, "owner"),
            "interview": (InterviewSession, "owner"),
            "skill_gap": (SkillGap, "resume__owner"),
        }[event.operation]
        deleted, _ = model.objects.filter(pk=event.target, **{owner_field: owner}).delete()
        if deleted and event.operation != "skill_gap":
            mark_refresh(owner.pk, erased=True)


class Command(BaseCommand):
    help = "Replay retained private erasures against an offline recovery database."

    def add_arguments(self, parser):
        parser.add_argument("--backup-stamp", required=True)
        parser.add_argument("--journal-since", required=True)
        parser.add_argument("--confirm-database", required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, backup_stamp, journal_since, confirm_database, apply, **options):
        if (
            not confirm_database.endswith("_restore")
            or confirm_database != settings.ERASURE_RESTORE_DATABASE
            or confirm_database != connection.settings_dict["NAME"]
        ):
            raise CommandError("Use the explicitly configured, isolated *_restore database.")
        try:
            backup = datetime.strptime(backup_stamp, BACKUP_FORMAT).replace(tzinfo=UTC)
            activation = datetime.strptime(journal_since, BACKUP_FORMAT).replace(tzinfo=UTC)
        except ValueError:
            raise CommandError("Use UTC timestamps in YYYYMMDDTHHMMSSZ format.") from None
        now = timezone.now()
        if not activation <= backup <= now or now - backup > timedelta(days=14):
            raise CommandError(
                "Backup is outside confirmed journal coverage or the restore window."
            )
        try:
            events = read_events()
        except JournalUnavailable:
            raise CommandError(
                "Erasure journal could not be verified. Keep the restore offline."
            ) from None
        if apply:
            with transaction.atomic():
                for event in events:
                    apply_event(event)
                # Credentials from a restored snapshot must never become valid again.
                Session.objects.all().delete()
                AuthToken.objects.all().delete()
                AuthEmailDelivery.objects.filter(state="pending").delete()
        self.stdout.write(f"{'Applied' if apply else 'Validated'} {len(events)} erasure record(s).")
