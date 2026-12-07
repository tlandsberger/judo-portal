from django.contrib import admin

from portal.core.admin import ReadOnlyAdmin, ReadOnlyInline

from .models import Conversation, Message


class MessageInline(ReadOnlyInline):
    model = Message
    fields = ("created_at", "role", "content", "tools", "failed")
    readonly_fields = fields


@admin.register(Conversation)
class ConversationAdmin(ReadOnlyAdmin):
    list_display = ("__str__", "user", "started_at")
    search_fields = ("user__email",)
    date_hierarchy = "started_at"
    inlines = (MessageInline,)
