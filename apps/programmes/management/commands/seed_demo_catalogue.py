"""Fill a development database with programmes, courses, content, enrolments
and reviews like the designs.

    python manage.py seed_demo_catalogue

Demo learners can't sign in (their passwords are unusable). Refuses to run
when DEBUG is off, so it can't touch a production database.
"""

from datetime import time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Organisation, Role, User
from apps.organisations.models import Course, Programme
from apps.programmes.models import AnswerOption, Enrolment, Lesson, Module, Question, Quiz, Review

OBJECTIVES = [
    "Understand the economic principles governing petroleum operations.",
    "Evaluate financial considerations in oil and gas investments.",
    "Analyse energy market trends and their commercial implications.",
    "Apply economic concepts to industry-related decisions.",
]
OUTCOMES = [
    "Explain key petroleum economics concepts.",
    "Interpret market influences on petroleum pricing.",
    "Identify important economic considerations in petroleum investment.",
]
READING = (
    "<h2>Introduction to Petroleum Economics</h2>"
    "<p>Petroleum economics studies how oil and gas projects create value: what they cost, "
    "what they earn and how risk and time change both.</p>"
    "<ul><li>Capital and operating costs</li><li>Fiscal terms and royalties</li>"
    "<li>Discounted cash flow and Net Present Value</li></ul>"
)
COURSES = [
    # title, code, category, level, format, price, hours, status
    ("HSE (Health, Safety & Environment) Masterclass", "HSE-101", "hse", "professional", "self_paced", 170000, 16, "active"),
    ("Introduction to Petroleum Economics", "IPE-001", "petroleum_economics", "beginner", "mixed", 170000, 24, "active"),
    ("Petroleum Accounting Fundamentals", "CRS-004", "finance_investment", "intermediate", "mixed", 160000, 30, "draft"),
    ("Energy Market Analysis", "EMA-210", "energy_economics", "advanced", "live", 170000, 12, "upcoming"),
    ("Leadership in Oil & Gas Operations", "LOG-300", "leadership", "executive", "live", 170000, 10, "archived"),
]
LEARNERS = [
    ("Chidi", "Nwosu", "chidinwosu.learner@phogbs.com", "ABC Energy Oil & Gas", 1),
    ("John", "Snow", "johnsnow.learner@nigerianoil.com", "ABC Energy Oil & Gas", 2),
    ("Ibrahim", "Musa", "ibrahimmusa.learner@absenergy.com", "ABC Energy Oil & Gas", None),
    ("Halima", "Sanni", "halimasanni.learner@gmail.com", None, 4),
    ("Bola", "Ariyo", "bolaariyo.learner@gmail.com", None, 50),
    ("Fawenhimi", "Damilare", "fawenhimi.learner@gmail.com", "ABC Energy Oil & Gas", 45),
    ("Nse", "Chioma", "nsechioma.learner@gmail.com", "ABC Energy Oil & Gas", None),
    ("Memunat", "Hassan", "memunathassan.learner@gmail.com", None, None),
]


