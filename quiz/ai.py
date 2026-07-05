"""
Smart Quiz — Groq AI Integration

Generates quiz questions and answers from extracted document text.
Supports MCQ and short-answer modes with user-controlled question count.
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

DEFAULT_MODEL          = "llama-3.3-70b-versatile"
DEFAULT_QUESTION_COUNT = 5
MIN_QUESTION_COUNT     = 1
MAX_QUESTION_COUNT     = 20
ZONE_CHARS             = 4000
MAX_RETRIES            = 3
MAX_COMPLETION_TOKENS  = 4096        # raised from 2048 — needed for 10+ MCQ questions
TEMPERATURE            = 0.5
API_URL                = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT             = "Mozilla/5.0"

# Any text with more than this many Devanagari characters is treated as Nepali.
NEPALI_CHAR_THRESHOLD = 20


def generate_questions_from_text(
    text: str,
    question_type: str = "mcq",
    num_questions: int = DEFAULT_QUESTION_COUNT,
) -> tuple[list[str], list[str]]:
    """
    Generate (questions, answers) from input text.

    Args:
        text:          Source text to generate questions from.
        question_type: "mcq" for multiple choice, "short" for short answer.
        num_questions: How many questions to generate (1–20).

    Returns:
        Tuple of (questions list, answers list). Returns ([], []) on failure.
    """
    api_key = getattr(settings, "GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your-groq-api-key-here":
        logger.error("GROQ_API_KEY missing or invalid")
        return [], []

    num_questions = max(MIN_QUESTION_COUNT, min(MAX_QUESTION_COUNT, num_questions))
    question_type = question_type.strip().lower()
    if question_type not in ("mcq", "short"):
        question_type = "mcq"

    models = _get_groq_models()
    if not models:
        fallback = getattr(settings, "GROQ_MODEL", DEFAULT_MODEL).strip()
        models = [fallback or DEFAULT_MODEL]

    sampled_text = _sample_text_zones(text)
    nepali = _is_nepali_text(sampled_text)

    # Ask AI for a small buffer so filter losses don't leave us short.
    # Cap at MAX_QUESTION_COUNT so we never exceed safe output range.
    requested_from_ai = min(num_questions + 3, MAX_QUESTION_COUNT)

    # Track best partial result across all models and attempts
    best_questions: list[str] = []
    best_answers:   list[str] = []

    for model in models:
        _warn_if_untested_model(model)

        for attempt in range(MAX_RETRIES):
            prompt = _build_prompt(sampled_text, requested_from_ai, question_type, nepali)
            raw, retry_after = _call_groq_api(api_key, model, prompt)

            if not raw:
                if attempt < MAX_RETRIES - 1:
                    wait = retry_after if retry_after else min(2 ** attempt, 60)
                    logger.warning("Retrying Groq API call in %d second(s)...", wait)
                    time.sleep(wait)
                continue

            questions, answers = _parse_response(raw)
            questions, answers = _quality_filter(questions, answers, question_type)

            logger.info(
                "Model %s attempt %d — %d questions after filtering (need %d, type=%s)",
                model, attempt + 1, len(questions), num_questions, question_type,
            )

            # Keep the best partial result seen across all attempts
            if len(questions) > len(best_questions):
                best_questions = questions
                best_answers   = answers

            # Return immediately trimmed to exactly num_questions
            if len(questions) >= num_questions:
                logger.info(
                    "Successfully generated exactly %d questions (type=%s)",
                    num_questions, question_type,
                )
                return questions[:num_questions], answers[:num_questions]

            if attempt < MAX_RETRIES - 1:
                logger.warning(
                    "Only %d questions after filtering (need %d) — retrying with larger buffer...",
                    len(questions), num_questions,
                )
                # On each retry ask for even more to compensate for filter losses
                requested_from_ai = min(requested_from_ai + 2, MAX_QUESTION_COUNT)

        logger.warning("Model %s did not produce enough valid questions", model)

    # Return best partial result rather than empty lists
    if best_questions:
        actual = min(len(best_questions), num_questions)
        logger.warning(
            "Returning best partial result: %d of %d requested questions",
            actual, num_questions,
        )
        return best_questions[:actual], best_answers[:actual]

    logger.error("Could not generate any valid questions after trying all models")
    return [], []


# ══════════════════════════════════════════════════════════════════════════════
#  Language detection
# ══════════════════════════════════════════════════════════════════════════════

def _is_nepali_text(text: str) -> bool:
    """
    Returns True if the text looks like Nepali/Devanagari script.
    Used ONLY to decide which prompt variant to build — English input
    always takes the untouched English-only path below.
    """
    devanagari_count = len(re.findall(r"[\u0900-\u097F]", text))
    return devanagari_count > NEPALI_CHAR_THRESHOLD


# ══════════════════════════════════════════════════════════════════════════════
#  Prompt builder
#
#  One unified template drives all four variants (mcq/short × en/ne).
#  Only the pieces that genuinely differ are swapped in below; the rest
#  (zone instructions, checklist skeleton, JSON-count discipline) is shared.
# ══════════════════════════════════════════════════════════════════════════════

DIV = "━" * 41

_ZONE_BLOCK = f"""{DIV}
STEP 1 — READ EACH ZONE INDEPENDENTLY

