import logging
import mimetypes
from pathlib import PurePath

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Max, Prefetch, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.models import Role
from apps.accounts.permissions import FULL, LIMITED, has_level
from apps.dashboard.views import AppShellMixin
from apps.organisations.models import CatalogueStatus, Course, DeliveryFormat, Programme, TrainingArrangement
from apps.people.views import ActionView, ModuleAccessMixin, back, paginate

from . import queries
from .forms import (
    WEEKDAYS,
    CourseBasicForm,
    CourseObjectivesForm,
    CoursePricingForm,
    DeliveryFormatForm,
    EnrolForm,
    InstructorForm,
    LessonForm,
    LiveScheduleForm,
    ModuleForm,
    ProgrammeBasicForm,
    ProgrammeCoursesForm,
    ProgrammeInstructorForm,
    ProgrammePricingForm,
    QuizSettingsForm,
    clean_list,
    parse_questions,
)
from .models import Enrolment, Lesson, LessonNote, Module, Question, Quiz, Review

logger = logging.getLogger(__name__)

MODULE = "programmes"
ENROLMENT_MODULE = "enrolments"
COURSE_TABS = [
    ("overview", "Overview"),
    ("content", "Content"),
    ("assessment", "Assessment"),
    ("enrolments", "Enrolments"),
    ("reviews", "Reviews"),
]
LESSON_PANELS = [
    ("transcript", "Transcript"),
    ("notes", "Notes"),
    ("announcement", "Announcement"),
    ("tools", "Tools"),
]
PROGRAMME_TABS = [
    ("overview", "Overview"),
    ("courses", "Courses"),
    ("enrolments", "Enrolments"),
]


def _filters(request, choices):
    return [value for value in request.GET.getlist("status") if value in dict(choices)]


def scope_enrolments(user, levels, enrolments):
    """Limited access to enrolments: corporate managers see their own
    organisation's learners, instructors the learners on their courses."""
    if has_level(user, ENROLMENT_MODULE, FULL, levels) or levels.get(ENROLMENT_MODULE) != LIMITED:
        return enrolments
    if user.role == Role.CORPORATE_ADMIN and user.organisation_id:
        return enrolments.filter(learner__organisation_id=user.organisation_id)
    if user.role == Role.FACULTY:
        return enrolments.filter(Q(course__instructor=user) | Q(programme__instructor=user))
    return enrolments.none()


class CataloguePage(AppShellMixin, ModuleAccessMixin, TemplateView):
    module = MODULE

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context.update(
            section="programmes",
            can_manage=has_level(user, MODULE, FULL, self.levels),
            can_enrol=has_level(user, ENROLMENT_MODULE, FULL, self.levels),
            can_see_enrolments=has_level(user, ENROLMENT_MODULE, LIMITED, self.levels),
        )
        return context


class CatalogueAction(ActionView):
    module = MODULE

    def default_url(self):
        return reverse("programmes:courses")


# Lists ---------------------------------------------------------------------


class CatalogueListView(CataloguePage):
    """Programme & Courses, with a Programmes tab and a Courses tab."""

    template_name = "programmes/list.html"
    kind = "programmes"

    def get_context_data(self, **kwargs):
        queries.refresh_upcoming()
        context = super().get_context_data(**kwargs)
        query = self.request.GET
        q = query.get("q", "").strip()[:100]
        statuses = _filters(self.request, CatalogueStatus.choices)
        formats = [f for f in query.getlist("format") if f in DeliveryFormat.values]
        context.update(
            kind=self.kind,
            nav_active=self.kind,
            filters={"q": q, "statuses": statuses, "formats": formats,
                     "count": int(bool(statuses)) + int(bool(formats))},
            status_choices=CatalogueStatus.choices,
            format_choices=DeliveryFormat.choices,
            next=self.request.get_full_path(),
        )
        try:
            if self.kind == "programmes":
                items = queries.programme_list(q, statuses, formats)
            else:
                items = queries.course_list(q, statuses, formats)
            context.update(paginate(self.request, items))
        except DatabaseError:
            logger.exception("Could not load the %s list", self.kind)
            context["load_error"] = True
        return context


