from django.contrib import admin

from .models import Activity, Course, Invoice, Payment, Programme, TrainingArrangement


@admin.register(Programme)
class ProgrammeAdmin(admin.ModelAdmin):
    list_display = ["name", "category", "status", "updated_at"]
    list_filter = ["status", "category"]
    search_fields = ["name"]
    raw_id_fields = ["instructor", "created_by"]


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ["title", "code", "delivery_format", "price", "status"]
    list_filter = ["status", "delivery_format", "programmes"]
    search_fields = ["title", "code"]
    filter_horizontal = ["programmes", "prerequisites"]
    raw_id_fields = ["instructor", "created_by"]


@admin.register(TrainingArrangement)
class TrainingArrangementAdmin(admin.ModelAdmin):
    list_display = ["organisation", "programme", "created_at"]
    list_filter = ["programme"]
    search_fields = ["organisation__name"]
    filter_horizontal = ["courses", "learners"]
    raw_id_fields = ["created_by"]


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    fields = ["amount", "payment_date", "method", "transaction_id", "status", "recorded_by"]
    raw_id_fields = ["recorded_by"]


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["number", "organisation", "total_amount", "payment_schedule", "created_at"]
    search_fields = ["number", "organisation__name"]
    raw_id_fields = ["training_arrangement", "created_by"]
    readonly_fields = ["number"]
    inlines = [PaymentInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ["invoice", "amount", "payment_date", "method", "status"]
    list_filter = ["status", "method"]
    search_fields = ["invoice__number", "transaction_id"]
    raw_id_fields = ["invoice", "recorded_by"]


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ["organisation", "description", "actor", "created_at"]
    search_fields = ["organisation__name", "description"]
    raw_id_fields = ["organisation", "actor"]
