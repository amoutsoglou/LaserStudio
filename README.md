# LaserStudio – Laser Design & GRBL Control

A standalone laser design + GRBL streaming application for **any GRBL 1.1 diode laser** (Ortur, Atomstack, Sculpfun, xTool, Creality, TwoTrees, EleksMaker, NEJE, Aufero, and custom machines).

Inspired by Vectric Aspire (vector design, offset, trace, arrays) and LightBurn (color layers, Line/Fill/Image modes, Frame, GRBL console).

## Quick Start

Double-click `LaserStudio.bat` (installs dependencies on first run) or:
```bash
python laser_studio.py
```

### First Run Wizard
On first launch you'll be guided through:
1. **Language** – English, Greek, German, French, Italian, Spanish
2. **Machine** – pick from presets or enter custom bed size
3. **Laser Head** – select your module (auto-loads optical watts, spot size, focal length)
4. **Origin** – front-left, rear-left, front-right, rear-right, or center
5. **Rotary** – optional Y-axis rotary (roller or chuck)

Settings are saved to `~/laserstudio_settings.json`. Projects save as `.lstudio` (JSON).

## Interface (v2)
- New dark / light theme (☀/☾ button top-right, or View menu); remembered between sessions
- Header with quick actions, live job-time estimate and machine-state pill (Idle / Run / Hold / Alarm)
- Left tool rail with tooltips; properties strip (X/Y/W/H, ratio lock, rotate, mirror)
- Canvas: rulers, adaptive grid, origin marker, selection handles for resizing (Shift = free ratio), live size labels
- Snap to grid (View menu; hold Alt to bypass)
- Right sidebar: Layers card with colour swatches, Laser tab with big DRO readout and jog pad, Macros tab (your own G-code buttons), Console tab; Job card with Start / Pause / Resume / Stop always visible
- Copy / Cut / Paste (Ctrl+C/X/V, works between sessions), Esc, zoom shortcuts, Ctrl+arrows = jog, F1 = shortcuts
- Unsaved-changes guard (● in title), recent files, autosave every minute with crash recovery (`~/laserstudio_autosave.lstudio`)

## Features

**Design (Aspire-style)**
- Rectangle, ellipse, polygon/star, text (any system font, Greek/UTF-8)
- Import SVG (in mm) and images (PNG/JPG/BMP)
- Move, scale (X/Y/W/H), rotate, mirror, duplicate, array/grid, center on bed
- Offset contour (+ outside / − inside), image vectorization (potrace/outline/centreline)
- Finger-joint box generator, nesting, text-on-circle
- Boolean operations: Union, Difference, Intersection, Weld
- Tabs/bridges, Kerf compensation

**Layers (LightBurn-style)**
- 10 color layers with Line / Fill / Line+Fill / Image modes
- Speed, max/min power, passes, line interval, overscan, bidirectional scan
- Fill angle, crosshatch, image dithering modes (Jarvis, Floyd-Steinberg, etc.)
- Air assist (M8/M9) per layer
- M3/M4 per layer (M4 = dynamic power, recommended for diode lasers)
- Overscan in mm or as % of speed
- **Offset Fill** (concentric inward contours)
- **Sub-layer**: second operation on the same objects (e.g. Fill, then Line)
- Line options: cut order (inner first / nearest / as drawn), lead-in, lead-out, overcut, power ramp, perforation
- Dot width correction for fills
- Preview time slider (scrub through the job, red marker = laser head position)
- Material presets auto-scaled to your laser head's optical watts

**Material Library**
- Built-in presets for wood, plywood, MDF, leather, fabric, acrylic, anodized aluminum, stainless+marking spray, slate, ceramic, painted glass
- **Auto-scales** speed/power/passes based on your head's optical watts (reference = 10W)
- Add your own materials – saved to `~/laserstudio_materials.json`
- **Always run a Material Test before cutting new material**