The document is split into three labelled zones:
  === DOCUMENT START ===
  === DOCUMENT MIDDLE ===
  === DOCUMENT END ===

ZONE QUOTAS — spread questions evenly across all three zones.
Do not take all questions from one zone."""

_DIFFICULTY_HEADER = f"""{DIV}
STEP 2 — DIFFICULTY MIX

  🟢 EASY   (30%) — single specific fact directly stated in the document
  🟡 MEDIUM (40%) — connect or compare two facts from the document
  🔴 HARD   (30%) — analyse, evaluate, or reason across the document"""

# Short-answer questions get explicit trigger words + answer-length guidance
# per difficulty tier; MCQ does not need this (the 4 options do that work).
_SHORT_DIFFICULTY_DETAIL = {
    False: """
     EASY   trigger words: "When", "How many", "Who", "Where", "What did X do" → 1-sentence answer with the exact fact/name/number.
     MEDIUM trigger words: "How did X lead to Y", "What made X different from Y" → 2 sentences: state the link, then explain it.
     HARD   trigger words: "Why did", "What does X reveal about Y" → 2 sentences: name key factors, then explain the reasoning.""",
    True: """
     EASY   trigger words: कहिले, कति, कसले, कहाँ, के गर्यो → exact fact/name/number in 1 sentence.
     MEDIUM trigger words: X ले Y लाई कसरी असर गर्‍यो, X र Y बीचको भिन्नता के हो → 2 sentences: link, then explanation.
     HARD   trigger words: किन भयो, X ले Y बारे के देखाउँछ → 2 sentences: key factors, then reasoning.""",
}

_LANG_NOTE = {
    False: "",
    True: f"""{DIV}
LANGUAGE:
Write EVERY question{{opts_word}} and every answer in Nepali (Devanagari script) — the same language as the document.
Do NOT translate anything into English{{no_mix}}.
Write like a real Nepali teacher setting an exam — natural sentence flow, not a literal word-for-word translation of an English quiz template.""",
}

_BANNED_LAZY_OPTIONS_RULE = (
    '\n✗ ABSOLUTELY BANNED, in any question: "सबै विकल्प", "माथिका सबै", "दुवै", or any option '
    "that just points back to the other options instead of stating its own specific answer. "
    "This pattern is lazy and NOT ALLOWED — every option must independently name a real, "
    "specific thing (a fact, name, number, process, or reason), never a reference to other options."
    '\n✗ Do not let more than one question in the whole set use a combined "X, Y, र Z" list as an '
    "option — vary how correct options are phrased so the set doesn't feel repetitive or templated"
)

_OPENER_VARIETY_RULE = (
    "\n✔ Vary question openers across the set — use a genuine mix of के, किन, कसरी, कुन, कति, "
    "कहाँ, कहिले, कसले — do NOT let most questions start with the same word"
)


def _build_prompt(text: str, num_questions: int, question_type: str, nepali: bool) -> str:
    is_mcq = question_type == "mcq"

    lang_note = _LANG_NOTE[nepali].format(
        opts_word=", every option," if is_mcq else "",
        no_mix=" unless the document itself uses an English proper noun" if is_mcq else "",
    )

    kind = "multiple-choice questions" if is_mcq else "short-answer questions"

    difficulty_block = _DIFFICULTY_HEADER
    if not is_mcq:
        difficulty_block += _SHORT_DIFFICULTY_DETAIL[nepali]

    # ---- Question rules ----
    if is_mcq:
        question_rules = """✔ Each question has exactly 4 options (A, B, C, D)
