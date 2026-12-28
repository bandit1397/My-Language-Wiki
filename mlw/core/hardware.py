"""컴퓨터 사양 확인 (Windows API 와 레지스트리만 사용)."""

from __future__ import annotations

import ctypes
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

GB = 1024**3


@dataclass
class Hardware:
    cpu: str
    threads: int
    ram_gb: float
    gpu: str
    vram_gb: float
    disk_free_gb: float

    @property
    def mode(self) -> str:
        if self.vram_gb >= 7.5 and self.ram_gb >= 15:
            return "고성능 모드"
        if self.ram_gb >= 15:
            return "일반 모드"
        return "저사양 모드"

    @property
    def model_advice(self) -> str:
        return {
            "저사양 모드": "20~40억(2B~4B) 매개변수급 4비트 양자화 모델",
            "일반 모드": "70~80억(7B~8B) 매개변수급 4비트 양자화 모델",
            "고성능 모드": "80~140억(8B~14B) 매개변수급 4비트 양자화 모델",
        }[self.mode]


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong)
        for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                  "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")
    ]


def _memory(field: str) -> float:
    try:
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return getattr(status, field) / GB
    except (AttributeError, OSError):
        return 0.0


def _ram_gb() -> float:
    return _memory("ullTotalPhys")


def available_ram_gb() -> float:
    """지금 바로 쓸 수 있는 메모리."""
    return _memory("ullAvailPhys")


def _cpu_name() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except (ImportError, OSError):
        return "확인 불가"


def _gpu() -> tuple[str, float]:
    """그래픽 메모리가 가장 큰 어댑터."""
    best = ("확인 불가", 0.0)
    try:
        import winreg
        root = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        for i in range(16):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{root}\\{i:04d}") as key:
                    name = str(winreg.QueryValueEx(key, "DriverDesc")[0])
                    try:
                        size = int(winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]) / GB
                    except (OSError, ValueError, TypeError):
                        size = 0.0
                    if best[0] == "확인 불가" or size > best[1]:
                        best = (name, size)
            except OSError:
                continue
    except ImportError:
        pass
    return best


def detect(data_path: Path) -> Hardware:
    probe = data_path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free / GB
    except OSError:
        free = 0.0
    gpu, vram = _gpu()
    return Hardware(_cpu_name(), os.cpu_count() or 1, _ram_gb(), gpu, vram, free)


def idle_seconds() -> float:
    """마지막으로 키보드나 마우스를 쓴 뒤 지난 시간. 무엇을 눌렀는지는 알 수 없다."""
    class Info(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]
    info = Info(ctypes.sizeof(Info))
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - info.time) & 0xFFFFFFFF) / 1000


def network_connected() -> bool | None:
    """Windows 가 네트워크에 연결되어 있다고 보는지. 아무것도 보내지 않는다. 알 수 없으면 None."""
    try:
        return bool(ctypes.WinDLL("wininet").InternetGetConnectedState(ctypes.byref(ctypes.c_ulong()), 0))
    except (OSError, AttributeError):
        return None
