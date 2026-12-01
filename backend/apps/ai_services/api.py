import hashlib

from django.conf import settings
from django.db import transaction
from rest_framework import serializers

from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.accounts.services import locked_session_user
from apps.common.private_storage import StorageUnavailable, write_blob
from apps.jobs.models import JobDescription
from apps.resumes.models import Resume


class ConsentInput(StrictSerializer):
    allow_external_ai = serializers.BooleanField(
        default=False,
        required=False,
        help_text=(
            "Allow selected document text to be sent to the configured hosted provider. "
            "Free text can still contain identifying details after filtering."
        ),
    )


class EvidenceSerializer(serializers.Serializer):
    quote = serializers.CharField()
    start = serializers.IntegerField()
    end = serializers.IntegerField()


class FindingSerializer(serializers.Serializer):
    category = serializers.CharField()
    value = serializers.CharField()
    source = serializers.ChoiceField(choices=["local", "ai", "user"])
    evidence = EvidenceSerializer(allow_null=True)


class UsageSerializer(serializers.Serializer):
    provider = serializers.CharField()
    model = serializers.CharField()
    latency_ms = serializers.IntegerField()
    input_tokens = serializers.IntegerField(allow_null=True)
    output_tokens = serializers.IntegerField(allow_null=True)
    estimated_cost_usd = serializers.CharField(allow_null=True)
    error_code = serializers.CharField(allow_blank=True)


@transaction.atomic
def submit(request, model, raw, allow_external_ai, fields):
    owner = locked_session_user(request)
    provider = settings.ANALYSIS_PROVIDER if allow_external_ai else "local"
    model_name = settings.ANALYSIS_MODEL if provider != "local" else ""
    if allow_external_ai and (
        provider not in {"openai", "gemini"}
        or not model_name
        or not {"openai": settings.OPENAI_API_KEY, "gemini": settings.GEMINI_API_KEY}.get(provider)
    ):
        raise AccountError("Hosted analysis is unavailable.", "AI_NOT_CONFIGURED", 503)
    digest = hashlib.sha256(f"v1:{provider}:{model_name}:".encode() + raw).hexdigest()
    queryset = model.objects.filter(owner=owner)
    existing = (
        queryset.defer("document" if model is Resume else "text").filter(digest=digest).first()
    )
    if existing:
        return existing, False
    if queryset.count() >= (10 if model is Resume else 50):
        raise AccountError(
            "Delete an older submission before adding another.", "SUBMISSION_LIMIT", 409
        )
    active = sum(
        cls.objects.filter(owner=owner, status__in=["pending", "processing"]).count()
        for cls in (Resume, JobDescription)
    )
    if active >= 4:
        raise AccountError("Wait for current analysis jobs to finish.", "ANALYSIS_QUEUE_LIMIT", 429)
    if model is Resume:
        try:
            inline, key = write_blob("resume", raw)
        except StorageUnavailable:
            raise AccountError(
                "Upload storage is unavailable.", "STORAGE_UNAVAILABLE", 503
            ) from None
        fields = {**fields, "document": inline or b"", "document_key": key}
    return queryset.create(
        owner=owner, digest=digest, provider=provider, model_name=model_name, **fields
    ), True
