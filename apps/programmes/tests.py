import json
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Organisation, Role
from apps.accounts.tests.helpers import PrivateMediaMixin, png_upload
from apps.organisations.models import CatalogueStatus, Course, Programme, TrainingArrangement
from apps.people.tests import make

from .queries import course_problems
from .models import Enrolment, Lesson, LessonNote, Module, Question, Quiz, Review
from .richtext import clean_html


def edit(course, step):
    return reverse("programmes:course_edit", args=[course.pk, step])


def ready_course(**extra):
    """A self-paced course with everything it needs to be published."""
    fields = dict(title="Petroleum Economics", objectives=["Understand NPV"], outcomes=["Explain NPV"],
                  delivery_format="self_paced", price=Decimal("170000"), status=CatalogueStatus.ACTIVE,
                  wizard_step=7)
    fields.update(extra)
    course = Course.objects.create(**fields)
    module = Module.objects.create(course=course, title="Introduction", position=1)
    Lesson.objects.create(module=module, kind=Lesson.Kind.PAGE, title="Welcome", duration_minutes=20,
                          body="<p>Hello</p>")
    return course


class ProgrammesTestCase(PrivateMediaMixin, TestCase):
    def setUp(self):
        self.admin = make("admin@phogbs.com", Role.SCHOOL_ADMIN, is_staff=True, is_superuser=True,
                          last_login=timezone.now())
        self.client.force_login(self.admin)


class ListTests(ProgrammesTestCase):
    def test_programme_and_course_lists(self):
        course = ready_course(code="PE-001")
        programme = Programme.objects.create(name="Energy Management", status="active",
                                             has_package_price=False)
        course.programmes.add(programme)
        response = self.client.get(reverse("programmes:programmes"))
        self.assertContains(response, "Energy Management")
        self.assertContains(response, "₦170,000")  # sum of course prices
        self.assertContains(response, "Self-paced")
        response = self.client.get(reverse("programmes:courses"))
        self.assertContains(response, "Petroleum Economics")
        self.assertContains(response, "PE-001")

    def test_search_and_filters(self):
        ready_course()
        Course.objects.create(title="Draft Leadership")
        url = reverse("programmes:courses")
        self.assertNotContains(self.client.get(url, {"q": "leader"}), "Petroleum Economics")
        response = self.client.get(url, {"status": "draft"})
        self.assertContains(response, "Draft Leadership")
        self.assertNotContains(response, "Petroleum Economics")
        self.assertContains(self.client.get(url, {"q": "zzz"}), "No courses found")

    def test_empty_states(self):
        self.assertContains(self.client.get(reverse("programmes:programmes")), "No programmes yet")
        self.assertContains(self.client.get(reverse("programmes:courses")), "No courses yet")

    def test_sidebar_links(self):
        response = self.client.get(reverse("programmes:courses"))
        self.assertContains(response, reverse("programmes:programmes"))
        self.assertContains(response, reverse("programmes:enrolments"))

    def test_bulk_archive(self):
        a, b = ready_course(), ready_course(title="Other")
        self.client.post(reverse("programmes:bulk_archive", args=["courses"]), {"ids": [a.pk, b.pk]})
        self.assertEqual(Course.objects.filter(status="archived").count(), 2)

    def test_bulk_archive_rejects_unknown_kind(self):
        response = self.client.post(reverse("programmes:bulk_archive", args=["enrolments"]), {"ids": [1]})
        self.assertEqual(response.status_code, 404)


