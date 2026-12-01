"""Record local model-loading memory; never claim this is a cloud memory limit."""
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
import platform
from pathlib import Path

from app.model_loader import ARTIFACTS_DIR, load_model_artifacts, load_alternative_model_artifacts


def resident_mib():
    if platform.system() == "Windows":
        class Memory(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                    "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                    "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")
            ]
        info = Memory()
        info.cb = ctypes.sizeof(info)
        process = ctypes.windll.kernel32.GetCurrentProcess
        process.restype = wintypes.HANDLE
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Memory), wintypes.DWORD]
        if not read(process(), ctypes.byref(info), info.cb):
            raise ctypes.WinError()
        return round(info.WorkingSetSize / (1024 * 1024), 2)
    if platform.system() == "Linux":
        resident_pages = int(Path("/proc/self/statm").read_text().split()[1])
        return round(resident_pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024), 2)
    raise RuntimeError("Memory profiling supports Windows and Linux.")


def profile():
    result = {"measured_at": datetime.now(timezone.utc).isoformat(), "os": platform.system(),
              "measurement": "Current resident process memory in an isolated model-loader process",
              "limitation": "Not full API memory or a hosted-service guarantee.",
              "baseline_mib": resident_mib()}
    default = load_model_artifacts()
    result["xgboost_loaded_mib"] = resident_mib()
    alternative = load_alternative_model_artifacts("random_forest")
    result["both_models_loaded_mib"] = resident_mib()
    result["loaded_versions"] = [default[3], alternative[3]]
    (ARTIFACTS_DIR / "historical_model_memory.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    profile()
