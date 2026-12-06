import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)
tmp = tempfile.mkdtemp()  # a throwaway database and log, so your real ones are never touched
os.environ["STELLA_MEMORY_DB"] = os.path.join(tmp, "test.db")
os.environ["STELLA_MEMORY_DAYS"] = "7"
sys.path.insert(0, "core")

import summarize  # noqa: E402
import summary_store as sums  # noqa: E402


def check(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)


now = time.time()
log_path = Path(tmp) / "conversations.jsonl"
summarize.LOG_FILE = log_path


def write_session(start, lines):
    with log_path.open("a", encoding="utf-8") as f:
        for i, (role, text) in enumerate(lines):
            stamp = datetime.fromtimestamp(start + i * 60, timezone.utc).isoformat(timespec="seconds")
            f.write(json.dumps({"time": stamp, "device": "pc", "role": role, "text": text}) + "\n")


# 1. A real conversation three days ago
write_session(now - 3 * 86400, [
    ("user", "I'm thinking of going to Goa with my friends in January."),
    ("assistant", "Nice! How many days were you thinking?"),
    ("user", "Maybe five days, around the 10th to the 15th, with a budget of about thirty thousand rupees."),
    ("assistant", "That should work. How will you travel?"),
    ("user", "Let's go by train and book a hostel near Baga."),
    ("assistant", "Sounds like a plan. Want a reminder to book the tickets?"),
    ("user", "Yes, remind me on the 20th of December to book the train."),
    ("assistant", "Done. I'll remind you on the 20th of December."),
])
# 2. Just routine commands two days ago
write_session(now - 2 * 86400, [
    ("user", "Open the calculator."), ("assistant", "Done."),
    ("user", "Set the volume to thirty percent."), ("assistant", "Done."),
])
# 3. A conversation still going on right now
write_session(now - 120, [
    ("user", "Hey, what's the weather like today?"), ("assistant", "Sunny and warm."),
    ("user", "Nice, I might go for a walk."), ("assistant", "Enjoy it."),
])

try:
    made = summarize.summarize_pending()
    check("exactly one summary made (the trip, not the commands or the live chat)", made == 1)
    rows = sums.recent(10)
    if rows:
        print("      Summary:", rows[0]["text"])

    until = float(sums.get_meta("summarized_until", "0"))
    check("the live conversation was left alone", until < now - 120)
    check("running again makes nothing new", summarize.summarize_pending() == 0)

    check("summary embedded", summarize.embed_missing() == 1)
    hits = summarize.find("what did we decide about the trip")
    check("'what did we decide about the trip' finds it", bool(hits) and "goa" in hits[0]["text"].lower())

    import embed

    for question in ("what did we decide about the trip", "who won the cricket world cup"):
        score = sums.semantic_search(embed.embed([question], query=True)[0], 1)[0]["score"]
        print(f"      score for {question!r}: {score:.2f} (threshold {summarize.min_score():.2f})")
    check("an unrelated question finds nothing", summarize.find("who won the cricket world cup") == [])
except Exception as e:
    print(f"\nFailed: {type(e).__name__}: {e}")
    print("A 503 or timeout means Gemini was busy, so just run it again.")