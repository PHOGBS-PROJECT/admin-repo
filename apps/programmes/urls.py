from django.urls import path

from . import views

app_name = "programmes"

urlpatterns = [
    path("programmes/", views.ProgrammeListView.as_view(), name="programmes"),
    path("programmes/new/", views.ProgrammeWizardView.as_view(), name="programme_create"),
    path("programmes/<int:pk>/", views.ProgrammeDetailView.as_view(), name="programme_detail"),
    path("programmes/<int:pk>/edit/<int:step>/", views.ProgrammeWizardView.as_view(), name="programme_edit"),
    path("courses/", views.CourseListView.as_view(), name="courses"),
    path("courses/new/", views.CourseWizardView.as_view(), name="course_create"),
    path("courses/<int:pk>/", views.CourseDetailView.as_view(), name="course_detail"),
    path("courses/<int:pk>/edit/<int:step>/", views.CourseWizardView.as_view(), name="course_edit"),
    path("<str:kind>/<int:pk>/status/", views.StatusView.as_view(), name="status"),
    path("<str:kind>/archive/", views.BulkArchiveView.as_view(), name="bulk_archive"),
    path("lessons/<int:pk>/note/", views.LessonNoteView.as_view(), name="lesson_note"),
    path("reviews/<int:pk>/visibility/", views.ReviewVisibilityView.as_view(), name="review_visibility"),
    path("files/<str:kind>/<int:pk>/", views.FileView.as_view(), name="file"),
    path("enrolments/", views.EnrolmentListView.as_view(), name="enrolments"),
    path("enrolments/add/", views.EnrolView.as_view(), name="enrol"),
    path("enrolments/<int:pk>/update/", views.EnrolmentUpdateView.as_view(), name="enrolment_update"),
]
