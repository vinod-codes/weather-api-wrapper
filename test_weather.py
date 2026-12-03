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
