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
import hashlib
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


def sha256_of(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def load_lexicon(path):
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return {k: v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        return {}


def apply_lexicon(text, lexicon, logfn):
    """把文案里的 forbidden_tts 自动纠正为规范 tts token，返回 (新文案, 命中列表)。"""
    new_text = text
    hits = []
    for term, info in lexicon.items():
        canonical = info.get("tts", term)
        for bad in info.get("forbidden_tts", []):
            if bad in new_text:
                new_text = new_text.replace(bad, canonical)
                hits.append((bad, canonical))
    if hits:
        for bad, good in hits:
            logfn(f"lexicon: 纠正发音 '{bad}' -> '{good}'", err=True)
    return new_text, hits


def speed_wav(src, dst, speed, logfn):
    """用 FFmpeg atempo 调速（保音高），speed!=1.0 才处理。"""
    if speed is None or abs(speed - 1.0) < 1e-6:
        if dst != src:
            shutil.copy2(src, dst)
        return dst
    # atempo 单段上限 2.0/下限 0.5，超出需链式
    chain = []
    rem = speed
    while rem > 2.0:
        chain.append(2.0); rem /= 2.0
    while rem < 0.5:
        chain.append(0.5); rem *= 2.0
    chain.append(round(rem, 4))
    filt = ",".join(f"atempo={c}" for c in chain)
    cmd = ["ffmpeg", "-y", "-i", src, "-filter:a", filt, "-ar", "48000", "-c:a", "pcm_s16le", dst]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        logfn(f"playback_speed={speed} 应用 (atempo 链: {filt})")
        return dst
    except Exception as e:
        logfn(f"WARN: 调速失败 ({e})，保留原速", err=True)
        if dst != src:
            shutil.copy2(src, dst)
        return dst


def write_manifest(path, **kw):
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(kw, fh, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def main():
    p = argparse.ArgumentParser(description="Local IndexTTS2 TTS via gradio_client（含治理：参考WAV校验/调速/发音词典/清单）")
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
    # ---- 治理能力（v2，吸收 rnskill tts-skill） ----
    p.add_argument("--speed", type=float, default=None,
                   help="播放速度（FFmpeg atempo 保音高）。不填则读 tts-routing.json 的 enforce_speed")
    p.add_argument("--verify-ref", action="store_true",
                   help="计算并比对 canonical 参考 WAV 的 SHA-256，漂移则告警（防克隆漂移）")
    p.add_argument("--manifest", default=None,
                   help="voice_manifest.json 输出路径（默认 <output>.manifest.json）；--no-manifest 关闭")
    p.add_argument("--no-manifest", action="store_true", help="不写 voice_manifest.json")
    p.add_argument("--lexicon", default=None,
                   help="发音词典 JSON（默认 references/pronunciation-lexicon.json）；--no-lexicon 关闭")
    p.add_argument("--no-lexicon", action="store_true", help="不做发音词典纠正")
    p.add_argument("--config", default=None, help="tts-routing.json 路径（默认脚本目录 references/tts-routing.json）")
    args = p.parse_args()

    if args.target_seconds:
        n = int(args.target_seconds * 4.5)  # 中文约 4.5 字/秒
        log(f"建议文案字数 ≈ {n} 字（按 ~4.5 字/秒，目标 {args.target_seconds}s）")

    # 读取治理配置
    cfg = {}
    cfg_path = args.config
    if cfg_path is None:
        cand = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "references", "tts-routing.json")
        cand = os.path.abspath(cand)
        cfg_path = cand if os.path.exists(cand) else None
    if cfg_path and os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
        except Exception:
            cfg = {}

    # 解析播放速度
    speed = args.speed
    if speed is None:
        dd = cfg.get("default_delivery", {})
        if dd.get("enforce_speed"):
            speed = float(dd.get("playback_speed", 1.0))

    # 解析发音词典
    lexicon = {}
    if not args.no_lexicon:
        lex_path = args.lexicon
        if lex_path is None:
            lp = cfg.get("pronunciation_lexicon")
            if lp:
                lex_path = os.path.join(os.path.dirname(os.path.abspath(cfg_path or ".")),
                                        "..", lp) if cfg_path else None
                lex_path = os.path.abspath(lex_path) if lex_path else None
        if lex_path and os.path.exists(lex_path):
            lexicon = load_lexicon(lex_path)
            if lexicon:
                log(f"发音词典已加载: {lex_path}（{len(lexicon)} 词条）")

    project = os.path.abspath(os.path.expanduser(args.project))
    ensure_webui(project, args.host, args.port, not args.no_auto_start)

    preset = load_preset(project, args.preset)
    if not preset or not preset["prompt_audio"]:
        log(f"ERROR: preset '{args.preset}' not found under {project}/outputs/presets", err=True)
        sys.exit(1)
    log(f"preset '{args.preset}' -> prompt_audio = {preset['prompt_audio']}")

    # 参考 WAV 校验（防漂移）
    ref_sha = None
    if args.verify_ref:
        ref_sha = sha256_of(preset["prompt_audio"])
        expected = cfg.get("canonical_reference", {}).get("expected_sha256")
        if ref_sha and expected and expected != "AUTO_FILL_ON_FIRST_VERIFY":
            if ref_sha != expected:
                log(f"WARN: 参考 WAV SHA-256 漂移！当前={ref_sha[:16]}… 期望={expected[:16]}… "
                    f"——声纹参考已被改动，克隆可能漂移，请核对。", err=True)
            else:
                log(f"参考 WAV SHA-256 校验通过: {ref_sha[:16]}…")
        elif ref_sha:
            log(f"参考 WAV SHA-256 = {ref_sha}（首次记录；建议写入 tts-routing.json expected_sha256 以启用漂移比对）")

    # 发音词典纠正（在送 TTS 前）
    text = args.text
    lex_hits = []
    if lexicon:
        text, lex_hits = apply_lexicon(text, lexicon, log)
        if lex_hits:
            log(f"文案已按发音词典纠正 {len(lex_hits)} 处")

    try:
        from gradio_client import Client
    except ImportError:
        log("ERROR: gradio_client not importable. Run this script with `uv run python`.", err=True)
        sys.exit(1)

    client = Client(f"http://{args.host}:{args.port}")
    kwargs = build_kwargs(client, text, preset["prompt_audio"],
                          args.emo_mode, args.emo_weight)
    log(f"calling /gen_single (emo_control_method={kwargs.get('emo_control_method')!r}) ...")
    result = client.predict(api_name="/gen_single", **kwargs)
    out = resolve_audio_result(result, project)
    if not out or not os.path.exists(out):
        log("ERROR: could not locate generated wav", err=True)
        sys.exit(1)
    log(f"generated: {out} ({duration(out)}s)")

    final_out = out
    if args.output:
        dst = os.path.abspath(os.path.expanduser(args.output))
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        shutil.copy2(out, dst)
        final_out = dst
        log(f"copied to: {dst} ({duration(dst)}s)")

    # 播放速度（调速后另存，保留原始 final_out 作为源）
    if speed is not None and abs(speed - 1.0) >= 1e-6:
        sp_dir = os.path.dirname(final_out) or "."
        sp_name = os.path.splitext(os.path.basename(final_out))[0] + f"_x{speed}.wav"
        sp_dst = os.path.join(sp_dir, sp_name)
        speed_wav(final_out, sp_dst, speed, log)
        final_out = sp_dst

    # 写 voice_manifest.json
    if not args.no_manifest:
        man_path = args.manifest
        if man_path is None:
            man_path = final_out + ".manifest.json"
        man_path = os.path.abspath(os.path.expanduser(man_path))
        write_manifest(man_path,
            provider="IndexTTS2",
            voice_id=args.preset,
            model="IndexTTS2-local",
            reference_path=os.path.abspath(preset["prompt_audio"]),
            reference_sha256=ref_sha,
            playback_speed=(speed if speed is not None else 1.0),
            output=os.path.abspath(final_out),
            used_fallback=False,
            lexicon_hits=[f"{b}->{g}" for b, g in lex_hits],
        )
        log(f"voice_manifest → {man_path}")

    print(f"OUTPUT:{final_out}")


if __name__ == "__main__":
    main()
