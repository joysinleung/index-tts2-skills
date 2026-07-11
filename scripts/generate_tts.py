#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generate_tts.py — 本地 IndexTTS2 语音生成（复用已加载模型的 WebUI 进程）

等价于在浏览器里：打开 WebUI → 选择预设（如 Hai）→ 输入文案 → 点击「生成语音」。
本脚本改用 gradio_client 直接调用本机 WebUI 后端的 /gen_single 接口，
复用已经加载的模型，不会重复加载、不占双份显存。

前置：在本机已安装 IndexTTS2（含 uv 虚拟环境），且 webui.py 可经 `uv run` 启动。

用法：
  cd (index-tts 项目目录) && uv run python (skill 路径)/scripts/generate_tts.py \
      --text "你的口播文案" --preset Hai --output /path/to/out.wav

常用参数：
  --text          口播文案（必填）
  --preset        预设名，对应 outputs/presets/{name}（默认 Hai）
  --project       IndexTTS2 项目根目录（默认 ~/Documents/index-tts-main）
  --host/--port   WebUI 地址（默认 127.0.0.1:7860）
  --output        目标 wav 路径；不传则只打印源路径
  --emo-weight    情绪强度 0~1.5（默认 1.0）
  --emo-mode      覆盖 emo_control_method 选项文本（默认取 choices[0]）
  --target-seconds 仅打印建议字数，不裁切文案
  --no-auto-start 若 WebUI 未运行则直接报错，不自动拉起
