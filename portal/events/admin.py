from django.contrib import admin

from portal.core.admin import PortalAdmin

from .models import (
    CalendarFeed,
    CalendarHint,
    Closure,
    ClosurePeriod,
    Event,
    EventAttachment,
    EventFollow,
    EventType,
    Guest,
    Occurrence,
    OccurrenceTargetGroup,
    ParticipantRole,
    Participation,
    QuickLink,
    Schedule,
    ScheduleTeam,
    TargetGroup,
    TargetGroupTemplate,
)


class TargetGroupInline(admin.StackedInline):
    model = TargetGroup
    extra = 0


class ScheduleInline(admin.TabularInline):
    model = Schedule
    extra = 0


class AttachmentInline(admin.TabularInline):
    model = EventAttachment
    extra = 0
    fields = ("title", "filename", "size", "public", "uploaded_by", "uploaded_at")
    readonly_fields = ("filename", "size", "uploaded_by", "uploaded_at")
    show_change_link = True

    def has_add_permission(self, request, obj=None) -> bool:  # type: ignore[no-untyped-def]
        return False  # Hochladen nur im Portal: dort werden Typ und Größe geprüft


@admin.register(Event)
class EventAdmin(PortalAdmin):
    list_display = ("title", "event_type", "location", "capacity", "guests_welcome")
    list_filter = ("event_type", "guests_welcome")
    search_fields = ("title",)
    secret_fields = ("guest_token",)
    inlines = (TargetGroupInline, ScheduleInline, AttachmentInline)


@admin.register(EventAttachment)
class EventAttachmentAdmin(PortalAdmin):
    allow_add = False  # Hochladen nur im Portal: dort werden Typ und Größe geprüft
    list_display = ("title", "event", "filename", "size", "public", "uploaded_at")
    list_filter = ("public",)
    search_fields = ("title", "filename", "event__title")
    readonly_fields = ("file", "filename", "size", "uploaded_by", "uploaded_at")


@admin.register(EventType)
class EventTypeAdmin(PortalAdmin):
    list_display = ("name", "order", "is_active")


@admin.register(ParticipantRole)
class ParticipantRoleAdmin(PortalAdmin):
    list_display = ("name", "order", "is_team", "is_billable", "is_default", "is_active")


class ScheduleTeamInline(admin.TabularInline):
    model = ScheduleTeam
    extra = 0
    raw_id_fields = ("member",)


@admin.register(Schedule)
class ScheduleAdmin(PortalAdmin):
    list_display = ("event", "weekday", "start_time", "valid_from", "valid_until")
    inlines = (ScheduleTeamInline,)


@admin.register(TargetGroupTemplate)
class TargetGroupTemplateAdmin(PortalAdmin):
    list_display = ("name", "min_age", "max_age")


class ClosurePeriodInline(admin.TabularInline):
    model = ClosurePeriod
    extra = 0


@admin.register(Closure)
class ClosureAdmin(PortalAdmin):
    list_display = ("name",)
    inlines = (ClosurePeriodInline,)


class ParticipationInline(admin.TabularInline):
    model = Participation
    extra = 0
    raw_id_fields = ("member", "guest")


class OccurrenceTargetGroupInline(admin.StackedInline):
    model = OccurrenceTargetGroup
    extra = 0


@admin.register(Occurrence)
class OccurrenceAdmin(PortalAdmin):
    list_display = ("event", "starts_at", "cancelled_at")
    list_filter = ("event",)
    date_hierarchy = "starts_at"
    inlines = (OccurrenceTargetGroupInline, ParticipationInline)


@admin.register(Participation)
class ParticipationAdmin(PortalAdmin):
    list_display = ("occurrence", "member", "guest", "role", "status", "created_at")
    list_filter = ("status", "role")
    search_fields = ("member__first_name", "member__last_name", "guest__first_name", "guest__last_name")
    raw_id_fields = ("occurrence", "member", "guest", "registered_by", "exception_by")
    date_hierarchy = "created_at"


@admin.register(Guest)
class GuestAdmin(PortalAdmin):
    allow_add = False
    list_display = ("last_name", "first_name", "event", "club", "confirmed_at", "created_at")
    search_fields = ("first_name", "last_name", "email", "club")
    secret_fields = ("token",)


@admin.register(QuickLink)
class QuickLinkAdmin(PortalAdmin):
    list_display = ("code", "event", "occurrence", "created_at")
    search_fields = ("code",)
    raw_id_fields = ("occurrence",)


@admin.register(CalendarFeed)
class CalendarFeedAdmin(PortalAdmin):
    allow_add = False
    list_display = ("user", "member", "created_at", "last_fetched_at")
    search_fields = ("user__email", "member__first_name", "member__last_name")
    secret_fields = ("token",)


@admin.register(CalendarHint)
class CalendarHintAdmin(PortalAdmin):
    list_display = ("user", "dismissed_at")


@admin.register(EventFollow)
class EventFollowAdmin(PortalAdmin):
    list_display = ("member", "event", "created_at")
    search_fields = ("member__first_name", "member__last_name", "event__title")
