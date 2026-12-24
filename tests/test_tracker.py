"""Offline regression tests. No Pi, network or current orbital data required."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from skyfield.api import load, wgs84

import iss_tracker as tracker
import orbit

# Historical ISS sample from https://rhodesmill.org/skyfield/earth-satellites.html
CSV = """OBJECT_NAME,OBJECT_ID,EPOCH,MEAN_MOTION,ECCENTRICITY,INCLINATION,RA_OF_ASC_NODE,ARG_OF_PERICENTER,MEAN_ANOMALY,EPHEMERIS_TYPE,CLASSIFICATION_TYPE,NORAD_CAT_ID,ELEMENT_SET_NO,REV_AT_EPOCH,BSTAR,MEAN_MOTION_DOT,MEAN_MOTION_DDOT
ISS (ZARYA),1998-067A,2024-05-06T19:53:04.999776,15.50957674,.000358,51.6393,160.4574,140.6673,205.7250,0,U,25544,999,45212,.0002731,.00015698,0
"""
NOW = datetime(2024, 5, 6, 20, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


class DataTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.cache = Path(tmp) / "iss.csv"
        self.get = self.enterContext(patch("orbit.requests.get"))
        self.get.return_value = Mock(status_code=200, text=CSV)

    def test_restart_reuses_fresh_cache(self):
        source = orbit.OrbitSource(NOW, self.cache)
        self.assertEqual(source.refresh(NOW).model.satnum, 25544)
        self.get.assert_called_once_with(orbit.URL, timeout=10, allow_redirects=False)
        self.assertEqual(self.cache.read_text(), CSV)
        os.utime(self.cache, (NOW.timestamp(), NOW.timestamp()))
        restarted = orbit.OrbitSource(NOW + HOUR, self.cache)
        self.assertIsNotNone(restarted.refresh(NOW + 5 * HOUR))
        self.assertEqual(self.get.call_count, 1)
        restarted.refresh(NOW + 6 * HOUR)
        self.assertEqual(self.get.call_count, 2)

    def test_invalid_download_cannot_replace_good_data(self):
        self.cache.write_text(CSV)
        source = orbit.OrbitSource(NOW, self.cache)
        good = source.satellite
        self.assertIsNotNone(good)
        for text in (
            "<html>\nQuery removed\n</html>",
            CSV.replace("25544", "12345"),
            CSV.replace("15.50957674", "0"),
            CSV.replace("160.4574", "NaN"),
            CSV.replace("2024-", "1999-"),
            CSV.replace("2024-", "2034-"),
            CSV + CSV.splitlines()[1],
            CSV[:80], "", "NORAD_CAT_ID\n25544",
        ):
            with self.subTest(text=text[:20]), self.assertLogs("orbit", "ERROR"):
                self.get.return_value.text = text
                self.assertIs(source.refresh(source.next_download), good)
                self.assertEqual(self.cache.read_text(), CSV)

    def test_offline_corrupt_cache_then_recovery(self):
        self.cache.write_bytes(b"bad\xff")
        self.get.side_effect = [requests.ConnectionError(), self.get.return_value]
        with self.assertLogs("orbit", "WARNING"):
            source = orbit.OrbitSource(NOW, self.cache)
            self.assertIsNone(source.refresh(NOW))
        self.assertIsNone(source.refresh(NOW + timedelta(minutes=1)))
        self.assertIsNotNone(source.refresh(NOW + timedelta(minutes=5)))
        self.assertEqual(self.get.call_count, 2)

    def test_offline_uses_cache_until_epoch_expires(self):
        self.cache.write_text(CSV)
        self.get.side_effect = requests.Timeout()
        source = orbit.OrbitSource(NOW, self.cache)
        with self.assertLogs("orbit", "WARNING"):
            self.assertIsNotNone(source.refresh(NOW + 8 * HOUR))
            self.assertIsNone(source.refresh(NOW + orbit.MAX_AGE))

    def test_non_200_pauses_automatic_downloads(self):
        for status in (301, 403, 503):
            with self.subTest(status=status), self.assertLogs("orbit", "ERROR"):
                self.get.reset_mock()
                self.get.return_value.status_code = status
                source = orbit.OrbitSource(NOW, self.cache)
                self.assertIsNone(source.refresh(NOW))
                self.assertIsNone(source.refresh(NOW + 24 * HOUR))
                self.get.assert_called_once()
                self.assertFalse(self.cache.exists())

    def test_failed_replace_keeps_previous_file_and_new_orbit_in_memory(self):
        old = CSV.replace("19:53", "18:53")
        self.cache.write_text(old)
        source = orbit.OrbitSource(NOW, self.cache)
        with patch.object(Path, "replace", side_effect=OSError()), self.assertLogs("orbit"):
            result = source.refresh(NOW + 8 * HOUR)
        self.assertEqual(result.epoch.utc_iso(), "2024-05-06T19:53:05Z")
        self.assertEqual(self.cache.read_text(), old)
        self.assertEqual(list(self.cache.parent.iterdir()), [self.cache])


class PassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sat = orbit.parse_iss(CSV, load.timescale(), NOW)
        cls.observer = wgs84.latlon(51.76, -0.23, elevation_m=55)
        cls.passes = orbit.predict_passes(cls.sat, cls.observer, NOW, 20)

    def test_peak_and_threshold(self):
        self.assertEqual(len(self.passes), 8)
        best = max(self.passes, key=lambda p: p.elevation)
        self.assertAlmostEqual(best.elevation, 86.325, delta=0.02)
        self.assertLess(best.rise, best.peak)
        self.assertLess(best.peak, best.end)
        self.assertEqual(orbit.predict_passes(self.sat, self.observer, NOW, 87), [])

    def test_restart_or_refresh_before_and_after_culmination(self):
        for p in self.passes:
            for when in (p.rise + timedelta(seconds=30), p.end - timedelta(seconds=30)):
                with self.subTest(when=when):
                    updated = orbit.predict_passes(self.sat, self.observer, when, 20)
                    state, selected = tracker.select_pass(updated, when)
                    self.assertEqual(state, "OVERHEAD")
                    self.assertLess(abs((selected.rise - p.rise).total_seconds()), 1)

    def test_state_boundaries(self):
        p = self.passes[0]
        for when, expected in (
            (p.rise - HOUR - timedelta(seconds=1), "IDLE"),
            (p.rise - HOUR, "UPCOMING"),
            (p.rise, "OVERHEAD"),
            (p.end, "IDLE"),
        ):
            self.assertEqual(tracker.select_pass([p], when)[0], expected)
        self.assertEqual(tracker.select_pass([], NOW), ("IDLE", None))
        self.assertEqual(tracker.select_pass(None, NOW), ("UNAVAILABLE", None))
        self.assertIn("No orbital data", tracker.display_lines("UNAVAILABLE", None, None, NOW, None))


class HardwareTests(unittest.TestCase):
    def test_banks_and_beep_transitions(self):
        gpio = Mock()
        hardware = tracker.Hardware(gpio)
        hardware.beep = Mock()
        with patch("iss_tracker.time.sleep"):
            for pins, expected, cue in (
                ((tracker.RED[1],), {27}, None), (tracker.RED, {17, 27, 22}, None),
                (tracker.AMBER, {5, 6, 13}, 10), (tracker.GREEN, {19, 26, 21}, 0),
            ):
                gpio.reset_mock()
                hardware.update(pins, (), cue)
                hardware.update(pins, (), None)
                self.assertEqual(gpio.output.call_count, 9)
                high = {c.args[0] for c in gpio.output.call_args_list if c.args[1]}
                self.assertEqual(high, expected)
                if cue is None:
                    hardware.beep.assert_not_called()
        self.assertEqual(hardware.beep.call_count, 3)

    def test_display_failure_leaves_leds_running(self):
        hardware = tracker.Hardware(Mock())
        hardware.oled = Mock()
        hardware.canvas = Mock(side_effect=OSError("I2C disconnected"))
        with self.assertLogs("iss_tracker", "WARNING"):
            hardware.update(tracker.RED, ("idle", ""), None)
        self.assertIsNone(hardware.oled)
        hardware.update((27,), ("error", ""), None)
        self.assertEqual(hardware.gpio.output.call_count, 18)
        hardware.cleanup()
        hardware.gpio.cleanup.assert_called_once()
