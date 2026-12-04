# 逆向笔记：G10S 飞鼠的语音键是怎么工作的

设备到手时的状态：遥控器上所有键（方向、OK、返回、音量、Home、菜单、Page、DEL、静音）在
Windows 里都正常，唯独红色麦克风键**完全没反应**。以下是把这颗键"接通"的全过程记录。

## 1. 设备拓扑

接收器是 **XING WEI 2.4G USB**，`USB\VID_1915&PID_1025`，复合设备，插上后系统里多出 4 个功能：

| 接口 | 类型 | 系统里叫 | 用途 |
|---|---|---|---|
| `MI_00` | USB Audio（input） | `麦克风 (2- Mic Device)` | 遥控器自带麦克风，**硬件常开** |
| `MI_02` | HID | `HID 键盘设备` | 键盘集合，**全程没观测到任何报文** |
| `MI_03 Col01` | HID | `HID-compliant mouse` | 鼠标（左右中键 + X/Y） |
| `MI_03 Col02` | HID | `符合 HID 标准的用户控制设备` | **消费类控制，语音键在这里** |
| `MI_03 Col03` | HID | `符合 HID 标准的系统控制设备` | 电源/睡眠类 |
| `MI_03 Col04` | HID | `HID-compliant vendor-defined device` | 厂商自定义，report id 8，未使用 |

最容易被误导的是 `MI_02` 那个"键盘集合"——它存在、描述符也合法，但按任何键都没有报告发出，
所以**不能**指望用"键盘钩子/扫描码"的方式接语音键。

## 2. 消费类控制的报文格式

`MI_03 Col02`（usage page `0x000C` Consumer，report id `2`）的输入报告是 3 字节：

```
byte0 = 0x02        report id
byte1 = usage 低字节
byte2 = usage 高字节
```

即 `usage = data[1] | (data[2] << 8)`，松键时发 `02 00 00`。

实测按下各键的报文：

| 按键 | 报文 | usage |
|---|---|---|
| **语音键** | `02 CF 00` | `0x00CF`（Voice Command） |
| 音量 + | `02 E9 00` | `0x00E9`（Volume Increment） |
| 返回 | `02 24 02` | `0x0224`（AC Back） |
| 松键 | `02 00 00` | `0x0000` |

语音键是**脉冲式**的：按下立即发 `02 CF 00`，约 110 ms 后自动补一个 `02 00 00`，
不管你是按住还是点一下。所以想做"按住说话"是做不到的——只能做"按一下开始 / 按一下结束"。

```python
import hid
path = next(d["path"] for d in hid.enumerate(0x1915, 0x1025) if d["usage_page"] == 0x000C)
dev = hid.device(); dev.open_path(path); dev.set_nonblocking(1)
while True:
    data = dev.read(64, 0)          # 3 字节
    if data:
        usage = data[1] | (data[2] << 8)
        if usage == 0x00CF:
            ...                      # 语音键
```

用 `usage_page == 0x000C` 直接枚举到这条集合，比按接口号猜稳定得多；读取用 4 ms 轮询足够
（实测密钥按下到读到报文 < 10 ms）。

## 3. 为什么 Windows 上没反应

`0x00CF` 在 HID Usage Tables 里是 *Voice Command*，安卓把它映射成 Google 语音助手。
Windows 的 shell 消费类映射表里没有这一项，于是这条报文被系统丢弃——设备管理里一切正常，
按键就是没反应。这不是驱动缺失，也不是坏键。

## 4. 麦克风

`MI_00` 的麦克风在接收器供电期间**一直在采集**（不按语音键也采集），只是没有程序去打开它而已。
用 `sounddevice` 录 16 kHz 单声道实测：

| 场景 | RMS |
|---|---|
| 安静房间 | 0.0005 – 0.002 |
| 数字静音（下拉到 0） | ≈ 0 |
| 人对着遥控器说话（约 30 cm） | 0.02 – 0.14 |

所以语音活动检测（VAD）用一个很低的阈值（默认 `min_speech_rms = 0.006`）就够，
主要作用不是"识别声音内容"，而是判断"用户还在说话 / 已经停了"。

## 5. 把按键变成 Win+H

三段拼起来：

1. **HID 读到 `0x00CF`** → 进入 dictation 状态
2. **把系统默认录音设备切到遥控器麦克风**，否则 Win+H 会用笔记本麦克风（离嘴 3 米，什么都听不到）
3. **`SendInput` 按一下 `Win+H`** 打开 Windows 语音输入；说完再按一下关闭

### 5.1 切默认录音设备

Windows 没给脚本用的命令行接口，只能调 Core Audio 未公开的 `IPolicyConfig`：

```python
# CLSID_PolicyConfigClient {870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}
# IID_IPolicyConfig        {F8679F50-850A-41CF-9C72-430F290290C8}
# 方法 13 = SetDefaultEndpoint(deviceId, role)，role 0/1/2 各调一次
```

ctypes 实现里有两个坑（都在 `src/mic_policy.py` 里解决了）：

- **取虚表函数地址**：`cast(cast(obj, POINTER(c_void_p))[0], POINTER(c_void_p*(index+1)))[index]`
  拿不到可调用地址，要分两步——先取 `vtable_addr`，再
  `cast(c_void_p(vtable_addr), POINTER(c_void_p*(index+1))).contents[index]`
- **`IPropertyStore::GetValue`**：直接传 `byref(GUID)+c_ulong` 会
  `OSError: exception: access violation writing 0x000000000000000E`，必须定义
  `PROPERTYKEY { fmtid: GUID, pid: ULONG }` 结构体再传 `byref(key)`

切换本身只要 ~40 ms。程序会在切换前把原默认设备 id 备份到
`%LOCALAPPDATA%\G10SVoice\mic_default_backup.json`，结束后（或程序退出时）恢复。

### 5.2 注入快捷键

`SendInput` 发键盘事件，`dwFlags` 里带 `LLKHF_INJECTED`。低级键盘钩子验证过顺序正确：
`DOWN 0xA2 (Ctrl) → DOWN 0x5B (Win) → UP 0x5B → UP 0xA2`。

顺带一个测量假象：先按住一个键再注入组合键时，`GetAsyncKeyState` 只能看到第一个键，
但钩子两边都能收到——所以别用 `GetAsyncKeyState` 判断注入是否成功。

`Win+H` 注入不会误触开始菜单（实测注入前后前台窗口不变）。

## 6. 顺带踩到的坑

- **微信输入法（WeType 3.0.3.11）接不上**：它能被 `Ctrl+Win` 唤起，语音面板也弹出来了，但
  面板不显示电平波形、说话不出字；它自己的日志
  `%TEMP%\WeTypeVoiceDiagnostic_*.log` 里每次都记
  `VoiceCompositionTrace abort reason=finished_without_text`。
  对照实验：靠近笔记本麦克风说话也没字 → 判定它的采集链路根本没起来，与切麦逻辑无关。
  所以本项目默认走 Windows 自带的 `Win+H`。
- **PyInstaller 单文件 exe 在某些目录下启动失败**：报
  `Could not create temporary directory!`。排查结果是目标目录带了
  `Everyone:(CI)(DENY)(DC)` 这类限制性 ACL（常见于同步盘/沙箱工作区），换个普通目录就正常。
- **Python `ctypes` 调 COM 没有 Python 3.12 的 `ctypes.c_...` 便利封装**，`IPolicyConfig`
  这类未公开接口只能手写 vtable 索引，建议先在独立脚本里验证再集成。