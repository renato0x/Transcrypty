from types import SimpleNamespace
import numpy as np
import pytest

from core import hardware


def test_profile_settings_constants():
    assert hardware.PROFILE_SETTINGS == {
        "economy": {"threads": 2, "step_ms": 600},
        "balanced": {"threads": 4, "step_ms": 400},
        "max": {"threads": 6, "step_ms": 300},
    }


def test_recommend_profile_tiers():
    # Economy: <= 4 logical cores OR < 8 GB RAM
    assert hardware.recommend_profile(
        hardware.HardwareInfo(ram_gb=16.0, logical_cores=4, avx2=True, is_64bit=True, gpu_name="", has_nvidia=False)
    ) == "economy"
    assert hardware.recommend_profile(
        hardware.HardwareInfo(ram_gb=6.0, logical_cores=12, avx2=True, is_64bit=True, gpu_name="", has_nvidia=False)
    ) == "economy"

    # Max: >= 10 logical cores AND >= 16 GB RAM
    assert hardware.recommend_profile(
        hardware.HardwareInfo(ram_gb=16.0, logical_cores=10, avx2=True, is_64bit=True, gpu_name="", has_nvidia=False)
    ) == "max"
    assert hardware.recommend_profile(
        hardware.HardwareInfo(ram_gb=32.0, logical_cores=16, avx2=True, is_64bit=True, gpu_name="NVIDIA RTX 4070", has_nvidia=True)
    ) == "max"

    # Balanced: in between
    assert hardware.recommend_profile(
        hardware.HardwareInfo(ram_gb=8.0, logical_cores=8, avx2=True, is_64bit=True, gpu_name="", has_nvidia=False)
    ) == "balanced"
    assert hardware.recommend_profile(
        hardware.HardwareInfo(ram_gb=12.0, logical_cores=12, avx2=True, is_64bit=True, gpu_name="", has_nvidia=False)
    ) == "balanced"


def test_meets_minimum_checks_all_requirements():
    ok, reasons = hardware.meets_minimum(
        hardware.HardwareInfo(ram_gb=4.0, logical_cores=4, avx2=True, is_64bit=True, gpu_name="", has_nvidia=False),
        machine="x86_64",
    )
    assert ok is True
    assert reasons == []

    ok_bad, reasons_bad = hardware.meets_minimum(
        hardware.HardwareInfo(ram_gb=3.5, logical_cores=4, avx2=False, is_64bit=False, gpu_name="", has_nvidia=False),
        machine="x86_64",
    )
    assert ok_bad is False
    assert len(reasons_bad) == 3
    joined = " ".join(reasons_bad).lower()
    assert "64" in joined
    assert "avx2" in joined
    assert "4" in joined or "ram" in joined


def test_detect_hardware_collects_system_and_gpu(monkeypatch):
    monkeypatch.setattr(hardware, "_detect_ram_gb", lambda: 16.0)
    monkeypatch.setattr(hardware, "_detect_logical_cores", lambda: 12)
    monkeypatch.setattr(hardware, "_detect_avx2", lambda: True)
    monkeypatch.setattr(hardware, "_detect_is_64bit", lambda: True)
    monkeypatch.setattr(hardware, "_detect_gpu", lambda: ("NVIDIA GeForce RTX 3060", True))

    hw = hardware.detect_hardware()
    assert hw == hardware.HardwareInfo(
        ram_gb=16.0,
        logical_cores=12,
        avx2=True,
        is_64bit=True,
        gpu_name="NVIDIA GeForce RTX 3060",
        has_nvidia=True,
    )


def test_detect_gpu_powershell_fallback_handles_nvidia_and_errors(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout="Intel(R) UHD Graphics\nNVIDIA GeForce RTX 3060\n")

    monkeypatch.setattr(hardware.sys, "platform", "win32")
    monkeypatch.setattr(hardware, "_query_gpu_wmi", lambda: None)
    monkeypatch.setattr(hardware.subprocess, "run", fake_run)

    name, has_nvidia = hardware._detect_gpu()
    assert "NVIDIA GeForce RTX 3060" in name
    assert has_nvidia is True
    assert len(calls) == 1
    assert calls[0][1].get("timeout") is not None

    # Error / timeout fallback returns empty safely without raising
    monkeypatch.setattr(hardware.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(OSError("no ps")))
    name2, has_nvidia2 = hardware._detect_gpu()
    assert name2 == ""
    assert has_nvidia2 is False


