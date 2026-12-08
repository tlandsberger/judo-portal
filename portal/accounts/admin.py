from django.contrib import admin

from portal.core.admin import PortalAdmin

from .models import EmailChange, Invitation, KnownDevice, User


@admin.register(User)
class UserAdmin(PortalAdmin):
    list_display = ("email", "first_name", "last_name", "roles", "is_active", "date_joined")
    search_fields = ("email", "first_name", "last_name")
    list_filter = ("is_active",)
    exclude = ("password", "groups", "user_permissions")
    readonly_fields = ("last_login", "date_joined")

    def remove(self, request, obj) -> None:  # type: ignore[no-untyped-def]
        from portal.privacy import services as privacy  # accounts kennt die anderen Apps sonst nicht

        privacy.delete_user(obj, request.user, "in der technischen Verwaltung gelöscht")


@admin.register(Invitation)
class InvitationAdmin(PortalAdmin):
    list_display = ("email", "roles", "created_at", "expires_at", "accepted_at")
    search_fields = ("email",)
    secret_fields = ("token",)


@admin.register(KnownDevice)
class KnownDeviceAdmin(PortalAdmin):
    allow_add = False
    list_display = ("user", "description", "first_seen", "last_seen")
    search_fields = ("user__email", "description")
    secret_fields = ("fingerprint",)


@admin.register(EmailChange)
class EmailChangeAdmin(PortalAdmin):
    allow_add = False
    list_display = ("user", "email", "created_at", "expires_at")
    search_fields = ("user__email", "email")
    secret_fields = ("token",)
