"""
Smart Quiz — Views

Page views  : index, dashboard, login, register, logout
API views   : /api/questions/, /api/submit/, /api/performance/,
              /api/leaderboard/, /api/upload/
"""

import json
import logging
import random
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    login  as auth_login,
    logout as auth_logout,
)
from django.contrib.auth.models import User
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from .models import GeneratedQuestion, Question, QuizResult, UserProfile
from .ai import generate_questions_from_text
from .utils import extract_text_from_file

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
#  Shared helpers
# ══════════════════════════════════════════════════════════════════════════════

def api_login_required(view_func):
    """
    Decorator for API views.
    Returns JSON 401 instead of redirecting to the login page,
    which is what the frontend expects (it checks status === 401 | 403).
    """
    @wraps(view_func)
    def _wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Authentication required."}, status=401)
        return view_func(request, *args, **kwargs)
    return _wrapper


def _get_or_create_profile(user: User) -> UserProfile:
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile


def _difficulty_from_streak(streak: int) -> str:
    """Mirror the frontend getDifficulty() logic."""
    if streak >= settings.STREAK_HARD:
        return "hard"
    if streak >= settings.STREAK_MEDIUM:
        return "medium"
    return "easy"


def _points_for_difficulty(difficulty: str) -> int:
    return settings.SCORE_POINTS.get(difficulty, 10)


def _parse_json_body(request) -> dict:
    try:
        return json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return {}


# ══════════════════════════════════════════════════════════════════════════════
#  Page Views
# ══════════════════════════════════════════════════════════════════════════════

def index(request):
    """Landing page."""
    return render(request, "index.html")


def dashboard_view(request):
    """Dashboard — requires login; redirect unauthenticated visitors."""
    if not request.user.is_authenticated:
        return redirect("login")
    return render(request, "dashboard.html")


def login_view(request):
    """
    Login page.
    The form sends `email` + `password` (not username), so we look up the
    username from the email before calling Django's authenticate().
    """
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        email    = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")

        if not email or not password:
            messages.error(request, "⚠ Email and password are required.")
            return render(request, "login.html")

        # Resolve email → username
        try:
            user_obj = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            messages.error(request, "⚠ Invalid email or password.")
            return render(request, "login.html")
        except User.MultipleObjectsReturned:
            messages.error(request, "⚠ Multiple accounts share this email. Contact support.")
            return render(request, "login.html")

        user = authenticate(request, username=user_obj.username, password=password)
        if user is not None:
            auth_login(request, user)
            # Clear per-session quiz state on a fresh login
            for key in ("answered_ids", "current_question_id", "quiz_mode"):
                request.session.pop(key, None)
            return redirect("dashboard")

        messages.error(request, "⚠ Invalid email or password.")

    return render(request, "login.html")


