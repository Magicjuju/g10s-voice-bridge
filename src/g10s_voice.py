# -*- coding: utf-8 -*-
"""G10S 语音桥 —— 把 3K G10S 飞鼠的语音键接到 Windows 语音输入（Win+H）。

原理
----
G10S 的 2.4G 接收器（XING WEI 2.4G USB, VID_1915&PID_1025）暴露：
  * MI_00  USB 音频输入（麦克风，硬件常开，系统里叫 "麦克风 (2- Mic Device)"）
  * MI_02  HID 键盘
  * MI_03  HID 鼠标 / 消费类控制(Consumer, report id 2) / 系统控制 / 厂商自定义
按语音键时消费类控制报 usage 0x00CF，松开报 0x0000；Windows 不认识 0x00CF
（那是安卓的 Google 语音），所以按键原本毫无反应。

本程序读这条报文 → 把系统默认录音设备临时切到遥控器麦克风 → 按一下 Win+H
打开 Windows 语音输入 → 说完停顿自动再按一次 Win+H 关掉 → 恢复原来的默认设备。

安装 / 卸载
-----------
    G10SVoice.exe --install     安装到 %LOCALAPPDATA%\\Programs\\G10SVoice（用户级，不需要管理员）
    G10SVoice.exe --uninstall   卸载（删自启、删注册表项、删程序与配置目录）
    不带参数双击：未安装会问要不要装；已安装就直接启动（托盘图标）

数据目录：%LOCALAPPDATA%\\G10SVoice（config.json / g10s_voice.log）
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import winsound

APP_NAME = "G10S 语音桥"
APP_VERSION = "1.0.0"
VID, PID = 0x1915, 0x1025
VOICE_USAGE = 0x00CF          # 消费类控制 usage：语音键
CONSUMER_PAGE = 0x000C

LOCALAPPDATA = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
DATA_DIR = os.path.join(LOCALAPPDATA, "G10SVoice")
os.environ["G10S_DATA_DIR"] = DATA_DIR            # 给 mic_policy 用来放备份文件
INSTALL_DIR = os.path.join(LOCALAPPDATA, "Programs", "G10SVoice")
EXE_NAME = "G10SVoice.exe"
INSTALLED_EXE = os.path.join(INSTALL_DIR, EXE_NAME)

CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LOG_PATH = os.path.join(DATA_DIR, "g10s_voice.log")
BASE = os.path.dirname(os.path.abspath(__file__))

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "G10SVoice"
UNINST_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\G10SVoice"

DEFAULT_CONFIG = {
    # target:
    #   "winh"   = Windows 自带语音输入 Win+H（按一下开、再按一下关，边听边出字）
    #   "wechat" = 微信/微信输入法的 Ctrl+Win 语音输入（按住—松开）
    "target": "winh",
    "trigger_keys": ["win", "h"],
    "auto_stop": True,
    "silence_ms": 1800,
    "no_speech_ms": 8000,
    "max_record_ms": 90000,
    "beep": True,
    "min_speech_rms": 0.006,
    "silence_rms": 0.0028,
    "switch_mic": True,        # 说话时把系统默认录音设备临时切到遥控器麦克风
    "mic_match": "Mic Device",
    "mic_settle_ms": 260,      # 切换设备后等一下再发快捷键
}

FROZEN = bool(getattr(sys, "frozen", False))
MUTEX_NAME = "Global\\g10s_voice_bridge"

# ---------------------------------------------------------------- 日志


def _ensure_dirs() -> None:
    for d in (DATA_DIR,):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass


_log_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    _ensure_dirs()
    with _log_lock:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    if VERBOSE:
        try:
            print(line, flush=True)
        except Exception:
            pass


def beep(freq: int, ms: int) -> None:
    if not CONFIG["beep"]:
        return
    try:
        winsound.Beep(freq, ms)
    except Exception:
        pass


# ---------------------------------------------------------------- Win32 小工具
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def message_box(text: str, caption: str = APP_NAME, flags: int = 0x00000004 | 0x00000040) -> int:
    """flags 默认 MB_YESNO|MB_ICONINFORMATION。"""
    try:
        return int(user32.MessageBoxW(None, text, caption, flags))
    except Exception:
        return 0


MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040
MB_ICONWARNING = 0x00000030
MB_ICONERROR = 0x00000010
MB_YESNO = 0x00000004
IDYES = 6


def _no_window_flags() -> int:
    return 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW


# ---------------------------------------------------------------- SendInput
ULONG_PTR = ctypes.c_size_t

VK = {"ctrl": 0xA2, "win": 0x5B, "alt": 0xA4, "shift": 0xA0, "h": 0x48}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_short),
                ("wParamH", ctypes.c_ushort)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


KEYEVENTF_KEYUP = 0x0002


def _send(*events) -> None:
    """events: (vk, is_up)"""
    arr = (INPUT * len(events))()
    for i, (vk, up) in enumerate(events):
        arr[i].type = 1
        arr[i].ki.wVk = vk
        arr[i].ki.wScan = 0
        arr[i].ki.dwFlags = KEYEVENTF_KEYUP if up else 0
    user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


# ---------------------------------------------------------------- 状态
CONFIG = dict(DEFAULT_CONFIG)
VERBOSE = False
_active = threading.Event()          # 是否正在"说话"
_state_lock = threading.Lock()
_held_keys: list[int] = []
_active_since = [0.0]
_quit = threading.Event()


def trigger_keys() -> list[int]:
    keys = [VK[k] for k in CONFIG["trigger_keys"] if k in VK]
    if keys:
        return keys
    if CONFIG.get("target") == "winh":
        return [VK["win"], VK["h"]]
    return [VK["ctrl"], VK["win"]]


def press_trigger() -> None:
    global _held_keys
    keys = trigger_keys()
    _send(*[(k, False) for k in keys])
    _held_keys = keys
    log("trigger DOWN: " + "+".join(CONFIG["trigger_keys"]))


def release_trigger() -> None:
    global _held_keys
    if not _held_keys:
        return
    _send(*[(k, True) for k in reversed(_held_keys)])
    log("trigger UP")
    _held_keys = []


def tap_trigger() -> None:
    """按一下（给 Win+H 这种开关式功能用）。"""
    keys = trigger_keys()
    _send(*[(k, False) for k in keys])
    time.sleep(0.05)
    _send(*[(k, True) for k in reversed(keys)])
    log("trigger TAP: " + "+".join(CONFIG["trigger_keys"]))


def is_winh() -> bool:
    return CONFIG.get("target") == "winh"


def start_dictation() -> None:
    with _state_lock:
        if _active.is_set():
            return
        _active.set()
        _active_since[0] = time.time()
        beep(880, 60)
        if CONFIG.get("switch_mic"):
            t0 = time.time()
            try:
                import mic_policy
                target = mic_policy.switch_to(CONFIG["mic_match"])
                log(f"默认录音设备 -> {target['name']} ({int((time.time() - t0) * 1000)}ms)")
                time.sleep(CONFIG.get("mic_settle_ms", 260) / 1000.0)
            except Exception as e:
                log(f"切换录音设备失败（继续走系统默认）：{e}")
        if is_winh():
            tap_trigger()
        else:
            press_trigger()


def restore_mic() -> None:
    try:
        import mic_policy
        prev = mic_policy.restore()
        if prev:
            log(f"默认录音设备已恢复 -> {prev['name']}")
    except Exception as e:
        log(f"恢复录音设备失败：{e}")


def stop_dictation(reason: str = "") -> None:
    with _state_lock:
        if not _active.is_set():
            return
        if is_winh():
            tap_trigger()          # 再按一下 = 停止听写（已出的字保留）
        else:
            release_trigger()
        _active.clear()
        _active_since[0] = 0.0
        beep(520, 60)
        log(f"dictation stop ({reason})")
        if CONFIG.get("switch_mic"):
            threading.Thread(target=restore_mic, daemon=True).start()


# ---------------------------------------------------------------- 麦克风 VAD
def find_remote_mic():
    try:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            name = d["name"]
            api = sd.query_hostapis(d["hostapi"])["name"]
            if d["max_input_channels"] > 0 and ("Mic Device" in name) and api.startswith("MME"):
                return i
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and "Mic Device" in d["name"]:
                return i
    except Exception:
        pass
    return None


def vad_worker(mic_index, stop_flag: threading.Event) -> None:
    """dictation 期间监听麦克风电平：说过话后长时间静音 -> 自动结束。"""
    import numpy as np
    import sounddevice as sd

    fs = 16000
    block = int(fs * 0.05)
    heard = False
    last_voice = time.time()
    started = time.time()
    try:
        with sd.InputStream(device=mic_index, channels=1, samplerate=fs,
                            dtype="float32", blocksize=block) as st:
            while not stop_flag.is_set():
                data, _ = st.read(block)
                rms = float(np.sqrt(np.mean(data[:, 0] ** 2)) + 1e-12)
                now = time.time()
                if rms >= CONFIG["min_speech_rms"]:
                    heard = True
                    last_voice = now
                deadline_hit = (
                    (heard and (now - last_voice) * 1000 >= CONFIG["silence_ms"])
                    or (not heard and (now - started) * 1000 >= CONFIG["no_speech_ms"])
                    or (now - started) * 1000 >= CONFIG["max_record_ms"]
                )
                if deadline_hit and CONFIG["auto_stop"]:
                    stop_dictation("VAD")
                    return
    except Exception as e:
        log(f"VAD 不可用（不影响快捷键）：{e}")
        while not stop_flag.is_set():
            if (time.time() - started) * 1000 >= CONFIG["max_record_ms"]:
                stop_dictation("max_record")
                return
            time.sleep(0.2)


# ---------------------------------------------------------------- HID
def find_consumer_device():
    import hid
    try:
        for d in hid.enumerate(VID, PID):
            if d["usage_page"] == CONSUMER_PAGE:
                return d["path"]
    except Exception as e:
        log(f"hid.enumerate 失败: {e}")
    return None


def hid_worker() -> None:
    import hid
    while not _quit.is_set():
        path = find_consumer_device()
        if not path:
            time.sleep(2.0)
            continue
        dev = None
        try:
            dev = hid.device()
            dev.open_path(path)
            dev.set_nonblocking(1)
            log(f"已连接遥控器接收器: {path.decode(errors='replace')[-40:]}")
            last = None
            while not _quit.is_set():
                data = dev.read(64, 0)
                if data:
                    usage = data[1] | (data[2] << 8) if len(data) >= 3 else 0
                    if usage != last:
                        log(f"HID usage=0x{usage:04X}")
                        if usage == VOICE_USAGE:
                            if _active.is_set():
                                stop_dictation("key")
                            else:
                                start_dictation()
                        last = usage
                else:
                    time.sleep(0.004)
        except Exception as e:
            log(f"HID 读取出错，重连中：{e}")
            stop_dictation("hid error")
        finally:
            if dev is not None:
                try:
                    dev.close()
                except Exception:
                    pass
        time.sleep(1.0)


# ---------------------------------------------------------------- 配置
def load_config() -> None:
    global CONFIG
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                CONFIG.update(json.load(f))
        except Exception as e:
            log(f"配置文件解析失败，用默认值：{e}")
    else:
        save_config()
    # 让 target 和按键自洽：winh 走 Win+H，wechat 走 Ctrl+Win
    if CONFIG.get("target") == "winh" and set(CONFIG.get("trigger_keys") or []) == {"ctrl", "win"}:
        CONFIG["trigger_keys"] = ["win", "h"]


def save_config() -> None:
    _ensure_dirs()
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(CONFIG, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def acquire_single_instance() -> bool:
    """命名互斥体防止重复启动（否则一个按键会被处理两次）。"""
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    if ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS
        return False
    globals()["_mutex"] = handle            # 保活
    return True


# ---------------------------------------------------------------- 安装 / 卸载
def is_installed_here() -> bool:
    try:
        return FROZEN and os.path.normcase(sys.executable) == os.path.normcase(INSTALLED_EXE)
    except Exception:
        return False


def autostart_enabled() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v, _ = winreg.QueryValueEx(k, RUN_VALUE)
            return bool(v)
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, f'"{INSTALLED_EXE}" --run')
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except OSError:
                pass


def _write_uninstall_key(size_kb: int) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINST_KEY) as k:
        for name, val in [
            ("DisplayName", APP_NAME),
            ("DisplayVersion", APP_VERSION),
            ("Publisher", "本机"),
            ("DisplayIcon", f"{INSTALLED_EXE},0"),
            ("InstallLocation", INSTALL_DIR),
            ("UninstallString", f'"{INSTALLED_EXE}" --uninstall'),
            ("QuietUninstallString", f'"{INSTALLED_EXE}" --uninstall --quiet'),
            ("NoModify", 1),
            ("NoRepair", 1),
            ("EstimatedSize", size_kb),
        ]:
            if isinstance(val, int):
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)
            else:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)


def _delete_uninstall_key() -> None:
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINST_KEY)
    except OSError:
        pass


def _kill_instances() -> None:
    """结束其它正在跑的 G10SVoice（不杀自己）。"""
    try:
        ps = (
            "$me=%d; Get-CimInstance Win32_Process -Filter \"Name='%s'\" | "
            "Where-Object { $_.ProcessId -ne $me } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
            % (os.getpid(), EXE_NAME)
        )
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       creationflags=_no_window_flags(), timeout=20)
    except Exception:
        pass


def _spawn_detached(cmdline: str) -> bool:
    """用 WMI 起一个"不是自己子进程"的进程：这样本进程立刻退出也不会把它带走
    （普通 Popen 在作业对象/沙箱里会被一起杀掉，卸载时就删不掉自己）。"""
    try:
        inner = cmdline.replace("'", "''")
        ps = (
            "$c = '" + inner + "'; "
            "Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
            "-Arguments @{CommandLine=$c} | Out-Null"
        )
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       creationflags=_no_window_flags(), timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        log(f"WMI 启动失败，退回 Popen：{e}")
    try:
        subprocess.Popen(["cmd", "/c", cmdline], close_fds=True,
                         creationflags=0x00000008 | _no_window_flags())
        return True
    except Exception as e:
        log(f"Popen 启动也失败：{e}")
        return False


def do_install(quiet: bool = False) -> int:
    if not FROZEN:
        if not quiet:
            message_box("这是开发版脚本，请用打包好的 G10SVoice.exe 安装。",
                        APP_NAME, MB_OK | MB_ICONWARNING)
        return 1
    if os.path.normcase(sys.executable) == os.path.normcase(INSTALLED_EXE):
        if not quiet:
            message_box("已经安装好了，直接双击运行即可（右下角托盘图标）。", APP_NAME,
                        MB_OK | MB_ICONINFORMATION)
        return 0
    if not quiet:
        r = message_box(
            "要不要把「G10S 语音桥」安装到本机？\n\n"
            "• 装到当前用户目录，不需要管理员权限\n"
            "• 开机自动启动，右下角托盘有图标\n"
            "• 不修改任何系统设置（只在说话那几秒临时切一下默认麦克风）\n"
            "• 随时可在托盘菜单或「应用和功能」里卸载",
            APP_NAME + " 安装", MB_YESNO | MB_ICONINFORMATION)
        if r != IDYES:
            return 0
    _ensure_dirs()
    os.makedirs(INSTALL_DIR, exist_ok=True)
    src = sys.executable
    tmp = INSTALLED_EXE + ".new"
    with open(src, "rb") as f, open(tmp, "wb") as g:
        g.write(f.read())
    _kill_instances()
    try:
        if os.path.exists(INSTALLED_EXE):
            os.chmod(INSTALLED_EXE, 0o700)
            os.remove(INSTALLED_EXE)
    except OSError:
        pass
    os.replace(tmp, INSTALLED_EXE)
    set_autostart(True)
    try:
        _write_uninstall_key(max(1, os.path.getsize(INSTALLED_EXE) // 1024))
    except Exception as e:
        log(f"写卸载信息失败：{e}")
    log(f"已安装到 {INSTALL_DIR}")
    _spawn_detached(f'"{INSTALLED_EXE}" --run')
    if FROZEN and os.path.normcase(sys.executable) != os.path.normcase(INSTALLED_EXE):
        time.sleep(0.6)
        return 0
    if not quiet:
        message_box(f"装好了！\n\n程序位置：{INSTALL_DIR}\n"
                    "右下角托盘里能看到它的图标；按遥控器语音键就能用。", APP_NAME,
                    MB_OK | MB_ICONINFORMATION)
    return 0


def do_uninstall(quiet: bool = False) -> int:
    if not quiet:
        r = message_box(
            "要卸载「G10S 语音桥」吗？\n\n"
            "会删掉：程序目录、开机自启项、配置和日志。\n"
            "不会动：系统声音设置（说话时会自动恢复原样）、Python 环境。",
            APP_NAME + " 卸载", MB_YESNO | MB_ICONWARNING)
        if r != IDYES:
            return 0
    stop_dictation("uninstall")
    try:
        set_autostart(False)
    except Exception:
        pass
    _delete_uninstall_key()
    _kill_instances()
    # 自己退出后由后台脚本清理目录（exe 正在运行时删不掉自己），带重试防文件占用
    cleanup_ps1 = os.path.join(os.environ.get("TEMP", DATA_DIR), "g10s_uninstall.ps1")
    script = (
        f"$targets = @('{INSTALL_DIR}', '{DATA_DIR}')\n"
        "Start-Sleep -Milliseconds 1500\n"
        "foreach ($t in $targets) {\n"
        "  for ($i = 0; $i -lt 40; $i++) {\n"
        "    if (-not (Test-Path -LiteralPath $t)) { break }\n"
        "    Remove-Item -LiteralPath $t -Recurse -Force -ErrorAction SilentlyContinue\n"
        "    Start-Sleep -Milliseconds 500\n"
        "  }\n"
        "}\n"
        "Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue\n"
    )
    try:
        with open(cleanup_ps1, "w", encoding="utf-8-sig") as f:
            f.write(script)
        _spawn_detached(f'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{cleanup_ps1}"')
    except Exception as e:
        log(f"清理脚本生成失败，改用 cmd：{e}")
        _spawn_detached(f'ping 127.0.0.1 -n 4 >nul & rmdir /s /q "{INSTALL_DIR}" & rmdir /s /q "{DATA_DIR}"')
    log("卸载中……")
    if not quiet:
        message_box("已卸载。托盘图标会在几秒内消失。", APP_NAME, MB_OK | MB_ICONINFORMATION)
    _quit.set()
    time.sleep(0.3)
    return 0


# ---------------------------------------------------------------- 托盘
def tray_image(size: int = 64):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256.0

    def r(*v):
        return [x * s for x in v]

    d.rounded_rectangle(r(56, 12, 200, 244), radius=46 * s, fill=(26, 26, 30, 255))
    d.ellipse(r(76, 56, 180, 160), outline=(255, 122, 26, 255), width=max(2, int(13 * s)))
    d.rounded_rectangle(r(114, 84, 142, 128), radius=14 * s, fill=(255, 122, 26, 255))
    d.arc(r(101, 96, 155, 146), start=0, end=180, fill=(255, 122, 26, 255), width=max(1, int(8 * s)))
    d.line(r(128, 146, 128, 160), fill=(255, 122, 26, 255), width=max(1, int(8 * s)))
    d.line(r(112, 161, 144, 161), fill=(255, 122, 26, 255), width=max(1, int(8 * s)))
    d.rounded_rectangle(r(92, 186, 164, 204), radius=9 * s, fill=(70, 70, 78, 255))
    d.rounded_rectangle(r(92, 214, 164, 232), radius=9 * s, fill=(70, 70, 78, 255))
    return img


def open_path(path: str) -> None:
    try:
        os.startfile(path)          # type: ignore[attr-defined]
    except Exception as e:
        log(f"打开失败 {path}: {e}")


def run_tray() -> None:
    import pystray

    def status_text(item=None):
        return f"运行中 · 目标 {'Win+H' if is_winh() else 'Ctrl+Win'}"

    def toggle_autostart(icon, item):
        try:
            set_autostart(not autostart_enabled())
        except Exception as e:
            log(f"切换自启失败：{e}")

    def reload_cfg(icon, item):
        load_config()
        log("配置已重新加载")

    def show_log(icon, item):
        open_path(LOG_PATH)

    def do_quit(icon, item):
        _quit.set()
        icon.stop()

    def do_uninstall_ui(icon, item):
        icon.stop()
        _quit.set()
        threading.Thread(target=do_uninstall, args=(False,), daemon=True).start()

    menu = pystray.Menu(
        pystray.MenuItem(status_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("打开日志", show_log),
        pystray.MenuItem("重新加载配置", reload_cfg),
        pystray.MenuItem("开机自动启动", toggle_autostart, checked=lambda i: autostart_enabled()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("打开安装目录", lambda i, it: open_path(INSTALL_DIR)),
        pystray.MenuItem("卸载", do_uninstall_ui),
        pystray.MenuItem("退出", do_quit),
    )
    icon = pystray.Icon("G10SVoice", tray_image(), APP_NAME, menu)
    icon.run()


def start_workers() -> None:
    mic = find_remote_mic()
    log(f"遥控器麦克风: {mic}")
    threading.Thread(target=hid_worker, daemon=True).start()

    def vad_loop():
        while not _quit.is_set():
            if _active.is_set():
                stop_flag = threading.Event()
                vad_worker(mic, stop_flag)
            else:
                time.sleep(0.1)

    def watchdog():
        while not _quit.is_set():
            time.sleep(0.5)
            if _active.is_set() and _active_since[0] and \
                    (time.time() - _active_since[0]) * 1000 > CONFIG["max_record_ms"] + 5000:
                log("watchdog: 强制结束")
                stop_dictation("watchdog")

    if mic is not None:
        threading.Thread(target=vad_loop, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()


# ---------------------------------------------------------------- main
def run_test() -> int:
    hold = 4.0
    for i, a in enumerate(sys.argv):
        if a == "--hold" and i + 1 < len(sys.argv):
            try:
                hold = float(sys.argv[i + 1])
            except ValueError:
                pass
    print(f"模拟按一次语音键（{'Win+H' if is_winh() else 'Ctrl+Win'}），{hold:.1f}s 后松开……")
    start_dictation()
    time.sleep(hold)
    stop_dictation("test")
    time.sleep(0.8)
    print("结束。看输入框里有没有出字。")
    return 0


def main() -> int:
    global VERBOSE
    VERBOSE = ("-v" in sys.argv or "--verbose" in sys.argv) or (not FROZEN)
    _ensure_dirs()
    load_config()

    if "--uninstall" in sys.argv:
        return do_uninstall(quiet="--quiet" in sys.argv)
    if "--install" in sys.argv:
        return do_install(quiet="--quiet" in sys.argv)
    if "--test" in sys.argv:
        return run_test()

    # 未安装状态双击 exe：先问要不要安装
    if FROZEN and not is_installed_here() and "--run" not in sys.argv:
        return do_install()

    if not acquire_single_instance():
        log("已有一个语音桥在跑，本次退出")
        return 0

    log("=" * 60)
    log(f"{APP_NAME} v{APP_VERSION} 启动 (目标 {'Win+H' if is_winh() else 'Ctrl+Win'})")
    start_workers()

    try:
        run_tray()
    except Exception:
        log("托盘初始化失败，退化成无界面常驻：\n" + traceback.format_exc())
        while not _quit.is_set():
            time.sleep(0.5)
    finally:
        _quit.set()
        stop_dictation("exit")
        restore_mic()
        log("退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())