import os
import time
import traceback
from dotenv import load_dotenv

load_dotenv(override=True)

from google import genai
from google.genai import types

model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
print("Using model:", model, flush=True)

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(
        timeout=20000,  # milliseconds
        retry_options=types.HttpRetryOptions(attempts=1),
    ),
)

start = time.time()
try:
    response = client.models.generate_content(
        model=model,
        contents="Say hi in five words.",
    )
    print("Reply:", response.text)
except Exception:
    traceback.print_exc()
print(f"Took {time.time() - start:.1f} seconds")