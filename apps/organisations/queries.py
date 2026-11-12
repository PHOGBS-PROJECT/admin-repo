"""Database queries for the Organisations pages."""

from dataclasses import dataclass
from datetime import datetime

from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.utils import timezone

from apps.accounts.models import STAFF_ROLES, Invitation, Organisation, Role, User
from apps.people.directory import ACTIVE_WINDOW, account_status

from .models import Invoice, Payment

ORG_STATUS_LABELS = {"active": "Active", "pending": "Pending", "inactive": "Inactive"}

# Training progress isn't tracked until the LMS exists, so every learner is
# "Not started" for now; the filter is ready for when it is.
TRAINING_STATUS_LABELS = {
    "completed": "Completed",
    "in_progress": "In Progress",
    "not_started": "Not Started",
}


def client_organisations():
    """Client organisations (not PHOGBS) with their status and staff count.

    "Pending" is an active organisation where nobody has signed in yet.
    """
    signed_in = User.objects.filter(organisation=OuterRef("pk"), last_login__isnull=False)
    return (
        Organisation.objects.exclude(kind=Organisation.Kind.SCHOOL)
        .annotate(
            has_signed_in=Exists(signed_in),
            staff_count=Count("members", filter=Q(members__role__in=STAFF_ROLES), distinct=True),
        )
        .order_by("name")
    )


def with_display_status(organisations):
    for organisation in organisations:
        if organisation.status == Organisation.Status.INACTIVE:
            organisation.display_status = "inactive"
        elif not organisation.has_signed_in:
            organisation.display_status = "pending"
        else:
            organisation.display_status = "active"
        organisation.display_status_label = ORG_STATUS_LABELS[organisation.display_status]
    return organisations


def filter_organisations(queryset, q="", statuses=(), types=()):
    if q:
        queryset = queryset.filter(
            Q(name__icontains=q) | Q(contact_name__icontains=q)
            | Q(contact_email__icontains=q) | Q(email__icontains=q)
        )
    if types:
        queryset = queryset.filter(org_type__in=types)
    if statuses:
        wanted = Q(pk__in=[])
        if "inactive" in statuses:
            wanted |= Q(status=Organisation.Status.INACTIVE)
        if "pending" in statuses:
            wanted |= Q(status=Organisation.Status.ACTIVE, has_signed_in=False)
        if "active" in statuses:
            wanted |= Q(status=Organisation.Status.ACTIVE, has_signed_in=True)
        queryset = queryset.filter(wanted)
    return queryset


def organisation_list_metrics():
    counts = Organisation.objects.exclude(kind=Organisation.Kind.SCHOOL).aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(status=Organisation.Status.ACTIVE)),
        inactive=Count("pk", filter=Q(status=Organisation.Status.INACTIVE)),
    )
    staff = User.objects.filter(
        role__in=STAFF_ROLES, organisation__isnull=False
    ).exclude(organisation__kind=Organisation.Kind.SCHOOL).count()
    return [
        {"label": "Total Organisations", "icon": "building", "value": counts["total"]},
        {"label": "Active Organisations", "icon": "building", "value": counts["active"]},
        {"label": "Associated Staff", "icon": "staff-badge", "value": staff},
        {"label": "Inactive organisations", "icon": "building", "value": counts["inactive"]},
    ]


def organisation_metrics(organisation, now=None):
    now = now or timezone.now()
    counts = User.objects.filter(organisation=organisation).aggregate(
        staff=Count("pk", filter=Q(role__in=STAFF_ROLES)),
        learners=Count("pk", filter=Q(role=Role.LEARNER)),
        active=Count("pk", filter=Q(is_active=True, last_login__gte=now - ACTIVE_WINDOW)),
        total=Count("pk"),
    )
    return [
        {"label": "Staff", "icon": "staff-badge", "value": counts["staff"]},
        {"label": "Learners", "icon": "staff-badge", "value": counts["learners"]},
        {"label": "Active Accounts", "icon": "wallet", "value": counts["active"]},
        {"label": "Inactive Accounts", "icon": "staff-badge", "value": counts["total"] - counts["active"]},
    ]