class ProgrammeListView(CatalogueListView):
    kind = "programmes"


class CourseListView(CatalogueListView):
    kind = "courses"


class BulkArchiveView(CatalogueAction):
    def post(self, request, kind):
        if kind not in ("courses", "programmes"):
            raise Http404
        model = Course if kind == "courses" else Programme
        ids = [i for i in request.POST.getlist("ids") if i.isdigit()]
        count = model.objects.filter(pk__in=ids).exclude(status=CatalogueStatus.ARCHIVED).update(
            status=CatalogueStatus.ARCHIVED, updated_at=timezone.now()
        )
        noun = "course" if kind == "courses" else "programme"
        if count:
            messages.success(request, f"{count} {noun}{'s' if count != 1 else ''} archived.")
        return self.done()


class StatusView(CatalogueAction):
    """Archive, restore or delete a programme or course."""

    def post(self, request, kind, pk):
        if kind not in ("course", "programme"):
            raise Http404
        model = Course if kind == "course" else Programme
        item = get_object_or_404(model, pk=pk)
        action = request.POST.get("action")
        list_url = reverse("programmes:courses" if kind == "course" else "programmes:programmes")
        if action == "archive" and not item.is_archived:
            item.status = CatalogueStatus.ARCHIVED
            item.save(update_fields=["status", "updated_at"])
            messages.success(request, f"{item} was archived. It can't take new enrolments.")
        elif action == "restore" and item.is_archived:
            problems = queries.course_problems(item) if kind == "course" else queries.programme_problems(item)
            item.status = CatalogueStatus.DRAFT if problems else queries.published_status(item)
            item.save(update_fields=["status", "updated_at"])
            messages.success(request, f"{item} was restored{' as a draft' if problems else ''}.")
        elif action == "delete":
            if kind == "course":
                in_use = item.enrolments.exists() or item.training_arrangements.exists()
            else:
                in_use = item.enrolments.exists() or TrainingArrangement.objects.filter(programme=item).exists()
            if in_use:
                messages.error(request, f"{item} has enrolments or training arrangements, so it can't be "
                                        "deleted. Archive it instead.")
                return self.done()
            name = str(item)
            item.delete()
            messages.success(request, f"{name} was deleted.")
            return redirect(list_url)
        return self.done()


# Wizards -------------------------------------------------------------------


class WizardView(CataloguePage):
    """Shared multi-step create/edit flow. Each step saves the draft."""

    template_name = "programmes/wizard.html"
    model = None
    steps = []
    required = FULL

    def dispatch(self, request, *args, **kwargs):
        self.item = None
        if "pk" in kwargs:
            self.item = get_object_or_404(self.model, pk=kwargs["pk"])
        self.step = kwargs.get("step", 1)
        if self.step not in dict(self.steps):
            raise Http404
        if self.item is None and self.step != 1:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    # Subclasses provide these.
    def forms_for_step(self, data=None, files=None):
        raise NotImplementedError

    def save_step(self, forms):
        raise NotImplementedError

    def problems(self):
        raise NotImplementedError

    def step_url(self, step):
        return reverse(self.edit_url_name, args=[self.item.pk, step])

    def detail_url(self):
        return reverse(self.detail_url_name, args=[self.item.pk])

    def get_context_data(self, forms=None, **kwargs):
        context = super().get_context_data(**kwargs)
        last = self.steps[-1][0]
        context.update(
            item=self.item,
            step=self.step,
            steps=self.steps,
            step_label=dict(self.steps)[self.step],
            last_step=last,
            progress=round(self.step / last * 100),
            is_published=bool(self.item and not self.item.is_draft),
            forms=forms if forms is not None else self.forms_for_step(),
            nav_active=self.nav_active,
            kind=self.kind,
            step_urls={number: self.step_url(number) for number, _ in self.steps} if self.item else {},
            previous_url=self.step_url(self.step - 1) if self.item and self.step > 1 else "",
            step_template=f"programmes/wizard/{self.kind}_{self.step}.html",
        )
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action", "next")
        forms = self.forms_for_step(request.POST, request.FILES)
        if not all(form.is_valid() for form in forms.values()):
            messages.error(request, "Please correct the highlighted fields.")
            return self.render_to_response(self.get_context_data(forms=forms))
        with transaction.atomic():
            response = self.save_step(forms)
            if response is not None:
                return response
            if self.item.wizard_step < self.step:
                self.item.wizard_step = self.step
            self.item.save()
        return self.after_save(action)

    def after_save(self, action):
        request = self.request
        last = self.steps[-1][0]
        if action == "draft":
            messages.success(request, "Draft saved." if self.item.is_draft else "Changes saved.")
            return redirect(self.detail_url())
        if action == "publish" and self.step == last:
            return self.publish()
        if action == "stay":
            return redirect(self.step_url(self.step))
        return redirect(self.step_url(min(self.step + 1, last)))

    def publish(self):
        problems = self.problems()
        if problems:
            for _, problem in problems:
                messages.error(self.request, problem)
            return redirect(self.step_url(problems[0][0]))
        if self.item.is_draft or self.item.is_archived:
            self.item.status = queries.published_status(self.item)
            self.item.save(update_fields=["status", "updated_at"])
            messages.success(self.request, f"{self.item} was created and is now "
                                           f"{self.item.get_status_display().lower()}.")
        else:
            messages.success(self.request, "Changes saved.")
        return redirect(self.detail_url())


