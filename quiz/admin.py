"""
Smart Quiz — Django Admin Configuration

Admin can:
  • Add / Edit / Delete questions (with inline validation)
  • View and manage users + their profiles
  • View quiz results (read-only audit log)
  • View AI-generated questions from uploads
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.utils.html import format_html

from .models import GeneratedQuestion, Question, QuizResult, UserProfile


# ── Admin site branding ───────────────────────────────────────────────────────
admin.site.site_header  = "Smart Quiz Administration"
admin.site.site_title   = "Smart Quiz Admin"
admin.site.index_title  = "Welcome to Smart Quiz Admin Panel"


# ══════════════════════════════════════════════════════════════════════════════
#  Inline: UserProfile inside the User admin
# ══════════════════════════════════════════════════════════════════════════════

class UserProfileInline(admin.StackedInline):
    model       = UserProfile
    can_delete  = False
    verbose_name_plural = "Profile"
    fields      = ("role", "score", "streak", "difficulty")
    extra       = 0


# ── Extend the built-in UserAdmin ─────────────────────────────────────────────
class CustomUserAdmin(BaseUserAdmin):
    inlines      = (UserProfileInline,)
    list_display = (
        "username", "email", "get_role", "get_score",
        "get_streak", "is_staff", "date_joined",
    )
    list_filter  = ("is_staff", "is_active", "userprofile__role")
    search_fields = ("username", "email")

    @admin.display(description="Role", ordering="userprofile__role")
    def get_role(self, obj):
        try:
            role = obj.userprofile.role
        except UserProfile.DoesNotExist:
            return "—"
        colour = "red" if role == "admin" else "green"
        return format_html('<span style="color:{};">{}</span>', colour, role.capitalize())

    @admin.display(description="Score", ordering="userprofile__score")
    def get_score(self, obj):
        try:
            return obj.userprofile.score
        except UserProfile.DoesNotExist:
            return 0

    @admin.display(description="Streak 🔥", ordering="userprofile__streak")
    def get_streak(self, obj):
        try:
            return obj.userprofile.streak
        except UserProfile.DoesNotExist:
            return 0


# Re-register User with our extended admin
admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)


# ══════════════════════════════════════════════════════════════════════════════
#  UserProfile (standalone view — useful for bulk management)
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display  = ("user", "role", "score", "streak", "difficulty")
    list_filter   = ("role", "difficulty")
    search_fields = ("user__username", "user__email")
    readonly_fields = ("user",)
    ordering      = ("-score", "-streak")

    def has_add_permission(self, request):
        # Profiles are auto-created by signals; block manual creation to avoid duplicates
        return False


# ══════════════════════════════════════════════════════════════════════════════
#  Question
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display   = (
        "truncated_question", "difficulty", "correct_answer",
        "correct_answer_index", "result_count", "created_at",
    )
    list_filter    = ("difficulty",)
    search_fields  = ("question_text", "correct_answer")
    ordering       = ("difficulty", "-created_at")
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {
            "fields": ("question_text", "difficulty"),
        }),
        ("Answer Options", {
            "description": (
                "Enter options as a JSON list, e.g. [\"Paris\", \"London\", \"Berlin\"]. "
                "correct_answer_index is zero-based."
            ),
            "fields": ("options", "correct_answer_index", "correct_answer", "explanation"),
        }),
        ("Metadata", {
            "classes": ("collapse",),
            "fields":  ("created_at", "updated_at"),
        }),
    )

    @admin.display(description="Question", ordering="question_text")
    def truncated_question(self, obj):
        return obj.question_text[:90] + ("…" if len(obj.question_text) > 90 else "")

    @admin.display(description="Attempts")
    def result_count(self, obj):
        return obj.results.count()

    def save_model(self, request, obj, form, change):
        """Auto-sync correct_answer text from index before saving."""
        if obj.options and 0 <= obj.correct_answer_index < len(obj.options):
            obj.correct_answer = obj.options[obj.correct_answer_index]
        super().save_model(request, obj, form, change)


# ══════════════════════════════════════════════════════════════════════════════
#  GeneratedQuestion
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(GeneratedQuestion)
class GeneratedQuestionAdmin(admin.ModelAdmin):
    list_display   = ("truncated_question", "user", "source_file", "created_at")
    list_filter    = ("user",)
    search_fields  = ("question_text", "answer", "user__username", "source_file")
    ordering       = ("-created_at",)
    readonly_fields = ("user", "question_text", "answer", "source_file", "created_at")

    @admin.display(description="Question")
    def truncated_question(self, obj):
        return obj.question_text[:80] + ("…" if len(obj.question_text) > 80 else "")

    def has_add_permission(self, request):
        # Generated questions come from the upload API only
        return False

    def has_change_permission(self, request, obj=None):
        # Read-only in admin — changes happen through the app
        return False


# ══════════════════════════════════════════════════════════════════════════════
#  QuizResult
# ══════════════════════════════════════════════════════════════════════════════

@admin.register(QuizResult)
class QuizResultAdmin(admin.ModelAdmin):
    list_display   = (
        "user", "question_snippet", "mode", "is_correct_display",
        "timed_out", "score_at_time", "streak_at_time", "created_at",
    )
    list_filter    = ("is_correct", "timed_out", "mode", "user")
    search_fields  = ("user__username", "answer_given", "question__question_text")
    ordering       = ("-created_at",)
    readonly_fields = (
        "user", "question", "answer_given", "is_correct",
        "timed_out", "mode", "score_at_time", "streak_at_time", "created_at",
    )
    date_hierarchy = "created_at"

    @admin.display(description="Question")
    def question_snippet(self, obj):
        if obj.question:
            return obj.question.question_text[:60] + "…"
        return "—"

    @admin.display(description="Result", boolean=True)
    def is_correct_display(self, obj):
        return obj.is_correct

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False