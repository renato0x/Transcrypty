"""Hardware capability detection, profile recommendation, and quick RTF benchmark."""
from dataclasses import dataclass
import ctypes
import os
import platform
import struct
import subprocess
import sys
import time
from typing import Callable, Optional

import numpy as np

PROFILE_SETTINGS = {
    "economy": {"threads": 2, "step_ms": 600},
    "balanced": {"threads": 4, "step_ms": 400},
    "max": {"threads": 6, "step_ms": 300},
}

_PF_AVX2_INSTRUCTIONS_AVAILABLE = 40
_DOWNGRADE_MAP = {
    "max": "balanced",
    "balanced": "economy",
    "economy": "economy",
}


@dataclass(frozen=True)
class HardwareInfo:
    ram_gb: float
    logical_cores: int
    avx2: bool
    is_64bit: bool
    gpu_name: str
    has_nvidia: bool


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _detect_ram_gb() -> float:
    try:
        if sys.platform == "win32" and hasattr(ctypes, "windll") and hasattr(ctypes.windll, "kernel32"):
            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 2)
        if sys.platform == "darwin":
            proc = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip().isdigit():
                return round(int(proc.stdout.strip()) / (1024 ** 3), 2)
        if os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].isdigit():
                            return round(int(parts[1]) / (1024 ** 2), 2)
    except Exception:
        pass
    return 0.0


def _detect_logical_cores() -> int:
    return max(1, os.cpu_count() or 1)


def _detect_is_64bit() -> bool:
    machine = platform.machine().lower()
    return (
        struct.calcsize("P") == 8
        or machine in {"amd64", "x86_64", "arm64", "aarch64"}
        or bool(os.environ.get("PROCESSOR_ARCHITEW6432"))
    )


def _detect_avx2() -> bool:
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        return True
    try:
        if sys.platform == "win32" and hasattr(ctypes, "windll") and hasattr(ctypes.windll, "kernel32"):
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(_PF_AVX2_INSTRUCTIONS_AVAILABLE))
        if sys.platform == "darwin":
            proc = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.leaf7_features"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0:
                return "AVX2" in proc.stdout.upper().split()
        if os.path.exists("/proc/cpuinfo"):
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("flags"):
                        return "avx2" in line.lower().split()
    except Exception:
        pass
    return False


def _query_gpu_wmi() -> list[str] | None:
    try:
        import wmi  # type: ignore

        client = wmi.WMI()
        return [
            str(gpu.Name).strip()
            for gpu in client.Win32_VideoController()
            if getattr(gpu, "Name", None)
        ]
    except Exception:
        return None


def _detect_gpu() -> tuple[str, bool]:
    names: list[str] = []
    if sys.platform == "win32":
        wmi_names = _query_gpu_wmi()
        if wmi_names is not None:
            names = wmi_names
        else:
            try:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    creationflags=creationflags,
                )
                if proc.returncode == 0 and proc.stdout:
                    names = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            except Exception:
                names = []
    elif sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["system_profiler", "SPDisplaysDataType"],
                capture_output=True,
                text=True,
                timeout=6,
            )
            if proc.returncode == 0 and proc.stdout:
                for line in proc.stdout.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("Chipset Model:"):
                        val = stripped.split(":", 1)[1].strip()
                        if val:
                            names.append(val)
        except Exception:
            names = []
    else:
        try:
            proc = subprocess.run(
                ["lspci"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0 and proc.stdout:
                for line in proc.stdout.splitlines():
                    low = line.lower()
                    if any(tag in low for tag in ("vga compatible", "3d controller", "display controller")):
                        parts = line.split(":", 2)
                        val = parts[-1].strip() if parts else line.strip()
                        if val:
                            names.append(val)
        except Exception:
            names = []

    cleaned = [n for n in names if n]
    gpu_name = ", ".join(cleaned)
    has_nvidia = any("nvidia" in n.lower() for n in cleaned)
    return gpu_name, has_nvidia


def detect_hardware() -> HardwareInfo:
    gpu_name, has_nvidia = _detect_gpu()
    return HardwareInfo(
        ram_gb=_detect_ram_gb(),
        logical_cores=_detect_logical_cores(),
        avx2=_detect_avx2(),
        is_64bit=_detect_is_64bit(),
        gpu_name=gpu_name,
        has_nvidia=has_nvidia,
    )


def recommend_profile(hw: HardwareInfo) -> str:
    if hw.logical_cores <= 4 or hw.ram_gb < 8.0:
        return "economy"
    if hw.logical_cores >= 10 and hw.ram_gb >= 16.0:
        return "max"
    return "balanced"


def meets_minimum(hw: HardwareInfo, machine: Optional[str] = None) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    mach = (machine or platform.machine()).lower()
    if not hw.is_64bit:
        reasons.append("A 64-bit operating system is required.")
    if mach not in {"arm64", "aarch64"} and not hw.avx2:
        reasons.append("CPU AVX2 instructions are required.")
    if hw.ram_gb < 4.0:
        reasons.append("At least 4 GB of RAM is required.")
    return len(reasons) == 0, reasons


def benchmark_profile(
    engine_factory: Callable[[int], object],
    profile: str,
    duration_s: float = 2.0,
) -> str:
    current = profile if profile in PROFILE_SETTINGS else "balanced"
    threads = PROFILE_SETTINGS[current]["threads"]
    engine = engine_factory(threads)
    try:
        if hasattr(engine, "load") and not getattr(engine, "loaded", False):
            engine.load()
        sample_count = max(1600, int(16000 * duration_s))
        audio = np.zeros(sample_count, dtype=np.float32)

        t0 = time.perf_counter()
        if hasattr(engine, "recognize"):
            engine.recognize(audio)
        elif hasattr(engine, "transcribe"):
            engine.transcribe(audio)
        else:
            engine(audio)
        elapsed = time.perf_counter() - t0
    finally:
        if hasattr(engine, "unload"):
            try:
                engine.unload()
            except Exception:
                pass

    actual_duration = sample_count / 16000.0
    rtf = elapsed / actual_duration
    if rtf > 0.5:
        return _DOWNGRADE_MAP[current]
    return current
