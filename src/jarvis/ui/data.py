"""Pure data shaping for the dashboard: request stats, weather."""
from __future__ import annotations

import time
from collections import Counter
from typing import Awaitable, Callable

WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
       51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
       71: "Light snow", 73: "Snow", 75: "Heavy snow", 80: "Showers", 81: "Showers", 82: "Heavy showers",
       95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm"}


def request_stats(records: list[dict], recent: int = 20, points: int = 30) -> dict:
    mix = Counter(r.get("tier") for r in records if r.get("tier"))
    latency = [{"ts": r.get("ts"), "ms": r["first_audio_ms"], "tier": r.get("tier")}
               for r in records if r.get("first_audio_ms")][-points:]
    return {"tier_mix": dict(mix), "latency": latency, "recent": list(reversed(records[-recent:]))}


def parse_open_meteo(data: dict, label: str) -> dict:
    cur = data.get("current", {})
    hourly = data.get("hourly", {})
    hours = [{"hour": t[11:16], "temp": v} for t, v in zip(hourly.get("time", []), hourly.get("temperature_2m", []))]
    return {"label": label, "temp_c": cur.get("temperature_2m"), "humidity": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"), "code": cur.get("weather_code"),
            "condition": WMO.get(cur.get("weather_code"), "—"), "hourly": hours[:12], "updated_at": time.time()}


def open_meteo_url(lat: float, lon: float) -> str:
    return ("https://api.open-meteo.com/v1/forecast?latitude={:.4f}&longitude={:.4f}"
            "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
            "&hourly=temperature_2m&forecast_hours=12&timezone=auto").format(lat, lon)


class WeatherCache:
    def __init__(self, fetch: Callable[[], Awaitable[dict]], ttl: float = 900) -> None:
        self.fetch, self.ttl = fetch, ttl
        self.value: dict | None = None
        self.fetched_at = 0.0

    async def get(self) -> dict | None:
        if self.value is None or time.time() - self.fetched_at >= self.ttl:
            try:
                self.value = await self.fetch()
                self.fetched_at = time.time()
            except Exception:
                self.fetched_at = time.time() - self.ttl + 60  # retry in a minute, keep last good value
        return self.value