class CourseWizardView(WizardView):
    model = Course
    steps = queries.COURSE_STEPS
    edit_url_name = "programmes:course_edit"
    detail_url_name = "programmes:course_detail"
    nav_active = "courses"
    kind = "course"

    def problems(self):
        return queries.course_problems(self.item)

    def forms_for_step(self, data=None, files=None):
        item = self.item or Course()
        step = self.step
        if step == 1:
            form = CourseBasicForm(data, files, instance=item)
            programme = self.request.GET.get("programme", "")
            if self.item is None and data is None and programme.isdigit():
                form.initial["programmes"] = [int(programme)]
            return {"basic": form}
        if step == 2:
            return {"objectives": CourseObjectivesForm(data, instance=item)}
        if step == 3:
            return {"format": DeliveryFormatForm(data, instance=item)}
        if step == 4:
            # The live schedule is only posted from the Live Classes tab; saving
            # from the Recorded tab mustn't clear it.
            if not item.has_live or (data is not None and "live_section" not in data):
                return {}
            return {"live": LiveScheduleForm(data, instance=item)}
        if step == 5:
            return {"pricing": CoursePricingForm(data, instance=item)}
        if step == 6:
            quiz = getattr(item, "quiz", None) if item.pk else None
            return {"quiz": QuizSettingsForm(data, instance=quiz or Quiz(course=item))}
        if step == 7:
            return {"instructor": InstructorForm(data, initial={"instructor": item.instructor_id})}
        return {}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course = self.item
        if self.step == 2:
            context["lists"] = self._lists(course)
        if self.step == 4 and course and "modules" not in kwargs:
            context.update(self.delivery_context(course))
        if self.step == 6:
            quiz = getattr(course, "quiz", None) if course else None
            questions = kwargs.get("questions_data")
            if questions is None:
                questions = queries.quiz_builder_data(quiz)
            context["quiz_questions"] = questions
        if self.step == 7:
            context["instructors"] = queries.faculty_members()
            context["needs_instructor"] = bool(course and course.has_live)
        if self.step in (3, 5):
            context["format_choices"] = DeliveryFormat.choices
        return context

    def _lists(self, course):
        post = self.request.POST if self.request.method == "POST" else None
        lists = {}
        for name in ("objectives", "outcomes", "requirements"):
            if post is not None:
                values = post.getlist(name)
            else:
                values = getattr(course, name) if course else []
            lists[name] = values or [""]
        return lists

    def delivery_context(self, course, lesson_form=None, module_form=None):
        query = self.request.GET if self.request.method == "GET" else self.request.POST
        modules = list(course.modules.prefetch_related("lessons"))
        context = {"modules": modules, "weekdays": WEEKDAYS,
                   "delivery_tab": query.get("tab") or ("recorded" if course.has_recorded else "live")}
        editing_lesson = query.get("lesson", "")
        adding = query.get("add", "")
        module_id = query.get("module", "")
        if lesson_form is None:
            if editing_lesson.isdigit():
                lesson = get_object_or_404(Lesson, pk=editing_lesson, module__course=course)
                lesson_form = LessonForm(instance=lesson, prefix="lesson")
                module_id = str(lesson.module_id)
            elif adding in Lesson.Kind.values and module_id.isdigit():
                lesson_form = LessonForm(initial={"kind": adding}, prefix="lesson")
        if lesson_form is not None:
            context["lesson_form"] = lesson_form
            context["lesson_module"] = int(module_id) if str(module_id).isdigit() else None
            context["lesson_kind"] = lesson_form["kind"].value()
        context["module_form"] = module_form or ModuleForm(prefix="module")
        return context

    def post(self, request, *args, **kwargs):
        if self.step == 4 and self.item and request.POST.get("action") in DELIVERY_ACTIONS:
            return self.delivery_action(request.POST["action"])
        if self.step == 6:
            return self.save_quiz()
        return super().post(request, *args, **kwargs)

    def save_step(self, forms):
        request = self.request
        step = self.step
        if step == 1:
            form = forms["basic"]
            is_new = self.item is None
            course = form.save(commit=False)
            if is_new:
                course.created_by = request.user
            course.save()
            form.save_m2m()
            self.item = course
            if is_new:
                messages.success(request, "Draft created. Continue setting up the course.")
        elif step == 2:
            course = self.item
            for name in ("objectives", "outcomes", "requirements"):
                setattr(course, name, clean_list(request.POST.getlist(name)))
            forms["objectives"].save()
        elif step == 3:
            old = self.item.delivery_format
            forms["format"].save()
            self.item.refresh_from_db()
            if old and old != self.item.delivery_format:
                messages.info(request, "Delivery format changed. Check the delivery setup.")
        elif step == 4:
            if "live" in forms:
                forms["live"].save()
        elif step == 5:
            forms["pricing"].save()
        elif step == 7:
            self.item.instructor = forms["instructor"].cleaned_data["instructor"]
        return None

    # Step 4: modules and lessons ------------------------------------------

    def delivery_action(self, action):
        request = self.request
        course = self.item
        post = request.POST
        tab = "tab=" + ("live" if post.get("tab") == "live" else "recorded")
        here = self.step_url(4)

        def module_from_post():
            return get_object_or_404(Module, pk=post.get("module_id") or 0, course=course)

        if action == "add_module":
            form = ModuleForm(post, prefix="module")
            if not form.is_valid():
                messages.error(request, "Enter a module title.")
                return self.render_to_response(self.get_context_data(**self.delivery_context(course, module_form=form)))
            position = (course.modules.aggregate(m=Max("position"))["m"] or 0) + 1
            module = form.save(commit=False)
            module.course = course
            module.position = position
            module.save()
            messages.success(request, f"{module.title} added.")
            return redirect(f"{here}?module={module.pk}&{tab}#module-{module.pk}")
        if action == "rename_module":
            module = module_from_post()
            form = ModuleForm(post, prefix="module", instance=module)
            if form.is_valid():
                form.save()
                messages.success(request, "Module title saved.")
            else:
                messages.error(request, "Enter a module title.")
            return redirect(f"{here}?{tab}#module-{module.pk}")
        if action == "delete_module":
            module = module_from_post()
            module.delete()
            messages.success(request, f"{module.title} and its lessons were removed.")
            return redirect(f"{here}?{tab}")
        if action in ("move_module_up", "move_module_down"):
            module = module_from_post()
            _move(list(course.modules.all()), module, up=action.endswith("up"))
            return redirect(f"{here}?{tab}#module-{module.pk}")
        if action == "save_lesson":
            lesson_id = post.get("lesson_id", "")
            lesson = get_object_or_404(Lesson, pk=lesson_id, module__course=course) if lesson_id else None
            module = lesson.module if lesson else module_from_post()
            form = LessonForm(post, request.FILES, instance=lesson, prefix="lesson")
            if not form.is_valid():
                messages.error(request, "Please correct the highlighted fields.")
                context = self.get_context_data(**self.delivery_context(course, lesson_form=form))
                context["lesson_module"] = module.pk
                context["lesson_id"] = lesson.pk if lesson else None
                return self.render_to_response(context)
            new = form.save(commit=False)
            if lesson is None:
                new.module = module
                new.position = (module.lessons.aggregate(m=Max("position"))["m"] or 0) + 1
            new.save()
            messages.success(request, f"{new.title} saved.")
            return redirect(f"{here}?{tab}#module-{module.pk}")
        if action == "delete_lesson":
            lesson = get_object_or_404(Lesson, pk=post.get("lesson_id") or 0, module__course=course)
            lesson.delete()
            messages.success(request, f"{lesson.title} was removed.")
            return redirect(f"{here}?{tab}#module-{lesson.module_id}")
        if action in ("move_lesson_up", "move_lesson_down"):
            lesson = get_object_or_404(Lesson, pk=post.get("lesson_id") or 0, module__course=course)
            _move(list(lesson.module.lessons.all()), lesson, up=action.endswith("up"))
            return redirect(f"{here}?{tab}#module-{lesson.module_id}")
        raise Http404

    # Step 6: quiz ---------------------------------------------------------

    def save_quiz(self):
        request = self.request
        course = self.item
        quiz = getattr(course, "quiz", None)
        form = QuizSettingsForm(request.POST, instance=quiz or Quiz(course=course))
        questions, errors = parse_questions(request.POST.get("questions_json"), request.FILES)
        if not form.is_valid() or errors:
            for error in errors:
                messages.error(request, error)
            if not form.is_valid():
                messages.error(request, "Please correct the highlighted fields.")
            data = _questions_for_redisplay(questions, quiz)
            return self.render_to_response(self.get_context_data(forms={"quiz": form}, questions_data=data))
        with transaction.atomic():
            if questions:
                quiz = form.save()
                queries.save_questions(quiz, questions)
            elif quiz is not None:
                # An assessment with no questions isn't kept.
                quiz.delete()
                messages.info(request, "The quiz had no questions, so it was removed.")
            if course.wizard_step < 6:
                course.wizard_step = 6
            course.save()
        return self.after_save(request.POST.get("action", "next"))


