# IndexTTS2-Skills

本地 IndexTTS2 语音生成 Skill —— 通过 `gradio_client` 调用本机已运行的 IndexTTS2 WebUI 后端，
复用已加载的 TTS 模型生成口播 / 配音音频，不重复加载、不占双份显存。

默认使用 `Hai` 预设（没有就换成你自己的，见下方「使用你自己的预设」），文案自由输入，一键产出 wav。

## 特性

- 复用已运行的 WebUI 进程，等价于在页面上「选预设 → 输入文案 → 点生成语音」，但不占双份显存
- WebUI 没启动时脚本可自动拉起（最多等 5 分钟），有则直接复用
- 动态读取 `/gen_single` 的真实参数签名，只覆盖必要字段，换版本不崩
- 单条命令完成生成，输出路径以 `OUTPUT:{path}` 打印，便于脚本/自动化解析

## 目录结构

```
index-tts2-skills/
├── SKILL.md                  # Skill 元数据与说明（WorkBuddy 读取）
├── README.md                 # 本文件
├── LICENSE                   # MIT
├── .gitignore
├── scripts/
│   └── generate_tts.py       # 核心生成脚本
└── references/
    └── api_reference.md      # /gen_single 参数表与踩坑记录
```

## 依赖

- 本机已安装 [IndexTTS2](https://github.com/index-tts/index-tts)（含 `uv` 虚拟环境），`webui.py` 可经 `uv run` 启动
- 音色预设目录 `outputs/presets/{name}/`（默认 `Hai`），含一个 `.json` 与 `prompt.wav`
- `gradio_client` 随 IndexTTS2 WebUI 依赖安装，用 `uv run python` 调用脚本即可解析

## 安装与使用

本 Skill 采用**通用的 Skill 元数据格式**（`SKILL.md`），不绑定任何特定平台：

- **WorkBuddy 等兼容 Agent**：把仓库放到 Agent 的 Skill 目录即可被自动识别、按需调用
- **其他 AI Agent**：只要能读取 `SKILL.md`，按其中的说明与脚本调用即可
- **脱离 Agent**：也能直接在命令行运行 `scripts/generate_tts.py`

### 方式 A：作为 WorkBuddy Skill

```bash
git clone <本仓库地址> ~/.workbuddy/skills/index-tts2-skills
```

重启/刷新 WorkBuddy 后，直接说「生成一段口播」即可被自动调用。
（其他兼容该 Skill 格式的 Agent 同理，放到各自的 Skill 目录即可。）

### 方式 B：独立使用（命令行 / 其他 Agent）

```bash
git clone <本仓库地址>
cd index-tts2-skills
# 之后用 uv run 调用脚本（见下方用法）
```

## 用法

在 IndexTTS2 项目目录下运行（保证 `uv` 能解析依赖）：

```bash
cd ~/Documents/index-tts-main
uv run python ~/.workbuddy/skills/index-tts2-skills/scripts/generate_tts.py \
    --text "大家好，今天想跟大伙儿分享一个小习惯……" \
    --preset Hai \
    --output ./hai_tts_demo.wav
```

生成完成后打印 `OUTPUT:/abs/path/to/hai_tts_demo.wav`。

### 参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--text` | 必填 | 口播文案 |
| `--preset` | `Hai` | 预设名，对应 `outputs/presets/{name}`；没有 Hai 就换成你自己的 |
| `--project` | `~/Documents/index-tts-main` | IndexTTS2 项目根目录 |
| `--host` | `127.0.0.1` | WebUI 地址 |
| `--port` | `7860` | WebUI 端口 |
| `--output` | 无 | 目标 wav 路径；不传则只打印源路径 |
| `--emo-weight` | `1.0` | 情绪强度 0~1.5 |
| `--emo-mode` | `choices[0]` | 覆盖 `emo_control_method` 选项文本 |
| `--target-seconds N` | 无 | 仅打印建议字数，不裁切文案 |
| `--no-auto-start` | 关 | WebUI 未运行时直接报错，不自动拉起 |

## 工作原理

脚本调用本机 WebUI 后端的 `/gen_single` 接口，关键坑位（已实测）见 `references/api_reference.md`：

1. `emo_control_method` 经 API 必须传**选项文本**（如 `Same as the voice reference`），不能传数字索引
2. 音色参考音频必须包成 Gradio `FileData` 结构，不能传裸路径
3. `gen_single` 返回的是 `gr.update(...)` 字典，真实 wav 落在 `outputs/spk_{timestamp}.wav`

## 使用你自己的预设

脚本默认 `--preset Hai`。`Hai` 是**我自己机器上**的一个音色预设，你本地不会有，请换成你自己的预设名：

```bash
uv run python ~/.workbuddy/skills/index-tts2-skills/scripts/generate_tts.py \
    --text "你的口播文案" --preset your_name --output ./out.wav
```

### 预设放在哪

预设就是 IndexTTS2 项目下的 `outputs/presets/{name}/` 目录，里面两个文件：

- `prompt.wav` —— 你的音色参考音频（几秒清晰人声即可）
- `preset.json` —— 参数配置（最小模板见下）

### 怎么创建自己的预设

方式一（推荐）：在 IndexTTS2 WebUI 页面上传参考音频、调整参数，保存为预设并命名；之后脚本就能用 `--preset 该名字` 调用。

方式二（手动）：在 IndexTTS2 项目目录下建目录、放文件：

```bash
mkdir -p outputs/presets/your_name
cp your_voice.wav outputs/presets/your_name/prompt.wav
```

`preset.json` 最小模板（复制后改 `prompt_audio` 即可，其余参数用默认）：

```json
{
  "version": "1.0",
  "emo_control_method": 0,
  "emo_weight": 1.0,
  "emo_vector": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
  "emo_text": "",
  "emo_random": false,
  "advanced_params": {
    "do_sample": true,
    "top_p": 0.8,
    "top_k": 30,
    "temperature": 0.8,
    "length_penalty": 0.0,
    "num_beams": 3,
    "repetition_penalty": 10.0,
    "max_mel_tokens": 1500,
    "max_text_tokens_per_segment": 120
  },
  "prompt_audio": "prompt.wav",
  "emo_audio": ""
}
```

脚本 `load_preset()` 会读取 json 里的 `prompt_audio` 字段，拼成绝对路径 `outputs/presets/your_name/prompt.wav` 作为音色参考。

## 注意事项

- 首次启动 WebUI 到端口监听约 1~2 分钟，Apple Silicon（MPS）推理比 CUDA 慢，预算额外时间
- 中文 TTS 约 4.5 字/秒，目标 N 秒建议文案约 `int(N * 4.5)` 字（如 20 秒约 90 字）
- 脚本不会自动关闭 WebUI，进程可跨调用复用；不需要时手动 kill 即可

## License

[MIT](./LICENSE) © 2026 joysinleung
