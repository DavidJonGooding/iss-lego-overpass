"""Predict continuous observing windows, including partial eclipses."""

from datetime import timedelta
from importlib.resources import files

import numpy as np
from skyfield.api import load_file

from orbit import Pass


def load_ephemeris():
    # Only open DE421. The package also ships an unrelated IERS file, but
    # OrbitSource uses Skyfield's built-in timescale instead of that file.
    path = files("skyfield_data").joinpath("data", "de421.bsp")
    return load_file(str(path))


def intervals(mask):
    """Return [start, stop) indices without joining separated visible segments."""
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return zip(edges[::2], edges[1::2])


def viewing_windows(satellite, observer, passes, eph, config):
    """Sample full passes, even at mid-pass startup. Retain the original duration."""
    ts = satellite.epoch.ts
    site = eph["earth"] + observer
    windows = []
    for p in passes:
        # One-second sampling bounds the timing resolution without network calls.
        offsets = np.arange(0, (p.end - p.rise).total_seconds())
        times = ts.from_datetime(p.rise) + offsets / 86400
        elevation, azimuth, _ = (satellite - observer).at(times).altaz()
        sun = site.at(times).observe(eph["sun"]).apparent().altaz()[0]
        eligible = (
            (elevation.degrees >= config.horizon_deg)
            & (sun.degrees <= config.max_sun_deg)
            & satellite.at(times).is_sunlit(eph)
        )
        for start, stop in intervals(eligible):
            rise = p.rise + timedelta(seconds=int(start))
            end = min(p.end, p.rise + timedelta(seconds=int(stop)))
            if (end - rise).total_seconds() < config.min_visible_seconds:
                continue
            peak = start + np.argmax(elevation.degrees[start:stop])
            windows.append(
                Pass(
                    rise,
                    p.rise + timedelta(seconds=int(peak)),
                    end,
                    elevation.degrees[peak],
                    azimuth.degrees[start],
                    azimuth.degrees[stop - 1],
                )
            )
    return windows
