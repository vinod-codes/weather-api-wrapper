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

