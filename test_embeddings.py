import os
import sys
import tempfile

from dotenv import load_dotenv

load_dotenv(override=True)
# A throwaway database, so your real memory is never touched
os.environ["STELLA_MEMORY_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
sys.path.insert(0, "core")

import embed  # noqa: E402
import memory_store as s  # noqa: E402
import remember  # noqa: E402


def check(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)


FACTS = [
    "Tee is allergic to peanuts",
    "Tee has a maths exam on 7 December 2026",
    "Tee has a dog named Bruno",
    "Tee prefers tea over coffee",
    "Tee lives in Mumbai",
]
# (what you say, a word the best match should contain)
QUERIES = [
    ("suggest me a snack", "peanut"),
    ("what should I drink in the morning", "tea"),
    ("do I have anything important next week", "exam"),
    ("I need to take the pet out for a walk", "dog"),
    ("I just moved to Pune", "mumbai"),
]

try:
    for fact in FACTS:
        s.add_fact(fact)
    done = remember.embed_missing()
    check(f"all {len(FACTS)} facts embedded", done == len(FACTS) and not s.missing_embeddings())

    vec = embed.embed(["hello there"])[0]
    check(f"vectors have {embed.DIM} numbers and unit length", vec.shape == (embed.DIM,) and abs(float((vec @ vec) ** 0.5) - 1) < 1e-3)

    print("\nBest matches by meaning (score 1.0 = identical, the threshold is %.2f):" % remember.min_score())
    for query, want in QUERIES:
        hits = s.semantic_search(embed.embed([query], query=True)[0], 3)
        ok = bool(hits) and want in hits[0]["text"].lower()
        check(f"'{query}' -> {hits[0]['text']!r}", ok)
        print("        " + " | ".join(f"{h['score']:.2f} {h['text'][4:30]}" for h in hits))

    unrelated = s.semantic_search(embed.embed(["who won the cricket world cup"], query=True)[0], 1)[0]
    print(f"\nUnrelated question, best score: {unrelated['score']:.2f} (this should be clearly below the scores above)")
    found = remember.find("who won the cricket world cup")
    check("an unrelated question recalls nothing", found == [])
    check("a related question recalls something", len(remember.find("suggest me a snack")) >= 1)
except Exception as e:
    print(f"\nFailed: {type(e).__name__}: {e}")
    print("A 503 or timeout means Gemini was busy, so just run it again.")