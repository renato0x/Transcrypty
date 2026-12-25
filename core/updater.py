"""GitHub Releases update checker, SHA-256 verifier, and silent installer launcher."""
from dataclasses import dataclass
import hashlib
import os
import platform
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import json
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal

from version import VERSION

GITHUB_API = "https://api.github.com/repos/renato0x/Transcrypty/releases/latest"

_RAW_HEX_RE = re.compile(r"^([0-9a-fA-F]{64})$")
_LINE_HEX_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+)$")


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    installer_url: str
    sha256_url: str
    html_url: str


def _parse_version(v: str) -> tuple[int, ...]:
    cleaned = str(v or "").strip().lstrip("vV")
    if not cleaned:
        return (0,)
    nums: list[int] = []
    for part in cleaned.split("."):
        match = re.match(r"^(\d+)", part.strip())
        nums.append(int(match.group(1)) if match else 0)
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums) if nums else (0,)


def parse_sha256_text(text: str, filename: Optional[str] = None) -> str:
    cleaned = (text or "").lstrip("\ufeff")
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        raise ValueError("Empty SHA-256 checksum content.")

    entries: list[tuple[str, Optional[str]]] = []
    for line in lines:
        raw_match = _RAW_HEX_RE.match(line)
        if raw_match:
            entries.append((raw_match.group(1).lower(), None))
            continue
        line_match = _LINE_HEX_RE.match(line)
        if line_match:
            entries.append((line_match.group(1).lower(), line_match.group(2).strip()))

    if not entries:
        raise ValueError("No valid SHA-256 digest found.")

    if filename and any(name is not None for _, name in entries):
        target_base = os.path.basename(filename).lower()
        for digest, entry_name in entries:
            if entry_name and os.path.basename(entry_name).lower() == target_base:
                return digest
        raise ValueError(f"SHA-256 entry for {filename!r} not found.")

    if len(entries) == 1:
        return entries[0][0]

    raise ValueError("Ambiguous SHA-256 checksum file without matching filename.")


