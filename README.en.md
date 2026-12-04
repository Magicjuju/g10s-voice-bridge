# G10S Voice Bridge

Turn the voice key on a **3K G10S air mouse** — which only speaks Google Assistant — into working
speech-to-text on Windows 11.

> Press the voice key → beep → talk into the remote → text appears at the cursor.

![remote](assets/remote.jpg)

The button sends a standard HID consumer report with usage `0x00CF` (Android maps it to Google
Assistant). Windows has no idea what that usage means, so pressing it does absolutely nothing.
This tool listens for that report, presses `Win+H` (Windows Voice Typing) for you, and temporarily
switches the default recording device to the remote's built-in microphone while you talk.

## Features

- **Press and talk** — opens Windows Voice Typing, auto-stops after you pause, text stays in the field
- **Automatic mic switching** — default input is switched to the remote mic only while dictating
- **A real app** — single exe, tray icon, autostart, appears in *Apps & features*, no admin required
- **Doesn't touch your system** — no drivers, no services, no keyboard hooks; input device is restored
- **Configurable** — pause length, hotkey combo, VAD thresholds in `config.json`
- **Also works with WeChat input method** — set `"target": "wechat"` to send `Ctrl+Win` instead

## Install

Download `G10SVoice.exe` from [Releases](../../releases), double-click, confirm.

Installs into `%LOCALAPPDATA%\Programs\G10SVoice`, adds a tray icon and autostart.
Uninstall from the tray menu, *Apps & features*, or `G10SVoice.exe --uninstall`.

Before first use: `Settings → Privacy & security → Speech` → enable **Online speech recognition**.
If the language is wrong you'll see a waveform but no text — add Chinese (Simplified) as a
speech language under `Settings → Time & language → Language & region`.

## Test your own remote

The bundled device is **XING WEI 2.4G USB receiver, `VID_1915 & PID_1025` exactly**. To check yours:

```python
import hid, time
DEV = (0x1915, 0x1025)  # your VID/PID
path = next(d["path"] for d in hid.enumerate(*DEV) if d["usage_page"] == 0x000C)
d = hid.device(); d.open_path(path); d.set_nonblocking(1)
while True:
    data = d.read(64, 0)
    if data and any(data[:3]):
        print(data[:4])
    time.sleep(0.004)
```

A voice-key press should print `[2, 207, 0]` — usage `0x00CF`. Anything else: change `VOICE_USAGE`
in `src/g10s_voice.py`.

## Build from source

```powershell
pip install hidapi sounddevice numpy pystray pillow pyinstaller
python src/g10s_voice.py                   # run from source
python src/g10s_voice.py --test --hold 4   # simulate a key press
.\build.ps1                                # single-file exe into dist\
```

How it works (HID reports, `IPolicyConfig` device switching) is documented in
[docs/protocol.md](docs/protocol.md).

## License

[MIT](LICENSE). Not affiliated with 3K or the G10S vendor.