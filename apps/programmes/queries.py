"""Lists, metrics, publishing rules and quiz saving for programmes and courses."""

from django.db import transaction
from django.db.models import Avg, Count, Prefetch, Q
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.organisations.models import CatalogueStatus, Course, DeliveryFormat, Programme

from .models import ACTIVE_WINDOW, AnswerOption, Enrolment, ENROLMENT_STATUS_LABELS, Lesson, Question, Quiz

STATUS_LABELS = dict(CatalogueStatus.choices)
FORMAT_LABELS = dict(DeliveryFormat.choices)

COURSE_STEPS = [
    (1, "Basic Information"),
    (2, "Objectives & Outcomes"),
    (3, "Delivery Format"),
    (4, "Delivery Setup"),
    (5, "Pricing"),
    (6, "Quiz"),
    (7, "Instructor Assignment"),
]
PROGRAMME_STEPS = [
    (1, "Basic Information"),
    (2, "Objectives & Outcomes"),
    (3, "Add Courses"),
    (4, "Pricing"),
    (5, "Instructor Assignment"),
]


# Lists ---------------------------------------------------------------------


def course_list(q="", statuses=(), formats=()):
    courses = Course.objects.annotate(
        enrolment_count=Count("enrolments", filter=~Q(enrolments__status=Enrolment.Status.WITHDRAWN),
                              distinct=True),
    ).order_by("-updated_at", "-pk")
    if q:
        courses = courses.filter(Q(title__icontains=q) | Q(code__icontains=q))
    if statuses:
        courses = courses.filter(status__in=statuses)
    if formats:
        courses = courses.filter(delivery_format__in=formats)
    return courses


def programme_list(q="", statuses=(), formats=()):
    programmes = Programme.objects.annotate(
        enrolment_count=Count("enrolments", filter=~Q(enrolments__status=Enrolment.Status.WITHDRAWN),
                              distinct=True),
    ).prefetch_related(Prefetch("courses", queryset=Course.objects.only("pk", "price", "delivery_format"))
                       ).order_by("-updated_at", "-pk")
    if q:
        programmes = programmes.filter(name__icontains=q)
    if statuses:
        programmes = programmes.filter(status__in=statuses)
    if formats:
        # A programme's format comes from its courses.
        wanted = Q()
        for value in formats:
            if value == DeliveryFormat.MIXED:
                wanted |= Q(courses__delivery_format=DeliveryFormat.MIXED)
            else:
                wanted |= Q(courses__delivery_format=value)
        programmes = programmes.filter(wanted).distinct()
    return programmes


def enrolment_list(q="", statuses=(), course=None, programme=None):
    enrolments = Enrolment.objects.select_related(
        "learner", "learner__organisation", "course", "programme"
    )
    if course is not None:
        enrolments = enrolments.filter(course=course)
    if programme is not None:
        enrolments = enrolments.filter(programme=programme)
    if q:
        enrolments = enrolments.filter(
            Q(learner__first_name__icontains=q) | Q(learner__last_name__icontains=q)
            | Q(learner__email__icontains=q) | Q(learner__organisation__name__icontains=q)
            | Q(course__title__icontains=q) | Q(programme__name__icontains=q)
        )
    if statuses:
        enrolments = enrolments.filter(display_status_q(statuses))
    return enrolments


def display_status_q(statuses, now=None):
    """Database filter matching Enrolment.display_status values."""
    now = now or timezone.now()
    recent = now - ACTIVE_WINDOW
    open_ = Q(learner__is_active=True, status=Enrolment.Status.ACTIVE)
    parts = {
        "suspended": Q(learner__is_active=False),
        "completed": Q(learner__is_active=True, status=Enrolment.Status.COMPLETED),
        "withdrawn": Q(learner__is_active=True, status=Enrolment.Status.WITHDRAWN),
        "invited": open_ & Q(learner__last_login__isnull=True),
        "active": open_ & Q(learner__last_login__gte=recent),
        "inactive": open_ & Q(learner__last_login__lt=recent),
    }
    query = Q(pk__in=[])
    for status in statuses:
        if status in parts:
            query |= parts[status]
    return query


ENROLMENT_FILTER_STATUSES = list(ENROLMENT_STATUS_LABELS.items())


# Metrics -------------------------------------------------------------------


def enrolment_metrics(enrolments):
    now = timezone.now()
    counted = enrolments.exclude(status=Enrolment.Status.WITHDRAWN)
    figures = counted.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=display_status_q(["active"], now)),
        completed=Count("pk", filter=Q(status=Enrolment.Status.COMPLETED)),
    )
    total = figures["total"]
    rate = f"{round(figures['completed'] / total * 100)}%" if total else "0%"
    return [
        {"label": "Total Enrolment", "value": total, "icon": "learners"},
        {"label": "Active Learners", "value": figures["active"], "icon": "learners"},
        {"label": "Completed Learners", "value": figures["completed"], "icon": "learners"},
        {"label": "Completion Rate", "value": rate, "icon": "learners"},
    ]