class CourseWizardTests(ProgrammesTestCase):
    def test_full_self_paced_flow(self):
        programme = Programme.objects.create(name="Oil & Gas Management", status="active")
        response = self.client.post(reverse("programmes:course_create"), {
            "title": "  Petroleum   Economics ", "code": "pe-001", "category": "petroleum_economics",
            "programmes": [programme.pk], "level": "professional", "duration_value": "16",
            "duration_unit": "hours", "description": "About oil money.", "thumbnail": png_upload("cover.png"),
            "action": "next",
        })
        course = Course.objects.get()
        self.assertRedirects(response, edit(course, 2))
        self.assertEqual(course.title, "Petroleum Economics")
        self.assertEqual(course.code, "PE-001")
        self.assertEqual(course.status, "draft")
        self.assertEqual(course.created_by, self.admin)
        self.assertEqual(list(course.programmes.all()), [programme])
        self.assertTrue(course.thumbnail)
        thumb = self.client.get(reverse("programmes:file", args=["course-thumbnail", course.pk]))
        self.assertEqual(thumb.status_code, 200)
        self.assertEqual(thumb["Content-Type"], "image/png")

        self.client.post(edit(course, 2), {
            "objectives": ["Understand NPV", "", "understand npv"], "outcomes": ["Explain NPV"],
            "requirements": [""], "announcement": "Welcome!", "action": "next",
        })
        course.refresh_from_db()
        self.assertEqual(course.objectives, ["Understand NPV"])
        self.assertEqual(course.requirements, [])

        self.client.post(edit(course, 3), {"delivery_format": "self_paced", "action": "next"})
        course.refresh_from_db()
        self.assertEqual(course.delivery_format, "self_paced")

        # Step 4: a module with a written lesson and an uploaded video.
        self.client.post(edit(course, 4), {"action": "add_module", "module-title": "Introduction"})
        module = Module.objects.get()
        self.client.post(edit(course, 4), {
            "action": "save_lesson", "module_id": module.pk, "lesson-kind": "page",
            "lesson-title": "Reading", "lesson-duration_value": "2", "lesson-duration_unit": "hours",
            "lesson-body": '<p onclick="x()">Hi <script>alert(1)</script><b>there</b></p>',
        })
        page = Lesson.objects.get(kind="page")
        self.assertEqual(page.duration_minutes, 120)
        self.assertEqual(page.body, "<p>Hi <b>there</b></p>")
        self.client.post(edit(course, 4), {
            "action": "save_lesson", "module_id": module.pk, "lesson-kind": "video",
            "lesson-title": "Welcome", "lesson-duration_value": "20", "lesson-duration_unit": "minutes",
            "lesson-file": SimpleUploadedFile("intro.mp4", b"\x00\x00\x00 ftypmp4", content_type="video/mp4"),
        })
        video = Lesson.objects.get(kind="video")
        self.assertEqual(video.file_name, "intro.mp4")
        self.assertEqual(video.position, 2)
        self.client.post(edit(course, 4), {"action": "move_lesson_up", "lesson_id": video.pk})
        self.assertEqual(list(module.lessons.values_list("kind", flat=True)), ["video", "page"])

        self.client.post(edit(course, 5), {"price": "170000", "action": "next"})
        response = self.client.post(edit(course, 6), {
            "title": "Final Exam", "kind": "exam", "instructions": "", "pass_mark": "70",
            "time_limit_minutes": "", "attempts_allowed": "2", "show_answers": "on",
            "questions_json": json.dumps([
                {"kind": "mcq", "text": "NPV measures?", "marks": 2, "options": [
                    {"text": "Value", "correct": True}, {"text": "Volume", "correct": False}]},
                {"kind": "theory", "text": "Explain IRR.", "marks": 5},
            ]),
            "action": "next",
        })
        self.assertRedirects(response, edit(course, 7))
        quiz = Quiz.objects.get()
        self.assertEqual(quiz.attempts_allowed, 2)
        self.assertEqual(quiz.questions.count(), 2)
        self.assertEqual(quiz.questions.first().options.filter(is_correct=True).count(), 1)

        response = self.client.post(edit(course, 7), {"instructor": "", "action": "publish"})
        course.refresh_from_db()
        self.assertRedirects(response, reverse("programmes:course_detail", args=[course.pk]))
        self.assertEqual(course.status, "active")

    def test_publish_lists_what_is_missing(self):
        course = Course.objects.create(title="Half done", wizard_step=1)
        response = self.client.post(edit(course, 7), {"instructor": "", "action": "publish"}, follow=True)
        course.refresh_from_db()
        self.assertEqual(course.status, "draft")
        self.assertRedirects(response, edit(course, 2))
        self.assertContains(response, "Add at least one learning objective.")
        self.assertContains(response, "Set the course price.")

    def test_live_course_needs_schedule_and_instructor_and_is_upcoming(self):
        faculty = make("tutor@phogbs.com", Role.FACULTY)
        course = Course.objects.create(title="Live HSE", objectives=["a"], outcomes=["b"],
                                       delivery_format="live", price=1000)
        self.assertIn(4, [step for step, _ in course_problems(course)])
        start = timezone.localdate() + timedelta(days=10)
        response = self.client.post(edit(course, 4), {
            "live_section": "1", "live_start_date": start.isoformat(), "live_weeks": "3",
            "live_session_start": "09:00", "live_session_end": "08:00", "live_days": ["tue", "thu"],
            "meeting_platform": "google_meet", "meeting_link": "https://meet.google.com/abc", "action": "next",
        })
        self.assertContains(response, "The session must end after it starts.")
        self.client.post(edit(course, 4), {
            "live_section": "1", "live_start_date": start.isoformat(), "live_weeks": "3",
            "live_session_start": "09:00", "live_session_end": "11:00", "live_days": ["thu", "tue"],
            "meeting_platform": "google_meet", "meeting_link": "https://meet.google.com/abc", "action": "next",
        })
        course.refresh_from_db()
        self.assertEqual(course.live_days, ["tue", "thu"])
        self.client.post(edit(course, 7), {"instructor": "", "action": "publish"})
        course.refresh_from_db()
        self.assertEqual(course.status, "draft")
        self.client.post(edit(course, 7), {"instructor": faculty.pk, "action": "publish"})
        course.refresh_from_db()
        self.assertEqual(course.status, "upcoming")
        self.assertEqual(course.instructor, faculty)

    def test_mixed_recorded_tab_keeps_live_schedule(self):
        course = Course.objects.create(title="Mixed", delivery_format="mixed",
                                       meeting_link="https://zoom.us/j/1", live_weeks=4)
        self.client.post(edit(course, 4), {"tab": "recorded", "action": "next"})
        course.refresh_from_db()
        self.assertEqual(course.meeting_link, "https://zoom.us/j/1")
        self.assertEqual(course.live_weeks, 4)

    def test_step_pages_render(self):
        course = ready_course(delivery_format="mixed")
        for step in range(1, 8):
            response = self.client.get(edit(course, step))
            self.assertEqual(response.status_code, 200, step)
        self.assertContains(self.client.get(edit(course, 4) + "?tab=live"), "Meeting Platform")
        module = course.modules.get()
        response = self.client.get(edit(course, 4) + f"?module={module.pk}&add=page")
        self.assertContains(response, "data-richtext")
        self.assertEqual(self.client.get(edit(course, 9)).status_code, 404)

    def test_rejects_bad_uploads(self):
        course = ready_course()
        module = course.modules.get()
        response = self.client.post(edit(course, 4), {
            "action": "save_lesson", "module_id": module.pk, "lesson-kind": "video",
            "lesson-title": "Bad", "lesson-duration_value": "5", "lesson-duration_unit": "minutes",
            "lesson-file": SimpleUploadedFile("evil.exe", b"MZ", content_type="application/octet-stream"),
        })
        self.assertContains(response, "Upload a video")
        self.assertFalse(Lesson.objects.filter(title="Bad").exists())
        response = self.client.post(edit(course, 1), {
            "title": "X", "duration_unit": "hours", "action": "next",
            "thumbnail": SimpleUploadedFile("fake.png", b"not an image", content_type="image/png"),
        })
        self.assertContains(response, "valid image")

    def test_duplicate_code(self):
        ready_course(code="PE-001")
        response = self.client.post(reverse("programmes:course_create"), {
            "title": "Another", "code": "pe-001", "duration_unit": "hours", "action": "next",
        })
        self.assertContains(response, "Another course already uses this course ID.")

    def test_quiz_validation_and_removal(self):
        course = ready_course()
        response = self.client.post(edit(course, 6), {
            "kind": "quiz", "pass_mark": "70", "attempts_allowed": "1",
            "questions_json": json.dumps([{"kind": "mcq", "text": "Q?", "options": [{"text": "only one"}]}]),
        })
        self.assertContains(response, "add at least two answer options")
        self.assertFalse(Quiz.objects.exists())
        quiz = Quiz.objects.create(course=course)
        Question.objects.create(quiz=quiz, kind="theory", text="Old")
        self.client.post(edit(course, 6), {"kind": "quiz", "pass_mark": "70", "attempts_allowed": "1",
                                           "questions_json": "[]", "action": "next"})
        self.assertFalse(Quiz.objects.exists())

    def test_needs_full_access(self):
        tutor = make("tutor@phogbs.com", Role.FACULTY)
        self.client.force_login(tutor)
        self.assertEqual(self.client.get(reverse("programmes:courses")).status_code, 200)
        self.assertEqual(self.client.get(reverse("programmes:course_create")).status_code, 403)
        course = ready_course()
        self.assertEqual(self.client.post(edit(course, 5), {"price": "1"}).status_code, 403)
        finance = make("money@phogbs.com", Role.FINANCE_ADMIN)
        self.client.force_login(finance)
        self.assertEqual(self.client.get(reverse("programmes:courses")).status_code, 403)