class Command(BaseCommand):
    help = "Add demo programmes, courses, enrolments and reviews to a development database."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo_catalogue only runs with DEBUG on (development databases).")
        with transaction.atomic():
            self.seed()
        self.stdout.write(self.style.SUCCESS("Demo programmes and courses added."))

    def seed(self):
        now = timezone.now()
        instructor, _ = User.objects.get_or_create(
            email="instructor.demo@phogbs.com",
            defaults={"first_name": "Fawenhimi", "last_name": "Damilare", "role": Role.FACULTY,
                      "organisation": Organisation.school(), "profile_completed_at": now},
        )
        corp, _ = Organisation.objects.get_or_create(
            name="ABC Energy Oil & Gas", defaults={"kind": Organisation.Kind.CORPORATE},
        )
        learners = []
        for first, last, email, org_name, days in LEARNERS:
            user, created = User.objects.get_or_create(email=email, defaults={
                "first_name": first, "last_name": last, "role": Role.LEARNER,
                "organisation": corp if org_name else None, "profile_completed_at": now,
                "last_login": now - timedelta(days=days) if days is not None else None,
            })
            if created:
                user.set_unusable_password()
                user.save(update_fields=["password"])
            learners.append(user)

        courses = []
        for title, code, category, level, fmt, price, hours, status in COURSES:
            course, created = Course.objects.get_or_create(code=code, defaults={
                "title": title, "category": category, "level": level, "delivery_format": fmt,
                "price": Decimal(price), "duration_value": hours, "duration_unit": "hours",
                "status": status, "wizard_step": 7 if status != "draft" else 4,
                "objectives": OBJECTIVES, "outcomes": OUTCOMES,
                "requirements": ["Basic understanding of business or economics.",
                                 "Relevant professional experience is an advantage."],
                "description": ("This course gives professionals the knowledge and practical understanding "
                                "of the economic principles that influence the petroleum industry."),
                "announcement": "Week 2 live class moves to Thursday this week.",
                "instructor": instructor if fmt != "self_paced" else None,
            })
            courses.append(course)
            if not created:
                continue
            if course.has_live:
                course.live_start_date = timezone.localdate() + timedelta(days=21 if status == "upcoming" else -7)
                course.live_weeks = 3
                course.live_session_start, course.live_session_end = time(9), time(11)
                course.live_days = ["tue", "thu"]
                course.meeting_platform = "google_meet"
                course.meeting_link = "https://meet.google.com/zwn-yqni-ghi"
                course.save()
            if course.has_recorded:
                for number in range(1, 4):
                    module = Module.objects.create(course=course, position=number,
                                                   title=["Introduction to Petroleum Economics",
                                                          "Costs, Revenues and Fiscal Terms",
                                                          "Investment Decisions"][number - 1])
                    Lesson.objects.create(module=module, kind="page", title="Petroleum Economics",
                                          duration_minutes=120, body=READING, position=1)
                    Lesson.objects.create(module=module, kind="page", title="Welcome to the basics of PPT",
                                          duration_minutes=7, body=READING, position=2)
            quiz = Quiz.objects.create(course=course, title=f"{code} Final Exam", kind="exam", attempts_allowed=2,
                                       time_limit_minutes=7, instructions="Answer every question.")
            question = Question.objects.create(
                quiz=quiz, kind="mcq", marks=1, position=0,
                text='In petroleum economics, what does the "Net Present Value (NPV)" of an upstream '
                     "oil and gas project primarily measure?",
                explanation="NPV discounts future cash flows to today's value.",
            )
            for index, (text, correct) in enumerate([
                ("The total gross revenue generated by the field over its producing life.", False),
                ("The difference between the present value of future cash inflows and outflows, "
                 "discounted at a target rate of return.", True),
                ("The number of years needed to recover the initial capital expenditure.", False),
                ("The breakeven oil price required to cover lifting costs.", False),
            ]):
                AnswerOption.objects.create(question=question, text=text, is_correct=correct, position=index)
            Question.objects.create(quiz=quiz, kind="theory", marks=5, position=1,
                                    text="Explain how royalties affect a project's economics.")

        live = [c for c in courses if c.status in ("active", "upcoming")]
        for index, learner in enumerate(learners):
            course = live[index % len(live)]
            Enrolment.objects.get_or_create(learner=learner, course=course, defaults={
                "progress": [60, 80, 0, 80, 0, 80, 0, 0][index],
                "status": "completed" if index == 3 else "active",
                "enrolled_at": now - timedelta(days=7 + index),
            })
            if learner.last_login:
                Review.objects.get_or_create(course=course, learner=learner, defaults={
                    "rating": Decimal("4.5") if index % 2 else Decimal("4.0"),
                    "comment": "Clear, practical, and well-paced",
                })

        for name, members, package in [
            ("Professional Certificate in Energy Management", courses[:2], None),
            ("Executive Leadership in Oil & Gas", courses[1:4], Decimal("450000")),
        ]:
            programme, created = Programme.objects.get_or_create(name=name, defaults={
                "category": "energy_management", "level": "professional", "duration_value": 3,
                "duration_unit": "months", "objectives": OBJECTIVES[:2], "outcomes": OUTCOMES[:2],
                "has_package_price": package is not None, "package_price": package,
                "status": "active", "wizard_step": 5, "instructor": instructor,
                "description": "A complete course of study for energy professionals.",
            })
            if created:
                programme.courses.set(members)
                for learner in learners[:3]:
                    Enrolment.objects.get_or_create(learner=learner, programme=programme)
