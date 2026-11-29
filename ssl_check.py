import ssl
import urllib.request

import certifi

URLS = [
    "https://api.open-meteo.com/v1/forecast?latitude=22.3&longitude=70.8&current=temperature_2m",
    "https://geocoding-api.open-meteo.com/v1/search?name=Rajkot&count=1",
]
contexts = {
    "Windows certificate store (what the weather tool used)": ssl.create_default_context(),
    "certifi list (what most Python libraries use)": ssl.create_default_context(cafile=certifi.where()),
}

for url in URLS:
    print(url.split("?")[0])
    for label, ctx in contexts.items():
        try:
            with urllib.request.urlopen(url, timeout=10, context=ctx) as r:
                print(f"  OK    {label} (HTTP {r.status})")
        except Exception as e:
            print(f"  FAIL  {label}: {e}")
    print()