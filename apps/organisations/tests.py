import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Invitation, Organisation, Role, User
from apps.accounts.tests.helpers import png_upload
from apps.people.tests import make

from .models import Activity, Course, Invoice, Payment, Programme, TrainingArrangement

MEDIA = tempfile.mkdtemp()


def org(name="Nigerian Oil & Co", **extra):
    extra.setdefault("email", "info@" + name.split()[0].lower() + ".com")
    extra.setdefault("contact_name", "Ada Obi")
    extra.setdefault("contact_email", "ada@" + name.split()[0].lower() + ".com")
    return Organisation.objects.create(name=name, kind=Organisation.Kind.CORPORATE, **extra)


def org_post(**overrides):
    data = {
        "name": "Dangote Group", "org_type": "corporate", "email": "info@dangote.com",
        "phone": "08031234567", "status": "active", "contact_name": "Bola Ade",
        "contact_email": "bola@dangote.com", "contact_phone": "",
    }
    data.update(overrides)
    return data


@override_settings(MEDIA_ROOT=MEDIA)
class OrganisationTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = make("admin@phogbs.com", Role.SCHOOL_ADMIN, is_staff=True, is_superuser=True,
                          last_login=timezone.now())
        self.client.force_login(self.admin)
        self.corp = org()

    def detail(self, tab=None, organisation=None, **query):
        url = reverse("organisations:detail", args=[(organisation or self.corp).pk])
        params = {"tab": tab, **query} if tab else query
        return self.client.get(url, params)


