# IndexTTS2 WebUI 后端 API 参考（/gen_single）

本 skill 通过 `gradio_client` 调用本机已运行的 IndexTTS2 WebUI 后端，
复用已加载的模型，等价于在页面上选预设 + 输入文案 + 点「生成语音」。

## 启动方式（用户原命令）

```bash
cd ~/Documents/index-tts-main
nohup uv run webui.py > /tmp/indextts_webui.log 2>&1 &
# 访问 http://127.0.0.1:7860/
```

脚本 `generate_tts.py` 在检测到端口未监听时，也会自动用同样方式拉起 WebUI。

## /gen_single 参数（按 webui.py 的 inputs 顺序）

| 序号 | 参数名 | 组件 | 说明 |
|------|--------|------|------|
| 1 | `emo_control_method` | Radio(type="index") | 情绪控制模式。经 API 必须传**选项文本**（如 `"Same as the voice reference"`），传数字索引会校验失败 |
| 2 | `prompt` | Audio | 音色参考音频。**必须包成 Gradio FileData**：`{"path": "/abs/prompt.wav", "meta": {"_type": "gradio.FileData"}}`，传裸字符串路径会报错 |
| 3 | `text` | Textbox | 口播文案 |
| 4 | `emo_ref_path` | Audio | 外部情绪参考音频；mode 0 不需要，传 `None` |
| 5 | `emo_weight` | Slider | 情绪强度 0~1.5，默认 1.0 |
| 6-13 | `vec1`..`vec8` | Slider | 自定义情绪向量；mode 2 才用，其他模式传默认 0 |
| 14 | `emo_text` | Textbox | 文本描述情绪；mode 3 才用，留空 |
| 15 | `emo_random` | Checkbox | 随机情绪，默认 False |
| 16 | `max_text_tokens_per_segment` | Number | 默认 120 |
| 17-24 | `do_sample, top_p, top_k, temperature, length_penalty, num_beams, repetition_penalty, max_mel_tokens` | 高级采样参数（`*args` 展开） | 来自 advanced_params |

> 实际调用由脚本 `build_kwargs()` 通过 `view_api` **动态**读取全部参数名与默认值，
> 只覆盖 `text / prompt / emo_control_method / emo_weight` 等少量字段，避免硬编码顺序。

## 关键坑位（已实测）

1. **`emo_control_method` 传选项文本，不是索引**。`Radio(type="index")` 在 UI 层是索引，
   但 gradio_client 在 API 层要求值在 `choices` 字符串列表里，再由 Gradio 转成索引。
   脚本默认取 `choices[0]`（即 "emotion from speaker" / "Same as the voice reference"）。
2. **参考音频必须包成 FileData**。`{"path": "...", "meta": {"_type": "gradio.FileData"}}`。
3. **`gen_single` 返回的是 `gr.update(value=path, visible=True)`**，不是裸路径。
   真实 wav 落在 `outputs/spk_{timestamp}.wav`。脚本 `resolve_audio_result()`
   优先从返回值取 `path/value/url`，取不到则回退到 `outputs/` 下最新 wav。
4. **模型加载慢**：WebUI 首次启动到端口监听约 1~2 分钟（Apple MPS 推理更慢）。
   脚本最多等待 300s。推理本身约 30s~2min。

## 预设（preset）结构

预设目录：`outputs/presets/{name}/`，含一个 `.json` 与 `prompt.wav`。
`load_preset()` 读取 json 里的 `prompt_audio` 字段（相对名如 `"prompt.wav"`），
拼成绝对路径 `outputs/presets/{name}/prompt.wav` 作为音色参考。

常用预设：`Hai`（示例预设，可自行替换为自己的预设）。

## 时长估算

中文 TTS 约 4.5 字/秒。目标 N 秒建议文案约 `int(N * 4.5)` 字。
例：20 秒口播约 90 字。脚本 `--target-seconds` 仅打印建议字数，不改文案。
