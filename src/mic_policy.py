# -*- coding: utf-8 -*-
"""切换 Windows 默认录音设备（输入）——纯 ctypes，无第三方依赖。

Windows 没有给脚本用的命令行接口，这里直接调 Core Audio 的
IMMDeviceEnumerator + 未公开的 IPolicyConfig::SetDefaultEndpoint，
跟在「设置 → 系统 → 声音」里点默认输入设备是同一个效果。

    python mic_policy.py list
    python mic_policy.py get
    python mic_policy.py set "Mic Device"     # 名称包含即可
    python mic_policy.py restore              # 恢复本文件备份的上一个默认设备
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from ctypes import POINTER, byref, c_void_p, c_ulong, c_wchar_p, cast

ole32 = ctypes.WinDLL("ole32")
CLSCTX_ALL = 0x17
COINIT_APARTMENTTHREADED = 0x2
COINIT_DISABLE_OLE1DDE = 0x4
STGM_READ = 0x0

CLSID_MMDeviceEnumerator = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_IMMDeviceEnumerator = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
CLSID_PolicyConfigClient = "{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}"
IID_IPolicyConfig = "{F8679F50-850A-41CF-9C72-430F290290C8}"

E_CAPTURE, E_RENDER = 1, 0
DEVICE_STATE_ACTIVE = 0x1
EROLES = (0, 1, 2)  # eConsole, eMultimedia, eCommunications

BACKUP_PATH = os.path.join(
    os.environ.get("G10S_DATA_DIR") or os.path.dirname(os.path.abspath(__file__)),
    "mic_default_backup.json")


class GUID(ctypes.Structure):
    _fields_ = [("Data1", c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, s: str) -> "GUID":
        g = cls()
        ole32.CLSIDFromString(c_wchar_p(s), byref(g))
        return g


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("p", c_void_p), ("p2", c_void_p)]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_ulong)]


PKEY_Device_FriendlyName = PROPERTYKEY(GUID.parse("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)


def _vt_call(obj: c_void_p, index: int, restype, *argtypes):
    vtable_addr = cast(obj, POINTER(c_void_p))[0]           # int
    arr = cast(c_void_p(vtable_addr), POINTER(c_void_p * (index + 1))).contents
    fn_addr = arr[index]
    if not fn_addr:
        raise OSError(f"vtable[{index}] 为空")
    return ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)(fn_addr)


def _release(obj) -> None:
    if obj:
        try:
            _vt_call(obj, 2, c_ulong)(obj)
        except Exception:
            pass


def _init() -> None:
    ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)


def _create(clsid: str, iid: str) -> c_void_p:
    p = c_void_p()
    hr = ole32.CoCreateInstance(byref(GUID.parse(clsid)), None, CLSCTX_ALL,
                                byref(GUID.parse(iid)), byref(p))
    if hr != 0:
        raise OSError(f"CoCreateInstance failed hr=0x{hr & 0xFFFFFFFF:08X} ({clsid})")
    return p


def _enumerator() -> c_void_p:
    return _create(CLSID_MMDeviceEnumerator, IID_IMMDeviceEnumerator)


def _friendly_name(dev: c_void_p) -> str:
    store = c_void_p()
    hr = _vt_call(dev, 4, ctypes.c_long, c_ulong, POINTER(c_void_p))(dev, STGM_READ, byref(store))
    if hr != 0 or not store:
        return ""
    pv = PROPVARIANT()
    try:
        hr = _vt_call(store, 5, ctypes.c_long, POINTER(PROPERTYKEY),
                      POINTER(PROPVARIANT))(store, byref(PKEY_Device_FriendlyName), byref(pv))
        if hr != 0:
            return ""
        name = cast(pv.p, c_wchar_p).value if pv.p else ""
    finally:
        _release(store)
        try:
            ole32.PropVariantClear(byref(pv))
        except Exception:
            pass
    return name or ""


def _device_id(dev: c_void_p) -> str:
    s = c_wchar_p()
    _vt_call(dev, 5, ctypes.c_long, POINTER(c_wchar_p))(dev, byref(s))
    return s.value or ""


def list_inputs() -> list[dict]:
    _init()
    enum = _enumerator()
    coll = c_void_p()
    try:
        _vt_call(enum, 3, ctypes.c_long, c_ulong, c_ulong,
                 POINTER(c_void_p))(enum, E_CAPTURE, DEVICE_STATE_ACTIVE, byref(coll))
        count = c_ulong()
        _vt_call(coll, 3, ctypes.c_long, POINTER(c_ulong))(coll, byref(count))
        out = []
        for i in range(count.value):
            dev = c_void_p()
            _vt_call(coll, 4, ctypes.c_long, c_ulong, POINTER(c_void_p))(coll, i, byref(dev))
            try:
                out.append({"id": _device_id(dev), "name": _friendly_name(dev)})
            finally:
                _release(dev)
        return out
    finally:
        _release(coll)
        _release(enum)


def get_default_input() -> dict | None:
    _init()
    enum = _enumerator()
    dev = c_void_p()
    try:
        hr = _vt_call(enum, 4, ctypes.c_long, c_ulong, c_ulong,
                      POINTER(c_void_p))(enum, E_CAPTURE, 0, byref(dev))
        if hr != 0 or not dev:
            return None
        return {"id": _device_id(dev), "name": _friendly_name(dev)}
    finally:
        _release(dev)
        _release(enum)


def set_default_input(device_id: str) -> None:
    _init()
    pc = _create(CLSID_PolicyConfigClient, IID_IPolicyConfig)
    try:
        fn = _vt_call(pc, 13, ctypes.c_long, c_wchar_p, ctypes.c_int)
        for role in EROLES:
            hr = fn(pc, device_id, role)
            if hr != 0:
                raise OSError(f"SetDefaultEndpoint(role={role}) hr=0x{hr & 0xFFFFFFFF:08X}")
    finally:
        _release(pc)


def find_input(keyword: str) -> dict | None:
    kw = keyword.lower()
    hits = [d for d in list_inputs() if kw in d["name"].lower()]
    if not hits:
        return None
    # "Mic Device" 精确优先
    exact = [d for d in hits if d["name"].lower().strip() == kw]
    return (exact or hits)[0]


def switch_to(keyword: str, remember: bool = True) -> dict:
    target = find_input(keyword)
    if not target:
        raise SystemExit(f"找不到名称包含 {keyword!r} 的录音设备")
    cur = get_default_input()
    if remember and cur and cur["id"] != target["id"]:
        try:
            with open(BACKUP_PATH, "w", encoding="utf-8") as f:
                json.dump(cur, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    set_default_input(target["id"])
    return target


def restore() -> dict | None:
    if not os.path.exists(BACKUP_PATH):
        return None
    try:
        with open(BACKUP_PATH, "r", encoding="utf-8") as f:
            prev = json.load(f)
        set_default_input(prev["id"])
        return prev
    except Exception:
        return None


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] == "list":
        cur = get_default_input()
        for d in list_inputs():
            mark = "  <== 默认" if cur and d["id"] == cur["id"] else ""
            print(f"{d['name']}{mark}")
        return 0
    if args[0] == "get":
        cur = get_default_input()
        print(f"{cur['name']}  ({cur['id']})" if cur else "无法读取")
        return 0
    if args[0] == "set" and len(args) > 1:
        t = switch_to(args[1])
        print(f"默认录音设备已切到：{t['name']}")
        return 0
    if args[0] == "restore":
        p = restore()
        print(f"已恢复：{p['name']}" if p else "没有备份可恢复")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())