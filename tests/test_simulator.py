"""Check the portable desktop file against the Pi's output and May 2024 replay."""

import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from iss_tracker import display_lines, leds, targets
from settings import Settings
from simulator import PINS, build, historical_forecast


def frame(scene, mode, second):
    return next(
        row for row in reversed(scene["modes"][mode]["frames"]) if row[0] <= second
    )


class SimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = Settings()
        with patch("requests.get", side_effect=AssertionError("No network in replays")):
            cls.schedule, cls.observer = historical_forecast(cls.config)
            with patch(
                "simulator.historical_forecast",
                return_value=(cls.schedule, cls.observer),
            ):
                cls.html = build(cls.config)
        raw = cls.html.split('id="data">', 1)[1].split("</script>", 1)[0]
        cls.scenes = json.loads(raw)["scenes"]
        cls.high = max(cls.scenes, key=lambda s: s["max"])

    def test_standalone_export(self):
        self.assertNotIn("<!--", self.html)
        self.assertNotIn("<script src", self.html)
        self.assertNotIn("<link ", self.html)
        self.assertEqual(len(self.scenes), 8)
        self.assertEqual(sum(bool(s["windows"]) for s in self.scenes), 5)
        self.assertEqual(self.high["max"], 86.3)

    def test_shortcuts_and_flashing(self):
        s = self.high
        self.assertEqual(frame(s, "hybrid", 0)[1:3], ["IDLE", 7])
        self.assertEqual(frame(s, "hybrid", s["rise"] - 600)[2], 56)
        self.assertEqual(frame(s, "hybrid", s["rise"] - 5.5)[2], 0)
        self.assertEqual(frame(s, "hybrid", s["rise"] - 5)[2], 56)
        self.assertEqual(frame(s, "hybrid", s["rise"])[1:3], ["OVERHEAD", 64])
        self.assertEqual(frame(s, "hybrid", s["peak"])[2], 448)
        self.assertEqual(frame(s, "hybrid", s["end"])[1], "IDLE")

    def test_replay_matches_tracker_at_culmination(self):
        for scene in self.scenes:
            t = scene["peak"]
            now = datetime.fromtimestamp(scene["start"] + t, timezone.utc)
            state, p, target = targets(self.schedule, now, "hybrid")
            satellite = self.schedule.satellite
            instant = satellite.epoch.ts.from_datetime(now)
            alt, az, distance = (satellite - self.observer).at(instant).altaz()
            live = (alt.degrees, az.degrees)
            expected = display_lines(state, p, target, now, self.config, live)
            row = frame(scene, "hybrid", t)
            self.assertEqual(row[3:], list(expected))
            self.assertEqual(
                row[2], sum(1 << PINS.index(pin) for pin in leds(state, p, now))
            )
            self.assertEqual(scene["track"][t - scene["rise"]][2], round(distance.km))

    def test_modes_quiet_hours_and_cues(self):
        dark = self.scenes[4]
        self.assertFalse(dark["windows"])
        self.assertFalse(dark["modes"]["hybrid"]["cues"])
        self.assertEqual(frame(dark, "orbital", dark["peak"])[1], "OVERHEAD")
        self.assertNotEqual(frame(dark, "visual", dark["peak"])[1], "OVERHEAD")
        s = self.high
        start, end = s["windows"][0]
        self.assertEqual(
            s["modes"]["hybrid"]["cues"],
            [[start - 600, 10, False], [start - 60, 1, False], [start, 0, False]],
        )
        self.assertEqual(frame(s, "visual", start)[1], "OVERHEAD")
        self.assertNotEqual(frame(s, "visual", end)[1], "OVERHEAD")
