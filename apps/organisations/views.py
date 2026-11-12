import json
import logging
import mimetypes
from pathlib import PurePath

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.invitations import invite
from apps.accounts.models import Organisation, Role, User
from apps.accounts.permissions import FULL, has_level
from apps.people.directory import Filters, search_staff
from apps.people.forms import AddStaffForm
from apps.people.views import MAIL_ERRORS, ActionView, PeoplePage, paginate

from . import queries
from .forms import AddLearnersForm, LogPaymentForm, OrganisationForm, TrainingArrangementForm
from .models import Invoice, Payment, TrainingArrangement, record

logger = logging.getLogger(__name__)

MODULE = "staff_organisations"
TABS = [
    ("overview", "Overview"),
    ("learners", "Associated Learners"),
    ("staff", "Associated Staff"),
    ("training", "Training Arrangements"),
    ("invoices", "Invoice & Payments"),
    ("activity", "Activity"),
]
ORG_FORM_SESSION_KEY = "_organisation_form"
LIST_CARDS = 6


def organisation_url(organisation, tab=None, **query):
    url = reverse("organisations:detail", args=[organisation.pk])
    params = {"tab": tab, **query} if tab else query
    if params:
        url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
    return url


class OrganisationPage(PeoplePage):
    module = MODULE

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        flashed = self.request.session.pop(ORG_FORM_SESSION_KEY, None)
        context.update(
            nav_active="organisations",
            can_manage_orgs=has_level(self.request.user, MODULE, FULL, self.levels),
            status_filter_choices=list(queries.ORG_STATUS_LABELS.items()),
            type_choices=Organisation.Type.choices,
        )
        if flashed and flashed.get("pk") is None:
            context["org_form"] = OrganisationForm(flashed["data"])
            context["org_form"].is_valid()
            context["open_org_form"] = True
        else:
            context["org_form"] = OrganisationForm()
        self.flashed_org_form = flashed
        return context


class OrganisationListView(OrganisationPage):
    """Organisations overview: metrics and the first organisation cards."""

    template_name = "organisations/list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            organisations = queries.client_organisations()
            context.update(
                metrics=queries.organisation_list_metrics(),
                cards=queries.with_display_status(list(organisations[:LIST_CARDS])),
                total=organisations.count(),
            )
        except DatabaseError:
            logger.exception("Could not load organisations")
            context["load_error"] = True
        return context


class OrganisationAllView(OrganisationPage):
    """View all organisations: search, filters and pages of cards."""

    template_name = "organisations/all.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET
        q = query.get("q", "").strip()[:100]
        statuses = [s for s in query.getlist("status") if s in queries.ORG_STATUS_LABELS]
        types = [t for t in query.getlist("type") if t in Organisation.Type.values]
        context["org_filters"] = {"q": q, "statuses": statuses, "types": types,
                                  "count": bool(statuses) + bool(types)}
        try:
            organisations = queries.filter_organisations(
                queries.client_organisations(), q, statuses, types
            )
            context.update(paginate(self.request, organisations))
            queries.with_display_status(context["page"].object_list)
        except DatabaseError:
            logger.exception("Could not load organisations")
            context["load_error"] = True
        return context


