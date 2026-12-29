from django.urls import path

from core.api_v2.commitments import (
    CommitmentAdjustmentsView,
    CommitmentDetailView,
    CommitmentPeriodsView,
    CommitmentRestartView,
    CommitmentsView,
)
from core.api_v2.reports import (
    ReportChartsView,
    ReportHierarchyView,
    ReportTalliesView,
    ReportTotalsView,
)
from core.api_v2.import_export import (
    ExportView,
    ImportUploadStreamView,
    ImportUploadView,
    ImportView,
)
from core.api_v2.backup import BackupPreviewView, BackupRestoreView, BackupSummaryView, BackupView
from core.api_v2.readings import ProjectReadingsView, ProjectReadingDetailView
from core.api_v2.views.account import (
    AccountView,
    ApiKeyView,
    AvatarView,
    BackgroundDownloadView,
    BackgroundView,
    ChatGPTLoginView,
    SocialAccountDetailView,
    SocialAccountsView,
)
from core.api_v2.views.contexts_tags import ContextDetailView, ContextsView, TagDetailView, TagsView
from core.api_v2.views.dashboard import (
    ClientErrorsView,
    DashboardAPIView,
    OnThisDayView,
    TimelineAPIView,
)
from core.api_v2.views.insights import (
    InsightAttachmentDetailView,
    InsightAttachmentsView,
    InsightChatBranchView,
    InsightChatDetailView,
    InsightChatsView,
    InsightOptionsView,
    InsightSelectionView,
    InsightStreamView,
)
from core.api_v2.views.me import MeView, PreferencesView
from core.api_v2.views.notifications import (
    NotificationPreferencesView,
    NotificationScheduleDetailView,
    NotificationSchedulesView,
    NotificationScheduleSnoozeView,
    WeeklyReviewView,
)
from core.api_v2.views.projects import (
    ProjectDetailView,
    ProjectMergePreviewView,
    ProjectMergeView,
    ProjectRelatedSummaryView,
    ProjectsView,
    ProjectSubprojectsView,
    SubprojectDetailView,
    SubprojectMergeView,
)
from core.api_v2.views.push import PushStatusView, PushSubscriptionsView, PushTestView
from core.api_v2.views.recommendations import (
    LunaRecommendationsRefreshView,
    LunaRecommendationsView,
    RecommendationUsageView,
    TimerRecommendationsView,
)
from core.api_v2.views.sessions import (
    SessionBestMatchOrderView,
    SessionDetailView,
    SessionRelatedSummaryView,
    SessionSplitView,
    SessionsView,
)
from core.api_v2.views.timers import (
    TimerDetailView,
    TimerReminderDetailView,
    TimerRestartView,
    TimersView,
    TimerStopView,
)


app_name = "api_v2"

from .media import MediaUpload, MediaDetail, MediaFile