def course_rating(course):
    figures = course.reviews.filter(is_hidden=False).aggregate(avg=Avg("rating"), count=Count("pk"))
    return figures["avg"], figures["count"]


def active_programme_count():
    return Programme.objects.filter(status=CatalogueStatus.ACTIVE).count()


# Publishing ----------------------------------------------------------------


def course_problems(course):
    """What's still missing before the course can be published: [(step, message)]."""
    problems = []
    if not course.title:
        problems.append((1, "Add a course title."))
    if not course.objectives:
        problems.append((2, "Add at least one learning objective."))
    if not course.outcomes:
        problems.append((2, "Add at least one learning outcome."))
    if not course.delivery_format:
        problems.append((3, "Choose a delivery format."))
    if course.has_recorded and not Lesson.objects.filter(module__course=course).exists():
        problems.append((4, "Add at least one module with a lesson."))
    if course.has_live:
        missing = [label for field, label in [
            ("live_start_date", "start date"), ("live_weeks", "duration"),
            ("live_session_start", "start time"), ("live_session_end", "end time"),
            ("meeting_platform", "meeting platform"), ("meeting_link", "meeting link"),
        ] if not getattr(course, field)]
        if not course.live_days:
            missing.append("days of the week")
        if missing:
            problems.append((4, "Finish the live class schedule: " + ", ".join(missing) + "."))
    if course.price is None:
        problems.append((5, "Set the course price."))
    if course.has_live and not course.instructor_id:
        problems.append((7, "Assign an instructor for the live classes."))
    return problems


def programme_problems(programme):
    problems = []
    if not programme.objectives:
        problems.append((2, "Add at least one learning objective."))
    if not programme.outcomes:
        problems.append((2, "Add at least one learning outcome."))
    if not programme.courses.exists():
        problems.append((3, "Add at least one course."))
    if programme.has_package_price is None:
        problems.append((4, "Choose how the programme is priced."))
    elif programme.has_package_price and programme.package_price is None:
        problems.append((4, "Enter the package price."))
    return problems


def published_status(item):
    """Status for a newly published item: Upcoming until a live course starts."""
    if isinstance(item, Course) and item.next_start:
        return CatalogueStatus.UPCOMING
    return CatalogueStatus.ACTIVE


def refresh_upcoming():
    """Upcoming courses whose start date has arrived become Active."""
    today = timezone.localdate()
    Course.objects.filter(status=CatalogueStatus.UPCOMING, live_start_date__lte=today).update(
        status=CatalogueStatus.ACTIVE
    )


# Quiz ----------------------------------------------------------------------


@transaction.atomic
def save_questions(quiz, questions):
    """Replace the quiz's questions with the builder's list (keeping images)."""
    existing = {q.pk: q for q in quiz.questions.all()}
    keep = set()
    for position, item in enumerate(questions):
        question = existing.get(item["id"]) or Question(quiz=quiz)
        question.kind = item["kind"]
        question.text = item["text"]
        question.marks = item["marks"]
        question.explanation = item["explanation"]
        question.allow_multiple = item["allow_multiple"]
        question.position = position
        if item["image"] is not None:
            question.image = item["image"]
        elif item["remove_image"]:
            question.image = ""
        question.save()
        keep.add(question.pk)
        question.options.all().delete()
        AnswerOption.objects.bulk_create([
            AnswerOption(question=question, text=o["text"], is_correct=o["correct"], position=i)
            for i, o in enumerate(item["options"])
        ])
    quiz.questions.exclude(pk__in=keep).delete()


def quiz_summary(questions):
    mcq = sum(1 for q in questions if q.kind == Question.Kind.MULTIPLE_CHOICE)
    return {"mcq": mcq, "theory": len(questions) - mcq, "marks": sum(q.marks for q in questions)}


def quiz_builder_data(quiz):
    """The quiz's questions as JSON-ready dicts for the builder and preview."""
    if quiz is None or not quiz.pk:
        return []
    data = []
    for question in quiz.questions.prefetch_related("options"):
        data.append({
            "id": question.pk,
            "kind": question.kind,
            "text": question.text,
            "marks": question.marks,
            "explanation": question.explanation,
            "allow_multiple": question.allow_multiple,
            "image_url": question_image_url(question),
            "options": [{"text": o.text, "correct": o.is_correct} for o in question.options.all()],
        })
    return data


def question_image_url(question):
    from django.urls import reverse

    return reverse("programmes:question_image", args=[question.pk]) if question.image else ""


def faculty_members():
    return User.objects.filter(role=Role.FACULTY, is_active=True).order_by("first_name", "last_name", "email")