@dataclass
class LearnerRow:
    kind: str  # "user" or "invite"
    pk: int
    name: str
    email: str
    account_status: str
    enrolments: int
    training_status: str
    initials: str = ""
    user: User | None = None
    invitation: Invitation | None = None
    last_active: datetime | None = None

    @property
    def is_user(self):
        return self.kind == "user"

    @property
    def account_status_label(self):
        return {"invited": "Invited"}.get(self.account_status, self.account_status.capitalize())

    @property
    def training_status_label(self):
        return TRAINING_STATUS_LABELS[self.training_status]


class LearnerResults:
    """Learner accounts then pending learner invitations, sliceable for Paginator."""

    def __init__(self, users, invites, now):
        self.users, self.invites, self.now = users, invites, now
        self._counts = None

    def _get_counts(self):
        if self._counts is None:
            self._counts = (self.users.count(), self.invites.count())
        return self._counts

    def count(self):
        return sum(self._get_counts())

    def __len__(self):
        return self.count()

    def __getitem__(self, key):
        start, stop = key.start or 0, key.stop
        users, invites = self._get_counts()
        if stop is None:
            stop = users + invites
        rows = []
        if start < users:
            for user in self.users[start:min(stop, users)]:
                rows.append(LearnerRow(
                    kind="user", pk=user.pk, name=user.get_full_name() or user.email,
                    email=user.email, account_status=account_status(user, self.now),
                    enrolments=user.enrolment_count, training_status="not_started",
                    initials=user.initials, user=user, last_active=user.last_login,
                ))
        if stop > users:
            for invitation in self.invites[max(0, start - users):stop - users]:
                rows.append(LearnerRow(
                    kind="invite", pk=invitation.pk, name="", email=invitation.email,
                    account_status="invited", enrolments=0, training_status="not_started",
                    invitation=invitation,
                ))
        return rows


def learner_results(organisation, q="", statuses=(), training=(), now=None):
    now = now or timezone.now()
    users = (
        User.objects.filter(organisation=organisation, role=Role.LEARNER)
        .annotate(enrolment_count=Count("training_arrangements", distinct=True))
        .order_by("first_name", "last_name", "email")
    )
    invites = (
        Invitation.objects.pending()
        .filter(organisation=organisation, role=Role.LEARNER)
        .filter(~Exists(User.objects.filter(email=OuterRef("email"))))
        .order_by("email")
    )
    if q:
        users = users.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q))
        invites = invites.filter(email__icontains=q)
    if statuses:
        cutoff = now - ACTIVE_WINDOW
        wanted = Q(pk__in=[])
        if "active" in statuses:
            wanted |= Q(is_active=True, last_login__gte=cutoff)
        if "inactive" in statuses:
            wanted |= Q(is_active=True) & (Q(last_login__isnull=True) | Q(last_login__lt=cutoff))
        if "suspended" in statuses:
            wanted |= Q(is_active=False)
        users = users.filter(wanted)
        if "invited" not in statuses:
            invites = invites.none()
    if training and "not_started" not in training:
        users, invites = users.none(), invites.none()
    return LearnerResults(users, invites, now)


def invoices_for(organisation, q=""):
    invoices = organisation.invoices.annotate(
        paid_total=Sum("payments__amount", filter=~Q(payments__status=Payment.Status.REVERSED))
    )
    if q:
        invoices = invoices.filter(number__icontains=q)
    return invoices.order_by("-created_at", "-pk")


def invoice_statuses(invoices, statuses):
    """Filter by Not paid / Partially paid / Fully paid (computed from payments)."""
    if not statuses:
        return list(invoices)
    return [invoice for invoice in invoices if invoice.status in statuses]


INVOICE_STATUS_LABELS = dict(Invoice.Status.choices)
