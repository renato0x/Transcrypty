import os

from core import paths


def test_windows_paths():
    env = {"APPDATA": r"C:\Users\u\AppData\Roaming", "LOCALAPPDATA": r"C:\Users\u\AppData\Local"}
    assert paths.config_dir("win32", env=env, home_dir=r"C:\Users\u") == os.path.join(
        env["APPDATA"], "Transcrypty"
    )
    assert paths.models_dir("win32", env=env, home_dir=r"C:\Users\u") == os.path.join(
        env["LOCALAPPDATA"], "Transcrypty", "models"
    )
    assert paths.logs_dir("win32", env=env, home_dir=r"C:\Users\u") == os.path.join(
        env["APPDATA"], "Transcrypty", "logs"
    )


def test_macos_paths():
    home = "/Users/renato"
    assert paths.config_dir("darwin", env={}, home_dir=home) == os.path.join(
        home, "Library", "Application Support", "Transcrypty"
    )
    assert paths.models_dir("darwin", env={}, home_dir=home) == os.path.join(
        home, "Library", "Application Support", "Transcrypty", "models"
    )
    assert paths.logs_dir("darwin", env={}, home_dir=home) == os.path.join(
        home, "Library", "Logs", "Transcrypty"
    )


def test_linux_paths_with_and_without_xdg():
    home = "/home/renato"
    assert paths.config_dir("linux", env={}, home_dir=home) == os.path.join(
        home, ".config", "transcrypty"
    )
    assert paths.models_dir("linux", env={}, home_dir=home) == os.path.join(
        home, ".local", "share", "transcrypty", "models"
    )
    assert paths.logs_dir("linux", env={}, home_dir=home) == os.path.join(
        home, ".local", "state", "transcrypty", "logs"
    )

    xdg = {
        "XDG_CONFIG_HOME": "/tmp/cfg",
        "XDG_DATA_HOME": "/tmp/data",
        "XDG_STATE_HOME": "/tmp/state",
    }
    assert paths.config_dir("linux", env=xdg, home_dir=home) == os.path.join("/tmp/cfg", "transcrypty")
    assert paths.models_dir("linux", env=xdg, home_dir=home) == os.path.join(
        "/tmp/data", "transcrypty", "models"
    )
    assert paths.logs_dir("linux", env=xdg, home_dir=home) == os.path.join(
        "/tmp/state", "transcrypty", "logs"
    )
