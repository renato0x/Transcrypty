import hashlib
import json
from pathlib import Path
import pytest

from core import updater


class FakeResponse:
    def __init__(self, body: bytes, headers=None):
        self._body = body
        self._pos = 0
        self.headers = headers or {"Content-Length": str(len(body))}

    def read(self, size=-1):
        if size is None or size < 0:
            chunk = self._body[self._pos:]
            self._pos = len(self._body)
            return chunk
        chunk = self._body[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_parse_version_handles_v_prefix_and_trailing_zeros():
    assert updater._parse_version("v1.0.0") == updater._parse_version("1.0")
    assert updater._parse_version("1.0.1") > updater._parse_version("1.0.0")
    assert updater._parse_version("1.0") > updater._parse_version("0.2")
    assert updater._parse_version("0.2") == updater._parse_version("0.2.0")


def test_parse_sha256_text_supports_raw_and_multi_line():
    digest_a = "a" * 64
    digest_b = "B" * 64

    assert updater.parse_sha256_text(f"  {digest_b}  \n") == digest_b.lower()
    assert updater.parse_sha256_text(
        f"{digest_a}  other.zip\n{digest_b}  Transcrypty_Setup_1.0.exe\n",
        filename="Transcrypty_Setup_1.0.exe",
    ) == digest_b.lower()

    with pytest.raises(ValueError):
        updater.parse_sha256_text("not-a-valid-hash")

    with pytest.raises(ValueError):
        updater.parse_sha256_text(
            f"{digest_a}  other.exe\n{digest_b}  another.exe\n",
            filename="Transcrypty_Setup_1.0.exe",
        )


def test_check_latest_returns_update_info_with_exe_and_sha256():
    payload = {
        "tag_name": "v1.0.0",
        "html_url": "https://github.com/renato0x/Transcrypty/releases/tag/v1.0.0",
        "assets": [
            {
                "name": "Transcrypty_Setup_1.0.0.exe",
                "browser_download_url": "https://example.test/Transcrypty_Setup_1.0.0.exe",
            },
            {
                "name": "Transcrypty_Setup_1.0.0.exe.sha256",
                "browser_download_url": "https://example.test/Transcrypty_Setup_1.0.0.exe.sha256",
            },
        ],
    }

    def fake_opener(req, timeout=10):
        assert req.full_url == updater.GITHUB_API
        return FakeResponse(json.dumps(payload).encode("utf-8"))

    info = updater.check_latest(current_version="0.2", opener=fake_opener, platform_name="win32")
    assert info == updater.UpdateInfo(
        version="1.0.0",
        installer_url="https://example.test/Transcrypty_Setup_1.0.0.exe",
        sha256_url="https://example.test/Transcrypty_Setup_1.0.0.exe.sha256",
        html_url="https://github.com/renato0x/Transcrypty/releases/tag/v1.0.0",
    )


def test_check_latest_returns_none_when_up_to_date():
    payload = {
        "tag_name": "v1.0.0",
        "html_url": "https://github.com/renato0x/Transcrypty/releases/tag/v1.0.0",
        "assets": [
            {
                "name": "Transcrypty_Setup_1.0.0.exe",
                "browser_download_url": "https://example.test/Transcrypty_Setup_1.0.0.exe",
            }
        ],
    }
    assert updater.check_latest(
        current_version="1.0",
        opener=lambda req, timeout=10: FakeResponse(json.dumps(payload).encode("utf-8")),
    ) is None


def test_download_and_verify_success_and_progress(tmp_path):
    installer_bytes = b"MZ" + (b"\x01\x02\x03\x04" * 4096)
    expected_sha = hashlib.sha256(installer_bytes).hexdigest()
    sha_body = f"{expected_sha}  Transcrypty_Setup_1.0.0.exe\n".encode("utf-8")

    info = updater.UpdateInfo(
        version="1.0.0",
        installer_url="https://example.test/Transcrypty_Setup_1.0.0.exe",
        sha256_url="https://example.test/Transcrypty_Setup_1.0.0.exe.sha256",
        html_url="https://example.test/release",
    )

    def fake_opener(req, timeout=30):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url.endswith(".sha256"):
            return FakeResponse(sha_body)
        return FakeResponse(installer_bytes)

    progress_values = []
    out_path = updater.download_and_verify(
        info,
        progress=progress_values.append,
        dest_dir=str(tmp_path),
        opener=fake_opener,
    )

    assert Path(out_path).exists()
    assert Path(out_path).read_bytes() == installer_bytes
    assert progress_values
    assert all(0.0 <= v <= 1.0 for v in progress_values)
    assert progress_values[-1] == 1.0


def test_download_and_verify_deletes_corrupted_file_on_mismatch(tmp_path):
    installer_bytes = b"corrupted-payload"
    wrong_sha = "0" * 64
    info = updater.UpdateInfo(
        version="1.0.0",
        installer_url="https://example.test/Transcrypty_Setup_1.0.0.exe",
        sha256_url="https://example.test/Transcrypty_Setup_1.0.0.exe.sha256",
        html_url="https://example.test/release",
    )

    def fake_opener(req, timeout=30):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url.endswith(".sha256"):
            return FakeResponse(f"{wrong_sha}  Transcrypty_Setup_1.0.0.exe".encode("utf-8"))
        return FakeResponse(installer_bytes)

    with pytest.raises(ValueError, match="SHA-256"):
        updater.download_and_verify(info, dest_dir=str(tmp_path), opener=fake_opener)

    assert not (tmp_path / "Transcrypty_Setup_1.0.0.exe").exists()


def test_launch_installer_passes_silent_restart_flags():
    launched = []

    def fake_spawner(args, **kwargs):
        launched.append((args, kwargs))

    updater.launch_installer(
        "C:\\Temp\\Transcrypty_Setup_1.0.0.exe",
        spawner=fake_spawner,
        platform_name="win32",
    )
    assert launched == [
        (
            [
                "C:\\Temp\\Transcrypty_Setup_1.0.0.exe",
                "/SILENT",
                "/CLOSEAPPLICATIONS",
                "/RESTARTAPPLICATIONS",
            ],
            {},
        )
    ]


def test_update_checker_signals_available_up_to_date_and_download(tmp_path, monkeypatch):
    checker = updater.UpdateChecker()
    events = []
    checker.update_available.connect(lambda info: events.append(("available", info.version)))
    checker.found.connect(lambda ver, url: events.append(("found", ver, url)))
    checker.up_to_date.connect(lambda: events.append(("up_to_date",)))
    checker.download_progress.connect(lambda pct: events.append(("progress", pct)))
    checker.ready_to_install.connect(lambda path: events.append(("ready", path)))
    checker.error.connect(lambda msg: events.append(("error", msg)))

    sample_info = updater.UpdateInfo(
        version="1.0.0",
        installer_url="https://example.test/Setup.exe",
        sha256_url="https://example.test/Setup.exe.sha256",
        html_url="https://example.test/rel",
    )

    monkeypatch.setattr(updater, "check_latest", lambda: sample_info)
    checker.run()
    assert ("available", "1.0.0") in events
    assert ("found", "1.0.0", "https://example.test/rel") in events

    events.clear()
    monkeypatch.setattr(updater, "check_latest", lambda: None)
    checker.run()
    assert events == [("up_to_date",)]

    events.clear()
    def fake_download(info, progress=None, dest_dir=None):
        if progress:
            progress(0.5)
            progress(1.0)
        return str(tmp_path / "Setup.exe")

    monkeypatch.setattr(updater, "download_and_verify", fake_download)
    checker.download(sample_info, dest_dir=str(tmp_path))
    assert ("progress", 0.5) in events
    assert ("progress", 1.0) in events
    assert ("ready", str(tmp_path / "Setup.exe")) in events

    events.clear()
    monkeypatch.setattr(updater, "check_latest", lambda: (_ for _ in ()).throw(RuntimeError("network down")))
    checker.run()
    assert events == [("error", "network down")]

    events.clear()
    monkeypatch.setattr(
        updater,
        "download_and_verify",
        lambda *a, **kw: (_ for _ in ()).throw(ValueError("bad sha")),
    )
    checker.download(sample_info, dest_dir=str(tmp_path))
    assert events == [("error", "bad sha")]


def test_download_and_verify_requires_sha256_url(tmp_path):
    info = updater.UpdateInfo(
        version="1.0.0",
        installer_url="https://example.test/Setup.exe",
        sha256_url="",
        html_url="https://example.test/rel",
    )
    with pytest.raises(ValueError, match="SHA-256"):
        updater.download_and_verify(info, dest_dir=str(tmp_path))


def test_check_latest_fails_closed_when_sha256_asset_missing():
    payload = {
        "tag_name": "v1.0.0",
        "html_url": "https://github.com/renato0x/Transcrypty/releases/tag/v1.0.0",
        "assets": [
            {
                "name": "Transcrypty_Setup_1.0.0.exe",
                "browser_download_url": "https://example.test/Transcrypty_Setup_1.0.0.exe",
            }
        ],
    }
    assert updater.check_latest(
        current_version="0.2",
        opener=lambda req, timeout=10: FakeResponse(json.dumps(payload).encode("utf-8")),
    ) is None


def test_parse_sha256_text_handles_utf8_bom_and_asterisk_prefix():
    digest = "c" * 64
    assert updater.parse_sha256_text(
        f"\ufeff{digest} *./dist/Transcrypty_Setup_1.0.0.exe\r\n",
        filename="Transcrypty_Setup_1.0.0.exe",
    ) == digest


def test_download_and_verify_rejects_non_http_url(tmp_path):
    info = updater.UpdateInfo(
        version="1.0.0",
        installer_url="file:///C:/Setup.exe",
        sha256_url="https://example.test/Setup.exe.sha256",
        html_url="https://example.test/rel",
    )
    with pytest.raises(ValueError, match="scheme"):
        updater.download_and_verify(info, dest_dir=str(tmp_path))


@pytest.mark.parametrize("bad_url", ["https://example.test/..", "https://example.test/."])
def test_download_and_verify_rejects_dot_segment_filename(tmp_path, bad_url):
    info = updater.UpdateInfo(
        version="1.0.0",
        installer_url=bad_url,
        sha256_url="https://example.test/Setup.exe.sha256",
        html_url="https://example.test/rel",
    )
    with pytest.raises(ValueError, match="Invalid installer filename"):
        updater.download_and_verify(info, dest_dir=str(tmp_path))


def test_select_platform_asset_windows_macos_linux():
    assets = [
        {"name": "Transcrypty_v1.0.0_Setup.exe", "browser_download_url": "https://x/win.exe"},
        {"name": "Transcrypty_v1.0.0_macOS_arm64.dmg", "browser_download_url": "https://x/arm.dmg"},
        {"name": "Transcrypty_v1.0.0_macOS_x64.dmg", "browser_download_url": "https://x/x64.dmg"},
        {"name": "Transcrypty_v1.0.0_Linux_x64.AppImage", "browser_download_url": "https://x/lin.AppImage"},
        {"name": "Transcrypty_v1.0.0_Linux_x64.tar.gz", "browser_download_url": "https://x/lin.tar.gz"},
    ]
    assert updater._select_platform_asset(assets, "win32", "AMD64")[0].endswith(".exe")
    assert updater._select_platform_asset(assets, "darwin", "arm64")[0].endswith("arm64.dmg")
    assert updater._select_platform_asset(assets, "darwin", "x86_64")[0].endswith("x64.dmg")
    assert updater._select_platform_asset(assets, "linux", "x86_64")[0].endswith(".AppImage")

    launched = []
    updater.launch_installer("/tmp/Transcrypty.dmg", spawner=launched.append, platform_name="darwin")
    assert launched[-1] == ["open", "/tmp/Transcrypty.dmg"]
    updater.launch_installer("/tmp/Transcrypty.AppImage", spawner=launched.append, platform_name="linux")
    assert launched[-1][0] == "xdg-open"
