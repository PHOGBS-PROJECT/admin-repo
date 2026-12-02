"""Forms for the course and programme wizards, course content and enrolments."""

import json
from decimal import Decimal
from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.accounts.models import Role, User
from apps.organisations.models import CatalogueStatus, Course, DurationUnit, Programme

from .models import Lesson, Module, Quiz
from .richtext import clean_html, has_text

MB = 1024 * 1024
THUMBNAIL_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
THUMBNAIL_MAX = 5 * MB
QUESTION_IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_TYPES = {".mp4", ".webm", ".mov", ".mkv", ".wmv", ".avi", ".3gp"}
DOCUMENT_TYPES = {".pdf", ".html", ".htm", ".epub", ".docx", ".pptx", ".md"}
CONTENT_MAX = 250 * MB
MAX_LIST_ITEMS = 30
MAX_QUESTIONS = 200
MAX_OPTIONS = 10

WEEKDAYS = [("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thur"), ("fri", "Fri")]
ATTEMPT_CHOICES = [(n, f"{n} attempt{'s' if n > 1 else ''}") for n in range(1, 6)] + [(0, "No attempt limit")]
LESSON_UNITS = [("minutes", "Minutes"), ("hours", "Hours")]


def _text(placeholder, **attrs):
    return forms.TextInput(attrs={"placeholder": placeholder, **attrs})


def check_extension(upload, allowed, max_bytes, kind):
    suffix = Path(upload.name).suffix.lower()
    if suffix not in allowed:
        names = ", ".join(sorted(s.lstrip(".").upper() for s in allowed))
        raise ValidationError(f"Upload a {kind} in one of these formats: {names}.")
    if upload.size > max_bytes:
        raise ValidationError(f"The file is too large. The maximum size is {max_bytes // MB} MB.")


def check_image(upload, allowed=THUMBNAIL_TYPES, max_bytes=THUMBNAIL_MAX):
    """Check an uploaded image's type, size and that it really is an image."""
    check_extension(upload, allowed, max_bytes, "image")
    from PIL import Image, UnidentifiedImageError

    try:
        upload.seek(0)
        with Image.open(upload) as image:
            image.verify()
            fmt = (image.format or "").lower()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ValidationError("This file isn't a valid image.")
    finally:
        upload.seek(0)
    if fmt not in {"jpeg", "png", "webp", "gif"}:
        raise ValidationError("This file isn't a valid image.")


def clean_list(values, limit=MAX_LIST_ITEMS, length=300):
    """Non-empty, de-duplicated lines from repeated inputs (objectives etc.)."""
    seen, items = set(), []
    for value in values:
        text = " ".join(str(value).split())[:length]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            items.append(text)
    return items[:limit]


def instructors():
    return User.objects.filter(role=Role.FACULTY, is_active=True).order_by("first_name", "last_name", "email")


class CatalogueBasicForm(forms.ModelForm):
    """Step 1 (Basic Information) fields shared by courses and programmes."""

    duration_value = forms.IntegerField(
        label="Estimated time", required=False, min_value=1, max_value=100000,
        widget=forms.NumberInput(attrs={"placeholder": "1", "min": "1"}),
    )
    duration_unit = forms.ChoiceField(choices=DurationUnit.choices, initial=DurationUnit.HOURS)
    remove_thumbnail = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", "Select category")] + list(self.fields["category"].choices)[1:]
        self.fields["level"].choices = [("", "Select level")] + list(self.fields["level"].choices)[1:]
        self.fields["thumbnail"].widget = forms.FileInput(attrs={"accept": ".jpg,.jpeg,.png,.webp"})

    def clean_thumbnail(self):
        upload = self.cleaned_data.get("thumbnail")
        if upload and upload is not getattr(self.instance, "thumbnail", None) and hasattr(upload, "content_type"):
            check_image(upload)
        return upload

    def save(self, commit=True):
        item = super().save(commit=False)
        if self.cleaned_data.get("remove_thumbnail") and "thumbnail" not in self.files:
            item.thumbnail = ""
        if commit:
            item.save()
            self.save_m2m()
        return item