✔ Exactly one option is correct; the other three are plausible but wrong
✔ Answerable ONLY by someone who read this document
✔ One clear unambiguous correct answer"""
        if nepali:
            question_rules += "\n✔ EVERY option must be its own distinct, specific, standalone fact — a full answer on its own"
            question_rules += _OPENER_VARIETY_RULE
        question_rules += """
✗ No yes/no questions"""
        question_rules += (
            '\n✗ No "के के हुन्?", "केही उदाहरण दिनुहोस्" style vague questions'
            if nepali else
            '\n✗ No "What are some…" or "What are a few…"'
        )
        question_rules += "\n✗ No near-duplicate questions"
        question_rules += (
            '\n✗ No "पाठमा उल्लेख भए अनुसार" / "दस्तावेजमा भनिए अनुसार" phrasing'
            if nepali else
            '\n✗ No "according to the text" phrasing'
        )
        if nepali:
            question_rules += _BANNED_LAZY_OPTIONS_RULE
    else:
        question_rules = """✔ Each question tests exactly ONE idea
✔ Answerable ONLY by someone who read this document
✔ One clear unambiguous correct answer"""
        if nepali:
            question_rules += _OPENER_VARIETY_RULE
        question_rules += "\n✗ No yes/no questions\n✗ No multi-part questions"
        question_rules += (
            '\n✗ No "के के हुन्?", "केही उदाहरण दिनुहोस्" style vague questions'
            if nepali else
            '\n✗ No "What are some…" or "What are a few…"'
        )
        question_rules += "\n✗ No near-duplicate questions"
        question_rules += (
            '\n✗ No "पाठमा उल्लेख भए अनुसार" / "दस्तावेजमा भनिए अनुसार" phrasing'
            if nepali else
            '\n✗ No "according to the text" phrasing'
        )

    # ---- Answer rules ----
    if is_mcq:
        answer_rules = "✔ Be specific — include names, numbers, dates, or key terms"
        answer_rules += (
            "\n✔ Write in natural, fluent Nepali — do NOT copy sentences directly from the document"
            if nepali else
            "\n✔ Write in your own words — do NOT copy sentences from the document"
        )
        answer_rules += (
            '\n✗ No filler like "दस्तावेजमा भनिएको छ…", "उत्तर यो हो…"'
            if nepali else
            '\n✗ No filler: "The document states…", "According to the text…"'
        )
    else:
        answer_rules = """✔ Directly address what the question asks:
    WHO      → name a person or group
    WHEN     → include a date or time period
    HOW MANY → include a number
    WHY      → give a reason or cause
    HOW      → describe a process or mechanism
