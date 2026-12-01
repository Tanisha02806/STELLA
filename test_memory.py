import os
import sys
import tempfile
import time
from contextlib import closing

# Use a throwaway database so your real memory is never touched
os.environ["STELLA_MEMORY_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["STELLA_MEMORY_DAYS"] = "7"
sys.path.insert(0, "core")

import memory_store as s  # noqa: E402


def check(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)


print("--- Part 1: the store (no internet needed) ---")
check("add a fact", s.add_fact("Tee is allergic to peanuts") == "added")
check("search finds it by a related word", len(s.search("can you suggest a snack with peanuts")) == 1)
check("near-duplicate is refreshed, not added twice", s.add_fact("Tee is allergic to peanuts.") == "refreshed")
check("secrets are refused", s.add_fact("Tee's wifi password is hunter2") == "skipped")
check("long card numbers are refused", s.add_fact("Tee's card is 4111 1111 1111 1111") == "skipped")

old = time.time() - 8 * 86400
with closing(s._connect()) as con, con:
    con.execute("INSERT INTO facts(text, created, last_seen) VALUES (?, ?, ?)", ("Tee played chess last week", old, old))
check("an 8-day-old fact is hidden from search", s.search("chess") == [])
check("purge removes exactly that fact", s.purge_expired() == 1)

import remember  # noqa: E402

context = remember.context_for("suggest me a snack")
check("context for the prompt includes the fact", "peanuts" in context)
print("      ", context)

check("forget removes the fact", s.forget("peanuts") == ["Tee is allergic to peanuts"])
check("it is really gone", s.live_count() == 0)

print()
print("--- Part 2: Gemini picks facts out of sentences (needs internet) ---")
try:
    from dotenv import load_dotenv

    load_dotenv(override=True)
    samples = [
        ("I have a maths exam next Monday and I'm allergic to peanuts.", "Good luck with the exam."),
        ("Open the calculator.", "Done."),
        ("What's the weather like today?", "Sunny and warm."),
    ]
    for said, reply in samples:
        data = remember.extract(said, reply)
        print(f"  {said!r}\n     -> facts: {data['facts']}")
    print("Expected: two facts for the first sentence (exam with a real date, peanut allergy), nothing for the others.")
except Exception as e:
    print(f"Part 2 failed: {type(e).__name__}: {e}")
    print("A 503 means Gemini is busy, so just run it again later. Anything about an API key means tell me")
    print("how test_gemini.py creates its client.")