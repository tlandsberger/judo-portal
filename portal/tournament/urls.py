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
    path("turnier/<int:pk>/gruppen/", views.tournament_groups, name="tournament_groups"),
    path("turnier/<int:pk>/gruppen/verschieben/", views.tournament_move, name="tournament_move"),
    path("turnier/<int:pk>/gruppen/<int:group_id>/", views.tournament_group_action, name="tournament_group_action"),
    path(
        "turnier/<int:pk>/gruppen/<int:group_id>/freundschaftskaempfe/",
        views.tournament_friendlies,
        name="tournament_friendlies",
    ),
    path(
        "turnier/<int:pk>/gruppen/<int:group_id>/reihung/",
        views.tournament_ranking,
        name="tournament_ranking",
    ),
    path("turnier/<int:pk>/kampfplan/", views.tournament_schedule, name="tournament_schedule"),
    path(
        "turnier/<int:pk>/kaempfe/<int:match_id>/ergebnis/",
        views.tournament_result,
        name="tournament_result",
    ),
    path("turnier/<int:pk>/ergebnisse/", views.tournament_results, name="tournament_results"),
    path("turnier/<int:pk>/ergebnisse/excel/", views.tournament_results_export, name="tournament_results_export"),
    path("turnier/koppeln/", views.tournament_pair, name="tournament_pair"),
    path("turnier/koppeln/<str:token>/", views.tournament_pair_token, name="tournament_pair_token"),
    path("turnier/<int:pk>/geraete/", views.tournament_devices, name="tournament_devices"),
    path(
        "turnier/<int:pk>/geraete/<int:device_id>/qr/<str:kind>/",
        views.tournament_device_qr,
        name="tournament_device_qr",
    ),
    path("turnier/<int:pk>/wiegen/", views.tournament_weigh, name="tournament_weigh"),
    path(
        "turnier/<int:pk>/wiegen/<int:competitor_id>/",
        views.tournament_weigh_competitor,
        name="tournament_weigh_competitor",
    ),
]
