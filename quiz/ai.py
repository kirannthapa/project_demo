"""
Smart Quiz — Groq AI Integration

Generates quiz questions and answers from extracted document text.
Uses Groq's OpenAI-compatible REST API directly via urllib,
with retries, truncation, validation, and response filtering.
"""

import json
import logging
import re
import ssl
import time
import urllib.error
import urllib.request
from typing import Optional

from django.conf import settings

logger = logging.getLogger(__name__)

TESTED_MODELS = {
    "llama-3.3-70b-versatile",
    "llama3-70b-8192",
    "llama3-8b-8192",
    "mixtral-8x7b-32768",
    "gemma2-9b-it",
}

DEFAULT_MODEL = "llama-3.3-70b-versatile"
DEFAULT_QUESTION_COUNT = 10
MIN_QUESTION_COUNT = 3
MAX_QUESTION_COUNT = 15
ZONE_CHARS = 4000
MAX_RETRIES = 3
MAX_COMPLETION_TOKENS = 2048
TEMPERATURE = 0.5
API_URL = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT = "Mozilla/5.0"


def generate_questions_from_text(text: str) -> tuple[list[str], list[str]]:
    """
    Generate (questions, answers) from input text.
    Always returns safe output ([], []) on failure.
    """
    api_key = getattr(settings, "GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your-groq-api-key-here":
        logger.error("GROQ_API_KEY missing or invalid")
        return [], []

    models = _get_groq_models()
    if not models:
        fallback = getattr(settings, "GROQ_MODEL", DEFAULT_MODEL).strip()
        models = [fallback or DEFAULT_MODEL]

    requested_count = _get_question_count()
    sampled_text = _sample_text_zones(text)

    for model in models:
        _warn_if_untested_model(model)

        for attempt in range(MAX_RETRIES):
            prompt = _build_prompt(sampled_text, requested_count)
            raw, retry_after = _call_groq_api(api_key, model, prompt)

            if not raw:
                if attempt < MAX_RETRIES - 1:
                    wait = retry_after if retry_after else min(2 ** attempt, 60)
                    logger.warning("Retrying Groq API call in %d second(s)...", wait)
                    time.sleep(wait)
                continue

            questions, answers = _parse_response(raw)
            questions, answers = _quality_filter(questions, answers)

            logger.info(
                "Model %s attempt %d — %d questions after filtering",
                model,
                attempt + 1,
                len(questions),
            )

            if len(questions) >= requested_count:
                return questions[:requested_count], answers[:requested_count]

            if attempt < MAX_RETRIES - 1:
                logger.warning(
                    "Only %d questions generated (need %d) — retrying...",
                    len(questions),
                    requested_count,
                )

        logger.warning("Model %s did not produce enough valid questions", model)

    logger.error(
        "Could not reach %d questions after trying all models — returning empty result",
        requested_count,
    )
    return [], []


def _get_question_count() -> int:
    try:
        value = int(getattr(settings, "UPLOAD_QUESTION_COUNT", DEFAULT_QUESTION_COUNT))
        return max(MIN_QUESTION_COUNT, min(MAX_QUESTION_COUNT, value))
    except (TypeError, ValueError):
        return DEFAULT_QUESTION_COUNT


def _get_groq_models() -> list[str]:
    models = getattr(settings, "GROQ_MODELS", [])
    if isinstance(models, (list, tuple)):
        return [str(m).strip() for m in models if str(m).strip()]
    if isinstance(models, str) and models.strip():
        return [models.strip()]
    return []


def _warn_if_untested_model(model: str) -> None:
    if model not in TESTED_MODELS:
        logger.warning("Model '%s' is not in the tested list.", model)


def _sample_text_zones(text: str, zone_chars: int = ZONE_CHARS) -> str:
    """
    Return a representative excerpt covering the ENTIRE document by
    splicing equal-sized chunks from the beginning, middle, and end.
    Each zone is clearly labeled so the prompt can enforce per-zone quotas.
    """
    total = 3 * zone_chars

    if len(text) <= total:
        third = max(1, len(text) // 3)
        return (
            "=== DOCUMENT START ===\n" + text[:third] + "\n\n"
            "=== DOCUMENT MIDDLE ===\n" + text[third:2 * third] + "\n\n"
            "=== DOCUMENT END ===\n" + text[2 * third:]
        )

    mid_start = (len(text) - zone_chars) // 2
    start_chunk = _trim_to_sentence(text[:zone_chars])
    middle_chunk = _trim_to_sentence(text[mid_start: mid_start + zone_chars])
    end_chunk = _trim_to_sentence(text[-zone_chars:])

    return (
        "=== DOCUMENT START ===\n" + start_chunk + "\n\n"
        "=== DOCUMENT MIDDLE ===\n" + middle_chunk + "\n\n"
        "=== DOCUMENT END ===\n" + end_chunk
    )


def _trim_to_sentence(chunk: str) -> str:
    """Trim trailing part of a chunk to end at the last full sentence."""
    last_punct = max(chunk.rfind("."), chunk.rfind("!"), chunk.rfind("?"))
    if last_punct > len(chunk) * 0.7:
        return chunk[: last_punct + 1]
    return chunk


def _build_prompt(text: str, min_questions: int) -> str:
    return f"""You are an expert QUIZ designer. Your job is to create a high-quality quiz
from ANY document you are given — regardless of its subject, language, or style.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
CRITICAL REQUIREMENT:
You MUST generate a MINIMUM of {min_questions} and MAXIMUM of {MAX_QUESTION_COUNT} questions.
Fewer than {min_questions} is a FAILURE. Count before submitting.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STEP 1 — READ EACH ZONE INDEPENDENTLY

The document is split into three labelled zones:
  === DOCUMENT START ===
  === DOCUMENT MIDDLE ===
  === DOCUMENT END ===

Before writing any question, read each zone and mentally note:
  - Key facts, figures, statistics, dates, names
  - Main concepts, definitions, processes, arguments
  - Examples, case studies, experiments, comparisons
  - Causes and effects, problems and solutions

ZONE QUOTAS — non-negotiable:
  • DOCUMENT START  → write 3 to 4 questions from content in this zone only
  • DOCUMENT MIDDLE → write 3 to 4 questions from content in this zone only
  • DOCUMENT END    → write 3 to 4 questions from content in this zone only

You must not borrow questions from one zone to cover another.
If a zone seems thin, look harder — there is always testable content.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STEP 2 — APPLY DIFFICULTY MIX

Across all your questions use this distribution:

  🟢 EASY (30%) — single specific fact, directly stated in the document
     Trigger words: "When", "How many", "Who", "Where", "What did X do"
     Answer length: 1 sentence with the exact fact, name, or number.

  🟡 MEDIUM (40%) — connect or compare two facts from the document
     Trigger words: "How did X lead to Y", "What made X different from Y",
                    "What was the effect of X on Y", "How did X and Y combine"
     Answer length: 2 sentences — state the link, then explain it.

  🔴 HARD (30%) — analyse, evaluate, or reason across the document
     Trigger words: "Why did", "What does X reveal about Y",
                    "What combination of factors caused",
                    "How does X challenge the assumption that Y"
     Answer length: 2 sentences — name the key factors, explain the reasoning.

Required counts:
  10 questions → 3 Easy, 4 Medium, 3 Hard
  12 questions → 4 Easy, 5 Medium, 3 Hard
  15 questions → 4 Easy, 6 Medium, 5 Hard

⚠ If more than 4 questions start with "What is" or "What was",
  you have too many Easy questions — rewrite until the mix is correct.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STEP 3 — QUESTION RULES

✔ Each question tests exactly ONE idea
✔ Must be answerable ONLY by someone who read this document
   — if general knowledge alone is enough, discard it and write a better one
✔ Must have ONE clear, unambiguous correct answer
✔ Questions must be self-contained — no "according to the text" phrasing
✗ No multi-part questions (no "and" joining two sub-questions)
✗ No yes/no questions
✗ No "What are some..." or "What are a few..." — too vague, always rewrite
✗ No near-duplicate questions (do not test the same fact twice)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
STEP 4 — ANSWER RULES

✔ Answer must directly address what the question asks:
    question asks WHO   → answer must name a person or group
    question asks WHEN  → answer must include a date or time period
    question asks HOW MANY → answer must include a number
    question asks WHY   → answer must give a reason or cause
    question asks HOW   → answer must describe a process or mechanism
✔ Be specific — include names, numbers, dates, or key terms
✔ Write in your own words — do NOT copy sentences from the document
✗ No filler openers: "The document states...", "According to the text...",
  "This refers to...", "The answer is..."
✗ Do not restate the question before answering it

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
GENERIC EXAMPLES (do NOT copy these — generate questions from your document):

🟢 EASY example pattern:
  Q: "In what year did [person] announce [discovery]?"
  A: "[Person] announced [discovery] in [year], after [brief context]."

🟡 MEDIUM example pattern:
  Q: "How did [event/factor A] contribute to [outcome B]?"
  A: "[Factor A] caused [intermediate step], which in turn led to [outcome B]."

🔴 HARD example pattern:
  Q: "Why did [approach/idea X] fail to account for [phenomenon Y]?"
  A: "[Approach X] assumed [flawed premise], but [phenomenon Y] demonstrated
      that [correct explanation], revealing [deeper implication]."

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PRE-SUBMIT CHECKLIST — verify every item before outputting:
  □ Total questions between 10 and 15
  □ 3–4 questions from DOCUMENT START zone
  □ 3–4 questions from DOCUMENT MIDDLE zone
  □ 3–4 questions from DOCUMENT END zone
  □ Correct Easy / Medium / Hard ratio
  □ No more than 4 questions starting with "What is" or "What was"
  □ No questions starting with "What are some..." or "What are a few..."
  □ Every answer directly addresses what its question asks
  □ No two questions test the same fact or concept

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OUTPUT FORMAT — return ONLY valid JSON, nothing else:
{{
  "questions": ["question 1", "question 2", ...],
  "answers":   ["answer 1",   "answer 2",   ...]
}}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
DOCUMENT:
\"\"\"{text}\"\"\"
"""


def _call_groq_api(api_key: str, model: str, prompt: str) -> tuple[Optional[str], Optional[int]]:
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a careful quiz generator that returns only valid JSON.",
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            "temperature": TEMPERATURE,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url=API_URL,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context()) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return body["choices"][0]["message"]["content"], None
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        retry_after = exc.headers.get("Retry-After")
        retry_after_sec = int(retry_after) if retry_after and retry_after.isdigit() else None
        logger.error("Groq API HTTP %s error: %s", exc.code, error_body[:300])
        return None, retry_after_sec
    except urllib.error.URLError as exc:
        logger.error("Groq API network error: %s", exc.reason)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        logger.error("Groq API response parse error: %s", exc)
    except Exception as exc:
        logger.error("Groq API unexpected error: %s", exc)

    return None, None


def _parse_response(raw: str) -> tuple[list[str], list[str]]:
    clean = re.sub(r"```(?:json)?", "", raw).strip()
    match = re.search(r"\{.*\}", clean, re.DOTALL)
    if not match:
        logger.warning("No JSON object found in Groq response: %s", raw[:300])
        return [], []

    try:
        data = json.loads(match.group())
    except json.JSONDecodeError as exc:
        logger.error("JSON decode failed: %s | raw: %s", exc, match.group()[:300])
        return [], []

    questions = data.get("questions", [])
    answers = data.get("answers", [])

    if not isinstance(questions, list) or not isinstance(answers, list):
        logger.error("Unexpected response shape from Groq.")
        return [], []

    min_len = min(len(questions), len(answers))
    questions = [str(q).strip() for q in questions[:min_len] if str(q).strip()]
    answers = [str(a).strip() for a in answers[:min_len] if str(a).strip()]
    return questions, answers


def _quality_filter(
    questions: list[str], answers: list[str]
) -> tuple[list[str], list[str]]:
    """
    Four gates — kept lean so they only drop genuinely bad pairs
    and never over-filter legitimate quiz content.
    """
    filtered = []
    seen_stems: set[str] = set()

    vague_openers = (
        "what is the importance of",
        "what is the significance of",
        "why is it important for",
        "what are some",
        "what are a few",
        "what are the various",
        "what are several",
        "what are different",
        "what are examples of",
        "how does the text",
        "how does the document",
        "what does the text",
        "what does the document",
        "according to the text",
        "according to the document",
        "as described in",
        "as mentioned in",
    )

    for q, a in zip(questions, answers):
        q_clean = q.strip()
        a_clean = a.strip()

        if not q_clean.endswith("?") or len(q_clean) < 10:
            logger.debug("Dropped (bad question shape): %s", q_clean[:60])
            continue

        if len(a_clean.split()) < 3:
            logger.debug("Dropped (too-short answer): %s", a_clean[:60])
            continue

        q_lower = q_clean.lower()
        if any(q_lower.startswith(v) for v in vague_openers):
            logger.debug("Dropped (vague question): %s", q_clean[:60])
            continue

        stem = " ".join(q_lower.split()[:8])
        if stem in seen_stems:
            logger.debug("Dropped (duplicate stem): %s", q_clean[:60])
            continue
        seen_stems.add(stem)

        filtered.append((q_clean, a_clean))

    if not filtered:
        return [], []

    qs, ans = zip(*filtered)
    return list(qs), list(ans)