class OrganisationDetailView(OrganisationPage):
    template_name = "organisations/detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organisation = get_object_or_404(
            queries.client_organisations(), pk=self.kwargs["pk"]
        )
        queries.with_display_status([organisation])
        tab = self.request.GET.get("tab", "overview")
        if tab not in dict(TABS):
            tab = "overview"
        q = self.request.GET.get("q", "").strip()[:100]
        next_url = organisation_url(organisation, tab)
        context.update(
            organisation=organisation,
            tab=tab,
            tabs=TABS,
            q=q,
            next=next_url,
            breadcrumb_name=organisation.name,
        )

        flashed = self.flashed_org_form
        if flashed and flashed.get("pk") == organisation.pk:
            context["edit_form"] = OrganisationForm(flashed["data"], instance=organisation)
            context["edit_form"].is_valid()
            context["open_edit_form"] = True
        else:
            context["edit_form"] = OrganisationForm(instance=organisation)

        learners_data = self.request.session.pop("_add_learners_form", None)
        context["learners_form"] = AddLearnersForm(learners_data, organisation=organisation) \
            if learners_data else AddLearnersForm(organisation=organisation)
        if learners_data:
            context["learners_form"].is_valid()
        context["open_add_learners"] = bool(learners_data) or self.request.GET.get("add_learners") == "1"
        context["wizard"] = self.request.GET.get("wizard") == "1"

        # Add Staff from this page adds a corporate manager for this organisation.
        if not context["open_add_staff"]:
            context["add_form"] = AddStaffForm(initial={
                "role": Role.CORPORATE_ADMIN, "organisation": organisation.pk,
            })

        getattr(self, f"tab_{tab}")(context, organisation, q)
        return context

    def tab_overview(self, context, organisation, q):
        context["metrics"] = queries.organisation_metrics(organisation)

    def tab_learners(self, context, organisation, q):
        query = self.request.GET
        statuses = [s for s in query.getlist("status") if s in ("active", "invited", "inactive", "suspended")]
        training = [t for t in query.getlist("training") if t in queries.TRAINING_STATUS_LABELS]
        context["learner_filters"] = {"statuses": statuses, "training": training,
                                      "count": bool(statuses) + bool(training)}
        context["training_choices"] = list(queries.TRAINING_STATUS_LABELS.items())
        context.update(paginate(self.request, queries.learner_results(organisation, q, statuses, training)))

    def tab_staff(self, context, organisation, q):
        filters = Filters(q=q, organisations=[str(organisation.pk)])
        context["filters"] = filters
        context.update(paginate(self.request, search_staff(filters)))

    def tab_training(self, context, organisation, q):
        arrangements = (
            organisation.training_arrangements.select_related("programme")
            .prefetch_related("courses", "learners")
        )
        if q:
            arrangements = arrangements.filter(programme__name__icontains=q) | arrangements.filter(
                courses__title__icontains=q
            )
            arrangements = arrangements.distinct()
        context.update(paginate(self.request, arrangements))
        for arrangement in context["page"].object_list:
            courses = list(arrangement.courses.all())
            learners = list(arrangement.learners.all())
            arrangement.course_list = courses
            arrangement.learner_count = len(learners)
            arrangement.fill_json = json.dumps({
                "action": reverse("organisations:edit_arrangement", args=[organisation.pk, arrangement.pk]),
                "fields": {
                    "programme": str(arrangement.programme_id or ""),
                    "courses": [str(c.pk) for c in courses],
                    "learners": [str(u.pk) for u in learners],
                    "notes": arrangement.notes,
                },
                "text": {
                    "programme": arrangement.programme.name if arrangement.programme else "—",
                    "courses": ", ".join(c.title for c in courses),
                    "learners": ", ".join(u.get_full_name() or u.email for u in learners) or "None yet",
                    "created": timezone.localtime(arrangement.created_at).strftime("%d/%m/%Y"),
                    "notes": arrangement.notes or "—",
                },
            })
        context["arrangement_form"] = TrainingArrangementForm(organisation=organisation)

    def tab_invoices(self, context, organisation, q):
        statuses = [s for s in self.request.GET.getlist("status") if s in queries.INVOICE_STATUS_LABELS]
        context["invoice_filters"] = {"statuses": statuses, "count": bool(statuses)}
        context["invoice_status_choices"] = list(queries.INVOICE_STATUS_LABELS.items())
        invoices = queries.invoice_statuses(queries.invoices_for(organisation, q), statuses)
        context.update(paginate(self.request, invoices))
        context["payment_form"] = LogPaymentForm(organisation=organisation)

    def tab_activity(self, context, organisation, q):
        activities = organisation.activities.select_related("actor")
        if q:
            activities = activities.filter(description__icontains=q)
        context.update(paginate(self.request, activities))


class InvoiceDetailView(OrganisationPage):
    template_name = "organisations/invoice.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organisation = get_object_or_404(queries.client_organisations(), pk=self.kwargs["pk"])
        invoice = get_object_or_404(
            queries.invoices_for(organisation), pk=self.kwargs["invoice_pk"]
        )
        last = invoice.last_payment
        context.update(
            organisation=organisation,
            invoice=invoice,
            last_payment=last,
            payments=invoice.payments.select_related("recorded_by"),
            payment_form=LogPaymentForm(organisation=organisation, initial={"invoice": invoice.pk}),
            tab="invoices",
            tabs=TABS,
            next=reverse("organisations:invoice", args=[organisation.pk, invoice.pk]),
            breadcrumb_name=organisation.name,
            edit_form=OrganisationForm(instance=organisation),
        )
        return context


