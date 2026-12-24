#!/usr/bin/env python3
"""Drive the LEGO ISS tracker. Keep UTC internally and convert for the user."""

import logging
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil

from skyfield.api import wgs84

from orbit import OrbitSource, Pass, predict_passes
from settings import read_settings
from visibility import load_ephemeris, viewing_windows

log = logging.getLogger(__name__)

# BCM numbering, left to right as viewed on the display.
RED = (17, 27, 22)
AMBER = (5, 6, 13)
GREEN = (19, 26, 21)
PIN_BUZZ = 18
DIRECTIONS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()


def compass(azimuth):
    return DIRECTIONS[int((azimuth + 11.25) // 22.5) % 16]


def select_pass(passes, now):
    """None denotes missing data. An empty list is a valid prediction."""
    if passes is None:
        return "UNAVAILABLE", None
    for p in passes:
        if p.end <= now:
            continue
        if p.rise <= now:
            return "OVERHEAD", p
        if (p.rise - now).total_seconds() <= 3600:
            return "UPCOMING", p
        return "IDLE", p
    return "IDLE", None


def duration(delta):
    minutes, seconds = divmod(max(0, int(delta.total_seconds())), 60)
    return f"{minutes}m{seconds:02d}s"


def leds(state, p, now):
    if state == "UNAVAILABLE":
        return (RED[1],)
    if state == "IDLE":
        return RED
    if state == "UPCOMING":
        seconds = (p.rise - now).total_seconds()
        if seconds <= 60:
            return AMBER if int(now.timestamp() * 2) % 2 == 0 else ()
        if seconds <= 600:
            return AMBER
        return AMBER[:2] if seconds <= 1800 else AMBER[:1]
    # Leave all three on around the peak, including peaks at a window boundary.
    if now < p.rise + (p.peak - p.rise) / 2:
        return GREEN[:1]
    if now >= p.peak + (p.end - p.peak) / 2:
        return GREEN[-1:]
    return GREEN


class Alerts:
    """Consume each cue once, even if muted or the predicted start moves slightly."""

    def __init__(self):
        self.sent = {}

    def due(self, target, now, config):
        if target is None:
            return None
        for minutes in config.alerts_minutes:
            due = target.rise - timedelta(minutes=minutes)
            if not 0 <= (now - due).total_seconds() < 15:
                continue
            previous = self.sent.get(minutes)
            if previous and abs(previous - target.rise) < timedelta(minutes=5):
                continue
            self.sent[minutes] = target.rise
            if not config.muted(now):
                return minutes
        return None


@dataclass
class Forecast:
    passes: list[Pass]
    windows: list[Pass]
    satellite: object
    expiry: datetime


def forecast(source, observer, eph, config):
    """Run network requests and prediction off the display thread."""
    now = datetime.now(timezone.utc)
    satellite = source.refresh(now)
    refresh = now + timedelta(hours=1)
    if source.next_download is not None:
        refresh = min(refresh, source.next_download)
    if satellite is None:
        log.error("No usable ISS data")
        return None, refresh
    passes = predict_passes(satellite, observer, now, config.min_peak_deg)
    if config.mode == "orbital":
        windows = []
        log.info("%d qualifying passes", len(passes))
    else:
        windows = viewing_windows(satellite, observer, passes, eph, config)
        log.info("%d passes, %d viewing windows", len(passes), len(windows))
    return Forecast(passes, windows, satellite, source.expiry), min(
        refresh, source.expiry
    )


def targets(schedule, now, mode):
    """Return display state, display interval and independent buzzer interval."""
    if schedule is None or now >= schedule.expiry:
        return "UNAVAILABLE", None, None
    view_state, window = select_pass(schedule.windows, now)
    if mode == "visual":
        return view_state, window, window
    state, p = select_pass(schedule.passes, now)
    return state, p, p if mode == "orbital" else window


def display_lines(state, p, target, now, config, live=None):
    if state == "UNAVAILABLE":
        return "No orbital data", "Check tracker log"
    if p is None:
        return "ISS Tracker [idle]", (
            "No windows found" if config.mode == "visual" else "No passes found"
        )
    local = p.rise.astimezone(config.timezone)
    label = "View" if config.mode == "visual" else "Pass"
    if state == "OVERHEAD":
        alt, az = live
        top = f"{compass(az)} {round(az) % 360:03d}  El {alt:.0f}deg"
        bottom = f"{label} left {duration(p.end - now)}"
    else:
        if state == "IDLE":
            top = f"{label} {local:%a %H:%M}"
        else:
            seconds = ceil((p.rise - now).total_seconds())
            countdown = f"{seconds}s" if seconds <= 60 else f"{ceil(seconds / 60)}m"
            top = f"{label} {local:%H:%M} in {countdown}"
        bottom = f"{compass(p.start_az)}>{compass(p.end_az)} Max {p.elevation:.0f}deg"
        if int(now.timestamp()) % 12 >= 8:
            bottom = f"Duration {duration(p.end - p.rise)}"
    if config.mode == "hybrid" and int(now.timestamp()) % 12 in range(4, 8):
        if target is None or target.rise >= p.end:
            bottom = "No view this pass"
        elif target.rise > now:
            start = target.rise.astimezone(config.timezone)
            bottom = f"View {start:%H:%M} {compass(target.start_az)}"
        else:
            bottom = f"View left {duration(target.end - now)}"
    return top, bottom


class Hardware:
    def __init__(self, gpio):
        self.gpio = gpio
        self.oled = None
        self.buzzer = None
        self.pins = None
        self.lines = None

    def setup(self):
        gpio = self.gpio
        gpio.setmode(gpio.BCM)
        for pin in (*RED, *AMBER, *GREEN, PIN_BUZZ):
            gpio.setup(pin, gpio.OUT, initial=gpio.LOW)
        self.buzzer = gpio.PWM(PIN_BUZZ, 1000)
        try:
            from luma.core.interface.serial import i2c
            from luma.core.render import canvas
            from luma.oled.device import ssd1306

            self.canvas = canvas
            self.oled = ssd1306(i2c(port=1, address=0x3C), width=128, height=32)
        except Exception as exc:
            log.warning("OLED unavailable, continuing with LEDs: %s", exc)

    def beep(self, frequency, seconds):
        self.buzzer.ChangeFrequency(frequency)
        self.buzzer.start(50)
        time.sleep(seconds)
        self.buzzer.stop()

    def update(self, pins, lines, cue):
        if pins != self.pins:
            for pin in (*RED, *AMBER, *GREEN):
                self.gpio.output(pin, pin in pins)
            self.pins = pins
        if cue == 0:
            self.beep(1500, 0.3)
        elif cue is not None:
            self.beep(1000, 0.15)
            time.sleep(0.1)
            self.beep(1200, 0.15)

        if self.oled is not None and lines != self.lines:
            self.lines = lines
            try:
                with self.canvas(self.oled) as draw:
                    for i, line in enumerate(lines):
                        draw.text((0, 16 * i), line, fill="white")
            except Exception as exc:
                log.warning("OLED disabled until restart: %s", exc)
                self.oled = None

    def cleanup(self):
        try:
            if self.buzzer is not None:
                self.buzzer.stop()
        finally:
            self.gpio.cleanup()
        if self.oled is not None:
            try:
                self.oled.cleanup()
            except Exception as exc:
                log.warning("OLED cleanup failed: %s", exc)


def track(hardware, stop, config):
    observer = wgs84.latlon(
        config.latitude, config.longitude, elevation_m=config.altitude_m
    )
    eph = None if config.mode == "orbital" else load_ephemeris()
    source = OrbitSource(datetime.now(timezone.utc))
    alerts = Alerts()
    schedule = pending = previous = None
    refresh = datetime.now(timezone.utc)

    with ThreadPoolExecutor(max_workers=1) as worker:
        while not stop.is_set():
            now = datetime.now(timezone.utc)
            if pending is not None and pending.done():
                schedule, refresh = pending.result()
                pending = None
            if pending is None and now >= refresh:
                pending = worker.submit(forecast, source, observer, eph, config)
            if schedule is None and previous is None and pending is not None:
                hardware.update((), ("ISS Tracker", "Calculating..."), None)
                stop.wait(0.25)
                continue
            state, p, target = targets(schedule, now, config.mode)
            if state != previous:
                log.info("State: %s -> %s", previous, state)
                previous = state
            live = None
            if state == "OVERHEAD":
                t = source.ts.from_datetime(now)
                alt, az, _ = (schedule.satellite - observer).at(t).altaz()
                live = alt.degrees, az.degrees
            lines = display_lines(state, p, target, now, config, live)
            hardware.update(leds(state, p, now), lines, alerts.due(target, now, config))
            flashing = state == "UPCOMING" and (p.rise - now).total_seconds() <= 60
            if flashing:
                stop.wait(0.5 - time.time() % 0.5)
            elif pending is not None:
                stop.wait(0.25)
            else:
                stop.wait(1.0 - time.time() % 1.0)


def main():
    import RPi.GPIO as GPIO

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    try:
        config = read_settings()
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Invalid config.toml: {exc}") from exc
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    hardware = Hardware(GPIO)
    try:
        hardware.setup()
        track(hardware, stop, config)
    finally:
        hardware.cleanup()


if __name__ == "__main__":
    import sys

    if "--simulate" in sys.argv or "--demo" in sys.argv:
        from simulator import launch

        launch([arg for arg in sys.argv[1:] if arg != "--simulate"])
    else:
        main()
