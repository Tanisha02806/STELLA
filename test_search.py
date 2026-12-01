import sys
import time

sys.path.insert(0, "core")

from dotenv import load_dotenv

load_dotenv(override=True)

from tools_search import SearchError, _domain, search_raw

EXPECT = "Takaichi"  # the correct answer, verified on the Japanese government's site

variants = [
    ("1. original query, no exclusions", dict(query="Who is the current prime minister of Japan?", exclude=[])),
    ("2. same query, with the exclusion list", dict(query="Who is the current prime minister of Japan?")),
    ("3. year added to the query", dict(query="current prime minister of Japan 2026")),
    ("4. news topic, last month", dict(query="Japan prime minister", topic="news", time_range="month")),
    ("5. advanced depth, year added (2 credits)", dict(query="current prime minister of Japan 2026", depth="advanced")),
]

for name, kwargs in variants:
    print(f"--- {name}")
    start = time.perf_counter()
    try:
        data = search_raw(**kwargs)
    except SearchError as e:
        print(f"    ERROR: {e}  ({time.perf_counter() - start:.1f}s)\n")
        continue
    results = data.get("results") or []
    text = " ".join(f"{r.get('title', '')} {r.get('content', '')}" for r in results)
    print(f"    {time.perf_counter() - start:.1f}s, {len(results)} results, mentions {EXPECT}: {'YES' if EXPECT in text else 'no'}")
    for r in results[:5]:
        print(f"      {_domain(r.get('url')):32} {str(r.get('title'))[:55]}")
    print()