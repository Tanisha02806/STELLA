from dotenv import load_dotenv

load_dotenv(override=True)

try:
    import numpy as np
    print("numpy", np.__version__)
except Exception as e:
    print("numpy missing:", e)

from google import genai

client = genai.Client()
for model in ["gemini-embedding-001", "text-embedding-004"]:
    try:
        r = client.models.embed_content(model=model, contents=["Tee is allergic to peanuts", "nuts"])
        print(model, "works, dimension", len(r.embeddings[0].values))
    except Exception as e:
        print(model, "failed:", type(e).__name__, str(e)[:150])