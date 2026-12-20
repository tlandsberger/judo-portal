"""URLs für Erklärungen und Nachweise (ADR 0037)."""

from __future__ import annotations

from django.urls import path

from . import views

urlpatterns = [
    path("erklaerungen/", views.compliance_mine, name="compliance_mine"),
    path("erklaerungen/erklaeren/<int:template_pk>/", views.compliance_declare, name="compliance_declare"),
    path("erklaerungen/erklaeren/<int:template_pk>/<int:year>/", views.compliance_declare, name="compliance_declare"),
    path("erklaerungen/nachweis/<int:template_pk>/", views.compliance_proof_submit, name="compliance_proof_submit"),
    path("erklaerungen/datei/<int:proof_pk>/", views.compliance_file, name="compliance_file"),
    path("erklaerungen/uebersicht/", views.compliance_overview, name="compliance_overview"),
    path("erklaerungen/uebersicht.xlsx", views.compliance_export, name="compliance_export"),
    path("erklaerungen/pruefen/", views.compliance_reviews, name="compliance_reviews"),
    path("erklaerungen/pruefen/<int:pk>/", views.compliance_review, name="compliance_review"),
    path("erklaerungen/vorlagen/", views.compliance_templates, name="compliance_templates"),
    path("erklaerungen/vorlagen/neu/<str:kind>/", views.compliance_template_add, name="compliance_template_add"),
    path("erklaerungen/vorlagen/<int:pk>/", views.compliance_template_edit, name="compliance_template_edit"),
    path(
        "erklaerungen/vorlagen/<int:pk>/version/",
        views.compliance_template_version,
        name="compliance_template_version",
    ),
    path(
        "erklaerungen/fuehrungszeugnis/<int:member_pk>/",
        views.compliance_record_certificate,
        name="compliance_record_certificate",
    ),
]
