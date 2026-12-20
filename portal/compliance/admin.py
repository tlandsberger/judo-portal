from django.contrib import admin

from portal.core.admin import PortalAdmin

from .models import Proof, ProofReview, Statement, Template, TemplateVersion, TrainerActivity


class TemplateVersionInline(admin.TabularInline):
    model = TemplateVersion
    extra = 0


@admin.register(Template)
class TemplateAdmin(PortalAdmin):
    list_display = ("name", "kind", "marker", "is_active", "four_eyes")
    list_filter = ("kind", "is_active")
    inlines = (TemplateVersionInline,)


@admin.register(Statement)
class StatementAdmin(PortalAdmin):
    list_display = ("template", "member", "year", "version", "given_at")
    list_filter = ("template",)
    raw_id_fields = ("member", "given_by")


class ProofReviewInline(admin.TabularInline):
    model = ProofReview
    extra = 0
    raw_id_fields = ("reviewer",)


@admin.register(Proof)
class ProofAdmin(PortalAdmin):
    allow_add = False  # Einreichen nur im Portal: dort werden Typ und Größe der Datei geprüft
    list_display = ("template", "member", "status", "valid_until", "submitted_at")
    list_filter = ("template", "status")
    raw_id_fields = ("member", "submitted_by")
    readonly_fields = ("file", "filename")
    inlines = (ProofReviewInline,)


@admin.register(TrainerActivity)
class TrainerActivityAdmin(PortalAdmin):
    list_display = ("member", "ended_on")
    raw_id_fields = ("member",)
