# weather-api-wrapper

A small command-line weather service that wraps the **Open-Meteo** APIs (geocoding + forecast — no API key needed) and caches results in SQLite so repeat queries are fast and don't hammer the API.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE) ![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB) ![Stdlib only](https://img.shields.io/badge/deps-stdlib%20only-brightgreen) ![Tests: 9 passing](https://img.shields.io/badge/tests-9%20passing-brightgreen)

```text
$ python3 weather.py "Bengaluru"
[cache miss] fetching live data for 'Bengaluru'...
Weather for Bengaluru, Karnataka, India  (source: live)
  Current: 23.4°C, Overcast
  Wind: 15.4 km/h   Humidity: 65%
  3-day forecast:
    2026-12-03: Overcast, 18.2°C - 28.3°C
    2026-12-04: Overcast, 17.9°C - 28.2°C
    2026-12-05: Overcast, 17.8°C - 30.2°C

$ python3 weather.py "Bengaluru"
[cache hit] 'Bengaluru' served from cache (0s old, TTL 600s)
Weather for Bengaluru, Karnataka, India  (source: cache)
  Current: 23.4°C, Overcast
```

## What it is

Every weather lookup is two HTTP calls (city → coordinates, coordinates → forecast). Without caching, a dashboard or script that asks for the same city every minute makes 120 calls an hour for data that barely changes. This wrapper caches each city's result for 10 minutes, logs cache hits vs misses so you can see it working, and degrades gracefully: if the API is down it serves the last cached result instead of crashing, and an unknown city gets a clear error message instead of a stack trace.

## Quick start

Python 3.12, standard library only — nothing to install. Needs network access to the Open-Meteo API (no key required).

```bash
python3 weather.py "Bengaluru"
python3 weather.py "New York" --cache-db /tmp/my_cache.db   # custom cache file
```

The default cache file is `~/.cache/weather-api-wrapper/weather_cache.db`.

## Features

| Feature | What it does |
| ------- | ------------ |
| Geocoding | `geocode_city()` resolves a city name to coordinates + display name via Open-Meteo |
| Forecast | `fetch_weather()` returns current conditions + 3-day daily forecast |
| Cache-first | Fresh cache (< 10 min TTL) is served with no HTTP calls at all |
| Stale fallback | Live lookup fails + cache exists → the stale result is served with a warning |
| Clear errors | Unknown city → "Could not find a city named …"; API down + no cache → "Could not reach the weather service" |
| Readable report | `format_report()` renders current conditions, wind, humidity, and the 3-day forecast as text |
| WMO codes | A 28-entry table translates API weather codes to plain English (`0` → "Clear sky", `61` → "Slight rain", …); unknown codes render as "Unknown" |

## Example session

Run on 3 Dec 2026, live against the real Open-Meteo API. The first run is a cache miss (two HTTP calls); the second run, seconds later, is served from the cache with no HTTP calls at all. (Live temperatures change by the hour — the numbers below are from that run.)

```text
$ python3 weather.py "Bengaluru"
[cache miss] fetching live data for 'Bengaluru'...
Weather for Bengaluru, Karnataka, India  (source: live)
  Current: 23.4°C, Overcast
  Wind: 15.4 km/h   Humidity: 65%
  3-day forecast:
    2026-12-03: Overcast, 18.2°C - 28.3°C
    2026-12-04: Overcast, 17.9°C - 28.2°C
    2026-12-05: Overcast, 17.8°C - 30.2°C

$ python3 weather.py "Nowheretownxyz"
[cache miss] fetching live data for 'Nowheretownxyz'...
Error: Could not find a city named 'Nowheretownxyz'. Check the spelling and try again.
```

## How it works

```text
weather.py
├── geocode_city()   -- Open-Meteo geocoding API: name -> lat/lon
├── fetch_weather()  -- Open-Meteo forecast API: current + 3-day daily
├── cache_get/put()  -- SQLite table weather_cache (city, payload, fetched_at)
├── get_weather()    -- cache-first lookup:
│                        fresh cache (< 10 min)  -> return it ("cache")
│                        stale/missing cache     -> fetch live ("live")
│                        live fails + cache exists -> serve stale ("stale-cache")
│                        live fails + no cache   -> clear WeatherError
└── format_report()  -- renders the report as text
```

## Tech stack

| Layer | Technology | Why |
| ----- | ---------- | --- |
| HTTP | `urllib` (stdlib) | No API key handling needed here, no extra dependency |
| Cache | `sqlite3` (stdlib) | One table, TTL-checked on read |
| CLI | `argparse` (stdlib) | City argument + `--cache-db` option |
| Tests | `unittest` + `unittest.mock` | Fake `urlopen` returns canned Open-Meteo JSON |

## Project structure

```text
weather-api-wrapper/
├── weather.py          # geocoding, forecast, cache, report, CLI
└── test_weather.py     # 9 tests (all HTTP mocked)
```

## Testing

```bash
python3 -m unittest test_weather -v
```

9 tests, all passing (verified 3 Dec 2026, `Ran 9 tests in 0.074s — OK`). All HTTP is mocked, so tests run offline. They cover: geocoding resolves a city to coordinates + display name; unknown city raises a clear error; **cache hit avoids a second HTTP call** — `urlopen` is called exactly twice (geocode + forecast) for two queries of the same city; TTL expiry triggers a refetch (entry back-dated past 600 s); API down + stale cache → stale data served with a warning; API down + no cache → clear error.

## Limits

- Needs network access to Open-Meteo — with no network and no cache, it fails with a clear error instead of data.
- The cache is a per-machine file; two machines do not share it.
- The forecast is 3 days and the report shows one line per day; there is no hourly breakdown.
- Runs locally only — it is not deployed anywhere.

## Contributing

A personal project by Vinod Guruswamy. Issues and suggestions are welcome.

## License

MIT — see [LICENSE](LICENSE).