✔ Be specific — include names, numbers, dates, or key terms"""
        answer_rules += (
            "\n✔ Write in natural, fluent Nepali — do NOT copy sentences directly from the document"
            if nepali else
            "\n✔ Write in your own words — do NOT copy sentences from the document"
        )
        answer_rules += (
            '\n✗ No filler like "दस्तावेजमा भनिएको छ…", "उत्तर यो हो…"'
            if nepali else
            '\n✗ No filler: "The document states…", "According to the text…", "The answer is…"'
        )
        answer_rules += "\n✗ Do not restate the question before answering"

    # ---- Checklist ----
    checklist_lines = [
        f"  □ EXACTLY {num_questions} questions — count them",
        f"  □ EXACTLY {num_questions} answers — count them",
        "  □ Questions spread across START / MIDDLE / END zones",
        '  □ Every question ends with a "?"',
    ]
    if is_mcq:
        checklist_lines.append("  □ Every question has exactly 4 options and an Answer letter")
    else:
        checklist_lines.append("  □ Correct Easy / Medium / Hard ratio")
    checklist_lines.append("  □ No two questions test the same fact")
    if nepali:
        checklist_lines.append("  □ Question openers are varied — not repetitive")
        if is_mcq:
            checklist_lines.append('  □ NO option anywhere says "सबै विकल्प" / "माथिका सबै" / "दुवै" or similar')
        checklist_lines.append("  □ Everything is in natural, fluent Nepali — no English translation feel")
    checklist = "\n".join(checklist_lines)

    # ---- Output format example ----
    if is_mcq:
        if nepali:
            example = (
                '"प्रश्न १? | A) विकल्प | B) विकल्प | C) विकल्प | D) विकल्प | Answer: A",\n'
                '    "प्रश्न २? | A) विकल्प | B) विकल्प | C) विकल्प | D) विकल्प | Answer: C"'
            )
            answer_example = '"A) सही विकल्पको पाठ",\n    "C) सही विकल्पको पाठ"'
        else:
            example = (
                '"Q1 question text? | A) option | B) option | C) option | D) option | Answer: A",\n'
                '    "Q2 question text? | A) option | B) option | C) option | D) option | Answer: C"'
            )
            answer_example = '"A) correct option text",\n    "C) correct option text"'
        output_format = f"""{{
  "questions": [
    {example}
  ],
  "answers": [
    {answer_example}
  ]
}}"""
    else:
        if nepali:
            output_format = """{
  "questions": ["प्रश्न १?", "प्रश्न २?", ...],
  "answers":   ["उत्तर १",   "उत्तर २",   ...]
}"""
        else:
            output_format = """{
  "questions": ["question 1?", "question 2?", ...],
  "answers":   ["answer 1",   "answer 2",   ...]
}"""

    role = "Nepali-medium QUIZ designer writing for Nepali school/college students" if nepali else "expert QUIZ designer"
    entirely_note = ", entirely in NATURAL NEPALI (Devanagari script)" if nepali else ""

    return f"""You are an {role}. You MUST generate EXACTLY {num_questions} {kind} from the document below{entirely_note}. Not fewer, not more — exactly {num_questions}.
{lang_note}
{DIV}
CRITICAL: COUNT YOUR QUESTIONS BEFORE OUTPUTTING.
If you have fewer than {num_questions} questions, write more before submitting.
The "questions" and "answers" arrays MUST each have exactly {num_questions} entries.

{_ZONE_BLOCK}

{difficulty_block}

{DIV}
STEP 3 — QUESTION RULES

{question_rules}

{DIV}
STEP 4 — ANSWER RULES

{answer_rules}

{DIV}
PRE-SUBMIT CHECKLIST — verify before outputting:
{checklist}

{DIV}
OUTPUT FORMAT — return ONLY valid JSON, nothing else:
{output_format}

Both arrays must have EXACTLY {num_questions} entries.