def register_view(request):
    """
    Registration page.
    Fields: username, email, password1, password2, role, admin_code (optional).
    Admin registrations require the secret ADMIN_REGISTRATION_CODE.
    """
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        username   = request.POST.get("username",   "").strip()
        email      = request.POST.get("email",      "").strip().lower()
        password1  = request.POST.get("password1",  "")
        password2  = request.POST.get("password2",  "")
        role       = request.POST.get("role",       "user")
        admin_code = request.POST.get("admin_code", "").strip()

        # ── Field-level validation ────────────────────────────────────────────
        if not all([username, email, password1, password2]):
            messages.error(request, "⚠ All fields are required.")
            return render(request, "register.html")

        if "@" not in email or "." not in email.split("@")[-1]:
            messages.error(request, "⚠ Please enter a valid email address.")
            return render(request, "register.html")

        if password1 != password2:
            messages.error(request, "⚠ Passwords do not match.")
            return render(request, "register.html")

        if len(password1) < 8:
            messages.error(request, "⚠ Password must be at least 8 characters.")
            return render(request, "register.html")

        if role not in ("user", "admin"):
            role = "user"

        # ── Admin code gate ───────────────────────────────────────────────────
        if role == "admin":
            if not admin_code:
                messages.error(request, "⚠ Admin code is required for administrator registration.")
                return render(request, "register.html")
            if admin_code != settings.ADMIN_REGISTRATION_CODE:
                messages.error(request, "⚠ Invalid admin code. Registration denied.")
                return render(request, "register.html")

        # ── Uniqueness checks ─────────────────────────────────────────────────
        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "⚠ Username is already taken.")
            return render(request, "register.html")

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "⚠ An account with this email already exists.")
            return render(request, "register.html")

        # ── Create user atomically ────────────────────────────────────────────
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password1,
                )
                # Grant Django staff status for admin role
                if role == "admin":
                    user.is_staff = True
                    user.save(update_fields=["is_staff"])

                # Create (or update) profile with the chosen role
                profile, _ = UserProfile.objects.get_or_create(user=user)
                profile.role = role
                profile.save(update_fields=["role"])

            auth_login(request, user)
            messages.success(request, f"🎉 Welcome, {username}! Your account has been created.")
            return redirect("dashboard")

        except Exception as exc:
            logger.exception("Registration failed for username='%s': %s", username, exc)
            messages.error(request, "⚠ Registration failed. Please try again.")

    return render(request, "register.html")


def logout_view(request):
    """Accept POST only (CSRF-protected form in the template)."""
    if request.method == "POST":
        auth_logout(request)
    return redirect("index")


# ══════════════════════════════════════════════════════════════════════════════
#  API — /api/questions/
# ══════════════════════════════════════════════════════════════════════════════

@api_login_required
@require_GET
def api_questions(request):
    """
    GET /api/questions/?mode=mcq|timer|upload

    Returns a single question dict compatible with the frontend's
    getCorrectIndex() helper:
      { id, question, options, correct_answer_index, difficulty }

    Adaptive difficulty is derived from the user's current streak.
    Already-answered question IDs are tracked in the session to avoid
    repetition within a session.
    """
    mode = request.GET.get("mode", "mcq").strip().lower()

    # Store active mode in session (used when recording QuizResult)
    request.session["quiz_mode"] = mode

    profile    = _get_or_create_profile(request.user)
    difficulty = _difficulty_from_streak(profile.streak)

    # Session-level deduplication
    answered_ids: list = request.session.get("answered_ids", [])

    # Attempt to find a question at the preferred difficulty, then fall back
    question = _pick_question(difficulty, answered_ids)

    if question is None:
        # All questions at all difficulties have been answered — reset
        logger.info(
            "User '%s' exhausted all questions; resetting session answered list.",
            request.user.username,
        )
        request.session["answered_ids"] = []
        answered_ids = []
        question = _pick_question(difficulty, [])

    if question is None:
        # Database is genuinely empty
        return JsonResponse(
            {
                "id": 0,
                "question": "No questions are available yet. Ask an admin to add some!",
                "options": [],
                "correct_answer_index": -1,
                "difficulty": "easy",
            },
            status=200,
        )

    # Mark as answered in the session
    if question.id not in answered_ids:
        answered_ids.append(question.id)
    request.session["answered_ids"] = answered_ids
    request.session["current_question_id"] = question.id
    request.session.modified = True

    return JsonResponse(
        {
            "id":                   question.id,
            "question":             question.question_text,
            "options":              question.options,
            "correct_answer_index": question.correct_answer_index,
            "difficulty":           question.difficulty,
        }
    )


def _pick_question(preferred_difficulty: str, exclude_ids: list) -> Question | None:
    """
    Try to return a question at the preferred difficulty.
    If none is available (all answered or none exist), cascade to other
    difficulties rather than returning nothing.
    """
    fallback_order = {
        "easy":   ["easy",   "medium", "hard"],
        "medium": ["medium", "easy",   "hard"],
        "hard":   ["hard",   "medium", "easy"],
    }
    for diff in fallback_order.get(preferred_difficulty, ["easy", "medium", "hard"]):
        qs = Question.objects.filter(difficulty=diff).exclude(id__in=exclude_ids)
        if qs.exists():
            return random.choice(list(qs))
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  API — /api/submit/
# ══════════════════════════════════════════════════════════════════════════════

