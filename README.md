# G10S 语音桥 · G10S Voice Bridge

把**只支持 Google 语音**的 3K G10S 飞鼠（Air Mouse）语音键，接到 Windows 11 自带语音输入上。

> 按一下遥控器语音键 → 嘀 → 对着遥控器说话 → 字直接出现在光标处。

<img src="assets/remote.jpg" width="220" alt="3K G10S 飞鼠遥控器">

遥控器上那颗红色麦克风键，原本只在安卓电视盒子上有用（它发的是一条标准 HID 消费类报文，
usage `0x00CF`，安卓把它映射成 Google 语音助手）。Windows 不认识这个 usage，所以你按下去
**毫无反应**——没有程序、没有驱动、没有任何提示。

本工具解决的就是这一步：读那条 HID 报文，替你把 `Win+H`（Windows 语音输入）按下去，
并在说话期间把系统默认录音设备临时切到遥控器自带麦克风。

---

## 特性

- 🎤 **按键即说**：按语音键自动打开 Windows 语音输入，说完停顿自动停止，文字留在输入框
- 🔊 **自动切麦克风**：说话时把默认录音设备临时切到遥控器麦克风，结束立刻恢复原样
- 🖱️ **真正的软件形态**：单文件 exe，托盘常驻，开机自启，`设置 → 应用` 里可卸载
- 🧩 **不干扰其他软件**：不装驱动、不装服务、不 hook 键盘，不需要管理员权限
- ⚙️ **可配置**：停顿时间、快捷键组合、阈值都在 `config.json` 里
- 🔁 **也能接微信输入法**：`target` 改成 `wechat` 就走微信/微信输入法的 `Ctrl+Win` 语音输入

## 下载安装

去 [Releases](../../releases) 下载 `G10SVoice.exe`，双击 → 点是。

- 装到 `%LOCALAPPDATA%\Programs\G10SVoice`，**不需要管理员权限**
- 托盘出现图标，开机自启
- 不满足条件会直接告诉你（见下方"确认你的遥控器能不能用"）

### 卸载

托盘图标 → 卸载；或 `设置 → 应用 → G10S 语音桥 → 卸载`；或命令行
`"%LOCALAPPDATA%\Programs\G10SVoice\G10SVoice.exe" --uninstall`

程序目录、配置、自启项、注册表项全部删干净。

## 使用

| 操作 | 结果 |
|---|---|
| 按语音键 | 嘀（880Hz）→ 语音输入打开 → 说话 |
| 停顿约 1.8 秒 | 嘀（520Hz）→ 自动停止，文字已上屏 |
| 再按一次语音键 | 手动停止 |

托盘菜单：打开日志 / 重新加载配置 / 开机自动启动 / 打开安装目录 / 卸载 / 退出。

> **第一次用之前**：`设置 → 隐私和安全性 → 语音`，打开「在线语音识别」。
> 语言不匹配会「有波形没字」：`设置 → 时间和语言 → 语言和区域`，把中文（简体）设为语音语言。

## 确认你的遥控器能不能用

本工具针对的设备是 **XING WEI 2.4G USB 接收器，`VID_1915 & PID_1025`**（3K G10S 配套）。

想知道你自己的飞鼠能不能用，插上接收器，跑这段（需要 `pip install hidapi`）：

```python
import hid, time
DEV = (0x1915, 0x1025)          # 改成你的 VID/PID
path = next(d["path"] for d in hid.enumerate(*DEV) if d["usage_page"] == 0x000C)
d = hid.device(); d.open_path(path); d.set_nonblocking(1)
print("按遥控器上的语音键（Ctrl+C 退出）")
while True:
    data = d.read(64, 0)
    if data and not any(x == 0 for x in data[:1]):
        print("报文:", data[:4])
    time.sleep(0.004)
```

按语音键时如果打出 `[2, 207, 0]`（即 usage `0x00CF`），就能用；改 `VID/PID` 即可。
如果是别的 usage，改 `src/g10s_voice.py` 里的 `VOICE_USAGE`。

## 配置

`%LOCALAPPDATA%\G10SVoice\config.json`（改完托盘点"重新加载配置"）

```json
{
  "target": "winh",
  "trigger_keys": ["win", "h"],
  "auto_stop": true,
  "silence_ms": 1800,
  "no_speech_ms": 8000,
  "max_record_ms": 90000,
  "beep": true,
  "min_speech_rms": 0.006,
  "switch_mic": true,
  "mic_match": "Mic Device",
  "mic_settle_ms": 260
}
```

| 字段 | 说明 |
|---|---|
| `target` | `winh` = Windows 语音输入；`wechat` = 微信/微信输入法的 Ctrl+Win |
| `silence_ms` | 说话后静音多久算说完（嫌停太早调大） |
| `no_speech_ms` | 一直没说话多久后放弃 |
| `min_speech_rms` | 说话判定阈值（环境吵、老是误触发就调大） |
| `switch_mic` | 说话时临时切默认录音设备，**别关** |
| `mic_match` | 遥控器麦克风的名字特征（`设置 → 声音` 里能看到） |

日志：`%LOCALAPPDATA%\G10SVoice\g10s_voice.log`，每次按键一行，排错先看它。

## 它到底改了什么

| 项目 | 影响 |
|---|---|
| 系统默认麦克风 | 只在按下语音键的 1–3 秒内切换，说完立刻恢复；退出时也恢复 |
| 注册表 | 仅当前用户：`HKCU\...\Run\G10SVoice`（自启）、`HKCU\...\Uninstall\G10SVoice`（卸载信息） |
| 驱动 / 服务 | 不装。设备本身就是系统自带 HID + USB Audio |
| Python | 不需要。exe 内已打包运行时 |
| 其他软件 | 不 hook、不改系统设置。正在录音的软件（游戏/会议/OBS）按设备 ID 固定麦克风，不受影响 |

## 从源码运行 / 构建

```powershell
pip install hidapi sounddevice numpy pystray pillow pyinstaller
python src/g10s_voice.py            # 直接跑（控制台模式，带日志输出）
python src/g10s_voice.py --test --hold 4   # 自检：模拟按一次快捷键
.\build.ps1                          # 打包单文件 exe 到 dist\
```

## 原理

见 [docs/protocol.md](docs/protocol.md)：HID 报文、设备拓扑、为什么 `0x00CF` 在 Windows 上没反应、
`IPolicyConfig` 切默认录音设备的 ctypes 细节。

## 已知问题

- 单文件 exe 放在带特殊 ACL 的目录（例如某些同步盘/沙箱工作区，含 `Everyone:(CI)(DENY)(DC)`）里
  双击会报 `Could not create temporary directory`，换个目录即可
- 遥控器麦克风是近场麦，离嘴超过 40cm 识别率明显下降
- 微信输入法（WeType）的语音面板在这台机器上不采集音频（面板无波形），所以默认走 Win+H

## License

[MIT](LICENSE) · 与 3K / G10S 厂商无关，纯个人折腾产物