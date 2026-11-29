from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import path
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import IsAdministrator
from apps.accounts.errors import AccountError
from apps.accounts.serializers import StrictSerializer
from apps.accounts.services import locked_session_user
from apps.accounts.throttling import AuthRateThrottle
from apps.interviews.models import Difficulty

from .content import MAX_SOURCE_BYTES
from .indexing import KnowledgeConflict, delete_document, ingest, reindex
from .models import KnowledgeDocument, SourceKind, Topic


class IngestionInput(StrictSerializer):
    key = serializers.RegexField(r"\A[a-z0-9][a-z0-9_-]{0,99}\Z")
    version = serializers.CharField(max_length=60)
    title = serializers.CharField(max_length=200)
    topic = serializers.ChoiceField(choices=Topic.choices)
    difficulty = serializers.ChoiceField(choices=Difficulty.choices, allow_blank=True, default="")
    kind = serializers.ChoiceField(choices=SourceKind.choices)
    source_url = serializers.URLField(max_length=500, allow_blank=True, default="")
    related_url = serializers.URLField(max_length=500, allow_blank=True, default="")
    license = serializers.CharField(max_length=100)
    content = serializers.CharField(max_length=MAX_SOURCE_BYTES)
    approved = serializers.BooleanField(
        help_text=(
            "Attest that the source was reviewed, licensed for this use "
            "and contains no private data."
        )
    )


class DocumentOutput(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeDocument
        fields = [
            "id",
            "key",
            "version",
            "revision",
            "title",
            "topic",
            "difficulty",
            "kind",
            "source_url",
            "related_url",
            "license",
            "status",
            "is_current",
            "retired_at",
            "index_profile",
            "error_code",
            "created_at",
        ]


def administrator_write(request):
    user = locked_session_user(request)
    if user.role != "administrator" or not user.is_staff:
        raise PermissionDenied


class AdminKnowledgeList(ListAPIView):
    permission_classes = [IsAdministrator]
    throttle_classes = [AuthRateThrottle]
    serializer_class = DocumentOutput
    queryset = KnowledgeDocument.objects.order_by("-created_at", "-pk")

    @extend_schema(request=IngestionInput, responses={200: DocumentOutput, 202: DocumentOutput})
    @transaction.atomic
    def post(self, request):
        administrator_write(request)
        body = IngestionInput(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        if not data.pop("approved"):
            raise AccountError("Source approval is required.", "SOURCE_APPROVAL_REQUIRED")
        try:
            doc, created = ingest(**data)
        except KnowledgeConflict as exc:
            raise AccountError(str(exc), "KNOWLEDGE_CONFLICT", 409) from None
        except (ValueError, ValidationError):
            raise AccountError(
                "Invalid document or source metadata.", "INVALID_KNOWLEDGE"
            ) from None
        return Response(DocumentOutput(doc).data, status=202 if created else 200)


class AdminKnowledgeResource(APIView):
    permission_classes = [IsAdministrator]
    throttle_classes = [AuthRateThrottle]

    @extend_schema(responses=DocumentOutput)
    def get(self, request, pk):
        doc = KnowledgeDocument.objects.filter(pk=pk).first()
        if not doc:
            raise NotFound
        return Response(DocumentOutput(doc).data)

    @extend_schema(responses={204: None})
    @transaction.atomic
    def delete(self, request, pk):
        administrator_write(request)
        if not delete_document(pk):
            raise NotFound
        return Response(status=204)


class AdminKnowledgeReindex(APIView):
    permission_classes = [IsAdministrator]
    throttle_classes = [AuthRateThrottle]

    @extend_schema(request=StrictSerializer, responses={202: DocumentOutput})
    @transaction.atomic
    def post(self, request, pk):
        administrator_write(request)
        body = StrictSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        doc = reindex(pk)
        if not doc:
            raise NotFound
        return Response(DocumentOutput(doc).data, status=202)


urlpatterns = [
    path("documents/", AdminKnowledgeList.as_view(), name="knowledge-documents"),
    path("documents/<uuid:pk>/", AdminKnowledgeResource.as_view(), name="knowledge-document"),
    path("documents/<uuid:pk>/reindex/", AdminKnowledgeReindex.as_view(), name="knowledge-reindex"),
]
