"""
Management command: seed_questions

Usage:
    python manage.py seed_questions
    python manage.py seed_questions --clear   # wipe existing first

Populates the database with sample questions across all three
difficulty levels so you can test the quiz engine immediately
after running migrations.
"""

from django.core.management.base import BaseCommand
from quiz.models import Question


QUESTIONS = [
    # ── Easy (7) ─────────────────────────────────────────────────────────────
    {
        "question_text": "What is the capital of France?",
        "options": ["London", "Paris", "Berlin", "Madrid"],
        "correct_answer_index": 1,
        "difficulty": "easy",
        "explanation": "Paris has been the capital of France since the 10th century.",
    },
    {
        "question_text": "What does CPU stand for?",
        "options": [
            "Central Processing Unit",
            "Computer Personal Unit",
            "Central Program Utility",
            "Core Processor Unit",
        ],
        "correct_answer_index": 0,
        "difficulty": "easy",
        "explanation": "CPU stands for Central Processing Unit — the brain of a computer.",
    },
    {
        "question_text": "Which planet is closest to the Sun?",
        "options": ["Venus", "Earth", "Mercury", "Mars"],
        "correct_answer_index": 2,
        "difficulty": "easy",
        "explanation": "Mercury is the innermost planet of our Solar System.",
    },
    {
        "question_text": "What is the chemical symbol for water?",
        "options": ["CO₂", "H₂O", "O₂", "NaCl"],
        "correct_answer_index": 1,
        "difficulty": "easy",
        "explanation": "Water is composed of two hydrogen atoms bonded to one oxygen atom (H₂O).",
    },
    {
        "question_text": "How many sides does a hexagon have?",
        "options": ["5", "6", "7", "8"],
        "correct_answer_index": 1,
        "difficulty": "easy",
        "explanation": "A hexagon (from Greek: hex = six) always has exactly six sides.",
    },
    {
        "question_text": "Who wrote 'Romeo and Juliet'?",
        "options": ["Charles Dickens", "William Shakespeare", "Mark Twain", "Jane Austen"],
        "correct_answer_index": 1,
        "difficulty": "easy",
        "explanation": "Romeo and Juliet was written by William Shakespeare around 1594–1596.",
    },
    {
        "question_text": "What is 12 × 12?",
        "options": ["124", "132", "144", "148"],
        "correct_answer_index": 2,
        "difficulty": "easy",
        "explanation": "12 × 12 = 144 (a perfect square).",
    },

    # ── Medium (7) ────────────────────────────────────────────────────────────
    {
        "question_text": "What is the time complexity of binary search on a sorted array?",
        "options": ["O(n)", "O(log n)", "O(n²)", "O(1)"],
        "correct_answer_index": 1,
        "difficulty": "medium",
        "explanation": (
            "Binary search halves the search space each step, giving O(log n) time complexity."
        ),
    },
    {
        "question_text": "Which data structure operates on a Last-In, First-Out (LIFO) basis?",
        "options": ["Queue", "Stack", "Heap", "Linked List"],
        "correct_answer_index": 1,
        "difficulty": "medium",
        "explanation": "A Stack follows LIFO — the last element pushed is the first one popped.",
    },
    {
        "question_text": "What does HTTP stand for?",
        "options": [
            "HyperText Transfer Protocol",
            "High Tech Transfer Process",
            "HyperText Transmission Protocol",
            "Home Tool Transfer Protocol",
        ],
        "correct_answer_index": 0,
        "difficulty": "medium",
        "explanation": "HTTP (HyperText Transfer Protocol) is the foundation of data communication on the Web.",
    },
    {
        "question_text": "Which organelle is known as the powerhouse of the cell?",
        "options": ["Nucleus", "Ribosome", "Mitochondria", "Golgi apparatus"],
        "correct_answer_index": 2,
        "difficulty": "medium",
        "explanation": "Mitochondria produce ATP through cellular respiration, earning the 'powerhouse' nickname.",
    },
    {
        "question_text": "Which programming language is Django built with?",
        "options": ["Ruby", "JavaScript", "Python", "Java"],
        "correct_answer_index": 2,
        "difficulty": "medium",
        "explanation": "Django is a high-level Python web framework first released in 2005.",
    },
    {
        "question_text": "In networking, what does DNS stand for?",
        "options": [
            "Dynamic Network System",
            "Domain Name System",
            "Data Node Service",
            "Direct Network Syntax",
        ],
        "correct_answer_index": 1,
        "difficulty": "medium",
        "explanation": "DNS (Domain Name System) translates human-readable domain names into IP addresses.",
    },
    {
        "question_text": "What is the value of π (pi) to two decimal places?",
        "options": ["3.12", "3.14", "3.16", "3.18"],
        "correct_answer_index": 1,
        "difficulty": "medium",
        "explanation": "π ≈ 3.14159…, commonly rounded to 3.14.",
    },

    # ── Hard (7) ──────────────────────────────────────────────────────────────
    {
        "question_text": "What is the worst-case time complexity of QuickSort?",
        "options": ["O(n log n)", "O(n²)", "O(n)", "O(log n)"],
        "correct_answer_index": 1,
        "difficulty": "hard",
        "explanation": (
            "QuickSort degrades to O(n²) when the pivot consistently produces highly "
            "unbalanced partitions (e.g., already-sorted input with naive pivot selection)."
        ),
    },
    {
        "question_text": "What does ACID stand for in the context of database transactions?",
        "options": [
            "Atomicity, Consistency, Isolation, Durability",
            "Automated Control, Integrity, Data",
            "Advanced Computing, Isolation, Distribution",
            "Access Control, Identity, Durability",
        ],
        "correct_answer_index": 0,
        "difficulty": "hard",
        "explanation": (
            "ACID properties guarantee reliable database transactions: "
            "Atomicity, Consistency, Isolation, Durability."
        ),
    },
    {
        "question_text": "Which sorting algorithm is guaranteed to be stable?",
        "options": ["QuickSort", "HeapSort", "Merge Sort", "Shell Sort"],
        "correct_answer_index": 2,
        "difficulty": "hard",
        "explanation": (
            "Merge Sort is inherently stable — equal elements maintain their original relative order."
        ),
    },
    {
        "question_text": "In Python, what does the GIL stand for?",
        "options": [
            "Global Index Lock",
            "Global Interpreter Lock",
            "General Instruction Limit",
            "Grouped Iteration Loop",
        ],
        "correct_answer_index": 1,
        "difficulty": "hard",
        "explanation": (
            "The GIL (Global Interpreter Lock) is a mutex in CPython that allows only one "
            "thread to execute Python bytecode at a time."
        ),
    },
    {
        "question_text": "What is the average-case time complexity of a hash table lookup?",
        "options": ["O(n)", "O(log n)", "O(1)", "O(n log n)"],
        "correct_answer_index": 2,
        "difficulty": "hard",
        "explanation": (
            "A well-distributed hash table resolves key lookups in O(1) amortised time on average."
        ),
    },
    {
        "question_text": "In the CAP theorem, what does the 'P' stand for?",
        "options": [
            "Performance",
            "Persistence",
            "Partition Tolerance",
            "Protocol",
        ],
        "correct_answer_index": 2,
        "difficulty": "hard",
        "explanation": (
            "The CAP theorem (Consistency, Availability, Partition Tolerance) states that a "
            "distributed system can guarantee at most two of the three properties simultaneously."
        ),
    },
    {
        "question_text": "Which HTTP status code indicates that a resource has been permanently moved?",
        "options": ["302 Found", "304 Not Modified", "301 Moved Permanently", "307 Temporary Redirect"],
        "correct_answer_index": 2,
        "difficulty": "hard",
        "explanation": (
            "301 Moved Permanently tells clients and search engines that the resource "
            "has moved to a new URL indefinitely."
        ),
    },
]


