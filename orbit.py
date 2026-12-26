"""ISS orbital data and geometric passes. All times are timezone-aware UTC."""

import csv
import io
import logging
import math
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from skyfield.api import EarthSatellite, load

log = logging.getLogger(__name__)
URL = "https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=CSV"
CACHE = Path.home() / ".cache" / "iss-tracker" / "iss.csv"
REFRESH = timedelta(hours=6)
MAX_AGE = timedelta(days=7)
LOOKAHEAD = timedelta(hours=48)
MARGIN = timedelta(minutes=15)
DATA_ERRORS = (ValueError, KeyError, IndexError, TypeError, OverflowError, csv.Error)


def parse_iss(text, ts, now):
    """Require one plausible, recent ISS record and a usable SGP4 solution."""
    rows = csv.DictReader(io.StringIO(text), strict=True)
    (row,) = rows
    if None in row or None in row.values() or row.get("NORAD_CAT_ID") != "25544":
        raise ValueError("Expected one complete record for NORAD 25544")
    if not (
        14 < float(row["MEAN_MOTION"]) < 17
        and 50 < float(row["INCLINATION"]) < 53
        and 0 <= float(row["ECCENTRICITY"]) < 0.05
    ):
        raise ValueError("Implausible ISS orbit")
    for key in (
        "RA_OF_ASC_NODE",
        "ARG_OF_PERICENTER",
        "MEAN_ANOMALY",
        "BSTAR",
        "MEAN_MOTION_DOT",
        "MEAN_MOTION_DDOT",
    ):
        if not math.isfinite(float(row[key])):
            raise ValueError(f"Invalid {key}")
    satellite = EarthSatellite.from_omm(ts, row)
    age = now - satellite.epoch.utc_datetime()
    if not -timedelta(days=1) <= age < MAX_AGE:
        raise ValueError(f"Unusable orbital epoch (age {age}). Check the Pi clock.")
    for when in (now, now + LOOKAHEAD):
        position = satellite.at(ts.from_datetime(when))
        if position.message or not 6500 < position.distance().km < 7500:
            raise ValueError("Cannot propagate a plausible ISS position")
    return satellite


def save_cache(path, text):
    """A failed or interrupted write must leave the previous file intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    )
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class OrbitSource:
    def __init__(self, now, path=CACHE):
        self.path = path
        self.ts = load.timescale(builtin=True)
        self.satellite = None
        self.next_download = now
        try:
            self.satellite = parse_iss(path.read_text(encoding="utf-8"), self.ts, now)
            saved = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            if saved <= now:
                self.next_download = min(saved + REFRESH, self.expiry)
            log.info("Loaded ISS cache, epoch %s", self.satellite.epoch.utc_iso())
        except FileNotFoundError:
            pass
        except (OSError, *DATA_ERRORS) as exc:
            log.warning("Ignoring invalid ISS cache: %s", exc)

    @property
    def expiry(self):
        return self.satellite.epoch.utc_datetime() + MAX_AGE

    def refresh(self, now):
        """Keep the last good orbit on failure. None means no usable data."""
        if self.next_download is not None and now >= self.next_download:
            self._download(now)
        if self.satellite is not None and now < self.expiry:
            return self.satellite
        return None

    def _download(self, now):
        self.next_download = now + REFRESH
        try:
            response = requests.get(URL, timeout=10, allow_redirects=False)
        except requests.RequestException as exc:
            log.warning("CelesTrak connection failed: %s", exc)
            self.next_download = now + timedelta(minutes=5)
            return

        if response.status_code != 200:
            # Avoid repeatedly requesting a blocked or obsolete URL.
            self.next_download = None
            log.error(
                "CelesTrak HTTP %s. Downloads paused until restart. Check %s",
                response.status_code,
                URL,
            )
            return
        try:
            candidate = parse_iss(response.text, self.ts, now)
        except DATA_ERRORS as exc:
            log.error("Rejected CelesTrak data: %s", exc)
            return
        if self.satellite is not None and candidate.epoch < self.satellite.epoch:
            log.warning("Ignoring older orbital elements")
            return
        self.satellite = candidate
        log.info("ISS data updated, epoch %s", candidate.epoch.utc_iso())
        try:
            save_cache(self.path, response.text)
        except OSError as exc:
            log.warning("Could not save ISS cache: %s", exc)


@dataclass(frozen=True)
class Pass:
    rise: datetime
    peak: datetime
    end: datetime
    elevation: float
    start_az: float
    end_az: float


def predict_passes(satellite, observer, now, min_elevation, *, lookahead=LOOKAHEAD):
    """Include an active pass and complete any rise just inside the far edge."""
    ts = satellite.epoch.ts
    times, events = satellite.find_events(
        observer,
        ts.from_datetime(now - MARGIN),
        ts.from_datetime(now + lookahead + MARGIN),
        altitude_degrees=0.0,
    )
    passes = []
    difference = satellite - observer
    rise = peak = None
    for t, event in zip(times, events):
        if event == 0:
            rise = t.utc_datetime()
            peak = None
            elevation = -90.0
        elif event == 1 and rise is not None:
            altitude = difference.at(t).altaz()[0].degrees
            if altitude > elevation:
                peak, elevation = t.utc_datetime(), altitude
        elif event == 2 and rise is not None:
            end = t.utc_datetime()
            if (
                peak is not None
                and elevation >= min_elevation
                and now < end
                and rise < now + lookahead
            ):
                edges = ts.from_datetimes([rise, end])
                az = difference.at(edges).altaz()[1].degrees
                passes.append(Pass(rise, peak, end, elevation, az[0], az[1]))
            rise = None
    return passes