DELIVERY_ACTIONS = {
    "add_module", "rename_module", "delete_module", "move_module_up", "move_module_down",
    "save_lesson", "delete_lesson", "move_lesson_up", "move_lesson_down",
}


def _move(items, item, up):
    index = items.index(item)
    other = index - 1 if up else index + 1
    if 0 <= other < len(items):
        items[index], items[other] = items[other], items[index]
    for position, current in enumerate(items, start=1):
        if current.position != position:
            current.position = position
            current.save(update_fields=["position"])


def _questions_for_redisplay(questions, quiz):
    """Builder data after a failed save, keeping existing image previews."""
    images = {}
    if quiz is not None:
        images = {q.pk: queries.question_image_url(q) for q in quiz.questions.all()}
    return [{**{k: v for k, v in q.items() if k != "image"},
             "image_url": "" if q["remove_image"] else images.get(q["id"], "")} for q in questions]


class ProgrammeWizardView(WizardView):
    model = Programme
    steps = queries.PROGRAMME_STEPS
    edit_url_name = "programmes:programme_edit"
    detail_url_name = "programmes:programme_detail"
    nav_active = "programmes"
    kind = "programme"

    def problems(self):
        return queries.programme_problems(self.item)

    def forms_for_step(self, data=None, files=None):
        item = self.item or Programme()
        if self.step == 1:
            return {"basic": ProgrammeBasicForm(data, files, instance=item)}
        if self.step == 3:
            return {"courses": ProgrammeCoursesForm(data, instance=item)}
        if self.step == 4:
            return {"pricing": ProgrammePricingForm(data, instance=item)}
        if self.step == 5:
            return {"instructor": ProgrammeInstructorForm(data, initial={"instructor": item.instructor_id})}
        return {}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        programme = self.item
        if self.step == 2:
            post = self.request.POST if self.request.method == "POST" else None
            context["lists"] = {
                name: (post.getlist(name) if post is not None else getattr(programme, name)) or [""]
                for name in ("objectives", "outcomes")
            }
        if self.step == 3:
            context["course_rows"] = list(context["forms"]["courses"].fields["courses"].queryset)
            context["selected_courses"] = {
                str(v) for v in (context["forms"]["courses"]["courses"].value() or [])
            }
        if self.step == 4 and programme:
            context["course_total"] = programme.course_total()
        if self.step == 5:
            context["instructors"] = queries.faculty_members()
        return context

    def save_step(self, forms):
        request = self.request
        if self.step == 1:
            form = forms["basic"]
            is_new = self.item is None
            programme = form.save(commit=False)
            if is_new:
                programme.created_by = request.user
            programme.save()
            self.item = programme
            if is_new:
                messages.success(request, "Draft created. Continue setting up the programme.")
        elif self.step == 2:
            for name in ("objectives", "outcomes"):
                setattr(self.item, name, clean_list(request.POST.getlist(name)))
        elif self.step == 3:
            forms["courses"].save()
        elif self.step == 4:
            forms["pricing"].save()
        elif self.step == 5:
            self.item.instructor = forms["instructor"].cleaned_data["instructor"]
        return None