# Actions


class OrganisationAction(ActionView):
    module = MODULE

    def default_url(self):
        return reverse("organisations:list")

    def organisation(self):
        return get_object_or_404(
            Organisation.objects.exclude(kind=Organisation.Kind.SCHOOL), pk=self.kwargs["pk"]
        )


class CreateOrganisationView(OrganisationAction):
    """Step 1 of Add Organisation; step 2 (add learners) opens on the new page."""

    def post(self, request):
        form = OrganisationForm(request.POST)
        if not form.is_valid():
            request.session[ORG_FORM_SESSION_KEY] = {"pk": None, "data": request.POST.dict()}
            return self.done()
        organisation = form.save(commit=False)
        organisation.kind = Organisation.Kind.CORPORATE
        organisation.created_by = request.user
        organisation.save()
        record(organisation, "Organisation created", request.user)
        messages.success(request, f"{organisation.name} was added.")
        return redirect(organisation_url(organisation, "learners", add_learners=1, wizard=1))


# Fields whose change is recorded on the Activity tab, by group.
CHANGE_GROUPS = [
    ({"contact_name", "contact_email", "contact_phone"}, "Primary contact updated"),
    ({"name", "org_type", "email", "phone"}, "Organisation details updated"),
]


class UpdateOrganisationView(OrganisationAction):
    def post(self, request, pk):
        organisation = self.organisation()
        old_status = organisation.status
        form = OrganisationForm(request.POST, instance=organisation)
        if not form.is_valid():
            request.session[ORG_FORM_SESSION_KEY] = {"pk": organisation.pk, "data": request.POST.dict()}
            return redirect(organisation_url(organisation))
        form.save()
        changed = set(form.changed_data)
        for fields, description in CHANGE_GROUPS:
            if changed & fields:
                record(organisation, description, request.user)
        if organisation.status != old_status:
            record(organisation, f"Status changed to {organisation.get_status_display()}", request.user)
        messages.success(request, "Organisation details saved.")
        return redirect(organisation_url(organisation))


class AddLearnersView(OrganisationAction):
    def post(self, request, pk):
        organisation = self.organisation()
        back_url = request.POST.get("next") or organisation_url(organisation, "learners")
        form = AddLearnersForm(request.POST, request.FILES, organisation=organisation)
        if not form.is_valid():
            request.session["_add_learners_form"] = {"emails": request.POST.get("emails", "")}
            for error in form.errors.get("csv_file", []) + form.errors.get("__all__", []):
                messages.error(request, error)
            return redirect(back_url)

        linked = form.cleaned_data["existing"]
        for user in linked:
            user.organisation = organisation
            user.save(update_fields=["organisation"])

        existing = dict(User.objects.filter(email__in=form.cleaned_data["email_list"])
                        .values_list("email", "organisation_id"))
        invited, skipped, failed = 0, [], 0
        for email in form.cleaned_data["email_list"]:
            if email in existing:
                skipped.append(email)
                continue
            try:
                invite(email, Role.LEARNER, request.user, request, organisation=organisation)
                invited += 1
            except MAIL_ERRORS:
                logger.exception("Could not send learner invitation to %s", email)
                invited += 1
                failed += 1

        parts = []
        if invited:
            parts.append(f"{invited} learner{'s' if invited != 1 else ''} invited")
        if linked:
            parts.append(f"{len(linked)} account{'s' if len(linked) != 1 else ''} linked")
        if parts:
            record(organisation, (", ".join(parts)).capitalize(), request.user)
            messages.success(request, (", ".join(parts)).capitalize() + ".")
        if skipped:
            messages.warning(
                request,
                f"{len(skipped)} address{'es' if len(skipped) != 1 else ''} already "
                f"{'have' if len(skipped) != 1 else 'has'} an account and "
                f"{'were' if len(skipped) != 1 else 'was'} skipped: {', '.join(skipped[:5])}"
                + ("…" if len(skipped) > 5 else ""),
            )
        if failed:
            messages.warning(request, f"{failed} invitation email(s) couldn't be sent; use Resend Invite.")
        return redirect(organisation_url(organisation, "learners"))


