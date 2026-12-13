"""Private capacity report. Values describe one observation, never model fit or permission."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MAX_MIB = 1 << 40
MAX_GPUS = 16
DISCRETE_MIB = 4 * 1024  # j299 I15 classification only
Vendor = Literal["nvidia", "amd", "intel", "apple", "other"]
VENDORS = ("nvidia", "amd", "intel", "apple", "other")


@dataclass(frozen=True)
class Gpu:
    vendor: Vendor
    total: int | None = None
    free: int | None = None


def _amount(value: int | None, *, minimum: int = 0) -> int | None:
    return value if type(value) is int and minimum <= value <= MAX_MIB else None


def _pair(total: int | None, free: int | None) -> tuple[int | None, int | None]:
    total, free = _amount(total, minimum=1), _amount(free)
    return total, free if total is not None and free is not None and free <= total else None


def _cards(devices: list[Gpu] | None) -> list[Gpu] | None:
    if type(devices) is not list or len(devices) > MAX_GPUS:
        return None
    cards = []
    for device in devices:
        if type(device) is not Gpu or type(device.vendor) is not str or device.vendor not in VENDORS:
            return None
        cards.append(Gpu(device.vendor, *_pair(device.total, device.free)))
    return cards


def _memory(cards: list[Gpu] | None, hint: bool | None, ram: int | None) -> tuple[str, int | None]:
    # A large adapter on an APU may be a BIOS reservation. Never combine cards or add system RAM.
    unknown = ("unknown", None)
    if not cards:
        return unknown
    nvidia = [gpu for gpu in cards if gpu.vendor == "nvidia"]
    candidates = nvidia or cards
    totals = [gpu.total for gpu in candidates if gpu.total is not None]
    if len(totals) != len(candidates):
        return unknown
    largest = max(totals)
    if nvidia:
        return "dedicated", largest
    if any(gpu.vendor == "other" for gpu in cards):
        return unknown
    if largest >= DISCRETE_MIB:
        return ("dedicated", largest) if hint is False else unknown
    if hint is True and ram is not None:
        return "unified", ram
    return unknown


def report(*, ram: int | None = None, free: int | None = None, commit_free: int | None = None,
           disk: int | None = None, disk_free: int | None = None, gpus: list[Gpu] | None = None,
           unified_hint: bool | None = None) -> dict:
    """All inputs in MiB. Only these fixed fields and validated enums may leave the reader."""
    ram, free = _pair(ram, free)
    disk, disk_free = _pair(disk, disk_free)
    cards = _cards(gpus)
    memory, capacity = _memory(cards, unified_hint, ram)
    return {
        "ramMiB": ram, "freeMiB": free, "commitFreeMiB": _amount(commit_free),
        "diskMiB": disk, "diskFreeMiB": disk_free, "memory": memory, "capacityMiB": capacity,
        "gpus": None if cards is None else [
            {"vendor": gpu.vendor, "totalMiB": gpu.total, "freeMiB": gpu.free} for gpu in cards],
        "fit": "unmeasured",
    }
