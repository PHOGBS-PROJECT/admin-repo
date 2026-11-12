from django.urls import path

from . import views

app_name = "organisations"

urlpatterns = [
    path("", views.OrganisationListView.as_view(), name="list"),
    path("all/", views.OrganisationAllView.as_view(), name="all"),
    path("add/", views.CreateOrganisationView.as_view(), name="create"),
    path("<int:pk>/", views.OrganisationDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.UpdateOrganisationView.as_view(), name="update"),
    path("<int:pk>/learners/add/", views.AddLearnersView.as_view(), name="add_learners"),
    path("<int:pk>/learners/<int:user_pk>/remove/", views.RemoveLearnerView.as_view(), name="remove_learner"),
    path("<int:pk>/training/add/", views.CreateArrangementView.as_view(), name="create_arrangement"),
    path("<int:pk>/training/<int:arrangement_pk>/edit/", views.EditArrangementView.as_view(), name="edit_arrangement"),
    path("<int:pk>/invoices/<int:invoice_pk>/", views.InvoiceDetailView.as_view(), name="invoice"),
    path("<int:pk>/payments/add/", views.LogPaymentView.as_view(), name="log_payment"),
    path("<int:pk>/payments/<int:payment_pk>/reverse/", views.ReversePaymentView.as_view(), name="reverse_payment"),
    path("<int:pk>/payments/<int:payment_pk>/evidence/", views.PaymentEvidenceView.as_view(), name="payment_evidence"),
]
