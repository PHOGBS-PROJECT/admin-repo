import csv
import io
import re
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.utils import timezone

from apps.accounts.forms import EMAIL_ERRORS
from apps.accounts.models import Organisation, Role, User, UserManager
from apps.accounts.validators import IDENTITY_DOCUMENT_ACCEPT, validate_identity_document, validate_phone

from .models import CatalogueStatus, Course, Invoice, Payment, Programme, TrainingArrangement

MAX_LEARNER_EMAILS = 500
MAX_CSV_BYTES = 5 * 1024 * 1024


def _text(placeholder, **attrs):
    return forms.TextInput(attrs={"placeholder": placeholder, **attrs})


class OrganisationForm(forms.ModelForm):
    """Step 1 of Add Organisation, and Edit Organisation."""

    class Meta:
        model = Organisation
        fields = ["name", "org_type", "email", "phone", "contact_name", "contact_email",
                  "contact_phone", "status"]
        labels = {
            "name": "Organisation Name",
            "org_type": "Organisation Type",
            "email": "Organisation Email",
            "phone": "Phone Number (optional)",
            "contact_name": "Contact Name",
            "contact_email": "Contact Email",
            "contact_phone": "Contact Phone Number (optional)",
            "status": "Organisation Status",
        }
        widgets = {
            "name": _text("Enter Organisation Name"),
            "email": forms.EmailInput(attrs={"placeholder": "Enter organisation email"}),
            "phone": _text("Enter phone number", inputmode="tel"),
            "contact_name": _text("Enter contact name"),
            "contact_email": forms.EmailInput(attrs={"placeholder": "Enter contact email"}),
            "contact_phone": _text("Enter contact phone number", inputmode="tel"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("email", "contact_name", "contact_email"):
            self.fields[name].required = True
        self.fields["org_type"].choices = [("", "Select organisation type")] + list(Organisation.Type.choices)
        self.fields["org_type"].error_messages["required"] = "Select an organisation type"
        for name in ("phone", "contact_phone"):
            self.fields[name].validators.append(validate_phone)
        for name in ("email", "contact_email"):
            self.fields[name].error_messages.update(EMAIL_ERRORS)

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        clash = Organisation.objects.filter(name__iexact=name)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise ValidationError("An organisation with this name already exists.")
        return name

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_contact_email(self):
        return self.cleaned_data["contact_email"].strip().lower()


EMAIL_SPLIT = re.compile(r"[\s,;]+")


def emails_from_text(text):
    return [part for part in EMAIL_SPLIT.split(text or "") if part]


def emails_from_csv(upload):
    if upload.size > MAX_CSV_BYTES:
        raise ValidationError("The CSV file is too large. The maximum size is 5 MB.")
    try:
        text = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError("The CSV file must be UTF-8 text.")
    emails = []
    for row in csv.reader(io.StringIO(text)):
        emails += [cell.strip() for cell in row if "@" in cell]
    if not emails:
        raise ValidationError("No email addresses were found in the CSV file.")
    return emails


class AddLearnersForm(forms.Form):
    """Step 2 of Add Organisation, and Add Learner: invite by email or CSV, or
    link learner accounts that don't belong to an organisation yet."""

    emails = forms.CharField(
        label="Learner emails",
        required=False,
        widget=forms.Textarea(attrs={"rows": 6, "placeholder": "Type emails, separated by commas or new lines…"}),
    )
    csv_file = forms.FileField(label="Upload CSV file", required=False,
                               widget=forms.FileInput(attrs={"accept": ".csv,text/csv"}))
    existing = forms.ModelMultipleChoiceField(
        label="Existing learner accounts", queryset=User.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, organisation, **kwargs):
        super().__init__(*args, **kwargs)
        self.organisation = organisation
        self.fields["existing"].queryset = User.objects.filter(
            role=Role.LEARNER, organisation__isnull=True, is_active=True
        ).order_by("email")

    def clean(self):
        raw = emails_from_text(self.cleaned_data.get("emails"))
        upload = self.cleaned_data.get("csv_file")
        if upload:
            try:
                raw += emails_from_csv(upload)
            except ValidationError as error:
                self.add_error("csv_file", error)
                return self.cleaned_data
        invalid, emails = [], []
        for email in raw:
            email = UserManager.normalize_email(email)
            try:
                validate_email(email)
            except ValidationError:
                invalid.append(email)
                continue
            if email not in emails:
                emails.append(email)
        if invalid:
            shown = ", ".join(invalid[:5]) + ("…" if len(invalid) > 5 else "")
            self.add_error("emails", f"These aren't valid email addresses: {shown}")
        if len(emails) > MAX_LEARNER_EMAILS:
            self.add_error("emails", f"Add at most {MAX_LEARNER_EMAILS} learners at a time.")
        if not emails and not self.cleaned_data.get("existing") and not self.errors:
            raise ValidationError("Enter at least one email address, upload a CSV or choose an account.")
        self.cleaned_data["email_list"] = emails
        return self.cleaned_data


class TrainingArrangementForm(forms.ModelForm):
    invoice_amount = forms.DecimalField(
        label="Invoice amount (₦, optional)", required=False, min_value=Decimal("0.01"),
        max_digits=14, decimal_places=2,
        widget=forms.NumberInput(attrs={"placeholder": "e.g. 370000", "step": "0.01"}),
        help_text="Creates an invoice for this arrangement.",
    )
    payment_schedule = forms.ChoiceField(
        label="Payment schedule", choices=Invoice._meta.get_field("payment_schedule").choices,
        required=False,
    )

    class Meta:
        model = TrainingArrangement
        fields = ["programme", "courses", "learners", "notes"]
        labels = {"programme": "Programme (optional)", "notes": "Notes (optional)"}
        widgets = {
            "courses": forms.CheckboxSelectMultiple,
            "learners": forms.CheckboxSelectMultiple,
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, organisation, **kwargs):
        super().__init__(*args, **kwargs)
        self.organisation = organisation
        # Drafts and archived items can't be arranged, but an arrangement
        # keeps showing the ones it already has.
        offered = ~Q(status__in=[CatalogueStatus.DRAFT, CatalogueStatus.ARCHIVED])
        programme_q, course_q = offered, offered
        if self.instance.pk:
            programme_q |= Q(pk=self.instance.programme_id)
            course_q |= Q(pk__in=self.instance.courses.values("pk"))
        self.fields["programme"].queryset = Programme.objects.filter(programme_q)
        self.fields["programme"].empty_label = "No programme (stand-alone courses)"
        self.fields["courses"].queryset = Course.objects.filter(course_q).distinct()
        self.fields["courses"].error_messages["required"] = "Choose at least one course"
        self.fields["learners"].queryset = User.objects.filter(
            organisation=organisation, role=Role.LEARNER
        ).order_by("first_name", "email")
        if self.instance.pk:
            # Invoices are created once; payments are logged against them.
            del self.fields["invoice_amount"]
            del self.fields["payment_schedule"]


class LogPaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ["invoice", "amount", "payment_date", "method", "transaction_id", "evidence", "status"]
        labels = {
            "amount": "Amount Received (₦)",
            "method": "Payment Method",
            "transaction_id": "Transaction ID",
            "evidence": "Payment Evidence",
        }
        widgets = {
            "amount": forms.NumberInput(attrs={"placeholder": "Enter amount received", "step": "0.01"}),
            "payment_date": forms.DateInput(attrs={"type": "date"}),
            "transaction_id": _text("Enter transaction id"),
            "evidence": forms.FileInput(attrs={"accept": IDENTITY_DOCUMENT_ACCEPT}),
        }

    def __init__(self, *args, organisation, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["invoice"].queryset = Invoice.objects.filter(organisation=organisation)
        self.fields["invoice"].empty_label = "Select invoice"
        self.fields["method"].choices = [("", "Select payment method")] + list(Payment.Method.choices)
        self.fields["status"].choices = [("", "Select payment status")] + list(Payment.Status.choices)
        self.fields["evidence"].validators.append(validate_identity_document)
        self.fields["payment_date"].initial = timezone.localdate()

    def clean_payment_date(self):
        date = self.cleaned_data["payment_date"]
        if date > timezone.localdate():
            raise ValidationError("The payment date can't be in the future.")
        return date

    def clean(self):
        invoice = self.cleaned_data.get("invoice")
        amount = self.cleaned_data.get("amount")
        status = self.cleaned_data.get("status")
        if not invoice or amount is None or not status:
            return self.cleaned_data
        if amount <= 0:
            self.add_error("amount", "Enter an amount greater than zero.")
        elif status == Payment.Status.REVERSED:
            if amount > invoice.amount_paid:
                self.add_error("amount", "A reversal can't be more than has been paid.")
        elif amount > invoice.outstanding:
            self.add_error("amount", f"That's more than the ₦{invoice.outstanding:,.2f} outstanding.")
        elif status == Payment.Status.FULLY_PAID and amount != invoice.outstanding:
            self.add_error("status", "This doesn't clear the invoice; choose Part payment.")
        elif status == Payment.Status.PART_PAYMENT and amount == invoice.outstanding:
            self.add_error("status", "This clears the invoice; choose Fully paid.")
        return self.cleaned_data
