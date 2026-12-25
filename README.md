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

**Instant, private, offline speech-to-text for Windows.**

Speak once, see text appear live right at your cursor — powered locally on CPU by NVIDIA Parakeet TDT 0.6B v3.

[![License: MIT][license-badge]][license-url]
[![Latest Release][release-badge]][release-url]
[![Windows 10/11 x64][windows-badge]][release-url]

<br/>

[**Download**][release-url]&nbsp;&nbsp;•&nbsp;&nbsp;[**Report a Bug**][issues-url]&nbsp;&nbsp;•&nbsp;&nbsp;[**Request a Feature**][issues-url]

</div>

---

## Features

- **Top-flush Notch HUD** — compact top-edge capsule (`#000000`) with a 60 fps audio-reactive wave, smooth spring transitions, drag-along-top positioning (double-click to recenter), and hover status preview without taskbar clutter.
- **Live Streaming Typing** — types committed words directly into the focused app via Unicode `SendInput`, with foreground window focus-lock and automatic clipboard fallback if focus changes or UIPI blocks input (e.g., elevated windows).
- **Parakeet TDT 0.6B v3 (int8 CPU)** — fast, fully local inference via `onnx-asr` and ONNX Runtime supporting **25 European languages** with automatic language detection.
- **Three Input Modes** — **Toggle** (press to start/stop), **Auto** (starts on trigger and stops automatically after configurable speech silence via Silero VAD), and **Push** (hold to talk, release to finish).
- **Three Performance Profiles** — **Economy** (2 threads, 600 ms), **Balanced** (4 threads, 400 ms), and **Max** (6 threads, 300 ms), with automatic first-run hardware recommendation and RTF benchmark safety fallback.
- **Global Shortcut (`Ctrl + Shift`)** — works across any app and can be customized from the settings panel.
- **System Tray & Floating Settings Panel** — toggle modes, language, auto-send (`Enter`), subtle sound cues, idle minimization, microphone selection, performance profile, silence timeout, and Windows startup.
- **Verified Auto-Updates** — checks GitHub Releases on launch or on demand, verifies installer downloads with SHA-256 checksums before running.

## Quick Start

1. Download `Transcrypty_v1.0.0_Setup.exe` from [Releases][release-url].
2. Run the installer (per-user install in `%LOCALAPPDATA%\Transcrypty` — no admin rights required).
   - During setup, you can review detected hardware, choose a performance profile, enable **Start with Windows**, and optionally disable Windows' built-in `Ctrl+Shift` keyboard layout toggle.