# Details -------------------------------------------------------------------


class CourseDetailView(CataloguePage):
    template_name = "programmes/course_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course = get_object_or_404(
            Course.objects.select_related("instructor").prefetch_related("programmes", "prerequisites"),
            pk=self.kwargs["pk"],
        )
        tab = self.request.GET.get("tab", "overview")
        if tab not in dict(COURSE_TABS):
            tab = "overview"
        tabs = [t for t in COURSE_TABS if t[0] != "enrolments" or context["can_see_enrolments"]]
        if tab not in dict(tabs):
            tab = "overview"
        context.update(
            course=course, tab=tab, tabs=tabs, nav_active="courses",
            next=self.request.get_full_path(),
            problems=queries.course_problems(course),
        )
        getattr(self, f"tab_{tab}")(context, course)
        return context

    def tab_overview(self, context, course):
        context["metrics"] = queries.enrolment_metrics(course.enrolments.all())
        context["rating"], context["review_count"] = queries.course_rating(course)

    def tab_content(self, context, course):
        modules = list(course.modules.prefetch_related("lessons"))
        quiz = Quiz.objects.filter(course=course).first()
        items = [("lesson", lesson) for module in modules for lesson in module.lessons.all()]
        if quiz and quiz.questions.exists():
            items.append(("quiz", quiz))
        selected = self.request.GET.get("item", "")
        current = None
        for index, (kind, obj) in enumerate(items):
            key = f"{kind}-{obj.pk}"
            if key == selected:
                current = (kind, obj)
                context["next_item"] = (
                    f"{items[index + 1][0]}-{items[index + 1][1].pk}" if index + 1 < len(items) else None
                )
        context.update(modules=modules, quiz=quiz, current=current,
                       selected=selected, has_quiz=bool(quiz and quiz.questions.exists()))
        if current and current[0] == "lesson":
            lesson = current[1]
            context["lesson"] = lesson
            context["open_module"] = lesson.module_id
            note = LessonNote.objects.filter(lesson=lesson, author=self.request.user).first()
            context["note"] = note
            panel = self.request.GET.get("panel", "")
            context["panel"] = panel if panel in dict(LESSON_PANELS) else "transcript"
            context["lesson_panels"] = LESSON_PANELS
        elif current and current[0] == "quiz":
            context["quiz_preview"] = _preview_data(quiz)
        if not current and modules:
            context["open_module"] = modules[0].pk

    def tab_assessment(self, context, course):
        quiz = Quiz.objects.filter(course=course).prefetch_related("questions").first()
        context["quiz"] = quiz
        if quiz:
            context["summary"] = queries.quiz_summary(list(quiz.questions.all()))

    def tab_enrolments(self, context, course):
        _enrolment_tab(self, context, course=course)

    def tab_reviews(self, context, course):
        reviews = course.reviews.select_related("learner")
        context["rating"], context["review_count"] = queries.course_rating(course)
        context.update(paginate(self.request, reviews))


