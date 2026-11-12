"""Corporate training: the programme catalogue, training arrangements with
client organisations, their invoices and payments, and an activity log.

Programmes and courses are a minimal catalogue (managed in Django admin for
now) that the full Programmes module will build on.
"""

import uuid
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Organisation, private_storage


class Programme(models.Model):
    name = models.CharField(max_length=200, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Course(models.Model):
    title = models.CharField(max_length=200)
    programme = models.ForeignKey(
        Programme, on_delete=models.SET_NULL, null=True, blank=True, related_name="courses",
        help_text="Leave empty for stand-alone courses such as masterclasses.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(fields=["programme", "title"], name="unique_course_per_programme")
        ]

    def __str__(self):
        return self.title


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
