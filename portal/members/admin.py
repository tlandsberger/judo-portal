from django.contrib import admin

from portal.core.admin import PortalAdmin
from portal.privacy import services as privacy

from .models import AccessOffer, Interest, Member, MemberLink, PendingLink


class MemberLinkInline(admin.TabularInline):
    model = MemberLink
    extra = 0
    autocomplete_fields = ("user",)


@admin.register(Member)
class MemberAdmin(PortalAdmin):
    list_display = ("last_name", "first_name", "member_number", "birth_date", "grade", "left_on")
    search_fields = ("first_name", "last_name", "member_number")
    list_filter = ("grade",)
    inlines = (MemberLinkInline,)

    def remove(self, request, obj) -> None:  # type: ignore[no-untyped-def]
        privacy.delete_member(obj, request.user, "in der technischen Verwaltung gelöscht")


@admin.register(MemberLink)
class MemberLinkAdmin(PortalAdmin):
    list_display = ("user", "member", "kind", "created_at")
    list_filter = ("kind",)
    search_fields = ("user__email", "member__first_name", "member__last_name")
    autocomplete_fields = ("user", "member")


@admin.register(PendingLink)
class PendingLinkAdmin(PortalAdmin):
    list_display = ("invitation", "member", "kind")


@admin.register(Interest)
class InterestAdmin(PortalAdmin):
    list_display = ("name", "position", "is_active")


@admin.register(AccessOffer)
class AccessOfferAdmin(PortalAdmin):
    list_display = ("member", "user", "notified_at", "dismissed_at")
    search_fields = ("user__email", "member__first_name", "member__last_name")