3. Launch Transcrypty and press <kbd>Ctrl</kbd> + <kbd>Shift</kbd>.
   - On first use, the Parakeet TDT 0.6B v3 (~660 MB) and Silero VAD models are downloaded once into `%LOCALAPPDATA%\Transcrypty\models\`.
4. Speak naturally — words stream directly to your cursor. Press <kbd>Ctrl</kbd> + <kbd>Shift</kbd> again (or pause in **Auto** mode, or release in **Push** mode) to finalize.

> **Note on `Ctrl + Shift` on Windows:** Windows uses `Ctrl + Shift` by default to switch keyboard layouts when multiple layouts are enabled. You can disable that Windows shortcut directly during installation, or pick a different global hotkey anytime inside **Settings → Advanced → Hotkey**.

## Modes & Performance Profiles

### Input Modes

| Mode | Behavior |
|------|----------|
| **Toggle** | Press hotkey once to start listening; press again to finalize. |
| **Auto** | Press hotkey to start; Silero VAD stops automatically after configurable silence (800–3000 ms). |
| **Push** | Hold hotkey while speaking; release to finalize. |

### Performance Profiles

| Profile | Threads | Streaming Step | Target Hardware |
|---------|---------|----------------|-----------------|
| **Economy** | 2 | 600 ms | `<= 4` logical cores or `< 8 GB` RAM |
| **Balanced** | 4 | 400 ms | Everyday 6–8 core laptops & desktops |
| **Max** | 6 | 300 ms | `>= 10` logical cores and `>= 16 GB` RAM |

## Supported Languages

Parakeet TDT 0.6B v3 automatically detects spoken speech across 25 European languages (`Auto` recommended):

`bg` Bulgarian · `cs` Czech · `da` Danish · `de` German · `el` Greek · `en` English · `es` Spanish · `et` Estonian · `fi` Finnish · `fr` French · `hr` Croatian · `hu` Hungarian · `it` Italian · `lt` Lithuanian · `lv` Latvian · `mt` Maltese · `nl` Dutch · `pl` Polish · `pt` Portuguese · `ro` Romanian · `ru` Russian · `sk` Slovak · `sl` Slovenian · `sv` Swedish · `uk` Ukrainian

## System Requirements

- **OS:** Windows 10 / 11 (64-bit)
- **CPU:** x86-64 processor with **AVX2** support
- **RAM:** 4 GB minimum (8 GB+ recommended)
- **Disk:** ~1 GB free space for the app and downloaded ONNX models

## Windows SmartScreen Notice

Transcrypty 1.0 binaries and installers are **unsigned open-source builds** distributed under the MIT License (no commercial Authenticode code-signing certificate is included in 1.0). Because the installer is unsigned, Windows Defender SmartScreen may display *"Windows protected your PC"* on first run.

If you downloaded the installer from the official [GitHub Releases][release-url] page, you can inspect the published `.sha256` checksum, click **More info** → **Run anyway**, or build the executable and installer directly from source below.

## Building from Source

**Prerequisites:**
- Windows 10/11 (64-bit)
- Python 3.14+
- [Inno Setup 6][inno-url] (required to build `Transcrypty_v1.0.0_Setup.exe`)

```bat
pip install -r requirements.txt pyinstaller
scripts\build.bat
```

`scripts\build.bat` regenerates the icon/installer bitmaps (`logo_source.py`), packages `dist\Transcrypty\Transcrypty.exe` via `pyinstaller Transcrypty.spec`, locates `ISCC.exe`, and compiles `Transcrypty_v1.0.0_Setup.exe`.

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Speech Recognition | [NVIDIA Parakeet TDT 0.6B v3][parakeet-url] (int8 CPU) via [onnx-asr][onnx-asr-url] & [ONNX Runtime][onnxruntime-url] |
| Voice Activity Detection | [Silero VAD][silero-url] (ONNX) |
| UI & Graphics | [PySide6][pyside6-url] (Qt 6) |
| Audio Capture | [sounddevice][sounddevice-url] |
| Text Injection | Win32 Unicode `SendInput` + Clipboard fallback |
| Packaging & Installer | [PyInstaller][pyinstaller-url] + [Inno Setup][inno-url] |

## Model Attribution

- **ASR Model:** **NVIDIA Parakeet TDT 0.6B v3** (`istupakov/parakeet-tdt-0.6b-v3-onnx`), licensed under [CC-BY-4.0][cc-by-4-url], running locally via [onnx-asr][onnx-asr-url].
- **VAD Model:** Silero VAD (`istupakov/silero-vad-onnx`), licensed under the MIT License.

## License

Distributed under the MIT License. See [`LICENSE`][license-url] for details.

---

<div align="center">

**[renato0x](https://github.com/renato0x)**

</div>

<!-- Badges -->
[license-badge]: https://img.shields.io/github/license/renato0x/Transcrypty?style=flat-square&color=blue
[release-badge]: https://img.shields.io/github/v/release/renato0x/Transcrypty?style=flat-square
[windows-badge]: https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-blue?style=flat-square&logo=windows&logoColor=white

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
[pyinstaller-url]: https://pyinstaller.org/
[inno-url]: https://jrsoftware.org/isinfo.php
[cc-by-4-url]: https://creativecommons.org/licenses/by/4.0/
