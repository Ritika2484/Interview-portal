from django.urls import include, path

from apps.feedback.api import QuestionFeedback, SessionFeedback
from apps.voice.api import voice_routes

from . import api
from .orchestration.api import InterviewOrchestration

urlpatterns = [
    path("", api.SessionList.as_view(), name="interview-list"),
    path("<uuid:pk>/", api.SessionDetail.as_view(), name="interview-detail"),
    path("<uuid:pk>/start/", api.SessionAction.as_view(action="start"), name="interview-start"),
    path("<uuid:pk>/pause/", api.SessionAction.as_view(action="pause"), name="interview-pause"),
    path("<uuid:pk>/resume/", api.SessionAction.as_view(action="resume"), name="interview-resume"),
    path("<uuid:pk>/cancel/", api.SessionAction.as_view(action="cancel"), name="interview-cancel"),
    path(
        "<uuid:pk>/questions/<uuid:question_id>/answers/",
        api.SubmitAnswer.as_view(),
        name="interview-answer",
    ),
    path("<uuid:pk>/history/", api.SessionHistory.as_view(), name="interview-history"),
    path("<uuid:pk>/summary/", api.SessionSummary.as_view(), name="interview-summary"),
    path(
        "<uuid:pk>/orchestration/", InterviewOrchestration.as_view(), name="interview-orchestration"
    ),
    path("<uuid:pk>/feedback/", SessionFeedback.as_view(), name="session-feedback"),
    path(
        "<uuid:pk>/questions/<uuid:question_id>/feedback/",
        QuestionFeedback.as_view(),
        name="question-feedback",
    ),
    path("<uuid:pk>/questions/<uuid:question_id>/", include(voice_routes)),
]