def _preview_data(quiz):
    data = queries.quiz_builder_data(quiz)
    return {
        "title": quiz.display_title,
        "instructions": quiz.instructions,
        "time_limit": quiz.time_limit_minutes,
        "pass_mark": quiz.pass_mark,
        "shuffle": quiz.shuffle_questions,
        "questions": data,
    }


def _enrolment_tab(view, context, course=None, programme=None):
    request = view.request
    if not context["can_see_enrolments"]:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()[:100]
    statuses = [s for s in request.GET.getlist("status") if s in dict(queries.ENROLMENT_FILTER_STATUSES)]
    enrolments = queries.enrolment_list(q, statuses, course=course, programme=programme)
    enrolments = scope_enrolments(request.user, view.levels, enrolments)
    context.update(paginate(request, enrolments))
    context.update(
        q=q,
        enrolment_filters={"statuses": statuses, "count": int(bool(statuses))},
        enrolment_status_choices=queries.ENROLMENT_FILTER_STATUSES,
        enrol_form=EnrolForm(item=course or programme),
        enrol_open=bool(course or programme) and (course or programme).status not in (
            CatalogueStatus.DRAFT, CatalogueStatus.ARCHIVED),
    )


class ProgrammeDetailView(CataloguePage):
    template_name = "programmes/programme_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        programme = get_object_or_404(
            Programme.objects.select_related("instructor").prefetch_related(
                Prefetch("courses", queryset=Course.objects.order_by("title"))
            ),
            pk=self.kwargs["pk"],
        )
        tab = self.request.GET.get("tab", "overview")
        tabs = [t for t in PROGRAMME_TABS if t[0] != "enrolments" or context["can_see_enrolments"]]
        if tab not in dict(tabs):
            tab = "overview"
        context.update(
            programme=programme, tab=tab, tabs=tabs, nav_active="programmes",
            next=self.request.get_full_path(),
            problems=queries.programme_problems(programme),
        )
        if tab == "overview":
            context["metrics"] = queries.enrolment_metrics(programme.enrolments.all())
        elif tab == "courses":
            context["courses"] = list(programme.courses.all())
        else:
            _enrolment_tab(self, context, programme=programme)
        return context


