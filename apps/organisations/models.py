"""The programme and course catalogue, training arrangements with client
organisations, their invoices and payments, and an activity log.

Programmes and courses are created with the wizards in apps/programmes;
their content (modules, lessons, quizzes), enrolments and reviews live there.
"""

import uuid
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone

from apps.accounts.models import Organisation, private_storage


class Category(models.TextChoices):
    ENERGY_ECONOMICS = "energy_economics", "Energy Economics"
    ENERGY_MANAGEMENT = "energy_management", "Energy Management"
    PETROLEUM_ECONOMICS = "petroleum_economics", "Petroleum Economics"
    OIL_GAS_MANAGEMENT = "oil_gas_management", "Oil & Gas Management"
    FINANCE_INVESTMENT = "finance_investment", "Finance & Investment"
    LEADERSHIP = "leadership", "Leadership and Management"
    HSE = "hse", "Health, Safety & Environment"
    OTHER = "other", "Other"


class Level(models.TextChoices):
    BEGINNER = "beginner", "Beginner"
    INTERMEDIATE = "intermediate", "Intermediate"
    ADVANCED = "advanced", "Advanced"
    PROFESSIONAL = "professional", "Professional"
    EXECUTIVE = "executive", "Executive"


class DurationUnit(models.TextChoices):
    MINUTES = "minutes", "Minutes"
    HOURS = "hours", "Hours"
    DAYS = "days", "Day(s)"
    WEEKS = "weeks", "Week(s)"
    MONTHS = "months", "Month(s)"
    YEARS = "years", "Year(s)"


# Singular and plural forms for showing a duration ("1 hour", "16 hours").
DURATION_WORDS = {
    "minutes": ("minute", "minutes"),
    "hours": ("hour", "hours"),
    "days": ("day", "days"),
    "weeks": ("week", "weeks"),
    "months": ("month", "months"),
    "years": ("year", "years"),
}


class CatalogueStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    ACTIVE = "active", "Active"
    UPCOMING = "upcoming", "Upcoming"
    ARCHIVED = "archived", "Archive"


class DeliveryFormat(models.TextChoices):
    SELF_PACED = "self_paced", "Self-paced"
    LIVE = "live", "Live"
    MIXED = "mixed", "Self-paced + Live"


class MeetingPlatform(models.TextChoices):
    ZOOM = "zoom", "Zoom"
    GOOGLE_MEET = "google_meet", "Google Meet"
    TEAMS = "teams", "Microsoft Teams"


def thumbnail_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    return f"catalogue-thumbnails/{type(instance).__name__.lower()}/{uuid.uuid4().hex}{suffix}"


class CatalogueItem(models.Model):
    """Fields shared by programmes and courses (the first wizard steps)."""

    category = models.CharField(max_length=30, choices=Category.choices, blank=True)
    level = models.CharField(max_length=20, choices=Level.choices, blank=True)
    duration_value = models.PositiveIntegerField(null=True, blank=True)
    duration_unit = models.CharField(
        max_length=10, choices=DurationUnit.choices, default=DurationUnit.HOURS
    )
    # Course files aren't public: thumbnails are served through a
    # permission-checked view like every other upload.
    thumbnail = models.FileField(upload_to=thumbnail_path, storage=private_storage, blank=True)
    description = models.TextField(blank=True)
    objectives = models.JSONField(default=list, blank=True)
    outcomes = models.JSONField(default=list, blank=True)
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    status = models.CharField(
        max_length=10, choices=CatalogueStatus.choices, default=CatalogueStatus.DRAFT
    )
    # The furthest wizard step saved, so a draft reopens where it was left.
    wizard_step = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        abstract = True

    @property
    def duration_display(self):
        if not self.duration_value:
            return "—"
        singular, plural = DURATION_WORDS.get(self.duration_unit, (self.duration_unit, self.duration_unit))
        return f"{self.duration_value} {singular if self.duration_value == 1 else plural}"

    @property
    def is_draft(self):
        return self.status == CatalogueStatus.DRAFT

    @property
    def is_archived(self):
        return self.status == CatalogueStatus.ARCHIVED