class CourseBasicForm(CatalogueBasicForm):
    programmes = forms.ModelMultipleChoiceField(
        queryset=Programme.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Programmes (optional)",
    )

    class Meta:
        model = Course
        fields = ["title", "code", "category", "programmes", "level", "duration_value",
                  "duration_unit", "thumbnail", "description"]
        labels = {
            "title": "Course Title",
            "code": "Course ID",
            "category": "Course Category",
            "level": "Course Level",
            "thumbnail": "Course Thumbnail",
            "description": "Course Description",
        }
        widgets = {
            "title": _text("Enter Course Title (e.g. Introduction to Petroleum Economics)"),
            "code": _text("Enter Course Code (e.g. IPE-001)"),
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "What this course covers and who it's for"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = Q(pk__in=self.instance.programmes.values("pk")) if self.instance.pk else Q(pk__in=[])
        self.fields["programmes"].queryset = Programme.objects.filter(
            ~Q(status=CatalogueStatus.ARCHIVED) | current
        )
        self.fields["title"].error_messages["required"] = "Enter the course title"

    def clean_title(self):
        return " ".join(self.cleaned_data["title"].split())

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if code:
            clash = Course.objects.filter(code__iexact=code)
            if self.instance.pk:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise ValidationError("Another course already uses this course ID.")
        return code


class ProgrammeBasicForm(CatalogueBasicForm):
    class Meta:
        model = Programme
        fields = ["name", "category", "level", "duration_value", "duration_unit", "thumbnail", "description"]
        labels = {
            "name": "Programme Name",
            "category": "Programme Category",
            "level": "Programme Level",
            "thumbnail": "Programme Thumbnail",
            "description": "Programme Description",
        }
        widgets = {
            "name": _text("Enter Programme Name (e.g. Professional Certificate in Petroleum Economics)"),
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "What this programme covers and who it's for"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].error_messages["required"] = "Enter the programme name"

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        clash = Programme.objects.filter(name__iexact=name)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise ValidationError("A programme with this name already exists.")
        return name


class CourseObjectivesForm(forms.ModelForm):
    """Step 2. Objectives, outcomes and requirements are repeated inputs read
    with clean_list() in the view; this form handles the rest."""

    class Meta:
        model = Course
        fields = ["prerequisites", "announcement"]
        labels = {"prerequisites": "Course Prerequisites", "announcement": "Course Announcement"}
        widgets = {
            "prerequisites": forms.CheckboxSelectMultiple,
            "announcement": forms.Textarea(attrs={"rows": 4, "placeholder": "Enter update or adjustment made on this course"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prerequisites"].queryset = Course.objects.exclude(pk=self.instance.pk).exclude(
            status=CatalogueStatus.ARCHIVED
        )
        self.fields["prerequisites"].required = False


class DeliveryFormatForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["delivery_format"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["delivery_format"]
        field.required = True
        field.error_messages["required"] = "Choose how this course is delivered"
        field.choices = [c for c in field.choices if c[0]]
        field.widget = forms.RadioSelect(choices=field.choices)


class LiveScheduleForm(forms.ModelForm):
    live_days = forms.MultipleChoiceField(
        choices=WEEKDAYS, required=False, widget=forms.CheckboxSelectMultiple, label="Days of the week"
    )

    class Meta:
        model = Course
        fields = ["live_start_date", "live_weeks", "live_session_start", "live_session_end",
                  "live_days", "meeting_platform", "meeting_link"]
        labels = {
            "live_start_date": "Start Date",
            "live_weeks": "Class Duration (in weeks)",
            "live_session_start": "Session starts",
            "live_session_end": "Session Ends",
            "meeting_platform": "Meeting Platform",
            "meeting_link": "Meeting Link",
        }
        widgets = {
            "live_start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "live_weeks": forms.NumberInput(attrs={"min": "1", "max": "104", "placeholder": "0"}),
            "live_session_start": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "live_session_end": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "meeting_link": forms.URLInput(attrs={"placeholder": "https://"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["meeting_platform"].choices = [("", "Select meeting platform")] + list(
            self.fields["meeting_platform"].choices
        )[1:]
        self.fields["live_weeks"].validators.append(_week_count)

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("live_session_start"), cleaned.get("live_session_end")
        if start and end and end <= start:
            self.add_error("live_session_end", "The session must end after it starts.")
        link = cleaned.get("meeting_link", "")
        if link and not link.startswith("https://"):
            self.add_error("meeting_link", "Use a secure meeting link that starts with https://")
        # Keep the days in week order.
        order = [value for value, _ in WEEKDAYS]
        cleaned["live_days"] = sorted(cleaned.get("live_days") or [], key=order.index)
        return cleaned


def _week_count(value):
    if value is not None and not 1 <= value <= 104:
        raise ValidationError("Enter between 1 and 104 weeks.")


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ["title"]
        labels = {"title": "Module Title"}
        widgets = {"title": _text("Enter Module Title (e.g. Introduction to Petroleum Economics)")}

    def clean_title(self):
        return " ".join(self.cleaned_data["title"].split())


class LessonForm(forms.ModelForm):
    """Upload Video, Upload Document and Create Document."""

    duration_value = forms.IntegerField(label="Estimated Time to Complete", min_value=1, max_value=100000,
                                        widget=forms.NumberInput(attrs={"placeholder": "1", "min": "1"}))
    duration_unit = forms.ChoiceField(choices=LESSON_UNITS, initial="minutes")

    class Meta:
        model = Lesson
        fields = ["kind", "title", "file", "body"]
        labels = {"title": "Name"}
        widgets = {
            "kind": forms.HiddenInput,
            "title": _text("Enter descriptive file name (e.g. Welcome and Course Overview)"),
            "body": forms.HiddenInput,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].error_messages["required"] = "Give this lesson a name"
        self.fields["duration_value"].error_messages["required"] = "Enter how long this takes"
        if self.instance.pk and self.instance.duration_minutes and not self.is_bound:
            minutes = self.instance.duration_minutes
            if minutes % 60 == 0:
                self.initial.update(duration_value=minutes // 60, duration_unit="hours")
            else:
                self.initial.update(duration_value=minutes, duration_unit="minutes")

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("kind")
        upload = cleaned.get("file")
        new_upload = upload and hasattr(upload, "content_type")
        if kind in (Lesson.Kind.VIDEO, Lesson.Kind.DOCUMENT):
            noun = "video" if kind == Lesson.Kind.VIDEO else "document"
            if new_upload:
                allowed = VIDEO_TYPES if kind == Lesson.Kind.VIDEO else DOCUMENT_TYPES
                try:
                    check_extension(upload, allowed, CONTENT_MAX, noun)
                except ValidationError as error:
                    self.add_error("file", error)
            elif not self.instance.file:
                self.add_error("file", f"Choose a {noun} to upload.")
        elif kind == Lesson.Kind.PAGE:
            cleaned["body"] = clean_html(cleaned.get("body"))
            if not has_text(cleaned["body"]):
                self.add_error("body", "Write the document's content.")
        value, unit = cleaned.get("duration_value"), cleaned.get("duration_unit")
        if value:
            cleaned["duration_minutes"] = value * 60 if unit == "hours" else value
        return cleaned

    def save(self, commit=True):
        lesson = super().save(commit=False)
        lesson.duration_minutes = self.cleaned_data["duration_minutes"]
        upload = self.cleaned_data.get("file")
        if upload and hasattr(upload, "content_type"):
            lesson.file_name = Path(upload.name).name[:255]
        if lesson.kind == Lesson.Kind.PAGE:
            lesson.file = ""
            lesson.file_name = ""
        else:
            lesson.body = ""
        if commit:
            lesson.save()
        return lesson


class CoursePricingForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["price"]
        labels = {"price": "Price per learner (₦)"}
        widgets = {"price": forms.NumberInput(attrs={"placeholder": "100,000.00", "min": "0", "step": "0.01"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["price"].required = True
        self.fields["price"].error_messages["required"] = "Enter the course price"
        self.fields["price"].min_value = Decimal("0")
        self.fields["price"].validators.append(_not_negative)


def _not_negative(value):
    if value is not None and value < 0:
        raise ValidationError("The price can't be negative.")


class QuizSettingsForm(forms.ModelForm):
    attempts_allowed = forms.TypedChoiceField(choices=ATTEMPT_CHOICES, coerce=int, initial=1,
                                              label="Attempts allowed")

    class Meta:
        model = Quiz
        fields = ["title", "kind", "instructions", "pass_mark", "time_limit_minutes", "attempts_allowed",
                  "shuffle_questions", "show_answers"]
        labels = {
            "title": "Assessment title",
            "kind": "Type",
            "instructions": "Quiz instruction",
            "pass_mark": "Pass Mark (%)",
            "time_limit_minutes": "Time Limit (minutes)",
            "shuffle_questions": "Shuffle question order",
            "show_answers": "Show correct answers after submission",
        }
        widgets = {
            "title": _text("e.g. HSE Final Exam"),
            "instructions": forms.Textarea(attrs={"rows": 4, "placeholder": "Enter quiz instruction…"}),
            "pass_mark": forms.NumberInput(attrs={"min": "0", "max": "100"}),
            "time_limit_minutes": forms.NumberInput(attrs={"min": "1", "placeholder": "30"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["time_limit_minutes"].min_value = 1
        self.fields["time_limit_minutes"].validators.append(_positive_minutes)


def _positive_minutes(value):
    if value is not None and value < 1:
        raise ValidationError("Enter at least 1 minute, or leave it empty for no time limit.")


def parse_questions(raw, files):
    """Questions sent by the quiz builder as JSON.

    Returns (questions, errors). Each question is a dict with kind, text,
    marks, explanation, allow_multiple, options [{text, correct}], an
    optional existing id, an optional new image upload and remove_image.
    """
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return [], ["The questions couldn't be read. Reload the page and try again."]
    if not isinstance(data, list):
        return [], ["The questions couldn't be read. Reload the page and try again."]
    if len(data) > MAX_QUESTIONS:
        return [], [f"A quiz can have at most {MAX_QUESTIONS} questions."]
    questions, errors = [], []
    for number, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind not in ("mcq", "theory"):
            continue
        text = str(item.get("text") or "").strip()[:5000]
        try:
            marks = int(item.get("marks") or 1)
        except (TypeError, ValueError):
            marks = 1
        marks = min(max(marks, 1), 100)
        allow_multiple = bool(item.get("allow_multiple")) and kind == "mcq"
        options = []
        if kind == "mcq":
            for option in (item.get("options") or [])[:MAX_OPTIONS]:
                if isinstance(option, dict) and str(option.get("text") or "").strip():
                    options.append({"text": str(option["text"]).strip()[:2000],
                                    "correct": bool(option.get("correct"))})
        if not text:
            errors.append(f"Question {number}: type the question.")
        if kind == "mcq":
            correct = sum(o["correct"] for o in options)
            if len(options) < 2:
                errors.append(f"Question {number}: add at least two answer options.")
            elif correct == 0:
                errors.append(f"Question {number}: select the correct answer.")
            elif correct > 1 and not allow_multiple:
                errors.append(f"Question {number}: only one answer can be correct unless "
                              "“Allow more than one correct answer” is ticked.")
        image = None
        key = str(item.get("image_key") or "")
        if key and f"image_{key}" in files:
            image = files[f"image_{key}"]
            try:
                check_image(image, QUESTION_IMAGE_TYPES)
            except ValidationError as error:
                errors.append(f"Question {number}: {error.messages[0]}")
                image = None
        try:
            existing = int(item.get("id")) if item.get("id") else None
        except (TypeError, ValueError):
            existing = None
        questions.append({
            "id": existing, "kind": kind, "text": text, "marks": marks,
            "explanation": str(item.get("explanation") or "").strip()[:2000],
            "allow_multiple": allow_multiple, "options": options, "image": image,
            "remove_image": bool(item.get("remove_image")),
        })
    return questions, errors


class InstructorForm(forms.Form):
    instructor = forms.ModelChoiceField(queryset=User.objects.none(), required=False,
                                        label="Course Facilitator", widget=forms.RadioSelect)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["instructor"].queryset = instructors()


class ProgrammeCoursesForm(forms.ModelForm):
    courses = forms.ModelMultipleChoiceField(
        queryset=Course.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Courses included in this programme",
    )

    class Meta:
        model = Programme
        fields = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = Q(pk__in=self.instance.courses.values("pk")) if self.instance.pk else Q(pk__in=[])
        self.fields["courses"].queryset = Course.objects.filter(
            ~Q(status=CatalogueStatus.ARCHIVED) | current
        ).order_by("title")
        if self.instance.pk:
            self.initial["courses"] = list(self.instance.courses.values_list("pk", flat=True))

    def save(self, commit=True):
        self.instance.courses.set(self.cleaned_data["courses"])
        return self.instance


class ProgrammePricingForm(forms.ModelForm):
    has_package_price = forms.TypedChoiceField(
        choices=[("yes", "Yes, set a programme package price"), ("no", "No, use individual pricing")],
        coerce=lambda v: v == "yes", widget=forms.RadioSelect,
        label="Does this programme have a package price?",
        error_messages={"required": "Choose how this programme is priced"},
    )

    class Meta:
        model = Programme
        fields = ["has_package_price", "package_price"]
        labels = {"package_price": "Package price per learner (₦)"}
        widgets = {"package_price": forms.NumberInput(attrs={"placeholder": "100,000.00", "min": "0", "step": "0.01"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.has_package_price is not None and not self.is_bound:
            self.initial["has_package_price"] = "yes" if self.instance.has_package_price else "no"
        self.fields["package_price"].validators.append(_not_negative)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("has_package_price"):
            if cleaned.get("package_price") is None:
                self.add_error("package_price", "Enter the package price")
        else:
            cleaned["package_price"] = None
        return cleaned


class ProgrammeInstructorForm(forms.Form):
    instructor = forms.ModelChoiceField(queryset=User.objects.none(), required=False,
                                        label="Programme Coordinator", widget=forms.RadioSelect)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["instructor"].queryset = instructors()


class EnrolForm(forms.Form):
    """Enrol one or more learners on a course or a whole programme."""

    item = forms.ChoiceField(label="Programme or course")
    learners = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(), widget=forms.CheckboxSelectMultiple, label="Learners",
        error_messages={"required": "Choose at least one learner"},
    )

    def __init__(self, *args, item=None, **kwargs):
        super().__init__(*args, **kwargs)
        offered = ~Q(status__in=[CatalogueStatus.DRAFT, CatalogueStatus.ARCHIVED])
        programmes = list(Programme.objects.filter(offered).values_list("pk", "name"))
        courses = list(Course.objects.filter(offered).values_list("pk", "title"))
        choices = [("", "Select a programme or course")]
        if programmes:
            choices.append(("Programmes", [(f"programme:{pk}", name) for pk, name in programmes]))
        if courses:
            choices.append(("Courses", [(f"course:{pk}", title) for pk, title in courses]))
        self.fields["item"].choices = choices
        self.fields["item"].error_messages["required"] = "Choose a programme or course"
        if item is not None:
            self.fields["item"].initial = f"{'course' if isinstance(item, Course) else 'programme'}:{item.pk}"
        self.fields["learners"].queryset = User.objects.filter(
            role=Role.LEARNER, is_active=True
        ).select_related("organisation").order_by("first_name", "last_name", "email")

    def clean_item(self):
        kind, _, pk = self.cleaned_data["item"].partition(":")
        model = {"course": Course, "programme": Programme}.get(kind)
        if model is None or not pk.isdigit():
            raise ValidationError("Choose a programme or course")
        try:
            return model.objects.exclude(status__in=[CatalogueStatus.DRAFT, CatalogueStatus.ARCHIVED]).get(pk=pk)
        except model.DoesNotExist:
            raise ValidationError("That programme or course isn't open for enrolment.")
