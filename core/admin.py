from django.contrib import admin

from .models import Member


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ["user_id", "name", "role", "is_active"]
    list_filter = ["role", "is_active"]
    search_fields = ["user_id", "name"]
    fields = [
        "user_id", "name", "contact_number", "role", "is_active", "created_at", "deactivated_at"
    ]
    readonly_fields = fields
    actions = None

    # Account writes must go through the guarded club-management workflow.
    # Keep the admin useful for inspection without bypassing invitations,
    # the last-manager rule, active-rental checks, or password hashing.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