# Content actions -----------------------------------------------------------


class LessonNoteView(AppShellMixin, ModuleAccessMixin, TemplateView):
    """Save your own note on a lesson (Notes tab in the content viewer)."""

    module = MODULE
    http_method_names = ["post"]

    def post(self, request, pk):
        lesson = get_object_or_404(Lesson.objects.select_related("module"), pk=pk)
        body = request.POST.get("body", "").strip()[:20000]
        if body:
            LessonNote.objects.update_or_create(lesson=lesson, author=request.user, defaults={"body": body})
            messages.success(request, "Note saved.")
        else:
            LessonNote.objects.filter(lesson=lesson, author=request.user).delete()
            messages.success(request, "Note cleared.")
        url = reverse("programmes:course_detail", args=[lesson.module.course_id])
        return redirect(f"{url}?tab=content&item=lesson-{lesson.pk}&panel=notes")


class ReviewVisibilityView(CatalogueAction):
    def post(self, request, pk):
        review = get_object_or_404(Review, pk=pk)
        review.is_hidden = not review.is_hidden
        review.save(update_fields=["is_hidden"])
        messages.success(request, "Review hidden from learners." if review.is_hidden else "Review shown again.")
        return back(request, reverse("programmes:course_detail", args=[review.course_id]) + "?tab=reviews")


# Files ---------------------------------------------------------------------

INLINE_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp", "image/gif",
                "video/mp4", "video/webm", "video/quicktime", "video/3gpp", "video/x-matroska"}


