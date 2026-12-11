from django.contrib import admin

from portal.core.admin import PortalAdmin

from .models import AgeClass, Competitor, Device, Group, Match, Tournament, TournamentLog, WeightClass


@admin.register(Tournament)
class TournamentAdmin(PortalAdmin):
    list_display = ("title", "day", "kind", "mats")
    search_fields = ("title",)


@admin.register(AgeClass)
class AgeClassAdmin(PortalAdmin):
    list_display = ("name", "tournament", "min_age", "max_age", "mode")
    list_filter = ("tournament",)


@admin.register(WeightClass)
class WeightClassAdmin(PortalAdmin):
    list_display = ("age_class", "gender", "upper_kg", "order")


@admin.register(Competitor)
class CompetitorAdmin(PortalAdmin):
    list_display = ("last_name", "first_name", "club", "tournament", "status")
    list_filter = ("tournament", "status")
    search_fields = ("first_name", "last_name", "club")


@admin.register(TournamentLog)
class TournamentLogAdmin(PortalAdmin):
    list_display = ("at", "tournament", "actor_name", "summary")
    list_filter = ("tournament",)


@admin.register(Device)
class DeviceAdmin(PortalAdmin):
    secret_fields = ("token", "code", "access")
    list_display = ("label", "tournament", "task", "paired_at", "valid_until", "revoked_at")
    list_filter = ("tournament", "task")


@admin.register(Group)
class GroupAdmin(PortalAdmin):
    list_display = ("name", "tournament", "number", "fixed", "system", "draw_seed")
    list_filter = ("tournament",)


@admin.register(Match)
class MatchAdmin(PortalAdmin):
    list_display = ("group", "bracket", "round", "slot", "white", "blue", "status", "winner", "result")
    list_filter = ("bracket", "status")
    raw_id_fields = ("group", "white", "blue", "winner", "white_from", "blue_from")