@api_login_required
@require_POST
def api_submit(request):
    """
    POST /api/submit/

    Request body (JSON):
        { "question_id": int, "answer": str, "timed_out": bool }

    Response (JSON):
        { "correct": bool, "score": int, "streak": int, "correct_answer": str }
    """
    data        = _parse_json_body(request)
    question_id = data.get("question_id")
    answer      = str(data.get("answer", "")).strip()
    timed_out   = bool(data.get("timed_out", False))

    if not question_id:
        return JsonResponse({"error": "question_id is required."}, status=400)

    try:
        question = Question.objects.get(id=question_id)
    except Question.DoesNotExist:
        return JsonResponse({"error": "Question not found."}, status=404)

    profile = _get_or_create_profile(request.user)

    # ── Evaluate correctness ──────────────────────────────────────────────────
    is_correct = False
    if not timed_out and answer:
        # The frontend sends the full option text as `answer`
        correct_option = (
            question.options[question.correct_answer_index]
            if 0 <= question.correct_answer_index < len(question.options)
            else question.correct_answer
        )
        is_correct = answer.lower() == correct_option.strip().lower()

    # ── Update score & streak ─────────────────────────────────────────────────
    if is_correct:
        profile.streak += 1
        profile.score  += _points_for_difficulty(question.difficulty)
    else:
        profile.streak = 0  # Any wrong answer / timeout resets the streak

    profile.difficulty = _difficulty_from_streak(profile.streak)
    profile.save(update_fields=["score", "streak", "difficulty"])

    # ── Persist result ────────────────────────────────────────────────────────
    mode = request.session.get("quiz_mode", "mcq")
    QuizResult.objects.create(
        user=request.user,
        question=question,
        answer_given=answer,
        is_correct=is_correct,
        timed_out=timed_out,
        mode=mode,
        score_at_time=profile.score,
        streak_at_time=profile.streak,
    )

    return JsonResponse(
        {
            "correct":        is_correct,
            "score":          profile.score,
            "streak":         profile.streak,
            "correct_answer": question.correct_answer,
        }
    )


# ══════════════════════════════════════════════════════════════════════════════
#  API — /api/performance/
# ══════════════════════════════════════════════════════════════════════════════

@api_login_required
@require_GET
def api_performance(request):
    """
    GET /api/performance/

    Returns current user's stats:
        { score, streak, difficulty, total_attempts, correct_answers, accuracy }
    """
    profile = _get_or_create_profile(request.user)

    total_attempts  = QuizResult.objects.filter(user=request.user).count()
    correct_answers = QuizResult.objects.filter(user=request.user, is_correct=True).count()
    accuracy        = (
        round(correct_answers / total_attempts * 100, 1) if total_attempts > 0 else 0
    )

    return JsonResponse(
        {
            "score":           profile.score,
            "streak":          profile.streak,
            "difficulty":      profile.difficulty,
            "total_attempts":  total_attempts,
            "correct_answers": correct_answers,
            "accuracy":        accuracy,
        }
    )


# ══════════════════════════════════════════════════════════════════════════════
#  API — /api/leaderboard/
# ══════════════════════════════════════════════════════════════════════════════

@api_login_required
@require_GET
def api_leaderboard(request):
    """
    GET /api/leaderboard/

    Returns an array of all users ranked by score (streak as tie-breaker):
    [
      { "rank": 1, "username": "...", "score": 100, "streak": 5, "is_me": true },
      ...
    ]
    """
    profiles = (
        UserProfile.objects.select_related("user")
        .order_by("-score", "-streak", "user__date_joined")
    )

    result = []
    for rank, profile in enumerate(profiles, start=1):
        result.append(
            {
                "rank":     rank,
                "username": profile.user.username,
                "score":    profile.score,
                "streak":   profile.streak,
                "is_me":    profile.user_id == request.user.id,
            }
        )

    return JsonResponse(result, safe=False)