class Programme(CatalogueItem):
    name = models.CharField(max_length=200, unique=True)
    has_package_price = models.BooleanField(null=True, blank=True)
    package_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    pricing_basis = models.CharField(
        max_length=20, choices=[("per_learner", "Per learner")], default="per_learner"
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def title(self):
        return self.name

    def course_total(self):
        courses = getattr(self, "_prefetched_objects_cache", {}).get("courses")
        if courses is not None:
            return sum((c.price or Decimal("0") for c in courses), Decimal("0"))
        return self.courses.aggregate(total=Sum("price"))["total"] or Decimal("0")

    @property
    def price(self):
        """Price per learner: the package price, or the sum of its courses."""
        if self.has_package_price:
            return self.package_price
        return self.course_total()

    @property
    def delivery_formats(self):
        """Formats the programme's courses use, for the Format column."""
        formats = {c.delivery_format for c in self.courses.all() if c.delivery_format}
        has_self = bool(formats & {DeliveryFormat.SELF_PACED, DeliveryFormat.MIXED})
        has_live = bool(formats & {DeliveryFormat.LIVE, DeliveryFormat.MIXED})
        if has_self and has_live:
            return DeliveryFormat.MIXED
        if has_live:
            return DeliveryFormat.LIVE
        if has_self:
            return DeliveryFormat.SELF_PACED
        return ""


class Course(CatalogueItem):
    title = models.CharField(max_length=200)
    code = models.CharField(max_length=30, blank=True)
    programmes = models.ManyToManyField(Programme, blank=True, related_name="courses")
    requirements = models.JSONField(default=list, blank=True)
    prerequisites = models.ManyToManyField(
        "self", symmetrical=False, blank=True, related_name="required_by"
    )
    announcement = models.TextField(blank=True)
    delivery_format = models.CharField(max_length=12, choices=DeliveryFormat.choices, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    # Live classes: one meeting room and a weekly timetable.
    live_start_date = models.DateField(null=True, blank=True)
    live_weeks = models.PositiveSmallIntegerField(null=True, blank=True)
    live_session_start = models.TimeField(null=True, blank=True)
    live_session_end = models.TimeField(null=True, blank=True)
    live_days = models.JSONField(default=list, blank=True)
    meeting_platform = models.CharField(max_length=20, choices=MeetingPlatform.choices, blank=True)
    meeting_link = models.URLField(max_length=500, blank=True)

    class Meta:
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(fields=["code"], condition=~Q(code=""), name="unique_course_code")
        ]

    def __str__(self):
        return self.title

    @property
    def has_recorded(self):
        return self.delivery_format in (DeliveryFormat.SELF_PACED, DeliveryFormat.MIXED)

    @property
    def has_live(self):
        return self.delivery_format in (DeliveryFormat.LIVE, DeliveryFormat.MIXED)

    @property
    def next_start(self):
        """The live start date if it's still ahead, otherwise None (available now)."""
        if self.has_live and self.live_start_date and self.live_start_date > timezone.localdate():
            return self.live_start_date
        return None


class TrainingArrangement(models.Model):
    """Courses an organisation has arranged for some of its learners."""

    organisation = models.ForeignKey(
        Organisation, on_delete=models.CASCADE, related_name="training_arrangements"
    )
    programme = models.ForeignKey(
        Programme, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    courses = models.ManyToManyField(Course, related_name="training_arrangements")
    learners = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="training_arrangements"
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.organisation}: {self.programme or 'Courses'}"


def _next_invoice_number():
    year = timezone.localdate().year
    prefix = f"INV-{year}-"
    last = (
        Invoice.objects.filter(number__startswith=prefix).order_by("-number")
        .values_list("number", flat=True).first()
    )
    sequence = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{sequence:04d}"


class Invoice(models.Model):
    class Status(models.TextChoices):
        NOT_PAID = "not_paid", "Not paid"
        PARTIALLY_PAID = "partially_paid", "Partially paid"
        FULLY_PAID = "fully_paid", "Fully Paid"

    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="invoices")
    number = models.CharField(max_length=20, unique=True, editable=False)
    training_arrangement = models.ForeignKey(
        TrainingArrangement, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices"
    )
    total_amount = models.DecimalField(max_digits=14, decimal_places=2)
    payment_schedule = models.CharField(
        max_length=20, choices=[("one_off", "One-off"), ("installment", "Installment")],
        default="one_off",
    )
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = _next_invoice_number()
        super().save(*args, **kwargs)

    @property
    def amount_paid(self):
        if hasattr(self, "paid_total"):  # annotated in list queries
            return self.paid_total or Decimal("0")
        return self.payments.exclude(status=Payment.Status.REVERSED).aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0")

    @property
    def outstanding(self):
        return max(self.total_amount - self.amount_paid, Decimal("0"))

    @property
    def status(self):
        paid = self.amount_paid
        if paid <= 0:
            return self.Status.NOT_PAID
        if paid < self.total_amount:
            return self.Status.PARTIALLY_PAID
        return self.Status.FULLY_PAID

    @property
    def status_label(self):
        return self.Status(self.status).label

    @property
    def progress_percent(self):
        if not self.total_amount:
            return 0
        return min(100, int(self.amount_paid / self.total_amount * 100))

    @property
    def last_payment(self):
        return self.payments.exclude(status=Payment.Status.REVERSED).order_by("-payment_date", "-pk").first()


def payment_evidence_path(payment, filename):
    suffix = Path(filename).suffix.lower()
    return f"payment-evidence/{payment.invoice.organisation_id}/{uuid.uuid4().hex}{suffix}"


class Payment(models.Model):
    class Method(models.TextChoices):
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CHEQUE = "cheque", "Cheque"
        OTHER = "other", "Other approved method"

    class Status(models.TextChoices):
        FULLY_PAID = "fully_paid", "Fully paid"
        PART_PAYMENT = "part_payment", "Part payment"
        REVERSED = "reversed", "Reversed"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    payment_date = models.DateField()
    method = models.CharField(max_length=20, choices=Method.choices)
    transaction_id = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices)
    evidence = models.FileField(upload_to=payment_evidence_path, storage=private_storage, blank=True)
    evidence_name = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-pk"]

    def __str__(self):
        return f"{self.invoice.number}: ₦{self.amount:,.0f}"


class Activity(models.Model):
    """What happened to an organisation, shown on its Activity tab."""

    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="activities")
    description = models.CharField(max_length=255)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name_plural = "activities"
        indexes = [models.Index(fields=["organisation", "-created_at"], name="org_activity_idx")]

    def __str__(self):
        return self.description


def record(organisation, description, actor=None):
    Activity.objects.create(organisation=organisation, description=description, actor=actor)
