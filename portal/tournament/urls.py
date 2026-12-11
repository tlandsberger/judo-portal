from django.urls import path

from . import views

urlpatterns = [
    path("turnier/anlegen/<int:occurrence_id>/", views.tournament_create, name="tournament_create"),
    path("turnier/<int:pk>/", views.tournament_overview, name="tournament_overview"),
    path("turnier/<int:pk>/einstellungen/", views.tournament_settings, name="tournament_settings"),
    path("turnier/<int:pk>/klassen/", views.tournament_classes, name="tournament_classes"),
    path("turnier/<int:pk>/wettkaempfer/", views.tournament_competitors, name="tournament_competitors"),
    path(
        "turnier/<int:pk>/wettkaempfer/uebernehmen/",
        views.tournament_competitors_sync,
        name="tournament_competitors_sync",
    ),
    path(
        "turnier/<int:pk>/wettkaempfer/nachmelden/",
        views.tournament_competitor_add,
        name="tournament_competitor_add",
    ),
    path(
        "turnier/<int:pk>/wettkaempfer/<int:competitor_id>/",
        views.tournament_competitor_edit,
        name="tournament_competitor_edit",
    ),
    path(
        "turnier/<int:pk>/wettkaempfer/<int:competitor_id>/status/",
        views.tournament_competitor_status,
        name="tournament_competitor_status",
    ),
]
