from django.urls import path

from . import views

urlpatterns = [
    path("turnier/anlegen/<int:occurrence_id>/", views.tournament_create, name="tournament_create"),
    path("turnier/<int:pk>/", views.tournament_overview, name="tournament_overview"),
    path("turnier/<int:pk>/einstellungen/", views.tournament_settings, name="tournament_settings"),
]