"""
import argparse
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import wave


def log(msg, err=False):
    out = sys.stderr if err else sys.stdout
    out.write(f"[index-tts2] {msg}\n")
    out.flush()


def wait_for_port(host, port, timeout):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(2)
    return False


def ensure_webui(project, host, port, auto_start):
    if wait_for_port(host, port, timeout=3):
        log(f"WebUI already running at http://{host}:{port}")
        return
    if not auto_start:
        log("ERROR: WebUI not running and --no-auto-start is set", err=True)
        sys.exit(1)
    log("WebUI not running — starting it in background...")
    log_path = "/tmp/indextts_webui.log"
    fh = open(log_path, "ab")
    proc = subprocess.Popen(
        ["uv", "run", "webui.py"],
        cwd=project,
        stdout=fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    log(f"launched WebUI (pid={proc.pid}, log={log_path})")
    if not wait_for_port(host, port, timeout=300):
        log("ERROR: WebUI failed to start within 5 min. Check log.", err=True)
        sys.exit(1)
    log("WebUI is up.")


def load_preset(project, preset_name):
    base = os.path.join(project, "outputs", "presets", preset_name)
    if not os.path.isdir(base):
        return None
    cfg = {}
    for f in sorted(os.listdir(base)):
        if f.endswith(".json"):
            try:
                with open(os.path.join(base, f), "r", encoding="utf-8") as fh:
                    cfg = json.load(fh)
                break
            except Exception:
                continue
    prompt_rel = cfg.get("prompt_audio")
    prompt_audio = os.path.join(base, prompt_rel) if prompt_rel else None
    if not prompt_audio or not os.path.exists(prompt_audio):
        wavs = sorted(glob.glob(os.path.join(base, "*.wav")))
        prompt_audio = wavs[0] if wavs else None
    return {"prompt_audio": prompt_audio, "cfg": cfg}


def extract_default_and_choices(prm):
    """Extract default value + enum choices from a view_api parameter dict.

    gradio_client's view_api dict uses `parameter_default` for the default and
    `type.enum` (or a `Literal[...]` string in `python_type`) for choices.
    """
    default = prm.get("parameter_default")
    choices = None
    t = prm.get("type") or {}
    if isinstance(t, dict):
        choices = t.get("enum") or t.get("choices")
    if choices is None:
        pt = prm.get("python_type") or {}
        lit = pt.get("type", "") if isinstance(pt, dict) else ""
        if isinstance(lit, str) and lit.startswith("Literal["):
            inner = lit[lit.find("[") + 1:lit.rfind("]")]
            choices = [c.strip().strip("'\"") for c in inner.split(",")]
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        choices = [c.get("value", c.get("label")) for c in choices]
    return default, choices


def build_kwargs(client, text, prompt_audio, emo_mode, emo_weight):
    """Pull every /gen_single parameter name + default from the live API,
    then override only the fields we drive. Avoids hardcoding order/defaults."""
    api = client.view_api(return_format="dict")
    ne = api.get("named_endpoints", {})
    ep = ne.get("/gen_single") if isinstance(ne, dict) else None
    if ep is None and isinstance(ne, list):
        for e in ne:
            if e.get("api_name") == "/gen_single":
                ep = e
                break
    if ep is None:
        raise RuntimeError("Cannot locate /gen_single in view_api output")
    params = ep.get("parameters", [])
    kwargs = {}
    emo_choices = None
    for prm in params:
        name = prm.get("parameter_name")
        if not name:
            continue
        default, choices = extract_default_and_choices(prm)
        if name == "emo_control_method":
            emo_choices = choices
        kwargs[name] = default
    # Drive the fields that matter for a simple voice-clone generation.
    kwargs["text"] = text
    kwargs["prompt"] = {
        "path": os.path.abspath(prompt_audio),
        "meta": {"_type": "gradio.FileData"},
    }
    if emo_mode:
        kwargs["emo_control_method"] = emo_mode
    elif emo_choices:
        kwargs["emo_control_method"] = emo_choices[0]
    # Mode 0 (emotion from speaker) needs no external emotion reference.
    kwargs["emo_ref_path"] = None
    kwargs["emo_text"] = ""
    kwargs["emo_random"] = False
    kwargs["emo_weight"] = emo_weight
    kwargs["max_text_tokens_per_segment"] = 120
    return kwargs


def resolve_audio_result(result, project):
    """Extract a wav path from the gradio_client predict return value."""
    cands = []
    if isinstance(result, dict):
        for key in ("path", "value", "url"):
            v = result.get(key)
            if isinstance(v, str) and v.lower().endswith(".wav"):
                cands.append(v)
            elif isinstance(v, dict) and isinstance(v.get("path"), str):
                cands.append(v["path"])
    elif isinstance(result, str) and result.lower().endswith(".wav"):
        cands.append(result)
    for c in cands:
        p = c if os.path.isabs(c) else os.path.join(project, c)
        if os.path.exists(p):
            return p
    # Fallback: newest wav in outputs/ (predict already blocked until done).
    wavs = sorted(glob.glob(os.path.join(project, "outputs", "*.wav")),
                  key=os.path.getmtime, reverse=True)
    return wavs[0] if wavs else None


def duration(path):
    try:
        w = wave.open(path)
        d = w.getnframes() / w.getframerate()
        w.close()
        return round(d, 2)
    except Exception:
        return None


def main():
    p = argparse.ArgumentParser(description="Local IndexTTS2 TTS via gradio_client")
    p.add_argument("--text", required=True, help="口播文案")
    p.add_argument("--preset", default="Hai", help="预设名（outputs/presets/{name}）")
    p.add_argument("--project", default=os.path.expanduser("~/Documents/index-tts-main"))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7860)
    p.add_argument("--output", default=None, help="目标 wav 路径")
    p.add_argument("--emo-weight", type=float, default=1.0)
    p.add_argument("--emo-mode", default=None, help="emo_control_method 选项文本")
    p.add_argument("--target-seconds", type=float, default=None,
                   help="仅打印建议字数，不裁切文案")
    p.add_argument("--no-auto-start", action="store_true")
    args = p.parse_args()

    if args.target_seconds:
        n = int(args.target_seconds * 4.5)  # 中文约 4.5 字/秒
        log(f"建议文案字数 ≈ {n} 字（按 ~4.5 字/秒，目标 {args.target_seconds}s）")

    project = os.path.abspath(os.path.expanduser(args.project))
    ensure_webui(project, args.host, args.port, not args.no_auto_start)

    preset = load_preset(project, args.preset)
    if not preset or not preset["prompt_audio"]:
        log(f"ERROR: preset '{args.preset}' not found under {project}/outputs/presets", err=True)
        sys.exit(1)
    log(f"preset '{args.preset}' -> prompt_audio = {preset['prompt_audio']}")

    try:
        from gradio_client import Client
    except ImportError:
        log("ERROR: gradio_client not importable. Run this script with `uv run python`.", err=True)
        sys.exit(1)

    client = Client(f"http://{args.host}:{args.port}")
    kwargs = build_kwargs(client, args.text, preset["prompt_audio"],
                          args.emo_mode, args.emo_weight)
    log(f"calling /gen_single (emo_control_method={kwargs.get('emo_control_method')!r}) ...")
    result = client.predict(api_name="/gen_single", **kwargs)
    out = resolve_audio_result(result, project)
    if not out or not os.path.exists(out):
        log("ERROR: could not locate generated wav", err=True)
        sys.exit(1)
    log(f"generated: {out} ({duration(out)}s)")

    if args.output:
        dst = os.path.abspath(os.path.expanduser(args.output))
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        shutil.copy2(out, dst)
        out = dst
        log(f"copied to: {out} ({duration(out)}s)")

    print(f"OUTPUT:{out}")


if __name__ == "__main__":
    main()
