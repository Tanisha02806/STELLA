import os
from dotenv import load_dotenv, find_dotenv

print("Found .env at:", find_dotenv() or "NOT FOUND")
print("System env var before loading .env:", "SET" if os.getenv("GEMINI_API_KEY") else "not set")

load_dotenv(override=True)
key = os.getenv("GEMINI_API_KEY")

if not key:
    print("GEMINI_API_KEY is missing from .env (check the spelling)")
else:
    print("Length:", len(key))
    print("Starts with:", key[:4])
    print("Has spaces:", key != key.strip() or " " in key)
    print("Has quotes:", '"' in key or "'" in key)