class ProgrammeWizardTests(ProgrammesTestCase):
    def test_full_flow(self):
        a = ready_course(price=Decimal("100000"))
        b = ready_course(title="Second", price=Decimal("70000"))
        response = self.client.post(reverse("programmes:programme_create"), {
            "name": "Energy Management", "duration_unit": "months", "duration_value": "3", "action": "next",
        })
        programme = Programme.objects.get()
        self.assertRedirects(response, reverse("programmes:programme_edit", args=[programme.pk, 2]))
        step = lambda n: reverse("programmes:programme_edit", args=[programme.pk, n])  # noqa: E731
        self.client.post(step(2), {"objectives": ["A"], "outcomes": ["B"], "action": "next"})
        self.client.post(step(3), {"courses": [a.pk, b.pk], "action": "next"})
        self.assertEqual(programme.courses.count(), 2)
        response = self.client.post(step(4), {"has_package_price": "yes", "package_price": "", "action": "next"})
        self.assertContains(response, "Enter the package price")
        self.client.post(step(4), {"has_package_price": "no", "package_price": "5", "action": "next"})
        programme.refresh_from_db()
        self.assertFalse(programme.has_package_price)
        self.assertIsNone(programme.package_price)
        self.assertEqual(programme.price, Decimal("170000"))
        self.client.post(step(5), {"instructor": "", "action": "publish"})
        programme.refresh_from_db()
        self.assertEqual(programme.status, "active")
        response = self.client.get(reverse("programmes:programme_detail", args=[programme.pk]), {"tab": "courses"})
        self.assertContains(response, "Second")

    def test_duplicate_name(self):
        Programme.objects.create(name="Energy Management")
        response = self.client.post(reverse("programmes:programme_create"), {
            "name": "energy management", "duration_unit": "hours", "action": "next",
        })
        self.assertContains(response, "A programme with this name already exists.")

    def test_needs_a_course(self):
        programme = Programme.objects.create(name="Empty", objectives=["a"], outcomes=["b"],
                                             has_package_price=True, package_price=1)
        self.client.post(reverse("programmes:programme_edit", args=[programme.pk, 5]), {"action": "publish"})
        programme.refresh_from_db()
        self.assertEqual(programme.status, "draft")


