#!/usr/bin/env python3
"""Drive a Raspberry Pi ISS display using local geometric pass predictions."""

import logging
import signal
import threading
import time
from datetime import datetime, timedelta, timezone

from skyfield.api import wgs84

from orbit import OrbitSource, predict_passes

log = logging.getLogger(__name__)

LAT = 51.76
LON = -0.23
ALTITUDE_M = 55
UPCOMING_WINDOW_S = 3600
MIN_ELEVATION_DEG = 20

# BCM pin numbers. Only the centre red LED lights when data is unavailable.
RED = (17, 27, 22)
AMBER = (5, 6, 13)
GREEN = (19, 26, 21)
PIN_BUZZ = 18
LED_BANKS = {
    "IDLE": RED,
    "UPCOMING": AMBER,
    "OVERHEAD": GREEN,
    "UNAVAILABLE": (RED[1],),
}


def select_pass(passes, now):
    """None denotes missing data. An empty list is a valid prediction."""
    if passes is None:
        return "UNAVAILABLE", None
    for p in passes:
        if p.end <= now:
            continue
        if p.rise <= now:
            return "OVERHEAD", p
        if (p.rise - now).total_seconds() <= UPCOMING_WINDOW_S:
            return "UPCOMING", p
        return "IDLE", p
    return "IDLE", None


def duration(delta):
    minutes, seconds = divmod(max(0, int(delta.total_seconds())), 60)
    return f"{minutes}m{seconds:02d}s"


def display_lines(state, p, now):
    if state == "UNAVAILABLE":
        return "No orbital data", "Check tracker log"
    if p is None:
        return "ISS Tracker [idle]", "No passes found"
    if state == "OVERHEAD":
        return "** ISS OVERHEAD **", f"Ends in {duration(p.end - now)}"
    local = p.rise.astimezone()
    if state == "UPCOMING":
        minutes = int((p.rise - now).total_seconds()) // 60
        return (
            f"Pass {local:%H:%M} in {minutes}m",
            f"El {p.elevation:.0f}deg  {duration(p.end - p.rise)}",
        )
    return "ISS Tracker [idle]", f"{local:%a %H:%M}  {p.elevation:.0f}deg"


class Hardware:
    def __init__(self, gpio):
        self.gpio = gpio
        self.oled = None
        self.buzzer = None
        self.state = None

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

    def update(self, state, p, now):
        if self.state != state:
            log.info("State: %s -> %s", self.state, state)
            for pin in (*RED, *AMBER, *GREEN):
                self.gpio.output(pin, pin in LED_BANKS[state])
            if state == "UPCOMING" and self.state == "IDLE":
                self.beep(1000, 0.15)
                time.sleep(0.1)
                self.beep(1200, 0.15)
            elif state == "OVERHEAD":
                self.beep(1500, 0.3)
            self.state = state

        if self.oled is not None:
            lines = display_lines(state, p, now)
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


def track(hardware, stop):
    observer = wgs84.latlon(LAT, LON, elevation_m=ALTITUDE_M)
    now = datetime.now(timezone.utc)
    source = OrbitSource(now)
    passes = None
    recalculate = now

    while not stop.is_set():
        now = datetime.now(timezone.utc)
        if now >= recalculate:
            satellite = source.refresh(now)
            now = datetime.now(timezone.utc)
            recalculate = now + timedelta(hours=1)
            if source.next_download is not None:
                recalculate = min(recalculate, source.next_download)
            if satellite is None or now >= source.expiry:
                passes = None
                log.error("No usable ISS data")
            else:
                recalculate = min(recalculate, source.expiry)
                passes = predict_passes(satellite, observer, now, MIN_ELEVATION_DEG)
                log.info("%d qualifying passes in the next 48 hours", len(passes))

        state, p = select_pass(passes, now)
        hardware.update(state, p, now)
        stop.wait(10)


def main():
    import RPi.GPIO as GPIO

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    hardware = Hardware(GPIO)
    try:
        hardware.setup()
        track(hardware, stop)
    finally:
        hardware.cleanup()


if __name__ == "__main__":
    main()