DOCUMENT:
\"\"\"{text}\"\"\"
"""


# ══════════════════════════════════════════════════════════════════════════════
#  Internal helpers
# ══════════════════════════════════════════════════════════════════════════════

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
    total = 3 * zone_chars
    if len(text) <= total:
        third = max(1, len(text) // 3)
        return (
            "=== DOCUMENT START ===\n" + text[:third] + "\n\n"
            "=== DOCUMENT MIDDLE ===\n" + text[third:2 * third] + "\n\n"
            "=== DOCUMENT END ===\n" + text[2 * third:]
        )
    mid_start    = (len(text) - zone_chars) // 2
    start_chunk  = _trim_to_sentence(text[:zone_chars])
    middle_chunk = _trim_to_sentence(text[mid_start: mid_start + zone_chars])
    end_chunk    = _trim_to_sentence(text[-zone_chars:])
    return (
        "=== DOCUMENT START ===\n" + start_chunk + "\n\n"
        "=== DOCUMENT MIDDLE ===\n" + middle_chunk + "\n\n"
        "=== DOCUMENT END ===\n" + end_chunk
    )


def _trim_to_sentence(chunk: str) -> str:
    last_punct = max(chunk.rfind("."), chunk.rfind("!"), chunk.rfind("?"))
    if last_punct > len(chunk) * 0.7:
        return chunk[: last_punct + 1]
    return chunk


def _call_groq_api(api_key: str, model: str, prompt: str) -> tuple[Optional[str], Optional[int]]:
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a careful quiz generator that returns only valid JSON.",
                },
                {"role": "user", "content": prompt},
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
        error_body      = exc.read().decode("utf-8", errors="replace")
        retry_after     = exc.headers.get("Retry-After")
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
    answers   = data.get("answers",   [])

    if not isinstance(questions, list) or not isinstance(answers, list):
        logger.error("Unexpected response shape from Groq.")
        return [], []

    min_len   = min(len(questions), len(answers))
    questions = [str(q).strip() for q in questions[:min_len] if str(q).strip()]
    answers   = [str(a).strip() for a in answers[:min_len]   if str(a).strip()]
    return questions, answers


def _quality_filter(
    questions: list[str],
    answers:   list[str],
    question_type: str = "mcq",
) -> tuple[list[str], list[str]]:
    """
    Drop genuinely bad Q&A pairs.
    For MCQ, each question string contains embedded options —
    length and shape checks apply to the stem only (before the first |).
    MCQ answers like "A) 1945" are valid so min word count is relaxed to 1.

    The "all/none of the above" check below only ever matches if those exact
    English or Nepali phrases are present, so it is a no-op for well-formed
    English output and only meaningfully filters the Nepali failure pattern.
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

    # MCQ answers like "A) 1945" are valid — only require 1 word
    min_answer_words = 1 if question_type == "mcq" else 3

    # "All of the above" style options are lazy/guessable. This has been the
    # observed failure mode specifically in Nepali generation, so we reject
    # the whole question if any option (or the answer) matches — checking
    # both English and Nepali phrasing for safety.
    lazy_option_markers = (
        "all of the above",
        "none of the above",
        "both a and b",
        "both b and c",
        "सबै विकल्प",
        "माथिका सबै",
        "दुवै",
    )

    for q, a in zip(questions, answers):
        q_clean = q.strip()
        a_clean = a.strip()

        # MCQ: check only the stem before the first pipe
        q_stem = q_clean.split("|")[0].strip() if question_type == "mcq" else q_clean

        if not q_stem.endswith("?") or len(q_stem) < 10:
            logger.debug("Dropped (bad question shape): %s", q_stem[:60])
            continue

        if question_type == "mcq":
            q_full_lower = q_clean.lower()
            if any(marker in q_full_lower for marker in lazy_option_markers):
                logger.debug("Dropped ('all/none of the above' option): %s", q_stem[:60])
                continue

        if len(a_clean.split()) < min_answer_words:
            logger.debug("Dropped (too-short answer): %s", a_clean[:60])
            continue

        q_lower = q_stem.lower()
        if any(q_lower.startswith(v) for v in vague_openers):
            logger.debug("Dropped (vague question): %s", q_stem[:60])
            continue

        stem = " ".join(q_lower.split()[:8])
        if stem in seen_stems:
            logger.debug("Dropped (duplicate stem): %s", q_stem[:60])
            continue
        seen_stems.add(stem)

        filtered.append((q_clean, a_clean))

    if not filtered:
        return [], []

    qs, ans = zip(*filtered)
    return list(qs), list(ans)