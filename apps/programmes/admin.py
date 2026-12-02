from django.contrib import admin

from .models import AnswerOption, Enrolment, Lesson, LessonNote, Module, Question, Quiz, Review


class LessonInline(admin.TabularInline):
    model = Lesson
    extra = 0
    fields = ["position", "kind", "title", "duration_minutes", "file"]


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ["title", "course", "position"]
    search_fields = ["title", "course__title"]
    raw_id_fields = ["course"]
    inlines = [LessonInline]


class AnswerOptionInline(admin.TabularInline):
    model = AnswerOption
    extra = 0


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["__str__", "quiz", "kind", "marks"]
    raw_id_fields = ["quiz"]
    inlines = [AnswerOptionInline]


@admin.register(Quiz)
class QuizAdmin(admin.ModelAdmin):
    list_display = ["__str__", "kind", "pass_mark", "attempts_allowed"]
    raw_id_fields = ["course"]


@admin.register(Enrolment)
class EnrolmentAdmin(admin.ModelAdmin):
    list_display = ["learner", "course", "programme", "status", "progress", "enrolled_at"]
    list_filter = ["status"]
    search_fields = ["learner__email", "course__title", "programme__name"]
    raw_id_fields = ["learner", "course", "programme", "enrolled_by"]


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ["course", "learner", "rating", "is_hidden", "created_at"]
    list_filter = ["is_hidden"]
    raw_id_fields = ["course", "learner"]


@admin.register(LessonNote)
class LessonNoteAdmin(admin.ModelAdmin):
    list_display = ["lesson", "author", "updated_at"]
    raw_id_fields = ["lesson", "author"]
