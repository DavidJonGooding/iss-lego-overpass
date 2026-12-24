# ISS Overpass Tracker

A Raspberry Pi project that sits alongside the **Lego ISS 21321** model and lights up when the International Space Station is about to pass over your home.

Three banks of LEDs indicate pass status. A small OLED shows the next pass and a buzzer announces the warning and rise. These are geometric passes, including daylight passes and those in Earth's shadow.

---

## How it works

The Raspberry Pi downloads [CelesTrak GP data](https://celestrak.org/NORAD/documentation/gp-data-formats.php) for NORAD 25544 in CSV format. Skyfield calculates rise, culmination and set locally for the next 48 hours. The tracker includes any qualifying pass already in progress when it starts or refreshes. No API key is needed.

| LED colour | Meaning |
|---|---|
| Three red | No qualifying pass within the next hour |
| Centre red only | Orbital data unavailable or expired. Check the log. |
| Three amber | A qualifying pass starts within 60 minutes |
| Three green | The ISS is above the geometric horizon on a qualifying pass |

The tracker filters passes by **peak** elevation. Green covers the whole pass from 0° rise to 0° set. The display uses the Pi's local time. It shows the day and time while idle, peak elevation and duration during the warning, then the remaining time during the pass. The buzzer sounds twice on the transition from idle to amber and once when entering green, including overnight.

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

Open `iss_tracker.py` and edit the coordinates at the top of the file:

```python
LAT = 51.76      # Positive north
LON = -0.23      # Negative west
ALTITUDE_M = 55  # Metres
```

You can find your coordinates from [Google Maps](https://maps.google.com) - right-click your location and the coordinates appear at the top of the context menu. The elevation can be an estimate, but for accurate readings try [this tool](https://www.freemaptools.com/elevation-finder.htm).

### 5. Run it

```bash
source venv/bin/activate
python3 iss_tracker.py
```

The first run needs internet access. The log should show the orbital epoch and the number of qualifying passes. To stop, press Ctrl+C. Stop the interactive copy before starting the service.

**Upgrading from the original script** — update the whole checkout, including `orbit.py`, and reinstall the requirements. Verify the wiring first. The tracker now drives all nine LEDs. It ignores old `iss.tle` files.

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

Set your location and pass preferences near the top of `iss_tracker.py`:

| Setting | Default | Description |
|---|---|---|
| `LAT` | 51.76 | Your latitude |
| `LON` | -0.23 | Your longitude |
| `ALTITUDE_M` | 55 | Your altitude in metres |
| `UPCOMING_WINDOW_S` | 3600 | How far ahead to trigger amber (seconds) |
| `MIN_ELEVATION_DEG` | 20 | Ignore passes below this max elevation |

Raising `MIN_ELEVATION_DEG` to 30 or 40 selects higher passes. This does not change the elevation used for rise and set.

---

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
The current 48-hour window has no qualifying passes. Check your location and peak elevation filter. If the OLED instead shows `No orbital data`, check the log.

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
python -m pip install 'skyfield>=1.54,<2' 'requests>=2.31,<3'
python -m unittest discover -s tests -v
```

The tests use a historical ISS record, simulated GPIO and mocked HTTP. On the Pi, check that the three LEDs of each colour match the pin map, that the OLED shows local time and that stopping the service releases the GPIO pins.

## Ideas for future development

- **3D-printed plinth** - enclosure and lid for the LEGO stand. CAD files are planned.

- **RTL-SDR radio recording** - automatically record the ISS on 145.800 MHz FM during passes using a cheap USB SDR dongle
- **SSTV image capture** - decode slow-scan TV images transmitted by the ISS during special events
- **Web dashboard** - Flask app serving a local page with ground track map and pass history
- **NeoPixel upgrade** - replace discrete LEDs with a short WS2812B strip for smoother colour transitions

---

## Licence

[MIT](LICENSE). If you build one, please share a photo!
