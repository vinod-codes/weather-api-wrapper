"""Tests for weather.py -- run with:  python3 -m unittest test_weather -v

All HTTP is mocked (unittest.mock patches urllib.request.urlopen), so the
tests never touch the network and run the same offline as online.
"""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

import weather

# Fake responses shaped exactly like the real Open-Meteo APIs return.
GEOCODE_BENGALURU = {
    "results": [{
        "name": "Bengaluru",
        "latitude": 12.97194,
        "longitude": 77.59369,
        "admin1": "Karnataka",
        "country": "India",
    }]
}
GEOCODE_UNKNOWN = {"results": []}

FORECAST_BENGALURU = {
    "current": {
        "temperature_2m": 24.5,
        "relative_humidity_2m": 68,
        "weather_code": 2,
        "wind_speed_10m": 11.2,
    },
    "daily": {
        "time": ["2026-12-03", "2026-12-04", "2026-12-05"],
        "weather_code": [2, 61, 0],
        "temperature_2m_max": [29.1, 28.0, 30.2],
        "temperature_2m_min": [19.4, 18.9, 19.8],
    },
}


class _FakeResponse:
    """Minimal stand-in for the object urllib.request.urlopen returns."""

    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen_factory():
    """Return a mock urlopen that answers geocode + forecast calls."""
    def fake_urlopen(request, timeout=10):
        url = request.full_url
        if "geocoding-api.open-meteo.com" in url:
            if "Bengaluru" in url:
                return _FakeResponse(GEOCODE_BENGALURU)
            return _FakeResponse(GEOCODE_UNKNOWN)
        if "api.open-meteo.com" in url:
            return _FakeResponse(FORECAST_BENGALURU)
        raise AssertionError(f"unexpected URL in test: {url}")
    return fake_urlopen


class WeatherTestCase(unittest.TestCase):
    def setUp(self):
        # A fresh temp cache DB per test, deleted afterwards.
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.unlink(self.db_path)
        self.addCleanup(lambda: os.path.exists(self.db_path) and os.unlink(self.db_path))

    def _patched(self):
        """Context manager patching urlopen with the fake API."""
        return mock.patch(
            "weather.urllib.request.urlopen",
            side_effect=_fake_urlopen_factory(),
        )

    def test_geocode_resolves_city(self):
        with self._patched():
            lat, lon, place = weather.geocode_city("Bengaluru")
        self.assertAlmostEqual(lat, 12.97194)
        self.assertAlmostEqual(lon, 77.59369)
        self.assertEqual(place, "Bengaluru, Karnataka, India")

    def test_unknown_city_raises_clear_error(self):
        with self._patched():
            with self.assertRaises(weather.WeatherError) as ctx:
                weather.geocode_city("Nowheretownxyz")
        self.assertIn("Could not find a city named 'Nowheretownxyz'", str(ctx.exception))

    def test_report_shape(self):
        with self._patched():
            report, source = weather.get_weather("Bengaluru", db_path=self.db_path)
        self.assertEqual(source, "live")
        self.assertEqual(report["place"], "Bengaluru, Karnataka, India")
        self.assertEqual(report["current"]["temperature_c"], 24.5)
        self.assertEqual(report["current"]["condition"], "Partly cloudy")  # code 2
        self.assertEqual(report["current"]["humidity_pct"], 68)
        self.assertEqual(len(report["forecast"]), 3)
        self.assertEqual(report["forecast"][0]["date"], "2026-12-03")
        self.assertEqual(report["forecast"][1]["condition"], "Slight rain")  # code 61

    def test_cache_hit_avoids_second_http_call(self):
        """Two queries for the same city -> the HTTP layer is hit once."""
        with self._patched() as urlopen_mock:
            weather.get_weather("Bengaluru", db_path=self.db_path)
            weather.get_weather("Bengaluru", db_path=self.db_path)
            # One geocode call + one forecast call on the first query, none on the second.
            self.assertEqual(urlopen_mock.call_count, 2)

    def test_cache_hit_returns_same_data(self):
        with self._patched():
            first, _ = weather.get_weather("Bengaluru", db_path=self.db_path)
            second, source = weather.get_weather("Bengaluru", db_path=self.db_path)
        self.assertEqual(source, "cache")
        self.assertEqual(first, second)

    def test_ttl_expiry_triggers_refetch(self):
        """A cache entry older than the TTL must be refetched, not reused."""
        with self._patched() as urlopen_mock:
            weather.get_weather("Bengaluru", db_path=self.db_path)
            # Age the cached row past the TTL by back-dating fetched_at.
            import sqlite3
            conn = sqlite3.connect(self.db_path)
            conn.execute(
                "UPDATE weather_cache SET fetched_at = ?",
                (time.time() - weather.CACHE_TTL_SECONDS - 60,),
            )
            conn.commit()
            conn.close()
            urlopen_mock.reset_mock()
            _, source = weather.get_weather("Bengaluru", db_path=self.db_path)
        self.assertEqual(source, "live")
        self.assertEqual(urlopen_mock.call_count, 2)  # geocode + forecast again

    def test_api_down_serves_stale_cache(self):
        """If the API is unreachable but a (stale) cache entry exists, serve it."""
        with self._patched():
            weather.get_weather("Bengaluru", db_path=self.db_path)
        # Age the entry past the TTL, then make every HTTP call fail.
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "UPDATE weather_cache SET fetched_at = ?",
            (time.time() - weather.CACHE_TTL_SECONDS - 60,),
        )
        conn.commit()
        conn.close()
        import urllib.error
        with mock.patch(
            "weather.urllib.request.urlopen",
            side_effect=urllib.error.URLError("network down"),
        ):
            report, source = weather.get_weather("Bengaluru", db_path=self.db_path)
        self.assertEqual(source, "stale-cache")
        self.assertEqual(report["current"]["temperature_c"], 24.5)

    def test_api_down_no_cache_raises_clear_error(self):
        import urllib.error
        with mock.patch(
            "weather.urllib.request.urlopen",
            side_effect=urllib.error.URLError("network down"),
        ):
            with self.assertRaises(weather.WeatherError) as ctx:
                weather.get_weather("Bengaluru", db_path=self.db_path)
        self.assertIn("Could not reach the weather service", str(ctx.exception))

    def test_format_report(self):
        report = {
            "place": "Bengaluru, Karnataka, India",
            "current": {"temperature_c": 24.5, "condition": "Partly cloudy",
                        "wind_kmh": 11.2, "humidity_pct": 68},
            "forecast": [{"date": "2026-12-03", "condition": "Partly cloudy",
                          "max_c": 29.1, "min_c": 19.4}],
        }
        text = weather.format_report(report, "live")
        self.assertIn("Bengaluru", text)
        self.assertIn("24.5°C", text)
        self.assertIn("Humidity: 68%", text)
        self.assertIn("2026-12-03", text)


if __name__ == "__main__":
    unittest.main()