def serve_private(fieldfile, name):
    """Stream a private upload (or redirect to a signed link). Only safe types
    open in the browser; anything else, HTML included, downloads."""
    if not fieldfile:
        raise Http404
    name = name or PurePath(fieldfile.name).name
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    disposition = "inline" if content_type in INLINE_TYPES else "attachment"
    if content_type not in INLINE_TYPES:
        content_type = "application/octet-stream"
    if settings.PRIVATE_FILES_SIGNED_URLS:
        safe = name.encode("ascii", "ignore").decode().replace('"', "") or "file"
        response = redirect(fieldfile.storage.url(fieldfile.name, parameters={
            "ResponseContentDisposition": f'{disposition}; filename="{safe}"',
            "ResponseContentType": content_type,
        }))
    else:
        try:
            handle = fieldfile.open("rb")
        except FileNotFoundError:
            raise Http404
        response = FileResponse(handle, filename=name, content_type=content_type,
                                as_attachment=disposition == "attachment")
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, max-age=300"
    return response


class FileView(AppShellMixin, ModuleAccessMixin, TemplateView):
    module = MODULE
    http_method_names = ["get"]

    def get(self, request, kind, pk):
        if kind == "course-thumbnail":
            item = get_object_or_404(Course, pk=pk)
            return serve_private(item.thumbnail, None)
        if kind == "programme-thumbnail":
            item = get_object_or_404(Programme, pk=pk)
            return serve_private(item.thumbnail, None)
        if kind == "lesson":
            lesson = get_object_or_404(Lesson, pk=pk)
            return serve_private(lesson.file, lesson.file_name)
        if kind == "question":
            question = get_object_or_404(Question, pk=pk)
            return serve_private(question.image, None)
        raise Http404


# Enrolments ----------------------------------------------------------------


class EnrolmentListView(AppShellMixin, ModuleAccessMixin, TemplateView):
    """Learner enrolments across all programmes and courses."""

    module = ENROLMENT_MODULE
    required = LIMITED
    template_name = "programmes/enrolments.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            section="enrolments", nav_active="enrolments",
            can_enrol=has_level(self.request.user, ENROLMENT_MODULE, FULL, self.levels),
            can_see_enrolments=True,
            show_item_column=True,
            next=self.request.get_full_path(),
        )
        try:
            _enrolment_tab(self, context)
        except DatabaseError:
            logger.exception("Could not load enrolments")
            context["load_error"] = True
        context["enrol_open"] = True
        return context


class EnrolView(ActionView):
    module = ENROLMENT_MODULE

    def default_url(self):
        return reverse("programmes:enrolments")

    def post(self, request):
        form = EnrolForm(request.POST)
        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)
            return self.done()
        item = form.cleaned_data["item"]
        field = "course" if isinstance(item, Course) else "programme"
        added, already = 0, 0
        for learner in form.cleaned_data["learners"]:
            enrolment, created = Enrolment.objects.get_or_create(
                learner=learner, **{field: item},
                defaults={"enrolled_by": request.user},
            )
            if created:
                added += 1
            elif enrolment.status == Enrolment.Status.WITHDRAWN:
                enrolment.status = Enrolment.Status.ACTIVE
                enrolment.enrolled_at = timezone.now()
                enrolment.save(update_fields=["status", "enrolled_at"])
                added += 1
            else:
                already += 1
        if added:
            messages.success(request, f"{added} learner{'s' if added != 1 else ''} enrolled on {item}.")
        if already:
            messages.info(request, f"{already} learner{'s were' if already != 1 else ' was'} already enrolled.")
        return self.done()


class EnrolmentUpdateView(ActionView):
    module = ENROLMENT_MODULE

    def default_url(self):
        return reverse("programmes:enrolments")

    def post(self, request, pk):
        enrolment = get_object_or_404(Enrolment.objects.select_related("learner"), pk=pk)
        action = request.POST.get("action")
        name = enrolment.learner.get_full_name() or enrolment.learner.email
        if action == "complete":
            enrolment.status = Enrolment.Status.COMPLETED
            enrolment.progress = 100
            enrolment.completed_at = timezone.now()
            messages.success(request, f"{name} marked as completed.")
        elif action == "withdraw":
            enrolment.status = Enrolment.Status.WITHDRAWN
            messages.success(request, f"{name} was withdrawn.")
        elif action == "reinstate":
            enrolment.status = Enrolment.Status.ACTIVE
            enrolment.completed_at = None
            messages.success(request, f"{name} was reinstated.")
        else:
            raise Http404
        enrolment.save()
        return self.done()
