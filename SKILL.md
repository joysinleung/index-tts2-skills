---
name: index-tts2-skills
slug: index-tts2-skills
displayName: "IndexTTS2 本地语音合成"
version: "1.0.2"
description: '在本地运行中的 IndexTTS2 WebUI 上生成语音：通过 gradio_client 调用其后端 /gen_single 接口，复用已加载的 TTS 模型（不重复加载、不占双份显存）。适用于用户想在本地合成语音 / 口播旁白、克隆已保存的预设声纹（如「Hai」），或在本机自动化 IndexTTS2 的 TTS 生成。'
agent_created: true
---

# IndexTTS2 本地语音合成

## 概述

驱动本地安装的 **IndexTTS2** 实例，将文本转为语音。调用路径与 WebUI 的「生成语音」按钮一致，但以编程方式触发。本方式通过 `gradio_client` 调用已运行的 `webui.py` 进程，因此模型不会被加载两次、显存也不会翻倍。默认声纹为用户的 `Hai` 预设。

## 适用场景

- 用户要求在本机生成口播 / 旁白 / 配音音频。
- 用户提到 IndexTTS2、其 WebUI，或 `Hai` 声纹预设。
- 用户想自动化 TTS 生成，而不是在 WebUI 里点按钮。

## 前置条件

- 本地已安装 IndexTTS2，且 `uv` 环境可用（默认项目目录 `~/Documents/index-tts-main`）。
- 声纹预设位于 `outputs/presets/{name}/`（默认 `Hai`）。
- 该项目的 `uv` 环境已包含 `gradio_client`（随 WebUI 依赖一起安装）。运行辅助脚本用 `uv run python`，以便依赖正确解析。

## 工作流

1. **确保 WebUI 已启动。** 检查 `127.0.0.1:7860`。若未监听且任务允许，用以下命令在后台启动：`nohup uv run webui.py > /tmp/indextts_webui.log 2>&1 &`（在项目目录下运行）。首次加载需 1–2 分钟。打包脚本也会自动启动它。
2. **选预设 + 写文案。** 加载 `outputs/presets/{name}/prompt.wav` 作为声纹参考。目标时长建议约每秒 4.5 个汉字（例如 20 秒片段约 90 字）。
3. **通过脚本生成。** 调用 `scripts/generate_tts.py`（见下）。它会读取实时的 `/gen_single` 签名、填充默认值、只覆盖被驱动的字段，并返回 wav 路径（`OUTPUT:{path}`）。
4. **交付文件。** 若给了 `--output`，脚本把 wav 复制到该处；否则在 `outputs/spk_{timestamp}.wav` 下报告路径。

**✅ 完成判据**：脚本打印 `OUTPUT:{绝对路径}` 且目标 wav 文件**存在** = 生成成功；缺 `OUTPUT:` 行或文件不存在 = 失败，需查看 `[index-tts2]` 进度行与报错（常见：WebUI 未起、preset 名错、emo 参数非法）。

## 使用打包脚本

从 IndexTTS2 项目目录运行，以便 `uv` 解析依赖：

```bash
cd ~/Documents/index-tts-main
uv run python ~/.workbuddy/skills/index-tts2-skills/scripts/generate_tts.py \
    --text "大家好，今天想跟大伙儿分享一个小习惯……" \
    --preset Hai \
    --output "./hai_tts_demo.wav"
```

常用参数：

- `--text` — 旁白文案（必填）。
- `--preset` — `outputs/presets/` 下的预设名（默认 `Hai`）。
- `--project` — IndexTTS2 根目录（默认 `~/Documents/index-tts-main`）。
- `--host/--port` — WebUI 地址（默认 `127.0.0.1:7860`）。
- `--output` — 目标 wav；省略则只打印源路径。
- `--emo-weight` — 情感强度 0–1.5（默认 1.0）。
- `--emo-mode` — 覆盖 `emo_control_method` 选项文本（默认 `choices[0]`）。
- `--target-seconds N` — 打印建议字数，不截断文案。
- `--no-auto-start` — WebUI 未启动时直接失败，而非自动拉起。

脚本打印以 `[index-tts2]` 为前缀的进度行，以及末尾的 `OUTPUT:{absolute-path}` 行，便于解析。

## 参考

完整的 `/gen_single` 参数表、文件数据包装格式、以及接入时遇到的坑，见 `references/api_reference.md`。要点：

- `emo_control_method` 必须作为**选项文本**传入，而非数字索引。
- 声纹参考音频必须包装为 Gradio `FileData` 字典，而非裸路径。
- `gen_single` 返回 `gr.update(...)` 字典；真正的 wav 落在 `outputs/spk_{timestamp}.wav`。

## 备注

- WebUI 进程可在多次调用间保持运行；脚本会复用它。告诉用户它仍在运行，或按用户意愿关闭。
- Apple MPS 推理比 CUDA 慢；在 Apple Silicon 上预留额外时间。

## 治理模型（v2 新增，吸收自 rnskill tts-skill）

把本地 TTS 当成**受控资产**而非随便调用的工具，防克隆漂移、防念错专名：

### 1. 参考 WAV 校验（防漂移）
- `--verify-ref`：计算 canonical 参考（`outputs/presets/{name}/prompt.wav`）的 SHA-256，与 `references/tts-routing.json` 的 `expected_sha256` 比对。
- 漂移（不一致）会**告警**——说明声纹参考被改动，克隆可能累积漂移。首次跑会在日志打印 SHA-256，建议回填进配置文件启用比对。

### 2. 播放速度（保音高）
- `--speed 1.12`：FFmpeg `atempo` 链式调速（单段上限 2.0/下限 0.5，超出自动拆链），**保留音高**。治理推荐 1.12x。
- 默认不加速（`tts-routing.json` 的 `enforce_speed:false`）；设 `true` 或显式 `--speed` 才生效，避免无感知改变既有产物。

### 3. 发音词典（防念错专名）
- `references/pronunciation-lexicon.json`：专名 → 规范 token + 禁止音译。如 `Codex` 必须保留原英文 token，禁止「扣代克斯」。
- 默认自动加载；文案命中 `forbidden_tts` 会**自动纠正**为规范写法并告警。`--no-lexicon` 关闭。

### 4. 产出清单（voice_manifest.json）
- 默认随成片写出 `<output>.manifest.json`，含 `provider / voice_id / reference_sha256 / playback_speed / output / used_fallback:false / lexicon_hits`。这是"这条音频是否合规"的凭证，归档前先看它。

```bash
cd ~/Documents/index-tts-main
uv run python ~/.workbuddy/skills/index-tts2-skills/scripts/generate_tts.py \
    --text "用 Codex 和扣代克斯都试过" --preset Hai --output ./out.wav \
    --verify-ref --speed 1.12
# 日志会纠正「扣代克斯→Codex」、校验参考 WAV、写出 out.wav.manifest.json
```
