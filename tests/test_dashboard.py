"""Offline regression checks for mission control."""

import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import requests

from dashboard.__main__ import Feed, example, handler, page
from dashboard.engine import REPLAY_TIME, weather
from settings import Settings


class ReplayTests(unittest.TestCase):
    def test_historical_pass_and_week(self):
        with patch("requests.get", side_effect=AssertionError("offline")):
            data = example(Settings())
        self.assertTrue(data["replay"])
        self.assertFalse(data["clouds"])
        now = data["now"]
        self.assertEqual(now, REPLAY_TIME.timestamp())
        passes = data["passes"]
        self.assertLess(passes[0]["end"], now)
        self.assertGreater(passes[-1]["rise"], now + 6 * 86400)
        self.assertLess(passes[-1]["rise"], now + 7 * 86400)
        (active,) = [p for p in passes if p["rise"] <= now < p["end"]]
        row = active["sky"]["rows"][now - active["rise"]]
        self.assertAlmostEqual(row[2], 418.4, delta=1)
        self.assertAlmostEqual(row[5], 42, delta=0.5)
        self.assertAlmostEqual(row[6], 272.8, delta=0.5)
        self.assertTrue(any(a <= now < b for a, b in active["windows"]))
        for p in passes:
            self.assertLessEqual(p["rise"], p["peak"])
            self.assertLessEqual(p["peak"], p["end"])
            self.assertEqual(len(p["sky"]["rows"]), p["end"] - p["rise"] + 1)
            for a, b in p["windows"]:
                self.assertTrue(p["rise"] <= a < b <= p["end"])
        self.assertIn(b'"replay":true', page(data))

    def test_no_pass_still_has_global_track(self):
        data = example(Settings(latitude=90, min_peak_deg=80))
        self.assertEqual(data["passes"], [])
        self.assertGreater(len(data["track"]["rows"]), 0)


class FeedTests(unittest.TestCase):
    @patch("dashboard.__main__.weather")
    @patch("dashboard.__main__.snapshot")
    @patch("dashboard.__main__.load_ephemeris")
    @patch("dashboard.__main__.OrbitSource")
    def test_expiry_and_default_privacy(self, source, eph, snapshot, forecast):
        now = datetime.now(timezone.utc)
        source.return_value.next_download = None
        source.return_value.expiry = now + timedelta(minutes=2)
        snapshot.return_value = {"now": int(now.timestamp())}
        feed = Feed(Settings())
        with patch.object(feed.stop, "wait", side_effect=lambda delay: feed.stop.set()):
            feed.run()
        self.assertEqual(
            json.loads(feed.latest[1])["expires"],
            int(source.return_value.expiry.timestamp()),
        )
        forecast.assert_not_called()
        eph.return_value.close.assert_called_once()

    @patch("dashboard.engine.requests.get")
    def test_optional_weather(self, get):
        get.return_value.json.return_value = {
            "hourly": {"time": [0, 3600, 7200], "cloud_cover": [0, 101, None]}
        }
        self.assertEqual(weather(Settings()), {0: 0})
        params = get.call_args.kwargs["params"]
        self.assertEqual((params["latitude"], params["longitude"]), (51.8, -0.2))
        get.side_effect = requests.Timeout()
        with self.assertLogs("dashboard.engine", level="WARNING"):
            self.assertEqual(weather(Settings()), {})

    def test_read_only_routes(self):
        feed = Feed(Settings())
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(page(), feed)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:

                def request(path, headers=None):
                    conn = HTTPConnection(*server.server_address, timeout=5)
                    try:
                        conn.request("GET", path, headers=headers or {})
                        response = conn.getresponse()
                        return response.status, response.read()
                    finally:
                        conn.close()

                self.assertIn(b"ISS Mission Control", request("/")[1])
                self.assertEqual(request("/config.toml")[0], 404)
                self.assertIn("message", json.loads(request("/snapshot.json")[1]))
                feed.latest = ('"123"', b'{"now":123}')
                self.assertEqual(request("/snapshot.json"), (200, feed.latest[1]))
                self.assertEqual(
                    request("/snapshot.json", {"If-None-Match": '"123"'}), (304, b"")
                )
            finally:
                server.shutdown()
                thread.join()
