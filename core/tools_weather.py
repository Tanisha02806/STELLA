"""Weather tool, using Open-Meteo (free, no API key)."""
import json
import logging
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from functools import lru_cache

import certifi

from tool_registry import tool

log = logging.getLogger("stella.weather")

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Verify HTTPS against certifi's up-to-date certificate list
_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())

# WMO weather codes, as Open-Meteo reports them
WMO = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "foggy", 48: "foggy with frost",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "heavy freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "heavy freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light rain showers", 81: "rain showers", 82: "violent rain showers",
    85: "light snow showers", 86: "heavy snow showers",
    95: "a thunderstorm", 96: "a thunderstorm with hail", 99: "a severe thunderstorm with hail",
}


def _get_json(url: str, params: dict) -> dict:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(full, headers={"User-Agent": "Stella-personal-assistant"})
    with urllib.request.urlopen(request, timeout=10, context=_SSL_CONTEXT) as response:
        return json.loads(response.read().decode("utf-8"))


@lru_cache(maxsize=64)
def _geocode(query: str):
    """Find the best match for 'City' or 'City, Region, Country'."""
    parts = [p.strip() for p in query.split(",") if p.strip()]
    name, hints = parts[0], [h.lower() for h in parts[1:]]
    data = _get_json(
        GEOCODE_URL, {"name": name, "count": 10, "language": "en", "format": "json"}
    )
    results = data.get("results") or []
    if not results:
        return None
    best, best_score = results[0], -1
    for r in results:
        haystack = " ".join(
            str(r.get(k, "")) for k in ("admin1", "admin2", "country", "country_code")
        ).lower()
        score = sum(h in haystack for h in hints)
        if score > best_score:  # ties keep the first (most relevant) result
            best, best_score = r, score
    return best


def _label(place: dict) -> str:
    out = []
    for part in (place.get("name"), place.get("admin1"), place.get("country")):
        if part and (not out or out[-1] != part):
            out.append(part)
    return ", ".join(out)


def _units():
    if os.getenv("STELLA_UNITS", "metric").strip().lower() == "imperial":
        return (
            {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch"},
            {"temperature": "degrees Fahrenheit", "wind": "miles per hour", "rain": "inches"},
        )
    return (
        {"temperature_unit": "celsius", "wind_speed_unit": "kmh", "precipitation_unit": "mm"},
        {"temperature": "degrees Celsius", "wind": "kilometres per hour", "rain": "millimetres"},
    )


def _r(x):
    return None if x is None else round(x)


def _at(values, i):
    return values[i] if values and i < len(values) else None


@tool(
    description=(
        "Get the current weather and a forecast for a place. Use this for any question "
        "about weather, temperature, rain, wind, or whether to take an umbrella or jacket."
    ),
    params={
        "location": {
            "type": "string",
            "description": (
                "City or place, optionally with region or country, for example 'Mumbai' "
                "or 'Paris, France'. Leave empty to use the user's home location."
            ),
        },
        "days": {
            "type": "integer",
            "description": (
                "How many days of forecast to include, from 1 to 7. Use 1 for now or "
                "today, 2 for tomorrow, and more for a week-ahead question."
            ),
        },
    },
    required=[],
)
def get_weather(location: str = "", days: int = 1) -> dict:
    query = (location or "").strip() or os.getenv("STELLA_LOCATION", "").strip()
    if not query:
        return {"error": "No place was given and no home location is set. Ask which place they mean."}
    try:
        days = max(1, min(7, int(days or 1)))
    except (TypeError, ValueError):
        days = 1

    try:
        place = _geocode(query)
    except Exception as e:
        return {"error": f"Couldn't reach the location service: {e}"}
    if place is None:
        return {"error": f"I couldn't find a place called '{query}'."}

    unit_params, unit_names = _units()
    params = {
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
        "precipitation,weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "hourly": "precipitation_probability",
        "forecast_hours": 12,
        "forecast_days": days,
        "timezone": "auto",
        **unit_params,
    }
    try:
        try:
            data = _get_json(FORECAST_URL, params)
        except urllib.error.HTTPError as e:
            log.warning("Forecast request rejected (%s), retrying without hourly data", e)
            params.pop("hourly")
            params.pop("forecast_hours")
            data = _get_json(FORECAST_URL, params)
    except Exception as e:
        return {"error": f"Couldn't reach the weather service: {e}"}

    cur = data.get("current") or {}
    daily = data.get("daily") or {}

    result = {
        "place": _label(place),
        "units": unit_names,
        "now": {
            "conditions": WMO.get(cur.get("weather_code"), "unknown"),
            "is_daytime": bool(cur.get("is_day", 1)),
            "temperature": _r(cur.get("temperature_2m")),
            "feels_like": _r(cur.get("apparent_temperature")),
            "humidity_percent": _r(cur.get("relative_humidity_2m")),
            "wind_speed": _r(cur.get("wind_speed_10m")),
            "rain_right_now": cur.get("precipitation"),
        },
    }

    probs = [p for p in ((data.get("hourly") or {}).get("precipitation_probability") or []) if p is not None]
    if probs:
        result["rain_chance_next_12_hours_percent"] = max(probs)

    forecast = []
    for i, date in enumerate(daily.get("time") or []):
        if i == 0:
            label = "today"
        elif i == 1:
            label = "tomorrow"
        else:
            label = datetime.strptime(date, "%Y-%m-%d").strftime("%A")
        forecast.append(
            {
                "day": label,
                "date": date,
                "conditions": WMO.get(_at(daily.get("weather_code"), i), "unknown"),
                "high": _r(_at(daily.get("temperature_2m_max"), i)),
                "low": _r(_at(daily.get("temperature_2m_min"), i)),
                "rain_chance_percent": _at(daily.get("precipitation_probability_max"), i),
            }
        )
    result["forecast"] = forecast
    return result