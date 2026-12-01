from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from apps.accounts.swagger import AccountSwaggerView
from apps.common.health import LivenessView, ReadinessView
from apps.common.operations import metrics
from apps.jobs.api import GapList, GapResource, JobList, JobResource
from apps.resumes.api import ResumeList, ResumeResource, ResumeReview
from apps.voice.api import VoicePolicy, practice

urlpatterns = [
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/interviews/", include("apps.interviews.urls")),
    path("api/v1/learning/", include("apps.learning.api")),
    path("api/v1/voice/options/", VoicePolicy.as_view(), name="voice-options"),
    path("voice/", practice, name="voice-practice"),
    path("api/v1/admin/knowledge/", include("apps.knowledge.api")),
    path("api/v1/resumes/", ResumeList.as_view(), name="resume-list"),
    path("api/v1/resumes/<uuid:pk>/", ResumeResource.as_view(), name="resume-detail"),
    path("api/v1/resumes/<uuid:pk>/review/", ResumeReview.as_view(), name="resume-review"),
    path("api/v1/job-descriptions/", JobList.as_view(), name="job-description-list"),
    path(
        "api/v1/job-descriptions/<uuid:pk>/", JobResource.as_view(), name="job-description-detail"
    ),
    path("api/v1/gap-analyses/", GapList.as_view(), name="gap-list"),
    path("api/v1/gap-analyses/<uuid:pk>/", GapResource.as_view(), name="gap-detail"),
    path("health/live/", LivenessView.as_view(), name="health-live"),
    path("health/ready/", ReadinessView.as_view(), name="health-ready"),
    path("ops/metrics/", metrics, name="operations-metrics"),
]
if settings.ENABLE_API_DOCS:
    urlpatterns += [
        path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
        path(
            "api/v1/docs/",
            AccountSwaggerView.as_view(url_name="schema"),
            name="swagger-ui",
        ),
    ]
if settings.ENABLE_ADMIN:
    urlpatterns += [path("admin/", admin.site.urls)]
