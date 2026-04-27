"""
Smart Quiz — App URL patterns

Page routes (match Django url names referenced in templates):
  /              → index
  /dashboard/    → dashboard
  /login/        → login
  /register/     → register
  /logout/       → logout

API routes (match URLS object in app.js + {% url 'api_upload_file' %} in dashboard.html):
  /api/questions/  → api_questions
  /api/submit/     → api_submit
  /api/performance/→ api_performance
  /api/leaderboard/→ api_leaderboard
  /api/upload/     → api_upload_file   ← name matches {% url 'api_upload_file' %}
"""

from django.urls import path
from . import views

urlpatterns = [
    # ── Page views ────────────────────────────────────────────────────────────
    path("",           views.index,         name="index"),
    path("dashboard/", views.dashboard_view, name="dashboard"),
    path("login/",     views.login_view,     name="login"),
    path("register/",  views.register_view,  name="register"),
    path("logout/",    views.logout_view,    name="logout"),

    # ── API endpoints ─────────────────────────────────────────────────────────
    path("api/questions/",   views.api_questions,   name="api_questions"),
    path("api/submit/",      views.api_submit,       name="api_submit"),
    path("api/performance/", views.api_performance,  name="api_performance"),
    path("api/leaderboard/", views.api_leaderboard,  name="api_leaderboard"),
    # Name MUST be "api_upload_file" — used in dashboard.html template tag
    path("api/upload/",      views.api_upload,       name="api_upload_file"),
]