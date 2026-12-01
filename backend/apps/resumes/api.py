from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.generics import ListCreateAPIView, RetrieveDestroyAPIView
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView

from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.accounts.services import locked_session_user
from apps.accounts.throttling import AuthRateThrottle
from apps.ai_services.api import ConsentInput, FindingSerializer, UsageSerializer, submit
from apps.ai_services.extraction import ResumeCategory, ground
from apps.common.erasure_journal import record_erasure
from apps.interviews.services import lock_interviews_for_erasure

from .documents import MAX_FILE_BYTES, DocumentError, identify
from .models import Resume


@extend_schema_field(OpenApiTypes.BINARY)
class ResumeFile(serializers.FileField):
    pass


class ResumeUpload(ConsentInput):
    file = ResumeFile()
    label = serializers.CharField(max_length=120, default="Resume", required=False)


class ResumeSummary(serializers.ModelSerializer):
    class Meta:
        model = Resume
        fields = [
            "id",
            "label",
            "file_type",
            "status",
            "error_code",
            "revision",
            "provider",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ResumeDetail(ResumeSummary):
    extracted = FindingSerializer(many=True)
    corrections = FindingSerializer(many=True, allow_null=True)
    usage = UsageSerializer(many=True)

    class Meta(ResumeSummary.Meta):
        fields = [*ResumeSummary.Meta.fields, "source_text", "extracted", "corrections", "usage"]
        read_only_fields = fields


class Correction(StrictSerializer):
    category = serializers.ChoiceField(choices=ResumeCategory.__args__)
    value = serializers.CharField(max_length=300)
    quote = serializers.CharField(max_length=600, required=False)


class ReviewInput(StrictSerializer):
    items = Correction(many=True, max_length=100)


class ResumeList(ListCreateAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = ResumeSummary

    def get_queryset(self):
        return Resume.objects.filter(owner=self.request.user).defer(
            "document", "source_text", "extracted", "corrections", "usage"
        )

    parser_classes = [MultiPartParser]

    @extend_schema(
        request={"multipart/form-data": ResumeUpload},
        responses={200: ResumeSummary, 202: ResumeSummary},
    )
    def post(self, request, *args, **kwargs):
        serializer = ResumeUpload(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload = serializer.validated_data["file"]
        if upload.size > MAX_FILE_BYTES:
            raise AccountError("Resume exceeds 10 MiB.", "FILE_TOO_LARGE", 413)
        raw = upload.read(MAX_FILE_BYTES + 1)
        try:
            file_type = identify(raw, upload.name)
        except DocumentError as exc:
            raise AccountError("Upload a supported PDF or DOCX file.", str(exc), 415) from None
        resume, created = submit(
            request,
            Resume,
            raw,
            serializer.validated_data["allow_external_ai"],
            {
                "file_type": file_type,
                "label": serializer.validated_data["label"],
            },
        )
        return Response(
            ResumeSummary(resume).data,
            status=202 if created else 200,
            headers={"Location": reverse("resume-detail", args=[resume.pk], request=request)},
        )


class ResumeResource(RetrieveDestroyAPIView):
    throttle_classes = [AuthRateThrottle]
    serializer_class = ResumeDetail

    def get_queryset(self):
        return Resume.objects.filter(owner=self.request.user).defer("document")

    def retrieve(self, request, *args, **kwargs):
        item = self.get_object()
        return Response(self.get_serializer(item).data, headers={"ETag": f'"{item.revision}"'})

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        locked_session_user(request)
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        from apps.learning.services import mark_refresh

        lock_interviews_for_erasure(resume=instance)
        record_erasure("resume", instance.owner_id, instance.pk)
        super().perform_destroy(instance)
        mark_refresh(instance.owner_id, erased=True)


class ResumeReview(APIView):
    throttle_classes = [AuthRateThrottle]

    @extend_schema(
        request=ReviewInput,
        responses=ResumeDetail,
        parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)],
    )
    @transaction.atomic
    def patch(self, request, pk):
        owner = locked_session_user(request)
        item = get_object_or_404(
            Resume.objects.defer("document").select_for_update(), pk=pk, owner=owner
        )
        if item.status != "completed":
            raise AccountError("Wait for analysis to complete.", "ANALYSIS_NOT_READY", 409)
        supplied = request.headers.get("If-Match")
        if supplied is None:
            raise AccountError("Provide the current resume ETag.", "PRECONDITION_REQUIRED", 428)
        if supplied != f'"{item.revision}"':
            raise AccountError("Refresh the resume before saving corrections.", "STALE_RESUME", 412)
        serializer = ReviewInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item.corrections = ground(
                serializer.validated_data["items"], item.source_text, origin="user"
            )
        except ValueError as exc:
            raise AccountError(str(exc), "INVALID_EVIDENCE") from None
        item.revision += 1
        item.save(update_fields=["corrections", "revision", "updated_at"])
        return Response(ResumeDetail(item).data, headers={"ETag": f'"{item.revision}"'})
