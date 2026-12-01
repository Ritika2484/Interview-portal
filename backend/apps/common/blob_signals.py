from django.db.models.signals import post_delete
from django.dispatch import receiver

from .private_storage import schedule_deletion


@receiver(post_delete, sender="resumes.Resume")
def cleanup_resume(sender, instance, **kwargs):
    schedule_deletion(instance.document_key)


@receiver(post_delete, sender="voice.VoiceTurn")
def cleanup_recording(sender, instance, **kwargs):
    schedule_deletion(instance.audio_key)
