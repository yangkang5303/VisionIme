# VisionIme

后台常驻的「环境感知 + 免打字输入」应用。用 **USB 摄像头** 作为 OpenCV 输入做简单物体识别，
并调用本地 LM Studio 视觉模型描述当前场景；同时提供类似 *typeless* 的长按听写（语音转文字）。
全离线、隐私优先：识别与场景描述都在本机完成。

> 目标平台：Linux (KDE Plasma / Wayland)。依赖 evdev、uinput、wl-clipboard、PipeWire 录音。

## 功能

### 1. 听写输入（typeless 风格）
- 按住 `左Ctrl + 左Super(Win)` 开始录音
- 松开结束 → 本地 **faster-whisper** 转文字
- 结果交给本地 **LM Studio** 大模型做同音字/错别字修正
- 复制到剪贴板，并自动注入粘贴到当前聚焦应用：
  - 普通应用 → `Ctrl+V`
  - 终端（Konsole/GNOME Terminal/kitty/foot 等）→ `Ctrl+Shift+V`（自动检测焦点窗口）

### 2. 场景描述
- 按住 `左Ctrl + 左Shift + 左Super(Win)` 抓一帧摄像头画面
- OpenCV 做简单物体识别（无模型开箱即用；可选 YOLO）
- 图像 + 识别结果发送给本机 LM Studio 视觉模型，生成场景描述
- 描述结果同样自动粘贴

### 3. 持久化通知
- 录音中 → 解析修正中 → 最终结果：依次替换显示，20 秒后自动消失

## 架构

```
main.py             CLI 入口
setup.sh            一键安装（依赖 + udev + input 组 + systemd）
requirements.txt    Python 依赖
visionime/
  config.py         配置加载/保存 (~/.config/visionime/config.json)
  hotkey.py         evdev 全局热键捕获（Wayland 可用）
  recording.py      arecord 录制麦克风
  stt.py            faster-whisper 离线识别（CPU/CUDA）
  paste.py          wl-clipboard 剪贴板 + uinput 注入 + 焦点感知粘贴
  vision.py         OpenCV 摄像头 + 物体检测
  lmstudio.py       本地 LM Studio OpenAI 兼容 API（视觉 + 文本纠错）
  notify.py         桌面通知（含超时）
  daemon.py         常驻主循环
scripts/
  activewindow.js   KWin 脚本：读取当前聚焦窗口的 resourceClass
```

## 安装

```bash
cd VisionIme
chmod +x setup.sh
./setup.sh
# 注销并重新登录（让 input 组生效）
./.venv/bin/python main.py --init-config   # 生成默认配置
```

**LM Studio**：加载一个带 `mmproj` 的视觉模型（如 Qwen3.x-VL 系列），启动 Local Server（端口 1234）。

## 运行

```bash
systemctl --user start visionime     # 启动
systemctl --user enable visionime    # 开机自启
journalctl --user -u visionime -f    # 查看日志
```

手动前台运行：
```bash
./.venv/bin/python main.py --verbose
```

测试子命令：
```bash
./.venv/bin/python main.py --test-vision   # 只跑一次 OpenCV 检测
./.venv/bin/python main.py --test-scene    # 抓图 + LLM 描述
```

## 配置

编辑 `~/.config/visionime/config.json`：
- 热键组合：`dictation_combo`、`scene_combo`
- 音频 / 识别：`mic_device`、`whisper_model`（tiny/base/small/medium/large-v3）、`whisper_language`、`stt_device`（auto/cpu/cuda）
- 纠错：`llm_correction`（是否用本地大模型修正错别字）
- 摄像头 / 检测：`camera_index`、`detection.method`（`contour` 或 `yolo`）、`detection.yolo_config`
- LM Studio：`lm_studio.base_url`、`lm_studio.model`、`lm_studio.language`
- 通知：通知超时见 `daemon.py` 内 `_stage_ttl`

## 权限说明

Wayland 无法注入任意按键，因此：
- 用 **evdev** 读键盘（需 `input` 组 + udev 规则，`setup.sh` 已配置）
- 用虚拟键盘（**uinput**）注入粘贴快捷键
- uinput 失败时自动降级为只写入剪贴板

## 许可

[Apache License 2.0](LICENSE)
