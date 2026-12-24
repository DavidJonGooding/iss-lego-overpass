"""Build a portable desktop replay using the tracker itself as the hardware driver."""

import argparse
import json
import webbrowser
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from math import ceil
from pathlib import Path

import numpy as np
from skyfield.api import load, wgs84

from iss_tracker import (
    AMBER,
    GREEN,
    RED,
    Alerts,
    Forecast,
    display_lines,
    leds,
    targets,
)
from orbit import parse_iss, predict_passes
from settings import Settings, read_settings
from visibility import load_ephemeris, viewing_windows

HERE = Path(__file__).parent
EPOCH = datetime(2024, 5, 6, 20, tzinfo=timezone.utc)
MODES = ("hybrid", "visual", "orbital")
PINS = (*RED, *AMBER, *GREEN)


def historical_forecast(config):
    """The May 2024 Skyfield example is also the regression suite's reference orbit."""
    ts = load.timescale(builtin=True)
    satellite = parse_iss((HERE / "iss-2024.csv").read_text(), ts, EPOCH)
    observer = wgs84.latlon(config.latitude, config.longitude, config.altitude_m)
    passes = predict_passes(satellite, observer, EPOCH, config.min_peak_deg)
    if not passes:
        raise ValueError("No qualifying passes at this location in the 48 h sample")
    eph = load_ephemeris()
    try:
        windows = viewing_windows(satellite, observer, passes, eph, config)
    finally:
        eph.close()
    return Forecast(passes, windows, satellite, EPOCH + timedelta(days=7)), observer


def panel_stream(schedule, config, start, length, positions):
    """Store only changes. A half-second frame preserves the final minute's flash."""
    frames, cues = [], []
    alerts = Alerts()
    preview = replace(config, quiet_end=config.quiet_start, sound=True)
    last = None
    for second in range(length + 1):
        now = start + timedelta(seconds=second)
        state, p, target = targets(schedule, now, config.mode)
        live = positions[second][:2] if state == "OVERHEAD" else None
        lines = display_lines(state, p, target, now, config, live)
        cue = alerts.due(target, now, preview)
        if cue is not None:
            cues.append([second, cue, not config.muted(now)])
        blink = state == "UPCOMING" and (p.rise - now).total_seconds() <= 60
        for fraction in (0, 0.5) if blink else (0,):
            at = now + timedelta(seconds=fraction)
            mask = sum(1 << PINS.index(pin) for pin in leds(state, p, at))
            frame = (state, mask, *lines)
            if frame != last:
                frames.append([second + fraction, *frame])
                last = frame
    return {"frames": frames, "cues": cues}


def replay(schedule, observer, index, config):
    p = schedule.passes[index]
    start = p.rise.replace(microsecond=0) - timedelta(minutes=61)
    end = p.end + timedelta(seconds=45)

    def offset(t):
        # Enter and leave an interval on the first one-second sample inside
        # or beyond it, matching the Pi's display loop and button shortcuts.
        return ceil((t - start).total_seconds())

    length = int(offset(end))
    satellite = schedule.satellite
    ts = satellite.epoch.ts
    first = offset(p.rise)
    times = ts.from_datetime(start) + np.arange(first, length + 1) / 86400
    alt, az, distance = (satellite - observer).at(times).altaz()
    positions = list(zip(alt.degrees, az.degrees, distance.km))
    samples = dict(enumerate(positions, first))
    windows = [
        [offset(w.rise), offset(w.end)]
        for w in schedule.windows
        if w.rise >= p.rise and w.end <= p.end
    ]
    return {
        "start": int(start.timestamp()),
        "length": length,
        "rise": offset(p.rise),
        "peak": round((p.peak - start).total_seconds()),
        "end": offset(p.end),
        "max": round(float(p.elevation), 1),
        "windows": windows,
        "track": [[round(a, 2), round(b, 2), round(c)] for a, b, c in positions],
        "modes": {
            mode: panel_stream(
                schedule, replace(config, mode=mode), start, length, samples
            )
            for mode in MODES
        },
    }


def build(config, speed=None, demo=False):
    schedule, observer = historical_forecast(config)
    scenes = [
        replay(schedule, observer, i, config) for i in range(len(schedule.passes))
    ]
    data = {
        "scenes": scenes,
        "zone": config.timezone.key,
        "mode": config.mode,
        "pins": PINS,
        "speed": speed,
        "demo": demo,
        "quiet": f"{config.quiet_start:%H:%M}–{config.quiet_end:%H:%M}",
        "sound": config.sound,
    }
    template = (HERE / "index.html").read_text(encoding="utf-8")
    for name in ("style.css", "station.svg", "player.js"):
        template = template.replace(
            "<!-- " + name + " -->", (HERE / name).read_text(encoding="utf-8")
        )
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    return template.replace("<!-- replay -->", payload)


def launch(argv=None):
    parser = argparse.ArgumentParser(
        description="Replay the ISS tracker offline in your browser."
    )
    parser.add_argument(
        "--config", type=Path, help="Use a local tracker configuration for this replay"
    )
    parser.add_argument("--output", type=Path, default=Path("ISS-Simulator.html"))
    parser.add_argument(
        "--no-open", action="store_true", help="Only build the portable HTML"
    )
    playback = parser.add_mutually_exclusive_group()
    playback.add_argument(
        "--demo", action="store_true", help="Play a 30-second demonstration"
    )
    playback.add_argument(
        "--speed",
        type=int,
        choices=(1, 10, 60, 300, 600),
        help="Start at this time scale",
    )
    args = parser.parse_args(argv)
    if args.config and not args.config.is_file():
        parser.error(f"Missing configuration: {args.config}")
    if args.output.suffix.lower() != ".html" or args.output.resolve().is_relative_to(
        HERE
    ):
        parser.error("Choose an .html output outside the simulator source directory")
    try:
        config = read_settings(args.config) if args.config else Settings()
        html = build(config, args.speed, args.demo)
        args.output.write_text(html, encoding="utf-8")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Open {args.output.resolve()} in your browser")
    if not args.no_open:
        webbrowser.open(args.output.resolve().as_uri())
