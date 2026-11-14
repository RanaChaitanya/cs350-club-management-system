from django.contrib import admin

from .models import Member


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ["user_id", "name", "role", "is_active"]
    list_filter = ["role", "is_active"]
    search_fields = ["user_id", "name"]
    exclude = ["password"]
