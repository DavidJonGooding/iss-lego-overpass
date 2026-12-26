# ISS Overpass Tracker

A Raspberry Pi project that sits alongside the **Lego ISS 21321** model and lights up when the International Space Station is about to pass over your home.

Three banks of LEDs count down to a pass. A small OLED shows where to look and a buzzer can alert you when the ISS is likely to be visible.

---

## ISS Mission Control

For a live view on a computer without the Pi, activate a Python 3.11+ virtual environment in the repository root. Copy `config.example.toml` to `config.toml` and edit the coordinates, elevation and time zone, or keep the example location by skipping the copy.

```bash
python -m pip install -r requirements-desktop.txt
python -m dashboard
```

The browser opens [localhost](http://127.0.0.1:8766/) automatically. Use `--no-open` for a headless machine, `--port` to change the port and Ctrl+C to stop. Keep the default loopback address for personal use. The read-only page includes observer coordinates and has no authentication, so only change `--host` on a trusted network. No GPIO, buzzer or OLED is accessed.

- **Ground track** shows the previous and next 45 minutes. Drag to pan, zoom or follow the ISS. The shaded footprint approximates the geometric horizon on a spherical Earth of radius 6,371 km. It ignores obstructions, refraction and lighting. Coastlines are rounded from [Natural Earth 1:110m land](https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_land.geojson) in the public domain.
- **Observer sky** looks upwards with east on the left. Mint marks predicted viewing windows using your horizon, twilight, sunlight and minimum duration settings. Hover over the track for a time or click to preview that point. Outside a pass the chart shows the next qualifying track while the numbers describe the current position.
- **Pass schedule** includes all passes meeting the minimum peak elevation, regardless of alert mode. Select a row to replay it, change speed, jump to peak or scrub. **Back to live** restores the current time. **Past 24 h** reconstructs passes from the current elements. All times use the configured time zone.
- **Live prediction** propagates the tracker’s cached CelesTrak elements with SGP4. The server recomputes the schedule every 15 minutes and the browser interpolates between samples. It stops displaying live predictions after 30 minutes without a new snapshot or at orbit expiry, whichever comes first. Keep the computer clock accurate. Predictions near the end of the week can shift, especially after a manoeuvre.
- **Optional clouds** are enabled with `python -m dashboard --clouds`. Once an hour this sends coordinates rounded to 0.1° to [Open-Meteo](https://open-meteo.com/en/terms) using its free non-commercial service. The percentage is total cloud cover at the forecast hour nearest peak. A dash means unavailable. Weather never changes the viewing windows or tracker alerts.

### Offline dashboard

Download **ISS-Mission-Control** from the artifacts of a successful GitHub Actions build, unzip it and open `ISS-Mission-Control.html`. Alternatively run `python -m dashboard --replay` locally or `python -m dashboard --export ISS-Mission-Control.html` to create a portable copy. These modes use the simulator’s historical ISS record with a fixed clock on 8 May 2024 and the example location. They make no network requests. Supply `--config config.toml` explicitly to use your own location offline. Exported pages include that location and time zone.

## Desktop simulator

Try the tracker on macOS, Windows or Linux without GPIO, a server or a live data feed. For a ready-to-open copy, download **ISS-Simulator** from the **Artifacts** section of a successful GitHub Actions run with the simulator build. Unzip it and open `ISS-Simulator.html` in your browser.

### Build it locally

From the repository root, activate a Python 3.11+ virtual environment and run the following. The desktop build only needs the orbit libraries and time zone data.

```bash
python -m pip install -r requirements-desktop.txt
python -m simulator
```

The command generates `ISS-Simulator.html` and opens it in your default browser. You can reopen the HTML file offline. Use `python -m simulator --demo` to start a 30-second tour, `--speed 60` to start at 60×, or `--no-open` to build without launching. The Pi entry point also accepts `python iss_tracker.py --simulate`.

### Explore a pass

- The replay opens paused near the highest pass. Select **Run 30 s demo** to see the countdown, rise, peak and set. The scrubber gives the overpass more space than the hour before it. The numbered speeds advance at a constant rate.
- Choose a pass and switch between Hybrid, Visual and Orbital. The virtual LEDs and OLED follow the selected mode. The sky chart always shows the full geometric track, looking up with east on the left. Mint marks the potential viewing window.
- Use the time shortcuts, drag the scrubber, or press Space to play and pause and the arrow keys to step ten seconds when the page has focus. Seeking does not trigger skipped alerts.
- Sound starts off. **Pi settings** honours the configured quiet hours. The sample viewing windows are overnight, so use **Preview tones** to hear the warning and acquisition cues regardless of muting. This only affects playback. At accelerated speeds the final-minute light flashes at a comfortable one cycle per real second.

The default build uses the [historical Skyfield ISS record](https://rhodesmill.org/skyfield/earth-satellites.html) for 6–8 May 2024 and the example location. The tracker computes the panel output for each second, including half-second changes during the flashing countdown. The station illustration is static. The sky chart, telemetry and panel follow the replay.

To test your own location and alert settings, run `python -m simulator --config config.toml`. The sample dates stay fixed. The exported file contains the resulting sky tracks and time zone, so only share builds you intend to make public. The simulator does not read or change the Pi's orbital cache.

---

## How it works

The Raspberry Pi downloads [CelesTrak GP data](https://celestrak.org/NORAD/documentation/gp-data-formats.php) for NORAD 25544 in CSV format. Skyfield calculates rise, culmination and set locally for the next 48 hours. The tracker includes any qualifying pass already in progress when it starts or refreshes. No API key is needed.

### Choose what to track

| Mode in `config.toml` | LEDs and OLED | Buzzer |
|---|---|---|
| `hybrid` (default) | Full passes, with viewing times on the OLED | Viewing windows only |
| `visual` | Viewing windows only | Viewing windows only |
| `orbital` | Full passes, including daytime and eclipse | Full passes |

A **full pass** runs from rise to set at 0° elevation and must reach a peak of at least 20° by default. A **viewing window** is a continuous part of a qualifying pass when the ISS is sunlit, at least 10° above the horizon and the Sun is at least 6° below the horizon. The default minimum window is 60 seconds. The ISS can enter or leave Earth's shadow partway through a pass.

The tracker samples these conditions once per second with [Skyfield](https://rhodesmill.org/skyfield/earth-satellites.html) and the DE421 ephemeris installed with `skyfield-data`. A predicted window is a chance to see the ISS. Cloud, local obstructions and apparent brightness are outside this model.

### Reading the display

| LEDs | Meaning |
|---|---|
| Three red | Nothing due within an hour |
| Centre red only | No usable orbital data. Check the log. |
| One, two, then three amber | At most 60, 30, then 10 minutes to go |
| Flashing amber | Final minute |
| Left green, all green, right green | First part, around peak elevation, then last part |

The green sequence shows progress through the selected interval. The OLED shows compass directions for the start and end, peak elevation and duration. While tracking, it updates the live compass bearing, azimuth in degrees clockwise from north and elevation every second. In Hybrid mode the lower line rotates through pass and viewing details. A pass with no remaining viewing window stays green until set.

The default alerts are a double beep 10 minutes and 1 minute before acquisition, then one longer beep at acquisition. In Hybrid and Visual modes these times refer to the **start of the viewing window**, even if the LEDs are already green. Quiet hours run from 22:00 to 08:00 local time. Muted cues are skipped.

---

## What you'll need

### Hardware

| Item | Notes |
|---|---|
| Raspberry Pi 3B | Target board for the RPi.GPIO driver and pin map |
| 5mm diffused red LEDs × 3 | Diffused lens gives a softer glow |
| 5mm diffused amber/yellow LEDs × 3 | |
| 5mm diffused green LEDs × 3 | |
| 560Ω resistors × 9 | One per LED |
| 0.91" OLED display, 128×32, SSD1306, I2C | The slim form factor suits the plinth well |
| Passive buzzer | Must be passive (not active) - Pi controls the tone via PWM |
| Female-to-female jumper wires | For connecting GPIO to breadboard |
| Breadboard | For prototyping; remove once wiring is finalised |
| Micro USB power supply (5V 2.5A) | For the Pi |
| MicroSD card (8GB+) with Raspberry Pi OS Lite (Bookworm or newer) | |

Most of these are available as a bundle - the [Adafruit Parts Pal](https://thepihut.com/products/adafruit-parts-pal) from The Pi Hut covers the LEDs, resistors, and breadboard in one purchase.

### Tools

- Soldering iron (optional but recommended for the final install)
- Optional enclosure of your choice

---

## Wiring

All LEDs are wired independently - one GPIO pin per LED, one 560Ω resistor per LED, all cathodes to a common GND rail.

```
GPIO17 ──[560Ω]──► Red LED 1    ──► GND
GPIO27 ──[560Ω]──► Red LED 2    ──► GND
GPIO22 ──[560Ω]──► Red LED 3    ──► GND

GPIO5  ──[560Ω]──► Amber LED 1  ──► GND
GPIO6  ──[560Ω]──► Amber LED 2  ──► GND
GPIO13 ──[560Ω]──► Amber LED 3  ──► GND

GPIO19 ──[560Ω]──► Green LED 1  ──► GND
GPIO26 ──[560Ω]──► Green LED 2  ──► GND
GPIO21 ──[560Ω]──► Green LED 3  ──► GND

GPIO18 ──────────► Buzzer (+)   ──► GND

GPIO2 (SDA) ─────► OLED SDA
GPIO3 (SCL) ─────► OLED SCL
3.3V ────────────► OLED VCC
GND  ────────────► OLED GND
```

All GPIO numbers are BCM (Broadcom) numbering, which is what this project uses throughout.

---

## Software setup

### 1. Prepare your Pi

Flash Raspberry Pi OS Lite to your SD card using [Raspberry Pi Imager](https://www.raspberrypi.com/software/). During setup, configure your Wi-Fi credentials and enable SSH so you can access the Pi headlessly.

Set your local time zone and enable I2C for the OLED. Check that the clock is correct with `timedatectl`.

```bash
sudo raspi-config
# Interface Options → I2C → Yes
```

### 2. Clone this repo

```bash
sudo apt update
sudo apt install -y git python3-venv python3-dev build-essential i2c-tools
cd ~
git clone https://github.com/DavidJonGooding/iss-lego-overpass.git
cd iss-lego-overpass
```

### 3. Create a virtual environment and install dependencies

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 4. Set your location

```bash
cp -n config.example.toml config.toml
nano config.toml
```

Set latitude (positive north), longitude (positive east), altitude in metres and local time zone. The tracker reads `config.toml` next to the script. Git ignores this file to keep your coordinates local. Without it the tracker uses the example settings.

### 5. Run it

```bash
source venv/bin/activate
python3 iss_tracker.py
```

The first run needs internet access. The log should show the orbital epoch and the number of qualifying passes. To stop, press Ctrl+C. Stop the interactive copy before starting the service.

**Upgrading from v1.1** — stop the service and copy any custom location from the old script before updating. Update the whole checkout, activate the virtual environment, reinstall `requirements.txt` and move your settings into `config.toml` as above. Python 3.11 or newer is required. The v1.1 wiring, cache and systemd service still work. Restart with `sudo systemctl restart iss-tracker`.

---

## Handy shell alias

Add this to `~/.bashrc` so you can start the tracker by just typing `iss`:

```bash
echo "alias iss='cd ~/iss-lego-overpass && source venv/bin/activate && python3 iss_tracker.py'" >> ~/.bashrc
source ~/.bashrc
```

---

## Auto-start on boot (systemd)

Once everything is working, you can make the tracker start automatically whenever the Pi powers on.

Run these commands from the checkout as your normal Pi user. The service template assumes the virtual environment is called `venv` inside the checkout. The commands substitute your username and checkout path during installation.

```bash
sed -e "s|/home/username/iss-lego-overpass|$PWD|g" -e "s|^User=username$|User=$(id -un)|" iss-tracker.service \
  | sudo tee /etc/systemd/system/iss-tracker.service >/dev/null
sudo systemd-analyze verify /etc/systemd/system/iss-tracker.service
sudo systemctl daemon-reload
sudo systemctl enable iss-tracker
sudo systemctl restart iss-tracker
```

Check it is running:

```bash
sudo systemctl status iss-tracker
journalctl -u iss-tracker -f   # live log output
```

To stop it temporarily (e.g. for other projects on the same Pi):

```bash
sudo systemctl stop iss-tracker
sudo systemctl disable iss-tracker   # also stop it starting on next boot
```

---

## Configuration

Edit [config.example.toml](config.example.toml) in your local copy named `config.toml`. Restart the tracker after changes. Omitted keys take their defaults. Unknown keys or invalid values stop startup with a message.

| Setting | Default | Purpose |
|---|---|---|
| `latitude`, `longitude`, `altitude_m` | 51.76, −0.23, 55 | Observer location |
| `timezone` | `"Europe/London"` | IANA zone for display and quiet hours, including daylight saving |
| `mode` | `"hybrid"` | `"orbital"`, `"visual"` or `"hybrid"` |
| `min_peak_deg` | 20 | Minimum peak of the full pass in every mode |
| `horizon_deg` | 10 | Minimum instantaneous elevation for viewing |
| `max_sun_deg` | −6 | Maximum solar elevation for viewing |
| `min_visible_seconds` | 60 | Minimum continuous viewing time |
| `sound` | `true` | Set to `false` for silent operation |
| `quiet_start`, `quiet_end` | `"22:00"`, `"08:00"` | Local 24-hour times. Equal times disable quiet hours. |
| `alerts_minutes` | `[10, 1, 0]` | Whole minutes before acquisition from 0 to 60. Use `[0]` for acquisition only. |

## Data and offline operation

The tracker recalculates predictions hourly. It checks for new orbital elements every six hours and reuses a recent cache on restart. It validates the ISS catalogue number, orbit, epoch and propagation before replacing `~/.cache/iss-tracker/iss.csv`. A network outage leaves the last good data usable until seven days after the orbital epoch. Predictions can drift before that, particularly following a manoeuvre.

Connection failures trigger another attempt after five minutes. A non-200 HTTP response pauses downloads until restart, in line with [CelesTrak's usage policy](https://celestrak.org/usage-policy.php). Check the logged status and resolve the cause before restarting. For server errors, wait at least 15 minutes. A rejected CSV leaves the cache intact and the next normal download is scheduled six hours later.

## Troubleshooting

**Centre red LED only**

Check `journalctl -u iss-tracker -n 50`, network access, the system clock and whether the service user can write the cache. No alerts sound without usable data.

**OLED not found**
```
WARNING OLED unavailable, continuing with LEDs: ...
```
Make sure I2C is enabled (`sudo raspi-config`) and the four OLED wires are correct. Run `i2cdetect -y 1` - you should see `3c` appear in the grid.

**No passes found**
The current 48-hour window has no qualifying passes. In Visual mode, `No windows found` means none met all viewing criteria. Check your location and thresholds. If the OLED shows `No orbital data`, check the log.

**LEDs not lighting**
Double-check the resistor is between the GPIO pin and the LED anode (long leg), and the cathode (short leg) goes to GND. Use a quick Python snippet to test individual pins:
```python
import RPi.GPIO as GPIO
GPIO.setmode(GPIO.BCM)
GPIO.setup(17, GPIO.OUT)
GPIO.output(17, GPIO.HIGH)   # should light red LED 1
```

**Permission error on GPIO**
```bash
sudo usermod -aG gpio,i2c "$USER"
# Log out and back in for the change to take effect
```

---

## Offline tests

From the checkout on a Pi or desktop with Python 3.11 or newer, run the following in an activated virtual environment.

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The tests use a historical ISS record, simulated GPIO and mocked HTTP. On the Pi, check that the three LEDs of each colour match the pin map, that the OLED shows local time and that stopping the service releases the GPIO pins.

## Ideas for future development

- **3D-printed plinth** - enclosure and lid for the LEGO stand. CAD files are planned.
- **RTL-SDR radio recording** - automatically record the ISS on 145.800 MHz FM during passes using a cheap USB SDR dongle
- **SSTV image capture** - decode slow-scan TV images transmitted by the ISS during special events
- **NeoPixel upgrade** - replace discrete LEDs with a short WS2812B strip for smoother colour transitions

---

## Licence

[MIT](LICENSE). If you build one, please share a photo!
