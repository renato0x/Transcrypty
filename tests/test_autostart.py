import os
import sys

from core import autostart


class FakeKey:
    def __init__(self, store, path):
        self._store = store
        self._path = path

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeWinreg:
    HKEY_CURRENT_USER = object()
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self):
        self.values = {}

    def OpenKey(self, hive, subkey, reserved=0, access=0):
        if (hive, subkey) not in self.values:
            raise FileNotFoundError(subkey)
        return FakeKey(self.values, (hive, subkey))

    def CreateKey(self, hive, subkey):
        self.values.setdefault((hive, subkey), {})
        return FakeKey(self.values, (hive, subkey))

    def QueryValueEx(self, key, name):
        bucket = self.values.get(key._path, {})
        if name not in bucket:
            raise FileNotFoundError(name)
        return (bucket[name], self.REG_SZ)

    def SetValueEx(self, key, name, reserved, reg_type, value):
        self.values[key._path][name] = value

    def DeleteValue(self, key, name):
        bucket = self.values.get(key._path, {})
        if name not in bucket:
            raise FileNotFoundError(name)
        del bucket[name]

    def CloseKey(self, key):
        pass


def test_default_command_script_vs_frozen(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    cmd = autostart.default_command()
    assert cmd.startswith(f'"{sys.executable}" ')
    assert cmd.endswith(f'"{os.path.abspath("transcrypty.py")}"')

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    frozen_cmd = autostart.default_command()
    assert frozen_cmd == f'"{sys.executable}"'


def test_is_enabled_and_set_enabled_uses_injected_registry():
    reg = FakeWinreg()
    assert autostart.is_enabled(reg_mod=reg) is False

    assert autostart.set_enabled(True, command='"C:\\App\\Transcrypty.exe"', reg_mod=reg) is True
    assert autostart.is_enabled(reg_mod=reg) is True
    assert reg.values[(reg.HKEY_CURRENT_USER, autostart.RUN_KEY)][autostart.APP_NAME] == '"C:\\App\\Transcrypty.exe"'

    assert autostart.set_enabled(False, reg_mod=reg) is True
    assert autostart.is_enabled(reg_mod=reg) is False

    # Disabling again when already absent stays safe and returns True
    assert autostart.set_enabled(False, reg_mod=reg) is True


def test_set_enabled_uses_default_command_when_omitted(monkeypatch):
    reg = FakeWinreg()
    monkeypatch.setattr(autostart, "default_command", lambda: '"python.exe" "transcrypty.py"')
    assert autostart.set_enabled(True, reg_mod=reg) is True
    assert reg.values[(reg.HKEY_CURRENT_USER, autostart.RUN_KEY)][autostart.APP_NAME] == '"python.exe" "transcrypty.py"'


def test_registry_oserror_handled_cleanly():
    class BrokenWinreg(FakeWinreg):
        def CreateKey(self, hive, subkey):
            raise OSError("access denied")

        def OpenKey(self, hive, subkey, reserved=0, access=0):
            raise OSError("access denied")

    reg = BrokenWinreg()
    assert autostart.is_enabled(reg_mod=reg) is False
    assert autostart.set_enabled(True, command="x", reg_mod=reg) is False
    assert autostart.set_enabled(False, reg_mod=reg) is False


def test_default_command_resolves_repo_entry_from_different_cwd(monkeypatch, tmp_path):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.chdir(tmp_path)
    cmd = autostart.default_command()
    expected_entry = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(autostart.__file__)), "..", "transcrypty.py")
    )
    assert cmd == f'"{sys.executable}" "{expected_entry}"'


def test_is_enabled_rejects_empty_or_whitespace_value():
    reg = FakeWinreg()
    reg.values[(reg.HKEY_CURRENT_USER, autostart.RUN_KEY)] = {autostart.APP_NAME: "   "}
    assert autostart.is_enabled(reg_mod=reg) is False
