"""Local configuration, validated before any GPIO pins are touched."""

import tomllib
from dataclasses import dataclass, fields
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True)
class Settings:
    latitude: float = 51.76
    longitude: float = -0.23
    altitude_m: float = 55
    timezone: ZoneInfo = ZoneInfo("Europe/London")
    mode: str = "hybrid"
    min_peak_deg: float = 20
    horizon_deg: float = 10
    max_sun_deg: float = -6
    min_visible_seconds: int = 60
    sound: bool = True
    quiet_start: time = time(22)
    quiet_end: time = time(8)
    alerts_minutes: tuple[int, ...] = (10, 1, 0)

    def muted(self, now):
        if not self.sound:
            return True
        local = now.astimezone(self.timezone).time()
        start, end = self.quiet_start, self.quiet_end
        if start > end:
            return local >= start or local < end
        return start <= local < end


def read_settings(path=Path(__file__).with_name("config.toml")):
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return Settings()

    unknown = set(data) - {f.name for f in fields(Settings)}
    if unknown:
        raise ValueError(f"Unknown settings: {sorted(unknown)}")
    for key, low, high in (
        ("latitude", -90, 90),
        ("longitude", -180, 180),
        ("altitude_m", -500, 9000),
        ("min_peak_deg", 0, 90),
        ("horizon_deg", 0, 90),
        ("max_sun_deg", -90, 90),
        ("min_visible_seconds", 1, 900),
    ):
        if key in data:
            value = data[key]
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}")
    if "min_visible_seconds" in data and type(data["min_visible_seconds"]) is not int:
        raise ValueError("min_visible_seconds must be an integer")
    if data.get("mode", "hybrid") not in ("orbital", "visual", "hybrid"):
        raise ValueError("mode must be orbital, visual or hybrid")
    if not isinstance(data.get("sound", True), bool):
        raise ValueError("sound must be true or false")
    if "alerts_minutes" in data:
        values = data["alerts_minutes"]
        if not isinstance(values, list) or any(
            type(n) is not int or not 0 <= n <= 60 for n in values
        ):
            raise ValueError("alerts_minutes must be an array of integers from 0 to 60")
        data["alerts_minutes"] = tuple(sorted(set(values), reverse=True))
    for key in ("quiet_start", "quiet_end"):
        if key in data:
            try:
                value = data[key]
                if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
                    raise ValueError
                data[key] = time.fromisoformat(value)
            except ValueError:
                raise ValueError(f'{key} must be a quoted time like "22:00"') from None
    if "timezone" in data:
        try:
            data["timezone"] = ZoneInfo(data["timezone"])
        except (TypeError, ValueError, ZoneInfoNotFoundError):
            raise ValueError("Use an IANA timezone such as Europe/London") from None
    return Settings(**data)
