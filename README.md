<div align="center">

<p align="center">
<pre>
 _____                                           _         
/__   \_ __ __ _ _ __  ___  ___ _ __ _   _ _ __ | |_ _   _ 
  / /\/ '__/ _` | '_ \/ __|/ __| '__| | | | '_ \| __| | | |
 / /  | | | (_| | | | \__ \ (__| |  | |_| | |_) | |_| |_| |
 \/   |_|  \__,_|_| |_|___/\___|_|   \__, | .__/ \__|\__, |
                                     |___/|_|        |___/   
</pre>
</p>

**Meet Transcrypty — private, instant voice typing for Windows, macOS, and Linux.**

Hit a shortcut, talk normally, and watch your words appear right where you are typing. Everything runs on your own computer, so your voice stays yours.

[![License: MIT][license-badge]][license-url]
[![Latest Release][release-badge]][release-url]
[![Platforms: Windows | macOS | Linux][platforms-badge]][release-url]

<br/>

[**Download**][release-url]&nbsp;&nbsp;•&nbsp;&nbsp;[**Report a Bug**][issues-url]&nbsp;&nbsp;•&nbsp;&nbsp;[**Request a Feature**][issues-url]

</div>

---

## What it does

- **Lives quietly at the top of your screen** — A small dark notch with a gentle wave waits out of the way. Hover to check status, drag it along the top edge, or hide it completely when idle.
- **Types while you speak** — Words appear live in the notch and settle straight into whatever app you are using. If you switch windows mid-sentence or type into a protected app, Transcrypty pauses and saves everything to your clipboard instead.
- **Private and offline** — After a one-time speech model download, Transcrypty works without an internet connection. Nothing is sent to the cloud.
- **Works in 25 European languages** — Speak in Portuguese, English, Spanish, French, German, Italian, and more — language is detected automatically.
- **Stays in your tray or menu bar** — Open the compact floating panel whenever you want to switch modes, pick your microphone, adjust sensitivity, customize the shortcut, or turn on startup launch.
- **Built-in update checks** — Check for new releases right from the menu, with SHA-256 verification before installing.

## Download & Quick Start

Pick the package for your computer from [Releases][release-url]:

| Platform | File | Notes |
|----------|------|-------|
| **Windows 10/11 (64-bit)** | `Transcrypty_v1.0.0_Setup.exe` | Per-user installer, no admin rights needed. |
| **macOS (Apple Silicon)** | `Transcrypty_v1.0.0_macOS_arm64.dmg` | Drag Transcrypty into Applications. |
| **macOS (Intel)** | `Transcrypty_v1.0.0_macOS_x64.dmg` | Drag Transcrypty into Applications. |
| **Linux (x64)** | `Transcrypty_v1.0.0_Linux_x64.AppImage` or `.tar.gz` | Make the AppImage executable and run it. |

1. Launch Transcrypty and look for the small notch at the top of your screen and its icon in your system tray / menu bar.
2. Press <kbd>Ctrl</kbd> + <kbd>Shift</kbd>. On first use, Transcrypty downloads the speech model once (~660 MB) right inside the notch.
3. Start speaking — your words type straight into your cursor.

### Platform tips

- **Windows:** When multiple keyboard layouts are installed, Windows also uses <kbd>Ctrl</kbd> + <kbd>Shift</kbd> to switch languages. The installer can turn that off for you, or you can pick another shortcut in **Settings → Advanced → Shortcut**. Because this is an unsigned open-source release, Windows SmartScreen may show a warning on first launch — verify the `.sha256` checksum if you like, then click **More info → Run anyway**.
- **macOS:** Grant **Microphone** and **Accessibility** permissions when prompted (System Settings → Privacy & Security) so global shortcuts and live typing work across apps. Because the app is unsigned, right-click → **Open** the first time you launch it (or clear quarantine if Gatekeeper blocks it).
- **Linux:** Global shortcuts work out of the box on X11 and XWayland. For live typing on Wayland, install `wtype` (or `ydotool`); on X11, installing `xdotool` gives the smoothest results. If none are available, Transcrypty automatically copies your text to the clipboard.

## Modes & Performance

You can change modes anytime from the tray/menu bar panel:

| Mode | How it feels |
|------|--------------|
| **Toggle** | Tap the shortcut to start, tap again to finish. |
| **Auto** | Tap to start, talk, and pause — Transcrypty finishes automatically after a short silence (adjustable). |
| **Push** | Hold the shortcut while speaking and release when you are done. |

Transcrypty also picks a comfortable performance preset for your machine (**Economy**, **Balanced**, or **Max**) so it feels responsive without getting in the way of your other apps. You can switch presets anytime in **Settings → Advanced**.

## Supported Languages

Auto-detected out of the box:

Bulgarian · Czech · Danish · German · Greek · English · Spanish · Estonian · Finnish · French · Croatian · Hungarian · Italian · Lithuanian · Latvian · Maltese · Dutch · Polish · Portuguese · Romanian · Russian · Slovak · Slovenian · Swedish · Ukrainian

## Building from Source

Requires Python 3.12+ (3.14 supported on Windows):

```bash
pip install -r requirements.txt pyinstaller
```

- **Windows** (requires Inno Setup 6): `scripts\build.bat`
- **macOS**: `bash scripts/build_macos.sh`
- **Linux**: `bash scripts/build_linux.sh`

## Credits & License

- Speech recognition powered by [NVIDIA Parakeet TDT 0.6B v3][parakeet-url] (CC-BY-4.0) running locally through [onnx-asr][onnx-asr-url] and [ONNX Runtime][onnxruntime-url].
- Voice activity detection powered by [Silero VAD][silero-url] (MIT).
- Desktop interface built with [PySide6][pyside6-url] (Qt 6) and [sounddevice][sounddevice-url].

Released under the [MIT License][license-url] — free and open source.

---

<div align="center">

**[renato0x](https://github.com/renato0x)**

</div>

<!-- Badges -->
[license-badge]: https://img.shields.io/github/license/renato0x/Transcrypty?style=flat-square&color=blue
[release-badge]: https://img.shields.io/github/v/release/renato0x/Transcrypty?style=flat-square
[platforms-badge]: https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux-x64%20%26%20arm64-2ea44f?style=flat-square

<!-- Links -->
[license-url]: https://github.com/renato0x/Transcrypty/blob/master/LICENSE
[release-url]: https://github.com/renato0x/Transcrypty/releases/latest
[issues-url]: https://github.com/renato0x/Transcrypty/issues
[parakeet-url]: https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3
[onnx-asr-url]: https://github.com/istupakov/onnx-asr
[onnxruntime-url]: https://onnxruntime.ai/
[silero-url]: https://github.com/snakers4/silero-vad
[pyside6-url]: https://doc.qt.io/qtforpython-6/
[sounddevice-url]: https://python-sounddevice.readthedocs.io/