def _select_platform_asset(
    assets: list[dict],
    platform_name: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[tuple[str, str]]:
    plat = (platform_name or sys.platform).lower()
    mach = (machine or platform.machine()).lower()

    if plat == "win32":
        exe_assets = [
            (str(a.get("name", "")), str(a.get("browser_download_url", "")))
            for a in assets
            if str(a.get("name", "")).lower().endswith(".exe") and a.get("browser_download_url")
        ]
        if not exe_assets:
            return None
        for name, url in exe_assets:
            low = name.lower()
            if "setup" in low or "installer" in low:
                return name, url
        return exe_assets[0]

    if plat == "darwin":
        dmg_assets = [
            (str(a.get("name", "")), str(a.get("browser_download_url", "")))
            for a in assets
            if str(a.get("name", "")).lower().endswith(".dmg") and a.get("browser_download_url")
        ]
        if not dmg_assets:
            return None
        want_tokens = ("arm64", "aarch64") if mach in ("arm64", "aarch64") else ("x64", "x86_64", "intel")
        for name, url in dmg_assets:
            low = name.lower()
            if any(tok in low for tok in want_tokens):
                return name, url
        for name, url in dmg_assets:
            if "universal" in name.lower():
                return name, url
        return None

    appimage_assets = [
        (str(a.get("name", "")), str(a.get("browser_download_url", "")))
        for a in assets
        if str(a.get("name", "")).lower().endswith(".appimage") and a.get("browser_download_url")
    ]
    if appimage_assets:
        return appimage_assets[0]

    tar_assets = [
        (str(a.get("name", "")), str(a.get("browser_download_url", "")))
        for a in assets
        if str(a.get("name", "")).lower().endswith(".tar.gz") and a.get("browser_download_url")
    ]
    return tar_assets[0] if tar_assets else None


def check_latest(
    current_version: str = VERSION,
    opener=None,
    platform_name: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[UpdateInfo]:
    open_fn = opener or urllib.request.urlopen
    req = urllib.request.Request(
        GITHUB_API,
        headers={
            "User-Agent": "Transcrypty",
            "Accept": "application/vnd.github+json",
        },
    )
    with open_fn(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if data.get("draft") or data.get("prerelease"):
        return None

    latest = str(data.get("tag_name", "")).strip().lstrip("vV")
    if not latest or _parse_version(latest) <= _parse_version(current_version):
        return None

    assets = data.get("assets") or []
    selected = _select_platform_asset(assets, platform_name=platform_name, machine=machine)
    if selected is None:
        return None
    installer_name, installer_url = selected

    sha256_url = ""
    expected_sha_name = f"{installer_name}.sha256".lower()
    for asset in assets:
        name = str(asset.get("name", ""))
        url = str(asset.get("browser_download_url", ""))
        if name.lower() == expected_sha_name and url:
            sha256_url = url
            break
    if not sha256_url:
        for asset in assets:
            name = str(asset.get("name", ""))
            url = str(asset.get("browser_download_url", ""))
            if name.lower().endswith(".sha256") and url:
                sha256_url = url
                break

    if not sha256_url:
        return None

    return UpdateInfo(
        version=latest,
        installer_url=installer_url,
        sha256_url=sha256_url,
        html_url=str(data.get("html_url", "")),
    )


def _emit_progress(callback: Optional[Callable[[float], None]], value: float) -> None:
    if callback is None:
        return
    try:
        callback(max(0.0, min(1.0, float(value))))
    except Exception:
        pass


def _validate_http_url(url: str, label: str) -> None:
    scheme = urllib.parse.urlparse(url).scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported {label} URL scheme: {scheme!r}")


def download_and_verify(
    info: UpdateInfo,
    progress: Optional[Callable[[float], None]] = None,
    dest_dir: Optional[str] = None,
    opener=None,
) -> str:
    if not info.installer_url:
        raise ValueError("Missing installer download URL.")
    if not info.sha256_url:
        raise ValueError("Missing SHA-256 checksum URL.")
    _validate_http_url(info.installer_url, "installer")
    _validate_http_url(info.sha256_url, "SHA-256")

    parsed_name = os.path.basename(urllib.parse.urlparse(info.installer_url).path)
    if parsed_name in (".", ".."):
        raise ValueError("Invalid installer filename.")
    filename = parsed_name or f"Transcrypty_Setup_{info.version}.exe"
    if filename in ("", ".", "..") or "/" in filename or "\\" in filename:
        raise ValueError("Invalid installer filename.")

    open_fn = opener or urllib.request.urlopen
    target_dir = dest_dir or os.path.join(tempfile.gettempdir(), "Transcrypty_Update")
    os.makedirs(target_dir, exist_ok=True)
    installer_path = os.path.join(target_dir, filename)

    sha_req = urllib.request.Request(info.sha256_url, headers={"User-Agent": "Transcrypty"})
    with open_fn(sha_req, timeout=30) as sha_resp:
        sha_text = sha_resp.read().decode("utf-8")
    expected_digest = parse_sha256_text(sha_text, filename=filename)

    exe_req = urllib.request.Request(info.installer_url, headers={"User-Agent": "Transcrypty"})
    hasher = hashlib.sha256()
    try:
        with open_fn(exe_req, timeout=30) as exe_resp:
            headers = getattr(exe_resp, "headers", None) or {}
            raw_len = headers.get("Content-Length") if hasattr(headers, "get") else None
            try:
                total_bytes = int(raw_len) if raw_len is not None else 0
            except (TypeError, ValueError):
                total_bytes = 0

            downloaded = 0
            with open(installer_path, "wb") as out_f:
                while True:
                    chunk = exe_resp.read(65536)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if total_bytes > 0:
                        _emit_progress(progress, downloaded / total_bytes)
    except Exception:
        if os.path.exists(installer_path):
            try:
                os.remove(installer_path)
            except OSError:
                pass
        raise

    actual_digest = hasher.hexdigest().lower()
    if actual_digest != expected_digest.lower():
        if os.path.exists(installer_path):
            try:
                os.remove(installer_path)
            except OSError:
                pass
        raise ValueError(
            f"SHA-256 verification failed: expected {expected_digest}, got {actual_digest}"
        )

    _emit_progress(progress, 1.0)
    return installer_path


def launch_installer(
    installer_path: str,
    spawner=None,
    platform_name: Optional[str] = None,
) -> None:
    spawn_fn = spawner or subprocess.Popen
    plat = (platform_name or sys.platform).lower()
    if plat == "win32":
        spawn_fn(
            [
                installer_path,
                "/SILENT",
                "/CLOSEAPPLICATIONS",
                "/RESTARTAPPLICATIONS",
            ]
        )
    elif plat == "darwin":
        spawn_fn(["open", installer_path])
    else:
        if installer_path.lower().endswith(".appimage"):
            try:
                os.chmod(installer_path, 0o755)
            except OSError:
                pass
        target_dir = os.path.dirname(os.path.abspath(installer_path))
        spawn_fn(["xdg-open", target_dir])


class UpdateChecker(QObject):
    update_available = Signal(object)
    up_to_date = Signal()
    download_progress = Signal(float)
    ready_to_install = Signal(str)
    error = Signal(str)
    found = Signal(str, str)

    def run(self):
        try:
            info = check_latest()
            if info is not None:
                self.update_available.emit(info)
                self.found.emit(info.version, info.html_url)
            else:
                self.up_to_date.emit()
        except Exception as exc:
            self.error.emit(str(exc))

    def download(self, info: UpdateInfo, dest_dir: Optional[str] = None):
        try:
            path = download_and_verify(
                info,
                progress=self.download_progress.emit,
                dest_dir=dest_dir,
            )
            self.ready_to_install.emit(path)
        except Exception as exc:
            self.error.emit(str(exc))


UpdaterWorker = UpdateChecker
