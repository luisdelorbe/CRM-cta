from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Team, TeamMembership, User


class MembershipInline(admin.TabularInline):
    model = TeamMembership
    extra = 0
    autocomplete_fields = ["user"]


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("email", "first_name", "last_name", "is_active", "is_staff", "last_login")
    list_filter = ("is_active", "is_staff", "groups")
    search_fields = ("email", "first_name", "last_name")
    ordering = ("email",)
    # Name, email and roles come from Entra and are overwritten on every sign-in,
    # so they are read-only here. Only "active" is managed in the CRM.
    readonly_fields = (
        "email", "first_name", "last_name", "entra_oid",
        "is_staff", "is_superuser", "groups",
        "last_login", "date_joined",
    )
    fieldsets = (
        (None, {"fields": ("email", "first_name", "last_name", "entra_oid")}),
        ("Access", {"fields": ("is_active", "is_staff", "is_superuser", "groups")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )

    # Users are created by their first Microsoft sign-in, never by hand.
    def has_add_permission(self, request):
        return False


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("name", "description")
    search_fields = ("name",)
    inlines = [MembershipInline]