**GRBL Streaming**
- USB serial connect (auto-detects CH340), baud configurable
- Home, Unlock ($X), Jog (arrows, 1mm / Shift 10mm)
- Frame: shape (convex hull) or bounds; optional low-power laser frame
- Start from: Absolute coordinates / Current position / User origin
- Pause / Resume / Resume from line (after Stop/Alarm)
- Real-time overrides (Feed/Power +/- 10% / 1% / Reset)
- Progress bar with ETA, console with `$$` settings viewer
- Safety dialog for Ortur $261 (flame) / $262 (shock)

**Rotary (Y-axis substitution)**
- Roller: `mm_per_rotation / (π × roller_diameter)`
- Chuck: `mm_per_rotation / (π × object_diameter)` – measure/calibrate
- Enable in Settings → Rotary, then Y moves become rotation

**Image Engraving (imag-r style)**
- Brightness, contrast, gamma, sharpen, exposure, highlights, shadows, whites, blacks
- Levels (input black/white), curves, vibrance, temperature, tint
- Multiple dithering modes + grayscale/threshold

**Internationalization**
- UI strings wrapped in `T('...')` – Greek source keys, JSON translations in `lang/`
- Current: English (complete), Greek (source). Add more in `lang/<code>.json`

## Build Standalone EXE

```bat
build_exe.bat
```
Outputs `dist\LaserStudio.exe` (~300 MB). Includes `lang/`, `ls_extras.py`, `ls_i18n.py`, `ls_machines.py`, `ls_theme.py`.

## Dependencies
Python 3.11+:
```
numpy pillow opencv-python shapely matplotlib pyserial ezdxf scikit-image potracer sv-ttk pyinstaller
```
`pip install` runs automatically via `LaserStudio.bat`.

## Safety
- **Wear laser safety glasses** for your laser wavelength (450 nm for blue diodes)
- **Ventilation** – fumes are toxic
- **Never cut PVC/vinyl** (chlorine gas, ruins optics/machine)
- **Never leave unattended** – fire risk
- Transparent/white/blue acrylic **does not cut** at 450 nm
- Built-in presets are **starting points only** – always Material Test first

## Machine Presets (configurable bed, origin, S max, max feed)
- Ortur Laser Master 2 Pro (S1/S2) – 400×430
- Ortur Laser Master 3 / LE – 400×400
- Atomstack A5 Pro / X7 Pro – 410×400
- Atomstack A20 / S20 Pro – 400×400
- Sculpfun S9 / S10 – 410×400
- Sculpfun S30 / S30 Pro – 410×400
- Sculpfun S30 Pro Max – 600×600
- xTool D1 / D1 Pro – 432×406
- Creality Falcon 10W – 400×415
- TwoTrees TS2 / TTS-55 – 450×450
- NEJE Master 2S Max – 460×810
- EleksMaker A3 Pro – 400×400
- Mini GRBL (300×200) – 300×200
- **Custom** – enter your own

## Laser Head Presets (optical watts, spot, focal)
- Ortur LU2-2 (2W), LU2-4 LF/SF (5W), LU2-10A (10W), LU3-20A (20W)
- Atomstack M50 (5W), M100 (10W), M150/M200 (20W)
- Sculpfun 5.5W / 10W / 20W / 40W
- xTool 10W / 20W / 40W
- Creality 10W / 40W
- **Custom** – enter your own watts/spot/focal

## Rotary Presets
- Ortur YRR 2.0 (roller, 20 mm, 62.83 mm/rot)
- Ortur YRC (chuck, 120 mm/rot)
- Atomstack R3 / R2 (roller, 20 mm, 62.83 mm/rot)
- Sculpfun / xTool RA2 (roller, 20 mm, 62.83 mm/rot)
- **Custom**

## Typical GRBL Settings for Diode Lasers
```
$32=1     (laser mode)
$30=1000  (S max – match in Settings)
$31=0     (S min)
$130/$131 = work area X/Y mm (read from GRBL with $$)
$110/$111 = max rate mm/min
```
Ortur firmware: keep `$261=1` (flame detect) and `$262>0` (shock detect) enabled.

---

*Written from scratch – no third-party application code copied.*