urlpatterns = [
    path("sessions/<uuid:session_uuid>/media/", MediaUpload.as_view()),
    path("session-media/<int:media_id>/", MediaDetail.as_view()),
    path("session-media/<int:media_id>/file/", MediaFile.as_view()),
    path('projects/<int:project_id>/readings/', ProjectReadingsView.as_view(), name='project-readings'),
    path('projects/<int:project_id>/readings/<int:reading_id>/', ProjectReadingDetailView.as_view(), name='project-reading-detail'),
    path("me/", MeView.as_view(), name="me"),
    path("me/preferences/", PreferencesView.as_view(), name="me-preferences"),
    path("me/account/", AccountView.as_view(), name="me-account"),
    path("me/avatar/", AvatarView.as_view(), name="me-avatar"),
    path("me/background/", BackgroundView.as_view(), name="me-background"),
    path(
        "me/background/download/",
        BackgroundDownloadView.as_view(),
        name="me-background-download",
    ),
    path(
        "me/api-keys/<str:provider>",
        ApiKeyView.as_view(),
        name="me-api-key",
    ),
    path(
        "me/chatgpt-login/",
        ChatGPTLoginView.as_view(),
        name="me-chatgpt-login",
    ),
    path(
        "me/social-accounts/",
        SocialAccountsView.as_view(),
        name="me-social-accounts",
    ),
    path(
        "me/social-accounts/<str:provider>",
        SocialAccountDetailView.as_view(),
        name="me-social-account-detail",
    ),
    path("insights/chats/", InsightChatsView.as_view(), name="insights-chats"),
    path("insights/chats/<uuid:chat_id>/branch/", InsightChatBranchView.as_view(), name="insights-chat-branch"),
    path(
        "insights/chats/<uuid:chat_id>",
        InsightChatDetailView.as_view(),
        name="insights-chat-detail",
    ),
    path("insights/options/", InsightOptionsView.as_view(), name="insights-options"),
    path(
        "insights/selection/",
        InsightSelectionView.as_view(),
        name="insights-selection",
    ),
    path("insights/stream/", InsightStreamView.as_view(), name="insights-stream"),
    path(
        "insights/attachments/",
        InsightAttachmentsView.as_view(),
        name="insights-attachments",
    ),
    path(
        "insights/attachments/<uuid:attachment_id>",
        InsightAttachmentDetailView.as_view(),
        name="insights-attachment-detail",
    ),
    path(
        "notifications/preferences/",
        NotificationPreferencesView.as_view(),
        name="notification-preferences",
    ),
    path(
        "notifications/schedules/",
        NotificationSchedulesView.as_view(),
        name="notification-schedules",
    ),
    path(
        "notifications/schedules/<int:schedule_id>",
        NotificationScheduleDetailView.as_view(),
        name="notification-schedule-detail",
    ),
    path(
        "notifications/schedules/<int:schedule_id>/snooze/",
        NotificationScheduleSnoozeView.as_view(),
        name="notification-schedule-snooze",
    ),
    path("push/status/", PushStatusView.as_view(), name="push-status"),
    path(
        "push/subscriptions/",
        PushSubscriptionsView.as_view(),
        name="push-subscriptions",
    ),
    path("push/test/", PushTestView.as_view(), name="push-test"),
    path("dashboard/", DashboardAPIView.as_view(), name="dashboard"),
    path("on-this-day/", OnThisDayView.as_view(), name="on-this-day"),
    path("client-errors/", ClientErrorsView.as_view(), name="client-errors"),
    path("reports/timeline/", TimelineAPIView.as_view(), name="report-timeline"),
    path(
        "reports/weekly-review/",
        WeeklyReviewView.as_view(),
        name="report-weekly-review",
    ),
    path(
        "recommendations/timers/",
        TimerRecommendationsView.as_view(),
        name="timer-recommendations",
    ),
    path(
        "recommendations/luna/",
        LunaRecommendationsView.as_view(),
        name="luna-recommendations",
    ),
    path(
        "recommendations/luna/refresh/",
        LunaRecommendationsRefreshView.as_view(),
        name="luna-recommendations-refresh",
    ),
    path(
        "recommendations/usage/",
        RecommendationUsageView.as_view(),
        name="recommendation-usage",
    ),
    path("export/", ExportView.as_view(), name="export"),
    path("backup/", BackupView.as_view(), name="backup"),
    path("backup/summary/", BackupSummaryView.as_view(), name="backup-summary"),
    path("backup/preview/", BackupPreviewView.as_view(), name="backup-preview"),
    path("backup/restore/", BackupRestoreView.as_view(), name="backup-restore"),
    path("import/", ImportView.as_view(), name="import"),
    path("import/uploads/", ImportUploadView.as_view(), name="import-upload"),
    path(
        "import/uploads/<uuid:upload_id>/stream/",
        ImportUploadStreamView.as_view(),
        name="import-upload-stream",
    ),
    path("commitments/", CommitmentsView.as_view(), name="commitments"),
    path(
        "commitments/<int:commitment_id>",
        CommitmentDetailView.as_view(),
        name="commitment-detail",
    ),
    path(
        "commitments/<int:commitment_id>/restart/",
        CommitmentRestartView.as_view(),
        name="commitment-restart",
    ),
    path(
        "commitments/<int:commitment_id>/adjustments/",
        CommitmentAdjustmentsView.as_view(),
        name="commitment-adjustments",
    ),
    path(
        "commitments/<int:commitment_id>/periods/",
        CommitmentPeriodsView.as_view(),
        name="commitment-periods",
    ),
    path("contexts/", ContextsView.as_view(), name="contexts"),
    path(
        "contexts/<int:context_id>",
        ContextDetailView.as_view(),
        name="context-detail",
    ),
    path("tags/", TagsView.as_view(), name="tags"),
    path("tags/<int:tag_id>", TagDetailView.as_view(), name="tag-detail"),
    path("reports/totals/", ReportTotalsView.as_view(), name="report-totals"),
    path("reports/tallies/", ReportTalliesView.as_view(), name="report-tallies"),
    path(
        "reports/hierarchy/",
        ReportHierarchyView.as_view(),
        name="report-hierarchy",
    ),
    path("reports/charts/", ReportChartsView.as_view(), name="report-charts"),
    path("timers/", TimersView.as_view(), name="timers"),
    path("timers/<int:session_id>", TimerDetailView.as_view(), name="timer-detail"),
    path(
        "timers/<int:session_id>/reminders/<int:reminder_id>",
        TimerReminderDetailView.as_view(),
        name="timer-reminder-detail",
    ),
    path(
        "timers/<int:session_id>/stop/",
        TimerStopView.as_view(),
        name="timer-stop",
    ),
    path(
        "timers/<int:session_id>/restart/",
        TimerRestartView.as_view(),
        name="timer-restart",
    ),
    path("sessions/", SessionsView.as_view(), name="sessions"),
    path(
        "sessions/best-match-order/",
        SessionBestMatchOrderView.as_view(),
        name="sessions-best-match-order",
    ),
    path(
        "sessions/related-summary/",
        SessionRelatedSummaryView.as_view(),
        name="sessions-related-summary",
    ),
    path(
        "sessions/<int:session_id>",
        SessionDetailView.as_view(),
        name="session-detail",
    ),
    path(
        "sessions/<int:session_id>/split/",
        SessionSplitView.as_view(),
        name="session-split",
    ),
    path("projects/", ProjectsView.as_view(), name="projects"),
    path(
        "projects/related-summary/",
        ProjectRelatedSummaryView.as_view(),
        name="projects-related-summary",
    ),
    path("projects/merge/", ProjectMergeView.as_view(), name="project-merge"),
    path(
        "projects/merge/preview/",
        ProjectMergePreviewView.as_view(),
        name="project-merge-preview",
    ),
    path(
        "projects/<int:project_id>",
        ProjectDetailView.as_view(),
        name="project-detail",
    ),
    path(
        "projects/<int:project_id>/subprojects/",
        ProjectSubprojectsView.as_view(),
        name="project-subprojects",
    ),
    path(
        "subprojects/merge/",
        SubprojectMergeView.as_view(),
        name="subproject-merge",
    ),
    path(
        "subprojects/<int:subproject_id>",
        SubprojectDetailView.as_view(),
        name="subproject-detail",
    ),
]
