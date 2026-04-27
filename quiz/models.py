"""
Smart Quiz — Database Models

Models:
  1. UserProfile   — role, score, streak, difficulty per user
  2. Question      — the quiz question bank (admin-managed)
  3. GeneratedQuestion — AI-generated questions from uploads (per user, transient)
  4. QuizResult    — every attempt a user makes (audit trail)
"""

from django.db import models
from django.contrib.auth.models import User


# ─── 1. UserProfile ───────────────────────────────────────────────────────────

class UserProfile(models.Model):
    ROLE_USER  = "user"
    ROLE_ADMIN = "admin"
    ROLE_CHOICES = [
        (ROLE_USER,  "User"),
        (ROLE_ADMIN, "Administrator"),
    ]

    DIFFICULTY_EASY   = "easy"
    DIFFICULTY_MEDIUM = "medium"
    DIFFICULTY_HARD   = "hard"
    DIFFICULTY_CHOICES = [
        (DIFFICULTY_EASY,   "Easy"),
        (DIFFICULTY_MEDIUM, "Medium"),
        (DIFFICULTY_HARD,   "Hard"),
    ]

    user       = models.OneToOneField(User, on_delete=models.CASCADE, related_name="userprofile")
    role       = models.CharField(max_length=10, choices=ROLE_CHOICES, default=ROLE_USER)
    score      = models.PositiveIntegerField(default=0)
    streak     = models.PositiveIntegerField(default=0)
    difficulty = models.CharField(max_length=10, choices=DIFFICULTY_CHOICES, default=DIFFICULTY_EASY)

    class Meta:
        verbose_name = "User Profile"
        verbose_name_plural = "User Profiles"
        ordering = ["-score", "-streak"]

    def __str__(self):
        return f"{self.user.username} | {self.role} | score={self.score} streak={self.streak}"

    @property
    def is_admin(self):
        return self.role == self.ROLE_ADMIN or self.user.is_staff


# ─── 2. Question ─────────────────────────────────────────────────────────────

class Question(models.Model):
    DIFFICULTY_EASY   = "easy"
    DIFFICULTY_MEDIUM = "medium"
    DIFFICULTY_HARD   = "hard"
    DIFFICULTY_CHOICES = [
        (DIFFICULTY_EASY,   "Easy"),
        (DIFFICULTY_MEDIUM, "Medium"),
        (DIFFICULTY_HARD,   "Hard"),
    ]

    question_text        = models.TextField(help_text="The question to ask the user.")
    options              = models.JSONField(
                               help_text="A JSON list of answer choices, e.g. [\"Paris\", \"London\", \"Berlin\"]"
                           )
    correct_answer       = models.CharField(
                               max_length=500,
                               help_text="The exact text of the correct option."
                           )
    correct_answer_index = models.PositiveSmallIntegerField(
                               default=0,
                               help_text="Zero-based index of the correct option in the options list."
                           )
    difficulty           = models.CharField(
                               max_length=10,
                               choices=DIFFICULTY_CHOICES,
                               default=DIFFICULTY_EASY,
                               db_index=True
                           )
    explanation          = models.TextField(
                               blank=True,
                               help_text="Optional explanation shown after answering."
                           )
    created_at           = models.DateTimeField(auto_now_add=True)
    updated_at           = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Question"
        verbose_name_plural = "Questions"
        ordering = ["difficulty", "id"]

    def __str__(self):
        return f"[{self.difficulty.upper()}] {self.question_text[:80]}"

    def clean(self):
        """Validate that correct_answer and correct_answer_index are consistent."""
        from django.core.exceptions import ValidationError
        if not isinstance(self.options, list) or len(self.options) < 2:
            raise ValidationError("options must be a list with at least 2 items.")
        if self.correct_answer_index >= len(self.options):
            raise ValidationError("correct_answer_index is out of range for the given options.")
        # Auto-sync correct_answer text from index
        self.correct_answer = self.options[self.correct_answer_index]

    def save(self, *args, **kwargs):
        # Keep correct_answer in sync with the index
        if self.options and self.correct_answer_index < len(self.options):
            self.correct_answer = self.options[self.correct_answer_index]
        super().save(*args, **kwargs)


# ─── 3. GeneratedQuestion ────────────────────────────────────────────────────

class GeneratedQuestion(models.Model):
    """
    AI-generated questions produced from a user's uploaded file.
    These are NOT stored in the main question bank — they are per-user artefacts.
    """
    user          = models.ForeignKey(User, on_delete=models.CASCADE, related_name="generated_questions")
    question_text = models.TextField()
    answer        = models.TextField()
    source_file   = models.CharField(max_length=255, help_text="Original filename that produced this question.")
    created_at    = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Generated Question"
        verbose_name_plural = "Generated Questions"
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.user.username}] {self.question_text[:60]}…"


# ─── 4. QuizResult ───────────────────────────────────────────────────────────

class QuizResult(models.Model):
    """
    Audit record for every question a user answers (or times out on).
    """
    MODE_MCQ    = "mcq"
    MODE_TIMER  = "timer"
    MODE_UPLOAD = "upload"
    MODE_CHOICES = [
        (MODE_MCQ,    "Classic MCQ"),
        (MODE_TIMER,  "Time Attack"),
        (MODE_UPLOAD, "Upload Mode"),
    ]

    user         = models.ForeignKey(User, on_delete=models.CASCADE, related_name="quiz_results")
    question     = models.ForeignKey(
                       Question,
                       on_delete=models.SET_NULL,
                       null=True,
                       blank=True,
                       related_name="results"
                   )
    answer_given = models.CharField(max_length=500, blank=True, default="")
    is_correct   = models.BooleanField(default=False)
    timed_out    = models.BooleanField(default=False, help_text="True when the timer expired before an answer was chosen.")
    mode         = models.CharField(max_length=10, choices=MODE_CHOICES, default=MODE_MCQ)
    score_at_time  = models.PositiveIntegerField(default=0, help_text="User's cumulative score at the moment of this attempt.")
    streak_at_time = models.PositiveIntegerField(default=0, help_text="User's streak at the moment of this attempt.")
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Quiz Result"
        verbose_name_plural = "Quiz Results"
        ordering = ["-created_at"]

    def __str__(self):
        status = "✓" if self.is_correct else ("⏰" if self.timed_out else "✗")
        q_id = self.question_id or "?"
        return f"{status} | {self.user.username} | Q:{q_id} | {self.mode}"