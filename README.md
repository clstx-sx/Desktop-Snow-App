# Desktop Snow App

An interactive Windows desktop snow overlay built with Python, PyQt6, and native Win32 APIs. Watch gentle snow collect along your taskbar and open windows, roll and stack custom snowmen with your cursor, fend off a mischievous Yeti, and let a tracked yellow snowcat clear the drifts.

## Features

- **Window-Aware Snowdrifts:** Snow accumulates smoothly along the top edges of open windows and above the Windows taskbar without blocking underlying window controls or resizing.
- **Resize & Fling Physics:** Shrinking a window sheds only the overhanging snow; dragging, flinging, or closing a window drops its snowcap and snowmen with gravity onto whatever sits below.
- **Interactive Snowball Rolling & Stacking:**
  - Sweep your cursor sideways through any snow pile to roll a snowball to your desired size.
  - **Left-click and drag** one snowball onto another to build a **2-ball snowman** (eyes + twig arms), keeping your exact rolled sizes.
  - Drop a **3rd snowball** on top to upgrade it to a **3-ball snowman** (red scarf + carrot nose + buttons).
  - Drop a **4th snowball** on top to break it apart.
- **Unattended Snowman Event:** Leave a snowman alone for ~10 seconds and a Yeti walks in to dissolve it in one snowball throw.
- **Tracked Snowcat Plough:** Automatically drives across the taskbar pushing a growing mound of snow once buildup gets deep (or trigger it anytime from the tray menu).
- **Native System Tray Integration:** Lives quietly next to your Windows clock with a 1-click ON/OFF toggle, settings, and optional **Start with Windows**.

## Controls

| Action | Control |
| --- | --- |
| Toggle snow ON / OFF | **Left-click** the snowflake icon in the system tray |
| Open menu (Plough, Clear Snow, Start with Windows, Quit) | **Right-click** the snowflake icon in the system tray |
| Roll a snowball | **Sweep cursor sideways** across any snowbank and stop when it reaches your preferred size |
| Stack a snowman | **Left-click, drag, and drop** a snowball onto another snowball or snowman |

## Download & Run (No Python Required)

1. Go to the **[Releases](https://github.com/clstx-sx/Desktop-Snow-App/releases/latest)** page and download **`DesktopSnow.exe`**.
2. Double-click **`DesktopSnow.exe`** to launch. *(If Windows SmartScreen appears on first run, click **More info → Run anyway**.)*
3. *(Optional)* Click the `^` arrow in your bottom-right taskbar and drag the white snowflake icon onto the taskbar to keep it permanently visible.

## Run From Source

**Requirements:** Windows 10/11, Python 3.9+

```bash
git clone [https://github.com/clstx-sx/Desktop-Snow-App.git](https://github.com/clstx-sx/Desktop-Snow-App.git)
cd Desktop-Snow-App
pip install PyQt6
python snow.py
```

### Build Standalone `.exe`

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name "DesktopSnow" snow.py
```

## Technical Highlights

- **Win32 Window Tracking (`ctypes`):** Enumerates visible, non-cloaked windows via `user32` and `dwmapi` (`DWMWA_EXTENDED_FRAME_BOUNDS`) with DPI scaling support.
- **Z-Order Occlusion:** Clips window snowbanks front-to-back using `QRegion` subtraction so background windows never bleed through foreground apps.
- **Dynamic Click-Through Hit-Testing:** Toggles `WS_EX_TRANSPARENT` and `WS_EX_NOACTIVATE` dynamically so clicks and window-border resizes pass straight through everywhere except directly over a draggable snowball.
- **Single-Instance IPC & Persistence:** Uses `QLocalServer`/`QLocalSocket` to prevent duplicate instances and `winreg` for optional Windows startup registration.
