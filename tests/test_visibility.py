"""Time, alerts, hardware cues and Skyfield integration with a fixed ISS record."""

import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from skyfield.api import load, wgs84

import iss_tracker as tracker
from orbit import Pass, parse_iss, predict_passes
from settings import Settings, read_settings
from test_tracker import CSV, NOW
from visibility import intervals, load_ephemeris, viewing_windows

SECOND = timedelta(seconds=1)
MINUTE = 60 * SECOND
PASS = Pass(NOW, NOW + 5 * MINUTE, NOW + 10 * MINUTE, 86, 250, 78)
VIEW = Pass(NOW + 3 * MINUTE, PASS.peak, NOW + 7 * MINUTE, 86, 274, 15)
CONFIG = Settings()


class SettingsTests(unittest.TestCase):
    def test_example_and_partial_file(self):
        example = Path(__file__).resolve().parents[1] / "config.example.toml"
        self.assertEqual(read_settings(example), CONFIG)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            self.assertEqual(read_settings(path), CONFIG)
            path.write_text('mode = "visual"\nalerts_minutes = [1, 5, 1]')
            config = read_settings(path)
            self.assertEqual(config.mode, "visual")
            self.assertEqual(config.alerts_minutes, (5, 1))

    def test_reject_bad_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            for value in (
                "latitude = -91",
                "longitude = nan",
                'mode = "bad"',
                'timezone = "Missing/City"',
                'quiet_start = "26:00"',
                "quiet_end = 12",
                "sound = 1",
                "alerts_minutes = [-1]",
                "min_visible_seconds = 0",
                "misspelled = true",
            ):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    path.write_text(value)
                    read_settings(path)

    def test_local_quiet_hours_in_gmt_and_bst(self):
        # 21:00 UTC in May is 22:00 BST. The same UTC time in January is 21:00 GMT.
        self.assertTrue(CONFIG.muted(NOW.replace(hour=21)))
        self.assertFalse(CONFIG.muted(NOW.replace(month=1, hour=21)))
        self.assertTrue(CONFIG.muted(NOW.replace(hour=6, minute=59)))
        self.assertFalse(CONFIG.muted(NOW.replace(hour=7)))
        daytime = replace(CONFIG, quiet_start=time(9), quiet_end=time(17))
        self.assertTrue(daytime.muted(NOW.replace(hour=12)))
        self.assertFalse(replace(CONFIG, quiet_start=time(8)).muted(NOW))
        for hour in (0, 1):
            repeated = datetime(2024, 10, 27, hour, 30, tzinfo=timezone.utc)
            self.assertTrue(CONFIG.muted(repeated))


class PanelTests(unittest.TestCase):
    def test_modes_and_alert_target(self):
        schedule = tracker.Forecast([PASS], [VIEW], None, PASS.end)
        self.assertEqual(
            tracker.targets(schedule, NOW, "hybrid"), ("OVERHEAD", PASS, VIEW)
        )
        self.assertEqual(
            tracker.targets(schedule, NOW, "visual"), ("UPCOMING", VIEW, VIEW)
        )
        orbital = replace(schedule, windows=[])
        self.assertEqual(
            tracker.targets(orbital, NOW, "orbital"), ("OVERHEAD", PASS, PASS)
        )
        self.assertEqual(
            tracker.targets(schedule, VIEW.end, "visual"), ("IDLE", None, None)
        )
        self.assertEqual(
            tracker.targets(schedule, VIEW.end, "hybrid"), ("OVERHEAD", PASS, None)
        )
        self.assertEqual(
            tracker.targets(schedule, PASS.end, "hybrid"), ("UNAVAILABLE", None, None)
        )
        dark = replace(schedule, windows=[])
        self.assertEqual(tracker.targets(dark, NOW, "hybrid"), ("OVERHEAD", PASS, None))

    def test_warning_and_rise_once_including_after_refresh(self):
        alerts = tracker.Alerts()
        for minutes in (10, 1, 0):
            now = VIEW.rise - minutes * MINUTE
            self.assertEqual(alerts.due(VIEW, now, CONFIG), minutes)
            moved = replace(VIEW, rise=VIEW.rise + SECOND)
            self.assertIsNone(alerts.due(moved, now + 2 * SECOND, CONFIG))
        self.assertIsNone(alerts.due(None, NOW, CONFIG))

    def test_no_late_or_muted_beeps(self):
        alerts = tracker.Alerts()
        self.assertIsNone(alerts.due(VIEW, VIEW.rise + 16 * SECOND, CONFIG))
        self.assertIsNone(alerts.due(VIEW, VIEW.rise, replace(CONFIG, sound=False)))
        self.assertIsNone(alerts.due(VIEW, VIEW.rise + SECOND, CONFIG))
        quiet = replace(VIEW, rise=NOW.replace(hour=23))
        self.assertIsNone(alerts.due(quiet, quiet.rise, CONFIG))
        self.assertIsNone(
            tracker.Alerts().due(VIEW, VIEW.rise, replace(CONFIG, alerts_minutes=()))
        )

    def test_countdown_and_progress(self):
        for seconds, expected in (
            (3600, (5,)),
            (1800, (5, 6)),
            (600, (5, 6, 13)),
            (60, (5, 6, 13)),
            (59.5, ()),
        ):
            self.assertEqual(
                tracker.leds("UPCOMING", PASS, NOW - seconds * SECOND), expected
            )
        for offset, expected in ((0, (19,)), (5, (19, 26, 21)), (9, (21,))):
            self.assertEqual(
                tracker.leds("OVERHEAD", PASS, NOW + offset * MINUTE), expected
            )
        self.assertEqual(tracker.leds("UNAVAILABLE", None, NOW), (27,))
        self.assertEqual(tracker.leds("IDLE", None, NOW), (17, 27, 22))

    def test_direction_and_live_angles(self):
        self.assertEqual(tracker.compass(359.9), "N")
        self.assertEqual(tracker.compass(248), "WSW")
        top, bottom = tracker.display_lines(
            "OVERHEAD", PASS, VIEW, NOW, CONFIG, (54, 134)
        )
        self.assertEqual(top, "SE 134  El 54deg")
        self.assertIn("10m00s", bottom)
        _, bottom = tracker.display_lines(
            "OVERHEAD", PASS, VIEW, NOW + 4 * SECOND, CONFIG, (1, 0)
        )
        self.assertEqual(bottom, "View 21:03 W")
        _, bottom = tracker.display_lines(
            "OVERHEAD", PASS, None, NOW + 4 * SECOND, CONFIG, (1, 0)
        )
        self.assertEqual(bottom, "No view this pass")

    def test_separate_runs(self):
        self.assertEqual(list(intervals([True, True, False, True])), [(0, 2), (3, 4)])
        self.assertEqual(list(intervals([False, False])), [])


class VisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eph = load_ephemeris()
        cls.addClassCleanup(cls.eph.close)
        cls.satellite = parse_iss(CSV, load.timescale(), NOW)
        cls.observer = wgs84.latlon(51.76, -0.23, elevation_m=55)
        cls.passes = predict_passes(cls.satellite, cls.observer, NOW, 20)

    def views(self, passes, config=CONFIG):
        return viewing_windows(self.satellite, self.observer, passes, self.eph, config)

    def test_observing_windows_and_partial_eclipses(self):
        # Independent solar geometry replay for 6–8 May 2024, allowing edge rounding.
        self.assertEqual(len(self.passes), 8)
        windows = self.views(self.passes)
        self.assertEqual(len(windows), 5)
        for w, seconds in zip(windows, [171, 400, 74, 306, 375]):
            self.assertAlmostEqual((w.end - w.rise).total_seconds(), seconds, delta=3)
            self.assertLessEqual(w.rise, w.peak)
            self.assertLess(w.peak, w.end)
        self.assertEqual(self.views([self.passes[4]]), [])  # wholly eclipsed
        self.assertEqual(self.views([self.passes[3]]), [])  # sky too bright
        self.assertTrue(self.views([self.passes[3]], replace(CONFIG, max_sun_deg=0)))

    def test_forecast_routes_alerts_to_the_right_acquisition(self):
        source = Mock(next_download=None, expiry=NOW + timedelta(days=7))
        source.refresh.return_value = self.satellite
        with patch("iss_tracker.datetime") as clock:
            clock.now.return_value = NOW
            schedule, refresh = tracker.forecast(
                source, self.observer, self.eph, CONFIG
            )
            orbital, _ = tracker.forecast(
                source, self.observer, None, replace(CONFIG, mode="orbital")
            )
        self.assertEqual(refresh, NOW + 60 * MINUTE)
        first = schedule.passes[0]
        window = schedule.windows[0]
        self.assertGreater(window.rise, first.end)
        self.assertEqual(
            tracker.targets(schedule, first.rise, "hybrid"), ("OVERHEAD", first, window)
        )
        self.assertEqual(
            tracker.targets(orbital, first.rise, "orbital"), ("OVERHEAD", first, first)
        )
        self.assertEqual(
            tracker.targets(schedule, window.rise, "visual"),
            ("OVERHEAD", window, window),
        )
        self.assertEqual(
            tracker.targets(schedule, window.rise, "hybrid"),
            ("OVERHEAD", schedule.passes[1], window),
        )

    def test_short_window_and_restart(self):
        p = self.passes[5]
        self.assertEqual(self.views([p], replace(CONFIG, min_visible_seconds=90)), [])
        (window,) = self.views([p])
        now = window.end - 5 * SECOND
        updated = predict_passes(self.satellite, self.observer, now, 20)
        recovered = self.views(updated[:1])
        self.assertEqual(tracker.select_pass(recovered, now)[0], "OVERHEAD")
