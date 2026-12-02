"""Course content (modules, lessons, quizzes), enrolments, reviews and notes.

Programmes and courses themselves are in apps/organisations/models.py,
because training arrangements and invoices already refer to them.
"""

import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Organisation, private_storage
from apps.organisations.models import Course, Programme

# A learner who hasn't signed in for this long shows as Inactive.
ACTIVE_WINDOW = timedelta(days=30)


def lesson_file_path(lesson, filename):
    suffix = Path(filename).suffix.lower()
    return f"course-content/{lesson.module.course_id}/{uuid.uuid4().hex}{suffix}"


def question_image_path(question, filename):
    suffix = Path(filename).suffix.lower()
    return f"course-content/{question.quiz.course_id}/questions/{uuid.uuid4().hex}{suffix}"


class Module(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="modules")
    title = models.CharField(max_length=200)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.title


class Lesson(models.Model):
    class Kind(models.TextChoices):
        VIDEO = "video", "Video"
        DOCUMENT = "document", "Document"
        PAGE = "page", "Reading"

    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="lessons")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    title = models.CharField(max_length=200)
    duration_minutes = models.PositiveIntegerField(default=0)
    file = models.FileField(upload_to=lesson_file_path, storage=private_storage, blank=True)
    file_name = models.CharField(max_length=255, blank=True)
    # Sanitised HTML for documents written in the editor (see richtext.py).
    body = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.title

    @property
    def kind_label(self):
        # Documents and written pages both read as "Reading" to learners.
        return "Video" if self.kind == self.Kind.VIDEO else "Reading"

    @property
    def duration_display(self):
        return format_minutes(self.duration_minutes)

    @property
    def extension(self):
        return Path(self.file_name or self.file.name).suffix.lower()

    @property
    def is_pdf(self):
        return self.kind == self.Kind.DOCUMENT and self.extension == ".pdf"


def format_minutes(minutes):
    if not minutes:
        return "—"
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    text = f"{hours} hr{'s' if hours != 1 else ''}"
    return f"{text} {rest} min" if rest else text


class Quiz(models.Model):
    """The course's assessment, built in step 6 of the course wizard."""

    class Kind(models.TextChoices):
        QUIZ = "quiz", "Quiz"
        EXAM = "exam", "Exam"

    course = models.OneToOneField(Course, on_delete=models.CASCADE, related_name="quiz")
    title = models.CharField(max_length=200, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.QUIZ)
    instructions = models.TextField(blank=True)
    pass_mark = models.PositiveSmallIntegerField(
        default=70, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    time_limit_minutes = models.PositiveIntegerField(null=True, blank=True)
    # 0 means no limit.
    attempts_allowed = models.PositiveSmallIntegerField(default=1)
    shuffle_questions = models.BooleanField(default=False)
    show_answers = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "quizzes"

    def __str__(self):
        return self.display_title

    @property
    def display_title(self):
        return self.title or f"{self.course.title} {self.get_kind_display()}"

    @property
    def attempts_label(self):
        return str(self.attempts_allowed) if self.attempts_allowed else "No limit"


class Question(models.Model):
    class Kind(models.TextChoices):
        MULTIPLE_CHOICE = "mcq", "Multiple choice"
        THEORY = "theory", "Theory"

    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    text = models.TextField()
    image = models.FileField(upload_to=question_image_path, storage=private_storage, blank=True)
    marks = models.PositiveSmallIntegerField(default=1)
    explanation = models.TextField(blank=True)
    allow_multiple = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.text[:60]


class AnswerOption(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    text = models.TextField()
    is_correct = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.text[:60]


class Enrolment(models.Model):
    """A learner enrolled on one course or on a whole programme."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        WITHDRAWN = "withdrawn", "Withdrawn"

    learner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="enrolments"
    )
    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, null=True, blank=True, related_name="enrolments"
    )
    programme = models.ForeignKey(
        Programme, on_delete=models.CASCADE, null=True, blank=True, related_name="enrolments"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    # Share of the content completed (self-paced) or classes attended (live).
    progress = models.PositiveSmallIntegerField(
        default=0, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    enrolled_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
    enrolled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-enrolled_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(course__isnull=False, programme__isnull=True)
                           | Q(course__isnull=True, programme__isnull=False)),
                name="enrolment_course_xor_programme",
            ),
            models.UniqueConstraint(
                fields=["learner", "course"], condition=Q(course__isnull=False),
                name="unique_course_enrolment",
            ),
            models.UniqueConstraint(
                fields=["learner", "programme"], condition=Q(programme__isnull=False),
                name="unique_programme_enrolment",
            ),
        ]
        indexes = [models.Index(fields=["status", "-enrolled_at"], name="enrolment_status_idx")]

    def __str__(self):
        return f"{self.learner} → {self.item}"

    @property
    def item(self):
        return self.course or self.programme

    @property
    def display_status(self):
        """Status shown in the enrolment tables (from the designs)."""
        learner = self.learner
        if not learner.is_active:
            return "suspended"
        if self.status == self.Status.COMPLETED:
            return "completed"
        if self.status == self.Status.WITHDRAWN:
            return "withdrawn"
        if learner.last_login is None:
            return "invited"
        if learner.last_login >= timezone.now() - ACTIVE_WINDOW:
            return "active"
        return "inactive"

    @property
    def display_status_label(self):
        return ENROLMENT_STATUS_LABELS[self.display_status]

    @property
    def organisation_type(self):
        organisation = self.learner.organisation
        if organisation and organisation.kind == Organisation.Kind.CORPORATE:
            return ("Corporate", organisation.name)
        return ("Direct", "")


ENROLMENT_STATUS_LABELS = {
    "active": "Active",
    "invited": "Invited",
    "inactive": "Inactive",
    "suspended": "Suspended",
    "completed": "Completed",
    "withdrawn": "Withdrawn",
}


class Review(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="reviews")
    learner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="course_reviews"
    )
    rating = models.DecimalField(
        max_digits=2, decimal_places=1,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    comment = models.TextField(blank=True)
    is_hidden = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["course", "learner"], name="one_review_per_learner")
        ]

    def __str__(self):
        return f"{self.course}: {self.rating}"


class LessonNote(models.Model):
    """Private notes a staff member keeps while going through a lesson."""

    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lesson_notes"
    )
    body = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lesson", "author"], name="one_note_per_lesson")
        ]
