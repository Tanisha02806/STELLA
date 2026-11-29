import json
import sys

sys.path.insert(0, "core")

from dotenv import load_dotenv

load_dotenv(override=True)

from tools_weather import get_weather

for query in ("", "Tokyo", "Paris, France", "Atlantisxyz"):
    print(f"=== {query or '(home location)'} ===")
    print(json.dumps(get_weather(query, days=2), indent=2))
    print()