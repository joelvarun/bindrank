"""Read the live device tree, including the rank the kernel actually used.

Everything here goes through SetupAPI with ctypes, so there is no dependency
and no elevation: SetupDiGetDevicePropertyW exposes the hardware id list, the
compatible id list, and the driver properties Windows recorded when it bound
the device, DEVPKEY_Device_DriverRank among them.
"""

from __future__ import annotations

import ctypes
import datetime
import hashlib
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

DIGCF_PRESENT = 0x02
DIGCF_ALLCLASSES = 0x04

DEVPROP_TYPE_STRING = 0x12
DEVPROP_TYPE_STRING_LIST = 0x2012
DEVPROP_TYPE_UINT32 = 0x07
DEVPROP_TYPE_FILETIME = 0x10

DEVPKEY_DEVICE = "{a45c254e-df1c-4efd-8020-67d146a850e0}"
DEVPKEY_DRIVER = "{a8b865dd-2e3d-4094-ad97-e593a70c75d6}"

PROPERTY_KEYS = {
    "description": (DEVPKEY_DEVICE, 2),
    "hardware_ids": (DEVPKEY_DEVICE, 3),
    "compatible_ids": (DEVPKEY_DEVICE, 4),
    "class_name": (DEVPKEY_DEVICE, 9),
    "driver_date": (DEVPKEY_DRIVER, 2),
    "driver_version": (DEVPKEY_DRIVER, 3),
    "bound_inf": (DEVPKEY_DRIVER, 5),
    "bound_section": (DEVPKEY_DRIVER, 6),
    "matching_device_id": (DEVPKEY_DRIVER, 8),
    "provider": (DEVPKEY_DRIVER, 9),
    "recorded_rank": (DEVPKEY_DRIVER, 14),
}


@dataclass
class Device:
    """A present device plus the binding Windows chose for it."""

    instance_id: str
    description: str = ""
    class_name: str = ""
    hardware_ids: List[str] = field(default_factory=list)
    compatible_ids: List[str] = field(default_factory=list)
    bound_inf: str = ""
    bound_section: str = ""
    matching_device_id: str = ""
    recorded_rank: Optional[int] = None
    driver_version: str = ""
    driver_date: str = ""
    provider: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: dict) -> "Device":
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def redacted(self, tag: str) -> "Device":
        """Replace the instance id, which can carry a serial number."""
        clone = Device.from_dict(self.to_dict())
        clone.instance_id = tag
        return clone


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, text: str) -> "_GUID":
        parts = text.strip("{}").split("-")
        guid = cls()
        guid.Data1 = int(parts[0], 16)
        guid.Data2 = int(parts[1], 16)
        guid.Data3 = int(parts[2], 16)
        for i, byte in enumerate(bytes.fromhex(parts[3] + parts[4])):
            guid.Data4[i] = byte
        return guid


class _DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_ulong)]


class _SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("ClassGuid", _GUID),
        ("DevInst", ctypes.c_ulong),
        ("Reserved", ctypes.POINTER(ctypes.c_ulong)),
    ]


def _filetime_to_date(value: int) -> str:
    if not value:
        return ""
    seconds = value / 10000000 - 11644473600
    try:
        return datetime.datetime.utcfromtimestamp(seconds).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


class _SetupApi:
    """Thin ctypes wrapper, created only on Windows."""

    def __init__(self) -> None:
        self.dll = ctypes.WinDLL("setupapi", use_last_error=True)
        self.dll.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        self.dll.SetupDiGetDevicePropertyW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            ctypes.POINTER(_DEVPROPKEY),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ubyte),
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.c_ulong,
        ]
        self.dll.SetupDiGetDeviceInstanceIdW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            ctypes.c_wchar_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
        ]

    def property(self, handle, info, guid: str, pid: int):
        key = _DEVPROPKEY()
        key.fmtid = _GUID.parse(guid)
        key.pid = pid
        ptype = ctypes.c_ulong(0)
        needed = ctypes.c_ulong(0)
        self.dll.SetupDiGetDevicePropertyW(
            handle, ctypes.byref(info), ctypes.byref(key), ctypes.byref(ptype),
            None, 0, ctypes.byref(needed), 0)
        if needed.value == 0:
            return None
        buf = (ctypes.c_ubyte * needed.value)()
        ok = self.dll.SetupDiGetDevicePropertyW(
            handle, ctypes.byref(info), ctypes.byref(key), ctypes.byref(ptype),
            buf, needed.value, None, 0)
        if not ok:
            return None
        return self._decode(bytes(buf), ptype.value)

    @staticmethod
    def _decode(raw: bytes, ptype: int):
        if ptype == DEVPROP_TYPE_UINT32:
            return int.from_bytes(raw[:4], "little")
        if ptype == DEVPROP_TYPE_FILETIME:
            return _filetime_to_date(int.from_bytes(raw[:8], "little"))
        if ptype in (DEVPROP_TYPE_STRING, DEVPROP_TYPE_STRING_LIST):
            text = raw.decode("utf-16-le", "replace").rstrip("\x00")
            items = [part for part in text.split("\x00") if part]
            if ptype == DEVPROP_TYPE_STRING_LIST:
                return items
            return items[0] if items else ""
        return None

    def instance_id(self, handle, info) -> str:
        buf = ctypes.create_unicode_buffer(512)
        needed = ctypes.c_ulong(0)
        ok = self.dll.SetupDiGetDeviceInstanceIdW(
            handle, ctypes.byref(info), buf, 512, ctypes.byref(needed))
        return buf.value if ok else ""


def enumerate_devices(present_only: bool = True) -> List[Device]:
    """Every device in the tree, with the driver properties Windows stored."""
    if not sys.platform.startswith("win"):
        raise RuntimeError("enumerate_devices needs Windows; load a saved corpus instead")
    api = _SetupApi()
    flags = DIGCF_ALLCLASSES | (DIGCF_PRESENT if present_only else 0)
    handle = api.dll.SetupDiGetClassDevsW(None, None, None, flags)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    devices: List[Device] = []
    position = 0
    while True:
        info = _SP_DEVINFO_DATA()
        info.cbSize = ctypes.sizeof(_SP_DEVINFO_DATA)
        if not api.dll.SetupDiEnumDeviceInfo(ctypes.c_void_p(handle), position, ctypes.byref(info)):
            break
        position += 1
        device = Device(instance_id=api.instance_id(handle, info))
        for name, (guid, pid) in PROPERTY_KEYS.items():
            value = api.property(handle, info, guid, pid)
            if value is not None:
                setattr(device, name, value)
        devices.append(device)
    api.dll.SetupDiDestroyDeviceInfoList(ctypes.c_void_p(handle))
    return devices


def with_ground_truth(devices: Sequence[Device]) -> List[Device]:
    """Devices that carry a recorded rank, the ones a model can be scored on."""
    return [d for d in devices if d.recorded_rank is not None and d.bound_inf]


def anonymise(devices: Sequence[Device]) -> List[Device]:
    """Stable, non reversible device tags so a corpus can be published."""
    out = []
    for device in devices:
        digest = hashlib.sha256(device.instance_id.encode("utf-16-le")).hexdigest()[:12]
        out.append(device.redacted("device-" + digest))
    return out
