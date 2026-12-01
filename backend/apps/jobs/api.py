from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import ListCreateAPIView, RetrieveDestroyAPIView
from rest_framework.response import Response
from rest_framework.reverse import reverse

from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.accounts.services import locked_session_user
from apps.accounts.throttling import AuthRateThrottle
from apps.ai_services.api import (
    ConsentInput,
    EvidenceSerializer,
    FindingSerializer,
    UsageSerializer,
    submit,
)
from apps.common.erasure_journal import record_erasure
from apps.interviews.services import lock_interviews_for_erasure
from apps.resumes.models import Resume

from .comparison import compare
from .models import JobDescription, SkillGap


class JobInput(ConsentInput):
    text = serializers.CharField(min_length=20, max_length=50_000)

    def validate_text(self, text):
        return text.replace("\r\n", "\n").replace("\r", "\n")


class JobSummary(serializers.ModelSerializer):
    class Meta:
        model = JobDescription
        fields = ["id", "status", "provider", "error_code", "created_at", "updated_at"]
        read_only_fields = fields


class JobDetail(JobSummary):
    extracted = FindingSerializer(many=True)
    usage = UsageSerializer(many=True)

    class Meta(JobSummary.Meta):
        fields = [*JobSummary.Meta.fields, "text", "extracted", "usage"]
        read_only_fields = fields


class JobList(ListCreateAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = JobSummary

    def get_queryset(self):
        return JobDescription.objects.filter(owner=self.request.user).defer(
            "text", "extracted", "usage"
        )

    @extend_schema(request=JobInput, responses={200: JobSummary, 202: JobSummary})
    def post(self, request, *args, **kwargs):
        serializer = JobInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        item, created = submit(
            request,
            JobDescription,
            data["text"].encode(),
            data["allow_external_ai"],
            {"text": data["text"]},
        )
        return Response(
            JobSummary(item).data,
            status=202 if created else 200,
            headers={
                "Location": reverse("job-description-detail", args=[item.pk], request=request)
            },
        )


class JobResource(RetrieveDestroyAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = JobDetail

    def get_queryset(self):
        return JobDescription.objects.filter(owner=self.request.user)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        locked_session_user(request)
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        from apps.learning.services import mark_refresh

        lock_interviews_for_erasure(job_description=instance)
        record_erasure("job", instance.owner_id, instance.pk)
        super().perform_destroy(instance)
        mark_refresh(instance.owner_id, erased=True)


class GapInput(StrictSerializer):
    resume_id = serializers.UUIDField()
    job_description_id = serializers.UUIDField()


class RequirementMatch(serializers.Serializer):
    skill = serializers.CharField()
    priority = serializers.ChoiceField(choices=["required", "preferred"])
    state = serializers.ChoiceField(choices=["matched", "self_reported", "not_evidenced"])
    job_evidence = EvidenceSerializer()
    resume_evidence = FindingSerializer(allow_null=True)


class PreparationTopic(serializers.Serializer):
    skill = serializers.CharField()
    topic = serializers.CharField()


class GapSummary(serializers.Serializer):
    algorithm = serializers.CharField()
    coverage_percent = serializers.FloatField(allow_null=True)
    items = RequirementMatch(many=True)
    preparation_topics = PreparationTopic(many=True)
    experience_requirements = FindingSerializer(many=True)
    explanation = serializers.CharField()


class GapOutput(serializers.ModelSerializer):
    summary = GapSummary()

    class Meta:
        model = SkillGap
        fields = [
            "id",
            "resume_id",
            "job_description_id",
            "resume_revision",
            "summary",
            "created_at",
        ]
        read_only_fields = fields


def owner_gaps(owner):
    return SkillGap.objects.filter(resume__owner=owner, job_description__owner=owner)


class GapList(ListCreateAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = GapOutput

    def get_queryset(self):
        return owner_gaps(self.request.user)

    @extend_schema(request=GapInput, responses={200: GapOutput, 201: GapOutput})
    @transaction.atomic
    def post(self, request, *args, **kwargs):
        serializer = GapInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        owner = locked_session_user(request)
        resume = get_object_or_404(
            Resume.objects.defer("document"), owner=owner, pk=data["resume_id"]
        )
        job = get_object_or_404(JobDescription, owner=owner, pk=data["job_description_id"])
        if resume.status != "completed" or job.status != "completed":
            raise AccountError("Both analyses must be complete.", "ANALYSIS_NOT_READY", 409)
        item = SkillGap.objects.filter(
            resume=resume,
            job_description=job,
            resume_revision=resume.revision,
        ).first()
        created = item is None
        if created:
            if owner_gaps(owner).count() >= 100:
                raise AccountError(
                    "Delete an older comparison before adding another.", "COMPARISON_LIMIT", 409
                )
            item = SkillGap.objects.create(
                resume=resume,
                job_description=job,
                resume_revision=resume.revision,
                summary=compare(resume, job),
            )
        return Response(
            GapOutput(item).data,
            status=201 if created else 200,
            headers={"Location": reverse("gap-detail", args=[item.pk], request=request)},
        )


class GapResource(RetrieveDestroyAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = GapOutput

    def get_queryset(self):
        return owner_gaps(self.request.user)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        locked_session_user(request)
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        record_erasure("skill_gap", self.request.user.pk, instance.pk)
        super().perform_destroy(instance)
