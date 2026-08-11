# Evals · index-tts2-skills

本地 TTS 流水线的发布前门禁（呼应 google/agents-cli 的 `eval` 哲学）。

## 功能门禁
- `python3 scripts/generate_tts.py --text "测试" --preset Hai` 能经 `gradio_client` 调通本地 IndexTTS2 `/gen_single`，返回有效音频路径。
- 模型不被二次加载（复用已运行 `webui.py` 进程，显存不翻倍）——可用 `nvidia-smi`/进程数核验。
- 默认声纹 `Hai` 预设可被解析。

## 数据门禁
- `references/pronunciation-lexicon.json` 为合法 JSON，且字段结构被 `scripts/generate_tts.py` 读取无误（中英混排词条可被应用）。
- `references/tts-routing.json` 路由表合法，文本→音色/语言路由匹配正确。

## 回归红线
- 不得把生成音频当参考（声线退化防护）。
- 不硬编码绝对路径到他人机器（保留 `~/Documents/index-tts-main` 默认 + 可覆盖）。