class RemoveLearnerView(OrganisationAction):
    def post(self, request, pk, user_pk):
        organisation = self.organisation()
        learner = get_object_or_404(User, pk=user_pk, organisation=organisation, role=Role.LEARNER)
        learner.organisation = None
        learner.save(update_fields=["organisation"])
        name = learner.get_full_name() or learner.email
        record(organisation, f"{name} removed from the organisation", request.user)
        messages.success(request, f"{name} no longer belongs to {organisation.name}.")
        return redirect(organisation_url(organisation, "learners"))


class ArrangementMixin:
    def save_arrangement(self, request, organisation, instance=None):
        form = TrainingArrangementForm(request.POST, instance=instance, organisation=organisation)
        if not form.is_valid():
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, error)
            return None
        with transaction.atomic():
            arrangement = form.save(commit=False)
            arrangement.organisation = organisation
            if instance is None:
                arrangement.created_by = request.user
            arrangement.save()
            form.save_m2m()
            amount = form.cleaned_data.get("invoice_amount")
            if amount:
                invoice = Invoice.objects.create(
                    organisation=organisation, training_arrangement=arrangement,
                    total_amount=amount,
                    payment_schedule=form.cleaned_data.get("payment_schedule") or "one_off",
                    created_by=request.user,
                )
                record(organisation, f"Invoice {invoice.number} created for ₦{amount:,.2f}", request.user)
        return arrangement


class CreateArrangementView(ArrangementMixin, OrganisationAction):
    def post(self, request, pk):
        organisation = self.organisation()
        if self.save_arrangement(request, organisation):
            record(organisation, "Training arrangement created", request.user)
            messages.success(request, "Training arrangement created.")
        return redirect(organisation_url(organisation, "training"))


class EditArrangementView(ArrangementMixin, OrganisationAction):
    def post(self, request, pk, arrangement_pk):
        organisation = self.organisation()
        arrangement = get_object_or_404(TrainingArrangement, pk=arrangement_pk, organisation=organisation)
        if self.save_arrangement(request, organisation, instance=arrangement):
            record(organisation, "Training arrangement updated", request.user)
            messages.success(request, "Training arrangement saved.")
        return redirect(organisation_url(organisation, "training"))


class LogPaymentView(OrganisationAction):
    def post(self, request, pk):
        organisation = self.organisation()
        form = LogPaymentForm(request.POST, request.FILES, organisation=organisation)
        back_url = request.POST.get("next") or organisation_url(organisation, "invoices")
        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)
            return redirect(back_url)
        payment = form.save(commit=False)
        payment.recorded_by = request.user
        upload = form.cleaned_data.get("evidence")
        if upload:
            payment.evidence_name = upload.name[:255]
        payment.save()
        record(
            organisation,
            f"{payment.get_status_display()} of ₦{payment.amount:,.2f} logged on {payment.invoice.number}",
            request.user,
        )
        messages.success(request, f"Payment logged on {payment.invoice.number}.")
        return redirect(back_url)


class ReversePaymentView(OrganisationAction):
    def post(self, request, pk, payment_pk):
        organisation = self.organisation()
        payment = get_object_or_404(Payment, pk=payment_pk, invoice__organisation=organisation)
        if payment.status != Payment.Status.REVERSED:
            payment.status = Payment.Status.REVERSED
            payment.save(update_fields=["status"])
            record(organisation, f"Payment of ₦{payment.amount:,.2f} on {payment.invoice.number} reversed",
                   request.user)
            messages.success(request, "Payment reversed; it no longer counts towards the invoice.")
        return redirect(reverse("organisations:invoice", args=[organisation.pk, payment.invoice_id]))


class PaymentEvidenceView(OrganisationPage):
    """Open a payment's evidence file (signed link on S3, streamed locally)."""

    def get(self, request, pk, payment_pk):
        payment = get_object_or_404(Payment, pk=payment_pk, invoice__organisation_id=pk)
        if not payment.evidence:
            raise Http404
        name = payment.evidence_name or PurePath(payment.evidence.name).name
        if settings.PRIVATE_FILES_SIGNED_URLS:
            safe = name.encode("ascii", "ignore").decode().replace('"', "") or "evidence"
            response = redirect(payment.evidence.storage.url(
                payment.evidence.name,
                parameters={"ResponseContentDisposition": f'inline; filename="{safe}"'},
            ))
        else:
            content_type = mimetypes.guess_type(payment.evidence.name)[0] or "application/octet-stream"
            response = FileResponse(payment.evidence.open("rb"), filename=name, content_type=content_type)
            response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response
