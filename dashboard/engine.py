"""Calculate time-tagged dashboard snapshots. No GPIO and no browser-side orbit model."""

import logging
from datetime import datetime, timedelta, timezone
from math import ceil

import numpy as np
import requests
from skyfield.api import load, wgs84

from orbit import parse_iss, predict_passes
from simulator import HERE as SAMPLE_DIR
from visibility import viewing_windows

log = logging.getLogger(__name__)
DAY = timedelta(days=1)
# This sits just before the high UK pass in the simulator's historical record.
REPLAY_TIME = datetime(2024, 5, 8, 1, 42, 55, tzinfo=timezone.utc)


def replay_satellite():
    csv = (SAMPLE_DIR / "iss-2024.csv").read_text(encoding="utf-8")
    return parse_iss(csv, load.timescale(builtin=True), REPLAY_TIME)


def weather(config):
    """Opt-in, non-commercial hourly forecasts. Only send approximate coordinates."""
    try:
        response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": round(config.latitude, 1),
                "longitude": round(config.longitude, 1),
                "hourly": "cloud_cover",
                "timeformat": "unixtime",
                "forecast_days": 8,
            },
            timeout=8,
            allow_redirects=False,
        )
        response.raise_for_status()
        rows = response.json()["hourly"]
        return {
            int(t): int(c)
            for t, c in zip(rows["time"], rows["cloud_cover"], strict=True)
            if type(c) in (int, float) and 0 <= c <= 100
        }
    except (
        requests.RequestException,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ) as exc:
        log.warning("Cloud forecast unavailable: %s", exc)
        return {}


def samples(sat, observer, eph, start, stop, step):
    """Uniform UTC samples. Geodetic ground point, inertial speed and local pointing."""
    offsets = np.arange(0, stop - start + step, step)
    t0 = datetime.fromtimestamp(start, timezone.utc)
    t = sat.epoch.ts.from_datetime(t0) + offsets / 86400
    position = sat.at(t)
    lat, lon = wgs84.latlon_of(position)
    height = wgs84.height_of(position)
    alt, az, distance = (sat - observer).at(t).altaz()
    columns = (
        lat.degrees,
        lon.degrees,
        height.km,
        position.speed().km_per_s,
        distance.km,
        alt.degrees,
        az.degrees,
        position.is_sunlit(eph).astype(int),
    )
    if not np.isfinite(columns).all():
        raise ValueError("Orbit propagation failed for the requested dates")
    rows = zip(
        *(np.round(c, n).tolist() for c, n in zip(columns, [4, 4, 2, 4, 1, 3, 3, 0]))
    )
    return {"start": start, "step": step, "rows": list(rows)}


def describe(p, windows, sat, observer, eph, clouds):
    rise, peak, end = [ceil(t.timestamp()) for t in (p.rise, p.peak, p.end)]
    spans = [
        [ceil(w.rise.timestamp()), ceil(w.end.timestamp())]
        for w in windows
        if p.rise <= w.rise < p.end
    ]
    # The full orbit supplies the map. A denser trace resolves fast zenith crossings.
    ground = samples(sat, observer, eph, rise - 2850, end + 2850, 20)
    ground["rows"] = [row[:2] for row in ground["rows"]]
    return {
        "rise": rise,
        "peak": peak,
        "end": end,
        "max": round(float(p.elevation), 1),
        "az": [round(float(p.start_az)), round(float(p.end_az))],
        "windows": spans,
        "cloud": clouds.get(round(peak / 3600) * 3600),
        "track": ground,
        "sky": samples(sat, observer, eph, rise, end, 1),
    }


def snapshot(sat, eph, config, now, *, replay=False, clouds=None):
    observer = wgs84.latlon(config.latitude, config.longitude, config.altitude_m)
    start = now - DAY
    passes = predict_passes(
        sat, observer, start, config.min_peak_deg, lookahead=8 * DAY
    )
    windows = viewing_windows(sat, observer, passes, eph, config)
    stamp = int(now.timestamp())
    # Enough data for the browser to move the orbit for 30 minutes between updates.
    current = samples(sat, observer, eph, stamp - 2880, stamp + 4800, 10)
    return {
        "now": stamp,
        "epoch": int(sat.epoch.utc_datetime().timestamp()),
        "replay": replay,
        "zone": config.timezone.key,
        "location": [round(config.latitude, 3), round(config.longitude, 3)],
        "minPeak": config.min_peak_deg,
        "clouds": clouds is not None,
        "track": current,
        "passes": [
            describe(p, windows, sat, observer, eph, clouds or {}) for p in passes
        ],
    }