class Command(BaseCommand):
    help = "Seed the database with sample quiz questions across all difficulty levels."

    def add_arguments(self, parser):
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Delete all existing questions before seeding.",
        )

    def handle(self, *args, **options):
        if options["clear"]:
            deleted, _ = Question.objects.all().delete()
            self.stdout.write(self.style.WARNING(f"Deleted {deleted} existing question(s)."))

        created = 0
        skipped = 0
        for q_data in QUESTIONS:
            text = q_data["question_text"]
            if Question.objects.filter(question_text=text).exists():
                skipped += 1
                continue

            idx = q_data["correct_answer_index"]
            opts = q_data["options"]
            Question.objects.create(
                question_text=text,
                options=opts,
                correct_answer=opts[idx],
                correct_answer_index=idx,
                difficulty=q_data["difficulty"],
                explanation=q_data.get("explanation", ""),
            )
            created += 1

        easy_count   = Question.objects.filter(difficulty="easy").count()
        medium_count = Question.objects.filter(difficulty="medium").count()
        hard_count   = Question.objects.filter(difficulty="hard").count()

        self.stdout.write(
            self.style.SUCCESS(
                f"\n✅  Seeding complete!\n"
                f"   Created : {created} question(s)\n"
                f"   Skipped : {skipped} (already existed)\n"
                f"\n   Easy   : {easy_count}\n"
                f"   Medium : {medium_count}\n"
                f"   Hard   : {hard_count}\n"
            )
        )