# ══════════════════════════════════════════════════════════════════════════════
#  API — /api/upload/
# ══════════════════════════════════════════════════════════════════════════════

@api_login_required
@require_POST
def api_upload(request):
    """
    POST /api/upload/   (multipart/form-data, field name: "file")

    1. Validates the uploaded file (type, size).
    2. Extracts text (PDF / image OCR / plain text).
    3. Sends text to Groq to generate questions & answers.
    4. Persists the generated items as GeneratedQuestion records.
    5. Returns:
         { "success": true, "message": "...", "questions": [...], "answers": [...] }
       or
         { "success": false, "message": "..." }
    """
    if "file" not in request.FILES:
        return JsonResponse({"success": False, "message": "No file uploaded."}, status=400)

    uploaded_file = request.FILES["file"]
    original_name = uploaded_file.name
    filename_lower = original_name.lower()

    # ── Extension whitelist ───────────────────────────────────────────────────
    allowed = getattr(settings, "ALLOWED_UPLOAD_EXTENSIONS", [".pdf", ".png", ".jpg", ".jpeg", ".txt"])
    if not any(filename_lower.endswith(ext) for ext in allowed):
        return JsonResponse(
            {
                "success": False,
                "message": (
                    "Unsupported file type. "
                    "Please upload a PDF, image (PNG/JPG), or plain text file."
                ),
            },
            status=400,
        )

    # ── Size check (10 MB) ────────────────────────────────────────────────────
    max_size = getattr(settings, "FILE_UPLOAD_MAX_MEMORY_SIZE", 10 * 1024 * 1024)
    if uploaded_file.size > max_size:
        return JsonResponse(
            {
                "success": False,
                "message": f"File too large. Maximum allowed size is {max_size // (1024 * 1024)} MB.",
            },
            status=400,
        )

    # ── Text extraction ───────────────────────────────────────────────────────
    try:
        extracted_text = extract_text_from_file(uploaded_file, filename_lower)
    except Exception as exc:
        logger.exception("Text extraction error for file '%s': %s", original_name, exc)
        return JsonResponse(
            {"success": False, "message": "Failed to extract text from the file."},
            status=500,
        )

    if not extracted_text or len(extracted_text.strip()) < 50:
        return JsonResponse(
            {
                "success": False,
                "message": (
                    "Not enough text could be extracted from the file. "
                    "Please try a different document."
                ),
            },
            status=422,
        )

    # ── Groq AI generation ────────────────────────────────────────────────────
    try:
        questions, answers = generate_questions_from_text(extracted_text)
    except Exception as exc:
        logger.exception("AI generation error: %s", exc)
        return JsonResponse(
            {"success": False, "message": "AI question generation failed. Please try again."},
            status=500,
        )

    if not questions:
        return JsonResponse(
            {
                "success": False,
                "message": (
                    "The AI could not generate questions from this content. "
                    "Make sure the document contains enough readable text."
                ),
            },
            status=500,
        )

    # ── Persist generated questions (NOT in the main question bank) ───────────
    try:
        objs = [
            GeneratedQuestion(
                user=request.user,
                question_text=q,
                answer=a,
                source_file=original_name[:255],
            )
            for q, a in zip(questions, answers)
        ]
        GeneratedQuestion.objects.bulk_create(objs)
    except Exception as exc:
        # Persistence failure is non-fatal; we still return the results.
        logger.error("Failed to save GeneratedQuestion records: %s", exc)

    return JsonResponse(
        {
            "success":   True,
            "message":   f"Generated {len(questions)} question(s) from your document!",
            "questions": questions,
            "answers":   answers,
        }
    )