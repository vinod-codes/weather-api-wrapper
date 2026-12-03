#!/usr/bin/env python3
"""weather.py -- a small weather API wrapper with a SQLite cache.

Uses the Open-Meteo APIs, which need no API key:
  * Geocoding API  -- turns a city name into latitude/longitude.
  * Forecast API   -- current conditions + a 3-day forecast.

Caching: results are stored in a SQLite database with a 10-minute TTL.
A repeat query for the same city within 10 minutes is served from the
cache ("cache hit") and makes no HTTP call. If the API is unreachable,
fresh-enough cached data is served instead; if the cache is older than
the TTL but still exists, it is served as stale data with a warning
rather than failing outright.

Only the Python standard library is used (urllib, sqlite3, json, ...).

Usage:
    python3 weather.py "Bengaluru"
    python3 weather.py "New York" --cache-db /tmp/my_cache.db
"""

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Cache lives for 10 minutes (600 seconds).
CACHE_TTL_SECONDS = 600

DEFAULT_CACHE_DB = os.path.expanduser(
    "~/.cache/weather-api-wrapper/weather_cache.db"
)

# WMO weather codes -> plain-English conditions.
# (https://open-meteo.com/en/docs -- "WMO Weather interpretation codes")
WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


class WeatherError(Exception):
    """Raised for any user-facing failure (unknown city, API down, ...)."""


def _http_get_json(url):
    """GET a URL and parse the JSON body. Raises WeatherError on failure."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "weather-api-wrapper/1.0"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise WeatherError(f"Weather service returned HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise WeatherError(
            f"Could not reach the weather service ({exc.reason}). "
            "Check your internet connection and try again."
        ) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise WeatherError(f"Weather service returned an unreadable response: {exc}") from exc


def geocode_city(city):
    """Resolve a city name to (latitude, longitude, display name).

    Raises WeatherError if the city cannot be found.
    """
    params = urllib.parse.urlencode({"name": city, "count": 1})
    data = _http_get_json(f"{GEOCODING_URL}?{params}")
    results = data.get("results") or []
    if not results:
        raise WeatherError(
            f"Could not find a city named '{city}'. "
            "Check the spelling and try again."
        )
    place = results[0]
    # Build a readable name, e.g. "Bengaluru, Karnataka, India".
    parts = [place["name"]]
    for key in ("admin1", "country"):
        if place.get(key):
            parts.append(place[key])
    return place["latitude"], place["longitude"], ", ".join(parts)


def fetch_weather(latitude, longitude):
    """Fetch current conditions + 3-day forecast for coordinates."""
    params = urllib.parse.urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "forecast_days": 3,
        "timezone": "auto",
    })
    return _http_get_json(f"{FORECAST_URL}?{params}")


# ---------------------------------------------------------------------------
# SQLite cache
# ---------------------------------------------------------------------------

def _connect(db_path):
    """Open the cache DB, creating the table if needed."""
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS weather_cache ("
        "  city TEXT PRIMARY KEY,"
        "  payload TEXT NOT NULL,"
        "  fetched_at REAL NOT NULL"
        ")"
    )
    return conn


def cache_get(db_path, city):
    """Return (payload, fetched_at) for a city, or None if not cached."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT payload, fetched_at FROM weather_cache WHERE city = ?",
            (city.lower(),),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return json.loads(row[0]), row[1]


def cache_put(db_path, city, payload):
    """Store a payload for a city (overwrites any previous entry)."""
    conn = _connect(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO weather_cache (city, payload, fetched_at)"
            " VALUES (?, ?, ?)",
            (city.lower(), json.dumps(payload), time.time()),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# High-level lookup: cache first, live API second, stale cache as fallback
# ---------------------------------------------------------------------------

def get_weather(city, db_path=DEFAULT_CACHE_DB, ttl=CACHE_TTL_SECONDS):
    """Return (report, source) where source is 'cache', 'live' or 'stale-cache'.

    report is a dict with keys: place, current, forecast (list of dicts).
    Raises WeatherError on unknown city or when neither live nor cached
    data is available.
    """
    cached = cache_get(db_path, city)
    if cached is not None:
        payload, fetched_at = cached
        if time.time() - fetched_at < ttl:
            print(f"[cache hit] '{city}' served from cache "
                  f"({int(time.time() - fetched_at)}s old, TTL {ttl}s)")
            return payload, "cache"
        print(f"[cache miss] cached data for '{city}' is "
              f"{int(time.time() - fetched_at)}s old (TTL {ttl}s) -- refetching")

    print(f"[cache miss] fetching live data for '{city}'...")
    try:
        latitude, longitude, place = geocode_city(city)
        raw = fetch_weather(latitude, longitude)
    except WeatherError:
        if cached is not None:
            # API is down but we have *something*: serve it and say so.
            print(f"[warning] live lookup failed -- serving stale cached data "
                  f"for '{city}' ({int(time.time() - cached[1])}s old)")
            return cached[0], "stale-cache"
        raise

    report = _build_report(place, raw)
    cache_put(db_path, city, report)
    return report, "live"


def _build_report(place, raw):
    """Shape the raw Open-Meteo JSON into the report we print/store."""
    current = raw["current"]
    daily = raw["daily"]
    forecast = [
        {
            "date": daily["time"][i],
            "condition": WEATHER_CODES.get(daily["weather_code"][i], "Unknown"),
            "max_c": daily["temperature_2m_max"][i],
            "min_c": daily["temperature_2m_min"][i],
        }
        for i in range(len(daily["time"]))
    ]
    return {
        "place": place,
        "current": {
            "temperature_c": current["temperature_2m"],
            "condition": WEATHER_CODES.get(current["weather_code"], "Unknown"),
            "wind_kmh": current["wind_speed_10m"],
            "humidity_pct": current["relative_humidity_2m"],
        },
        "forecast": forecast,
    }


def format_report(report, source):
    """Render a report dict as human-readable text."""
    cur = report["current"]
    lines = [
        f"Weather for {report['place']}  (source: {source})",
        f"  Current: {cur['temperature_c']}°C, {cur['condition']}",
        f"  Wind: {cur['wind_kmh']} km/h   Humidity: {cur['humidity_pct']}%",
        "  3-day forecast:",
    ]
    for day in report["forecast"]:
        lines.append(
            f"    {day['date']}: {day['condition']}, "
            f"{day['min_c']}°C - {day['max_c']}°C"
        )
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Current weather + 3-day forecast for a city (Open-Meteo, no API key)."
    )
    parser.add_argument("city", help='City name, e.g. "Bengaluru"')
    parser.add_argument(
        "--cache-db", default=DEFAULT_CACHE_DB,
        help="SQLite cache file (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    try:
        report, source = get_weather(args.city, db_path=args.cache_db)
    except WeatherError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(format_report(report, source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