class DetailTests(ProgrammesTestCase):
    def setUp(self):
        super().setUp()
        self.course = ready_course()
        self.lesson = Lesson.objects.get()
        corp = Organisation.objects.create(name="ABC Energy", kind=Organisation.Kind.CORPORATE)
        self.learner = make("chidi@abc.com", Role.LEARNER, org=corp, last_login=timezone.now())
        self.enrolment = Enrolment.objects.create(learner=self.learner, course=self.course, progress=60)

    def tab(self, tab, **query):
        return self.client.get(reverse("programmes:course_detail", args=[self.course.pk]), {"tab": tab, **query})

    def test_tabs_render(self):
        self.assertContains(self.tab("overview"), "Course Information")
        self.assertContains(self.tab("content"), "Welcome")
        self.assertContains(self.tab("assessment"), "No assessment yet")
        response = self.tab("enrolments")
        self.assertContains(response, "chidi@abc.com")
        self.assertContains(response, "ABC Energy")
        self.assertContains(response, "60%")
        self.assertContains(self.tab("reviews"), "No reviews yet")

    def test_metrics(self):
        other = make("bola@gmail.com", Role.LEARNER)
        Enrolment.objects.create(learner=other, course=self.course, status="completed")
        response = self.tab("overview")
        metrics = {m["label"]: m["value"] for m in response.context["metrics"]}
        self.assertEqual(metrics, {"Total Enrolment": 2, "Active Learners": 1, "Completed Learners": 1,
                                   "Completion Rate": "50%"})

    def test_content_viewer_and_notes(self):
        response = self.tab("content", item=f"lesson-{self.lesson.pk}")
        self.assertContains(response, "<p>Hello</p>", html=True)
        self.client.post(reverse("programmes:lesson_note", args=[self.lesson.pk]), {"body": "Remember NPV"})
        self.assertEqual(LessonNote.objects.get().body, "Remember NPV")
        response = self.tab("content", item=f"lesson-{self.lesson.pk}", panel="notes")
        self.assertContains(response, "Remember NPV")

    def test_quiz_preview(self):
        quiz = Quiz.objects.create(course=self.course, time_limit_minutes=7)
        Question.objects.create(quiz=quiz, kind="theory", text="Explain IRR")
        response = self.tab("content", item=f"quiz-{quiz.pk}")
        self.assertContains(response, "quiz-preview-data")
        self.assertContains(response, "Explain IRR")
        self.assertContains(self.tab("assessment"), "Preview")

    def test_reviews_hide(self):
        review = Review.objects.create(course=self.course, learner=self.learner, rating=4.5, comment="Clear")
        self.assertContains(self.tab("reviews"), "4.5")
        self.client.post(reverse("programmes:review_visibility", args=[review.pk]))
        review.refresh_from_db()
        self.assertTrue(review.is_hidden)

    def test_archive_restore_delete(self):
        url = reverse("programmes:status", args=["course", self.course.pk])
        self.client.post(url, {"action": "archive"})
        self.course.refresh_from_db()
        self.assertEqual(self.course.status, "archived")
        self.client.post(url, {"action": "restore"})
        self.course.refresh_from_db()
        self.assertEqual(self.course.status, "active")
        self.client.post(url, {"action": "delete"})
        self.assertTrue(Course.objects.filter(pk=self.course.pk).exists())  # has an enrolment
        self.enrolment.delete()
        self.client.post(url, {"action": "delete"})
        self.assertFalse(Course.objects.filter(pk=self.course.pk).exists())

    def test_arranged_course_cannot_be_deleted(self):
        self.enrolment.delete()
        corp = Organisation.objects.get(name="ABC Energy")
        arrangement = TrainingArrangement.objects.create(organisation=corp)
        arrangement.courses.add(self.course)
        self.client.post(reverse("programmes:status", args=["course", self.course.pk]), {"action": "delete"})
        self.assertTrue(Course.objects.filter(pk=self.course.pk).exists())

    def test_files_need_access(self):
        self.client.logout()
        response = self.client.get(reverse("programmes:file", args=["lesson", self.lesson.pk]))
        self.assertEqual(response.status_code, 302)

    def test_html_documents_download(self):
        module = self.course.modules.get()
        doc = Lesson(module=module, kind="document", title="Doc", file_name="notes.html")
        doc.file.save("notes.html", SimpleUploadedFile("notes.html", b"<script>alert(1)</script>"))
        response = self.client.get(reverse("programmes:file", args=["lesson", doc.pk]))
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertIn("attachment", response["Content-Disposition"])