def test_detect_hardware_real_smoke():
    hw = hardware.detect_hardware()
    assert isinstance(hw, hardware.HardwareInfo)
    assert hw.ram_gb > 0
    assert hw.logical_cores >= 1
    assert isinstance(hw.avx2, bool)
    assert isinstance(hw.is_64bit, bool)
    assert isinstance(hw.gpu_name, str)
    assert isinstance(hw.has_nvidia, bool)


def test_benchmark_profile_keeps_fast_profile_and_downgrades_slow_profile(monkeypatch):
    seen = {}

    class FakeEngine:
        def __init__(self, threads):
            seen["threads"] = threads
            self.loaded = False

        def load(self):
            self.loaded = True

        def recognize(self, audio):
            seen["samples"] = len(audio)
            seen["dtype"] = audio.dtype
            return []

        def unload(self):
            self.loaded = False

    # Fast pass: elapsed = 0.2s on 2.0s audio -> RTF 0.1 <= 0.5 -> stays "max"
    ticks = iter([10.0, 10.2])
    monkeypatch.setattr(hardware.time, "perf_counter", lambda: next(ticks))
    assert hardware.benchmark_profile(FakeEngine, "max", duration_s=2.0) == "max"
    assert seen["threads"] == 6
    assert seen["samples"] == 32000
    assert seen["dtype"] == np.float32

    # Slow pass: elapsed = 1.5s on 2.0s audio -> RTF 0.75 > 0.5 -> max -> balanced
    ticks = iter([20.0, 21.5])
    monkeypatch.setattr(hardware.time, "perf_counter", lambda: next(ticks))
    assert hardware.benchmark_profile(FakeEngine, "max", duration_s=2.0) == "balanced"

    # Slow pass: balanced -> economy
    ticks = iter([30.0, 31.5])
    monkeypatch.setattr(hardware.time, "perf_counter", lambda: next(ticks))
    assert hardware.benchmark_profile(FakeEngine, "balanced", duration_s=2.0) == "economy"
    assert seen["threads"] == 4

    # Slow pass: economy stays economy
    ticks = iter([40.0, 42.0])
    monkeypatch.setattr(hardware.time, "perf_counter", lambda: next(ticks))
    assert hardware.benchmark_profile(FakeEngine, "economy", duration_s=2.0) == "economy"
    assert seen["threads"] == 2


def test_detect_ram_avx2_and_is_64bit_edge_cases(monkeypatch):
    # WOW64 env var should count as 64-bit even if pointer size / machine appear 32-bit
    monkeypatch.setattr(hardware.struct, "calcsize", lambda fmt: 4)
    monkeypatch.setattr(hardware.platform, "machine", lambda: "x86")
    monkeypatch.setenv("PROCESSOR_ARCHITEW6432", "AMD64")
    assert hardware._detect_is_64bit() is True

    monkeypatch.delenv("PROCESSOR_ARCHITEW6432", raising=False)
    assert hardware._detect_is_64bit() is False

    # Missing kernel32 windll fallback returns safe defaults without raising
    monkeypatch.setattr(hardware.sys, "platform", "win32")
    monkeypatch.setattr(hardware, "ctypes", SimpleNamespace())
    monkeypatch.setattr(hardware.os.path, "exists", lambda _p: False)
    assert hardware._detect_ram_gb() == 0.0
    assert hardware._detect_avx2() is False
    ok, reasons = hardware.meets_minimum(
        hardware.HardwareInfo(ram_gb=0.0, logical_cores=4, avx2=False, is_64bit=False, gpu_name="", has_nvidia=False),
        machine="x86_64",
    )
    assert ok is False
    assert len(reasons) == 3

    # ARM64 systems do not require x86 AVX2
    ok_arm, reasons_arm = hardware.meets_minimum(
        hardware.HardwareInfo(ram_gb=8.0, logical_cores=8, avx2=False, is_64bit=True, gpu_name="Apple M3", has_nvidia=False),
        machine="arm64",
    )
    assert ok_arm is True
    assert reasons_arm == []


def test_benchmark_profile_handles_non_positive_duration_and_unload_error(monkeypatch):
    class UnloadErrorEngine:
        def __init__(self, threads):
            self.loaded = True

        def transcribe(self, audio):
            return "ok"

        def unload(self):
            raise RuntimeError("cleanup boom")

    ticks = iter([1.0, 1.01])
    monkeypatch.setattr(hardware.time, "perf_counter", lambda: next(ticks))
    assert hardware.benchmark_profile(UnloadErrorEngine, "unknown", duration_s=0.0) == "balanced"
