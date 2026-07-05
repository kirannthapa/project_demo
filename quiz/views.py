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
    return render(request, "index.html")


def dashboard_view(request):
    if not request.user.is_authenticated:
        return redirect("login")
    return render(request, "dashboard.html")


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        email    = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")

        if not email or not password:
            messages.error(request, "⚠ Email and password are required.")
            return render(request, "login.html")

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
            for key in ("answered_ids", "current_question_id", "quiz_mode"):
                request.session.pop(key, None)
            return redirect("dashboard")

        messages.error(request, "⚠ Invalid email or password.")

    return render(request, "login.html")


def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        username   = request.POST.get("username",   "").strip()
        email      = request.POST.get("email",      "").strip().lower()
        password1  = request.POST.get("password1",  "")
        password2  = request.POST.get("password2",  "")
        role       = request.POST.get("role",       "user")
        admin_code = request.POST.get("admin_code", "").strip()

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

        if role == "admin":
            if not admin_code:
                messages.error(request, "⚠ Admin code is required for administrator registration.")
                return render(request, "register.html")
            if admin_code != settings.ADMIN_REGISTRATION_CODE:
                messages.error(request, "⚠ Invalid admin code. Registration denied.")
                return render(request, "register.html")

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "⚠ Username is already taken.")
            return render(request, "register.html")

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "⚠ An account with this email already exists.")
            return render(request, "register.html")

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password1,
                )
                if role == "admin":
                    user.is_staff = True
                    user.save(update_fields=["is_staff"])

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
    if request.method == "POST":
        auth_logout(request)
    return redirect("index")


# ══════════════════════════════════════════════════════════════════════════════
#  API — /api/questions/
# ══════════════════════════════════════════════════════════════════════════════

@api_login_required
@require_GET
def api_questions(request):
    mode = request.GET.get("mode", "mcq").strip().lower()
    request.session["quiz_mode"] = mode

    profile    = _get_or_create_profile(request.user)
    difficulty = _difficulty_from_streak(profile.streak)
    answered_ids: list = request.session.get("answered_ids", [])
    question = _pick_question(difficulty, answered_ids)

    if question is None:
        logger.info(
            "User '%s' exhausted all questions; resetting session answered list.",
            request.user.username,
        )
        request.session["answered_ids"] = []
        answered_ids = []
        question = _pick_question(difficulty, [])

    if question is None:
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

    is_correct = False
    if not timed_out and answer:
        correct_option = (
            question.options[question.correct_answer_index]
            if 0 <= question.correct_answer_index < len(question.options)
            else question.correct_answer
        )
        is_correct = answer.lower() == correct_option.strip().lower()

    if is_correct:
        profile.streak += 1
        profile.score  += _points_for_difficulty(question.difficulty)
    else:
        profile.streak = 0

    profile.difficulty = _difficulty_from_streak(profile.streak)
    profile.save(update_fields=["score", "streak", "difficulty"])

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
    POST /api/upload/   (multipart/form-data)

    Fields:
      • paste_text     — plain text typed/pasted in the UI
      • file           — PDF / image / .txt upload
      • question_type  — "mcq" or "short" (default: "mcq")
      • num_questions  — integer 1–20 (default: 5)
    """
    has_file   = "file" in request.FILES
    paste_text = request.POST.get("paste_text", "").strip()
    has_paste  = bool(paste_text)

    if not has_file and not has_paste:
        return JsonResponse(
            {"success": False, "message": "Please paste some text or upload a file."},
            status=400,
        )

    # ── Read question_type and num_questions from POST ────────────────────────
    question_type = request.POST.get("question_type", "mcq").strip().lower()
    if question_type not in ("mcq", "short"):
        question_type = "mcq"

    try:
        num_questions = int(request.POST.get("num_questions", 5))
        num_questions = max(1, min(20, num_questions))
    except (TypeError, ValueError):
        num_questions = 5

    # ── Extract text from file ────────────────────────────────────────────────
    extracted_text = ""
    original_name  = "pasted_text"

    if has_file:
        uploaded_file  = request.FILES["file"]
        original_name  = uploaded_file.name
        filename_lower = original_name.lower()

        allowed = getattr(
            settings, "ALLOWED_UPLOAD_EXTENSIONS",
            [".pdf", ".png", ".jpg", ".jpeg", ".txt"],
        )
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

        max_size = getattr(settings, "FILE_UPLOAD_MAX_MEMORY_SIZE", 10 * 1024 * 1024)
        if uploaded_file.size > max_size:
            return JsonResponse(
                {
                    "success": False,
                    "message": (
                        f"File too large. "
                        f"Maximum allowed size is {max_size // (1024 * 1024)} MB."
                    ),
                },
                status=400,
            )

        try:
            extracted_text = extract_text_from_file(uploaded_file, filename_lower)
        except Exception as exc:
            logger.exception("Text extraction error for file '%s': %s", original_name, exc)
            return JsonResponse(
                {"success": False, "message": "Failed to extract text from the file."},
                status=500,
            )

    # ── Combine sources ───────────────────────────────────────────────────────
    combined_text = "\n\n".join(filter(None, [extracted_text, paste_text]))

    if len(combined_text.strip()) < 50:
        return JsonResponse(
            {
                "success": False,
                "message": (
                    "Not enough text to generate questions. "
                    "Please paste a longer paragraph or upload a different file."
                ),
            },
            status=422,
        )

    # ── AI generation — pass question_type and num_questions ──────────────────
    try:
        questions, answers = generate_questions_from_text(
            combined_text,
            question_type=question_type,
            num_questions=num_questions,
        )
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
                    "Please provide more detailed text or try a different file."
                ),
            },
            status=500,
        )

    # ── Persist generated questions ───────────────────────────────────────────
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
        logger.error("Failed to save GeneratedQuestion records: %s", exc)

    return JsonResponse(
        {
            "success":   True,
            "message":   f"Generated {len(questions)} question(s) successfully!",
            "questions": questions,
            "answers":   answers,
        }
    )