class ListTests(OrganisationTestCase):
    def test_list_and_all_pages(self):
        org("Access Bank", status=Organisation.Status.INACTIVE)
        response = self.client.get(reverse("organisations:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nigerian Oil &amp; Co")
        self.assertNotContains(response, Organisation.school().name + "</h3>")
        response = self.client.get(reverse("organisations:all"), {"status": "inactive"})
        self.assertContains(response, "Access Bank")
        self.assertNotContains(response, "Nigerian Oil")

    def test_pending_until_a_member_signs_in(self):
        response = self.client.get(reverse("organisations:all"), {"status": "pending"})
        self.assertContains(response, "Nigerian Oil")
        make("mgr@noc.com", Role.CORPORATE_ADMIN, org=self.corp, last_login=timezone.now())
        response = self.client.get(reverse("organisations:all"), {"status": "active"})
        self.assertContains(response, "Nigerian Oil")

    def test_search(self):
        org("Access Bank")
        response = self.client.get(reverse("organisations:all"), {"q": "access"})
        self.assertContains(response, "Access Bank")
        self.assertNotContains(response, "Nigerian Oil")

    def test_no_access_without_permission(self):
        self.client.force_login(make("fac@phogbs.com", Role.FACULTY))
        self.assertEqual(self.client.get(reverse("organisations:list")).status_code, 403)


class CreateAndEditTests(OrganisationTestCase):
    def test_create_goes_to_add_learners_step(self):
        response = self.client.post(reverse("organisations:create"), org_post())
        created = Organisation.objects.get(name="Dangote Group")
        self.assertEqual(created.kind, Organisation.Kind.CORPORATE)
        self.assertEqual(created.created_by, self.admin)
        self.assertIn("add_learners=1", response["Location"])
        self.assertIn("wizard=1", response["Location"])
        page = self.client.get(response["Location"])
        self.assertContains(page, "Add Learners to Dangote Group")
        self.assertContains(page, "data-open-on-load")
        self.assertTrue(Activity.objects.filter(organisation=created, description="Organisation created").exists())

    def test_invalid_create_reopens_form(self):
        response = self.client.post(reverse("organisations:create"), org_post(name="Nigerian oil & co"),
                                    HTTP_REFERER=reverse("organisations:list"))
        self.assertEqual(Organisation.objects.filter(name__iexact="nigerian oil & co").count(), 1)
        page = self.client.get(reverse("organisations:list"))
        self.assertContains(page, 'id="add-organisation-dialog"')
        self.assertContains(page, "data-open-on-load")

    def test_edit_records_activity(self):
        self.client.post(reverse("organisations:update", args=[self.corp.pk]),
                         org_post(name=self.corp.name, contact_name="New Person", status="inactive"))
        self.corp.refresh_from_db()
        self.assertEqual(self.corp.contact_name, "New Person")
        descriptions = set(Activity.objects.values_list("description", flat=True))
        self.assertIn("Primary contact updated", descriptions)
        self.assertIn("Status changed to Inactive", descriptions)

    def test_school_cannot_be_edited_here(self):
        response = self.client.post(reverse("organisations:update", args=[Organisation.school().pk]), org_post())
        self.assertEqual(response.status_code, 404)

    def test_every_tab_renders(self):
        for tab in ["overview", "learners", "staff", "training", "invoices", "activity", "bogus"]:
            self.assertEqual(self.detail(tab).status_code, 200, tab)


class LearnerTests(OrganisationTestCase):
    def test_add_by_email_and_csv(self):
        make("taken@noc.com", Role.LEARNER, org=None)
        csv = SimpleUploadedFile("learners.csv", b"email\ncsv1@noc.com\nCSV2@noc.com\n", "text/csv")
        self.client.post(reverse("organisations:add_learners", args=[self.corp.pk]), {
            "emails": "one@noc.com, two@noc.com\ntaken@noc.com", "csv_file": csv,
        })
        invited = set(Invitation.objects.filter(organisation=self.corp).values_list("email", flat=True))
        self.assertEqual(invited, {"one@noc.com", "two@noc.com", "csv1@noc.com", "csv2@noc.com"})
        self.assertTrue(all(i.role == Role.LEARNER for i in Invitation.objects.filter(organisation=self.corp)))
        self.assertEqual(len(mail.outbox), 4)
        response = self.detail("learners")
        self.assertContains(response, "Awaiting sign up")
        self.assertContains(response, "one@noc.com")

    def test_link_existing_and_remove(self):
        learner = make("free@learner.com", Role.LEARNER, org=Organisation.school())
        learner.organisation = None
        learner.save()
        self.client.post(reverse("organisations:add_learners", args=[self.corp.pk]), {"existing": [learner.pk]})
        learner.refresh_from_db()
        self.assertEqual(learner.organisation, self.corp)
        self.assertContains(self.detail("learners"), "free@learner.com")
        self.client.post(reverse("organisations:remove_learner", args=[self.corp.pk, learner.pk]))
        learner.refresh_from_db()
        self.assertIsNone(learner.organisation)

    def test_empty_submission_is_rejected(self):
        self.client.post(reverse("organisations:add_learners", args=[self.corp.pk]), {"emails": ""})
        self.assertFalse(Invitation.objects.filter(organisation=self.corp).exists())


class TrainingAndPaymentTests(OrganisationTestCase):
    def setUp(self):
        super().setUp()
        self.programme = Programme.objects.create(name="Oil & Gas Management", status="active")
        self.course = Course.objects.create(title="Pipeline Economics", status="active")
        self.course.programmes.add(self.programme)
        self.learner = make("learner@noc.com", Role.LEARNER, org=self.corp)

    def create_arrangement(self, amount="370000"):
        return self.client.post(reverse("organisations:create_arrangement", args=[self.corp.pk]), {
            "programme": self.programme.pk, "courses": [self.course.pk], "learners": [self.learner.pk],
            "notes": "Cohort A", "invoice_amount": amount, "payment_schedule": "installment",
        })

    def test_arrangement_creates_invoice(self):
        self.create_arrangement()
        arrangement = TrainingArrangement.objects.get()
        self.assertEqual(list(arrangement.learners.all()), [self.learner])
        invoice = Invoice.objects.get()
        self.assertTrue(invoice.number.startswith(f"INV-{timezone.now().year}-"))
        self.assertEqual(invoice.status, "not_paid")
        response = self.detail("training")
        self.assertContains(response, "Pipeline Economics")
        self.assertContains(self.detail("invoices"), "₦370,000")

    def test_edit_arrangement(self):
        self.create_arrangement(amount="")
        arrangement = TrainingArrangement.objects.get()
        self.assertFalse(Invoice.objects.exists())
        self.client.post(reverse("organisations:edit_arrangement", args=[self.corp.pk, arrangement.pk]), {
            "programme": self.programme.pk, "courses": [self.course.pk], "notes": "Changed",
        })
        arrangement.refresh_from_db()
        self.assertEqual(arrangement.notes, "Changed")
        self.assertEqual(arrangement.learners.count(), 0)

    def test_drafts_are_not_offered(self):
        Course.objects.create(title="Unfinished Draft Course")
        response = self.detail("training")
        self.assertContains(response, "Pipeline Economics")
        self.assertNotContains(response, "Unfinished Draft Course")

    def test_arrangement_needs_a_course(self):
        self.client.post(reverse("organisations:create_arrangement", args=[self.corp.pk]),
                         {"programme": self.programme.pk})
        self.assertFalse(TrainingArrangement.objects.exists())

    def log(self, invoice, amount, status="part_payment", **extra):
        data = {"invoice": invoice.pk, "amount": amount, "payment_date": timezone.localdate().isoformat(),
                "method": "bank_transfer", "transaction_id": "TX1", "status": status}
        data.update(extra)
        return self.client.post(reverse("organisations:log_payment", args=[self.corp.pk]), data)

    def test_payments_update_invoice_status(self):
        self.create_arrangement()
        invoice = Invoice.objects.get()
        self.log(invoice, "100000", evidence=png_upload())
        self.assertEqual(invoice.status, "partially_paid")
        self.assertEqual(invoice.outstanding, Decimal("270000"))
        payment = Payment.objects.get()
        self.assertTrue(payment.evidence)
        response = self.client.get(reverse("organisations:invoice", args=[self.corp.pk, invoice.pk]))
        self.assertContains(response, "Payment Overview")
        self.assertContains(response, "₦100,000")
        evidence = self.client.get(reverse("organisations:payment_evidence", args=[self.corp.pk, payment.pk]))
        self.assertEqual(evidence.status_code, 200)

        self.log(invoice, "270000", status="fully_paid")
        self.assertEqual(invoice.status, "fully_paid")

    def test_overpayment_and_future_date_rejected(self):
        self.create_arrangement()
        invoice = Invoice.objects.get()
        self.log(invoice, "999999")
        self.log(invoice, "1000", payment_date=(timezone.localdate() + timedelta(days=2)).isoformat())
        self.assertFalse(Payment.objects.exists())

    def test_reverse_payment(self):
        self.create_arrangement()
        invoice = Invoice.objects.get()
        self.log(invoice, "100000")
        payment = Payment.objects.get()
        self.client.post(reverse("organisations:reverse_payment", args=[self.corp.pk, payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, "reversed")
        self.assertEqual(invoice.amount_paid, 0)
        self.assertEqual(invoice.status, "not_paid")

    def test_other_organisations_invoice_is_404(self):
        self.create_arrangement()
        invoice = Invoice.objects.get()
        other = org("Access Bank")
        url = reverse("organisations:invoice", args=[other.pk, invoice.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.log(invoice, "1000")  # posts to self.corp: fine
        response = self.client.post(reverse("organisations:log_payment", args=[other.pk]), {
            "invoice": invoice.pk, "amount": "1000", "payment_date": timezone.localdate().isoformat(),
            "method": "bank_transfer", "status": "part_payment",
        })
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(response.status_code, 302)
