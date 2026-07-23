---
name: index-tts2-skills
slug: index-tts2-skills
displayName: "IndexTTS2 本地语音合成"
version: "1.0.1"
description: 'Generate speech audio locally through a running IndexTTS2 WebUI by calling its backend /gen_single endpoint with gradio_client, reusing the already-loaded TTS model (no second model load, no double VRAM). Use when the user wants to synthesize speech / 口播 narration locally, clone a saved preset voice (e.g. "Hai"), or automate IndexTTS2 TTS on this machine.'
agent_created: true
---

# IndexTTS2 Local TTS

## Overview

Drive a locally installed **IndexTTS2** instance to turn text into speech, using the
same inference path as the WebUI's "生成语音" button but invoked programmatically.
The approach calls the already-running `webui.py` process through `gradio_client`, so
the model is never loaded twice and VRAM is not doubled. The default voice is the
user's `Hai` preset.

## When to use

- The user asks to generate 口播 / narration / voiceover audio on this machine.
- The user mentions IndexTTS2, its WebUI, or the `Hai` voice preset.
- The user wants to automate TTS generation instead of clicking through the WebUI.

## Prerequisites

- IndexTTS2 installed locally with a working `uv` environment (default project dir
  `~/Documents/index-tts-main`).
- A voice preset under `outputs/presets/{name}/` (default `Hai`).
- `gradio_client` available in that project's `uv` environment (it ships with the
  WebUI deps). Run the helper script with `uv run python` so the import resolves.

## Workflow

1. **Ensure the WebUI is up.** Check `127.0.0.1:7860`. If not listening and the task
   allows it, start it in the background with
   `nohup uv run webui.py > /tmp/indextts_webui.log 2>&1 &` (run from the project dir).
   First load takes 1–2 minutes. The bundled script also auto-starts it.
2. **Pick the preset + write the copy.** Load `outputs/presets/{name}/prompt.wav` as the
   voice reference. For a target duration, aim for ~4.5 Chinese characters per second
   (e.g. ~90 chars for a 20s clip).
3. **Generate via the script.** Call `scripts/generate_tts.py` (see below). It reads the
   live `/gen_single` signature, fills defaults, overrides only the driven fields, and
   returns the wav path (`OUTPUT:{path}`).
4. **Deliver the file.** If `--output` is given, the script copies the wav there;
   otherwise report the path under `outputs/spk_{timestamp}.wav`.

**✅ 完成判据**：脚本打印 `OUTPUT:{绝对路径}` 且目标 wav 文件**存在** = 生成成功；缺 `OUTPUT:` 行或文件不存在 = 失败，需看 `[index-tts2]` 进度行与报错（常见：WebUI 未起、preset 名错、emo 参数非法）。

## Using the bundled script

Run from the IndexTTS2 project directory so `uv` resolves dependencies:

```bash
cd ~/Documents/index-tts-main
uv run python ~/.workbuddy/skills/index-tts2-skills/scripts/generate_tts.py \
    --text "大家好，今天想跟大伙儿分享一个小习惯……" \
    --preset Hai \
    --output "./hai_tts_demo.wav"
```

Common flags:

- `--text` — the narration copy (required).
- `--preset` — preset name under `outputs/presets/` (default `Hai`).
- `--project` — IndexTTS2 root (default `~/Documents/index-tts-main`).
- `--host/--port` — WebUI address (default `127.0.0.1:7860`).
- `--output` — destination wav; if omitted, only the source path is printed.
- `--emo-weight` — emotion strength 0–1.5 (default 1.0).
- `--emo-mode` — override `emo_control_method` option text (default `choices[0]`).
- `--target-seconds N` — print a suggested character count, does not truncate copy.
- `--no-auto-start` — fail instead of auto-launching the WebUI when it is down.

The script prints progress lines prefixed with `[index-tts2]` and a final
`OUTPUT:{absolute-path}` line for easy parsing.

## Reference

For the full `/gen_single` parameter table, the file-data wrapping format, and the
pitfalls encountered while wiring this up, read `references/api_reference.md`. Key
points to remember:

- `emo_control_method` must be passed as an **option text**, not a numeric index.
- The voice-reference audio must be wrapped as a Gradio `FileData` dict, not a bare path.
- `gen_single` returns a `gr.update(...)` dict; the real wav lands in
  `outputs/spk_{timestamp}.wav`.

## Notes

- The WebUI process may be left running between calls; the script reuses it. Tell the
  user it is still up, or kill it, as they prefer.
- Apple MPS inference is slower than CUDA; budget extra time on Apple Silicon.
