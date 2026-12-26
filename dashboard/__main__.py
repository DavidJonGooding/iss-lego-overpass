"""Run locally with python -m dashboard. Export a portable example with --export."""

import argparse
import json
import logging
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from orbit import OrbitSource
from settings import Settings, read_settings
from visibility import load_ephemeris
from .engine import REPLAY_TIME, replay_satellite, snapshot, weather

HERE = Path(__file__).parent
log = logging.getLogger(__name__)


def page(replay=None):
    template = (HERE / "index.html").read_text(encoding="utf-8")
    for name in ("style.css", "app.js", "land.json"):
        template = template.replace(
            "<!-- " + name + " -->", (HERE / name).read_text(encoding="utf-8")
        )
    encoded = json.dumps(replay, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    return template.replace("<!-- data -->", encoded).encode()


def example(config):
    eph = load_ephemeris()
    try:
        return snapshot(replay_satellite(), eph, config, REPLAY_TIME, replay=True)
    finally:
        eph.close()


class Feed:
    """One refresh loop per server, shared by every screen. Never download per request."""

    def __init__(self, config, clouds=False):
        self.config = config
        self.clouds = clouds
        self.latest = None
        self.message = "Calculating the seven-day schedule…"
        self.stop = threading.Event()

    def run(self):
        try:
            source = OrbitSource(datetime.now(timezone.utc))
            eph = load_ephemeris()
        except Exception:
            log.exception("Cannot initialise dashboard")
            self.message = "Cannot load orbit libraries. Check requirements-desktop.txt and restart."
            return
        cloud_data = None
        next_weather = 0
        try:
            while not self.stop.is_set():
                now = datetime.now(timezone.utc)
                due = now + timedelta(minutes=15)
                try:
                    sat = source.refresh(now)
                    if source.next_download is not None:
                        due = min(due, source.next_download)
                    if sat is None:
                        self.latest = None
                        self.message = "No usable ISS orbit. Check the connection, cache and server log."
                    else:
                        if self.clouds and now.timestamp() >= next_weather:
                            cloud_data = weather(self.config)
                            next_weather = now.timestamp() + 3600
                        data = snapshot(sat, eph, self.config, now, clouds=cloud_data)
                        data["expires"] = min(
                            int(source.expiry.timestamp()), data["now"] + 1800
                        )
                        payload = json.dumps(
                            data, separators=(",", ":"), allow_nan=False
                        ).encode()
                        self.latest = (f'"{data["now"]}"', payload)
                        due = min(due, source.expiry)
                except Exception:
                    log.exception("Prediction failed")
                    self.message = "Prediction unavailable. Check the server log."
                    due = now + timedelta(minutes=5)
                self.stop.wait(
                    max(1, (due - datetime.now(timezone.utc)).total_seconds())
                )
        finally:
            eph.close()


def handler(html, feed):
    class Dashboard(BaseHTTPRequestHandler):
        def do_GET(self):
            tag = None
            if self.path == "/":
                payload, mime = html, "text/html; charset=utf-8"
            elif self.path == "/snapshot.json" and feed is not None:
                snapshot_data = feed.latest
                if snapshot_data:
                    tag, payload = snapshot_data
                    if self.headers.get("If-None-Match") == tag:
                        self.send_response(304)
                        self.send_header("ETag", tag)
                        self.end_headers()
                        return
                else:
                    payload = json.dumps({"message": feed.message}).encode()
                mime = "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            if tag:
                self.send_header("ETag", tag)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    return Dashboard


def main():
    parser = argparse.ArgumentParser(description="Local read-only ISS dashboard")
    parser.add_argument("--config", type=Path)
    parser.add_argument(
        "--host", default="127.0.0.1", help="Bind address (loopback by default)"
    )
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument(
        "--clouds",
        action="store_true",
        help="Send approximate coordinates to Open-Meteo",
    )
    parser.add_argument(
        "--replay", action="store_true", help="Use the May 2024 example offline"
    )
    parser.add_argument(
        "--export", type=Path, help="Write a standalone historical replay, then exit"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    offline = args.replay or args.export is not None
    if offline and args.clouds:
        parser.error("Forecast weather is only available in live mode")
    if args.config and not args.config.is_file():
        parser.error("Configuration file not found")
    try:
        config = (
            read_settings(args.config)
            if args.config
            else (Settings() if offline else read_settings())
        )
        html = page(example(config) if offline else None)
        if args.export:
            if (
                args.export.suffix.lower() != ".html"
                or args.export.resolve().is_relative_to(HERE)
            ):
                parser.error("Choose an HTML file outside the dashboard source folder")
            args.export.write_bytes(html)
            return
        feed = None if offline else Feed(config, args.clouds)
        with ThreadingHTTPServer((args.host, args.port), handler(html, feed)) as server:
            if feed:
                threading.Thread(target=feed.run, daemon=True).start()
            address = "127.0.0.1" if args.host == "0.0.0.0" else args.host
            url = f"http://{address}:{server.server_port}/"
            print(f"ISS mission control at {url}", flush=True)
            if not args.no_open:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                if feed:
                    feed.stop.set()
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