class EnrolmentTests(ProgrammesTestCase):
    def setUp(self):
        super().setUp()
        self.course = ready_course()
        self.learner = make("halima@gmail.com", Role.LEARNER)

    def test_enrol_and_update(self):
        self.client.post(reverse("programmes:enrol"), {"item": f"course:{self.course.pk}",
                                                       "learners": [self.learner.pk]})
        enrolment = Enrolment.objects.get()
        self.assertEqual(enrolment.enrolled_by, self.admin)
        self.assertEqual(enrolment.display_status, "invited")  # never signed in
        self.client.post(reverse("programmes:enrol"), {"item": f"course:{self.course.pk}",
                                                       "learners": [self.learner.pk]})
        self.assertEqual(Enrolment.objects.count(), 1)
        url = reverse("programmes:enrolment_update", args=[enrolment.pk])
        self.client.post(url, {"action": "complete"})
        enrolment.refresh_from_db()
        self.assertEqual((enrolment.status, enrolment.progress), ("completed", 100))
        self.client.post(url, {"action": "withdraw"})
        enrolment.refresh_from_db()
        self.assertEqual(enrolment.status, "withdrawn")

    def test_cannot_enrol_on_drafts(self):
        draft = Course.objects.create(title="Draft")
        self.client.post(reverse("programmes:enrol"), {"item": f"course:{draft.pk}", "learners": [self.learner.pk]})
        self.assertFalse(Enrolment.objects.exists())

    def test_enrolments_page_search_and_filter(self):
        programme = Programme.objects.create(name="MBA Energy", status="active")
        Enrolment.objects.create(learner=self.learner, programme=programme)
        Enrolment.objects.create(learner=make("ade@x.com", Role.LEARNER, is_active=False), course=self.course)
        url = reverse("programmes:enrolments")
        response = self.client.get(url)
        self.assertContains(response, "MBA Energy")
        self.assertContains(response, "Suspended")
        response = self.client.get(url, {"status": "suspended"})
        rows = [e.learner.email for e in response.context["page"].object_list]
        self.assertEqual(rows, ["ade@x.com"])
        self.assertContains(response, f'value="course:{self.course.pk}"')  # offered in the Enrol dialog
        self.assertContains(response, '<span class="filter-count">1</span>', html=True)
        self.assertContains(self.client.get(url, {"q": "halima"}), "halima@gmail.com")

    def test_corporate_manager_sees_own_learners(self):
        corp = Organisation.objects.create(name="NNPC", kind=Organisation.Kind.CORPORATE)
        mine = make("staff@nnpc.com", Role.LEARNER, org=corp)
        Enrolment.objects.create(learner=mine, course=self.course)
        Enrolment.objects.create(learner=self.learner, course=self.course)
        manager = make("boss@nnpc.com", Role.CORPORATE_ADMIN, org=corp)
        self.client.force_login(manager)
        response = self.client.get(reverse("programmes:enrolments"))
        self.assertContains(response, "staff@nnpc.com")
        self.assertNotContains(response, "halima@gmail.com")
        self.assertNotContains(response, "Enrol Learner")
        self.assertEqual(self.client.post(reverse("programmes:enrol"), {}).status_code, 403)


class RichTextTests(TestCase):
    def test_clean_html(self):
        self.assertEqual(clean_html('<h2 style="text-align: center; color: red">T</h2>'),
                         '<h2 style="text-align: center">T</h2>')
        self.assertEqual(clean_html('<a href="javascript:alert(1)">x</a>'), "<a>x</a>")
        self.assertEqual(clean_html('<a href="https://phogbs.com">x</a>'),
                         '<a href="https://phogbs.com" rel="noopener noreferrer" target="_blank">x</a>')
        self.assertEqual(clean_html("<img src=x onerror=alert(1)><p>ok</p>"), "<p>ok</p>")
        self.assertEqual(clean_html("<p><b>open"), "<p><b>open</b></p>")
        self.assertEqual(clean_html("<style>p{}</style><iframe src=x>hi</iframe>text"), "text")
        self.assertEqual(clean_html("<p>a &lt;script&gt;</p>"), "<p>a &lt;script&gt;</p>")
