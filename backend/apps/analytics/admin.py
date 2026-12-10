from django.contrib import admin

from .models import Visit, Visitor


@admin.register(Visitor)
class VisitorAdmin(admin.ModelAdmin):
    list_display = ["visitor_hash", "first_seen", "last_seen"]
    search_fields = ["visitor_hash"]
    ordering = ["-last_seen"]
    readonly_fields = ["visitor_hash", "first_seen", "last_seen"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Visit)
class VisitAdmin(admin.ModelAdmin):
    list_display = ["id", "visitor", "country", "started_at", "last_seen"]
    list_filter = ["country", "started_at"]
    ordering = ["-started_at"]
    readonly_fields = ["visitor", "country", "started_at", "last_seen"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
