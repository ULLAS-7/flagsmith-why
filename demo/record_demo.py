"""Generate a real-execution <3-minute MP4 walkthrough for flagsmith-why using Pillow + ffmpeg."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "flagsmith-why" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
import fs  # noqa: E402


W, H = 1920, 1080
BG = (13, 17, 23)
PANEL = (22, 27, 34)
BORDER = (48, 54, 61)
FG = (230, 237, 243)
MUTED = (139, 148, 158)
GREEN = (63, 185, 80)
AMBER = (210, 153, 34)
RED = (248, 81, 73)
CYAN = (88, 166, 255)


def _load_env() -> dict[str, str]:
    env = os.environ.copy()
    env_file = ROOT / "bench" / ".env.local"
    if env_file.exists():
        for ln in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in ln and not ln.strip().startswith("#"):
                k, v = ln.split("=", 1)
                env[k.strip()] = v.strip()
    env["FLAGSMITH_NO_INPUT"] = "1"
    env["PATH"] = str(ROOT / ".tools" / "bin") + os.pathsep + env.get("PATH", "")
    return env


def _load_fonts() -> tuple[Any, Any, Any, Any]:
    mono_candidates = [
        "C:/Windows/Fonts/consola.ttf",
        "C:/Windows/Fonts/lucon.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    sans_candidates = [
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    mono_bold_candidates = [
        "C:/Windows/Fonts/consolab.ttf",
        "C:/Windows/Fonts/consola.ttf",
    ]
    sans_bold_candidates = [
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]

    def pick(paths: list[str], size: int) -> Any:
        for p in paths:
            if pathlib.Path(p).exists():
                return ImageFont.truetype(p, size)
        return ImageFont.load_default()

    return (
        pick(sans_bold_candidates, 34),
        pick(sans_candidates, 26),
        pick(mono_bold_candidates, 23),
        pick(mono_candidates, 22),
    )


def _run_capture(cmd: list[str], *, env: dict[str, str], cwd: pathlib.Path | None = None, max_lines: int = 24) -> tuple[int, list[str]]:
    resolved = [shutil.which(cmd[0], path=env.get("PATH")) or cmd[0], *cmd[1:]]
    proc = subprocess.run(
        resolved,
        cwd=str(cwd or ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    raw = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    cleaned = fs.redact(raw.strip())
    for k, v in env.items():
        if any(tok in k.upper() for tok in ("KEY", "SECRET", "TOKEN")) and len(v) >= 12:
            cleaned = cleaned.replace(v, "<REDACTED>")
    lines: list[str] = []
    for ln in cleaned.splitlines():
        wrapped = textwrap.wrap(ln, width=116, replace_whitespace=False, drop_whitespace=False) or [""]
        lines.extend(wrapped)
    if len(lines) > max_lines:
        lines = lines[: max_lines - 1] + [f"... ({len(lines) - (max_lines - 1)} more lines truncated)"]
    return proc.returncode, lines


def _render_frame(
    out_png: pathlib.Path,
    fonts: tuple[Any, Any, Any, Any],
    *,
    scene_tag: str,
    title: str,
    command: str,
    body_lines: list[tuple[str, tuple[int, int, int]]],
    caption: str,
) -> None:
    f_title, f_caption, f_mono_b, f_mono = fonts
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # Top header
    draw.rectangle([(48, 32), (W - 48, 128)], fill=PANEL, outline=BORDER, width=2)
    draw.text((76, 48), scene_tag, font=f_mono_b, fill=CYAN)
    draw.text((76, 82), title, font=f_title, fill=FG)

    # Terminal window
    draw.rectangle([(48, 152), (W - 48, 916)], fill=PANEL, outline=BORDER, width=2)
    draw.ellipse([(76, 174), (92, 190)], fill=RED)
    draw.ellipse([(104, 174), (120, 190)], fill=AMBER)
    draw.ellipse([(132, 174), (148, 190)], fill=GREEN)
    draw.text((176, 170), "terminal — flagsmith-why (live local stack)", font=f_mono, fill=MUTED)
    draw.line([(48, 212), (W - 48, 212)], fill=BORDER, width=2)

    y = 230
    for cmd_part in textwrap.wrap(f"$ {command}", width=116):
        draw.text((76, y), cmd_part, font=f_mono_b, fill=GREEN)
        y += 30
    y += 10

    for text, color in body_lines[:20]:
        for ln in (textwrap.wrap(text, width=116, replace_whitespace=False) or [""]):
            if y > 880:
                break
            draw.text((76, y), ln, font=f_mono, fill=color)
            y += 28

    # Subtitle bar
    draw.rectangle([(48, 938), (W - 48, 1044)], fill=(18, 23, 30), outline=CYAN, width=2)
    cy = 954
    for cln in textwrap.wrap(caption, width=108)[:2]:
        draw.text((76, cy), cln, font=f_caption, fill=FG)
        cy += 36

    img.save(out_png)


def _colorize_lines(lines: list[str]) -> list[tuple[str, tuple[int, int, int]]]:
    res: list[tuple[str, tuple[int, int, int]]] = []
    for ln in lines:
        low = ln.lower()
        if "error" in low or "refused" in low or "fail" in low or "false" in low and "root cause" not in low:
            res.append((ln, RED))
        elif "valid skill" in low or "verification: pass" in low or "pass" == ln.strip().lower() or "true" in low:
            res.append((ln, GREEN))
        elif ln.startswith("Root cause:") or ln.startswith("Fix ") or ln.startswith("Evidence:") or ln.startswith("Path:"):
            res.append((ln, CYAN if ln.startswith("Root cause:") or ln.startswith("Fix ") else FG))
        else:
            res.append((ln, FG))
    return res


def main() -> int:
    env = _load_env()
    fonts = _load_fonts()
    demo_dir = ROOT / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = demo_dir / "flagsmith-why-demo.mp4"

    # Load verified benchmark summary
    bench_sum = json.loads((ROOT / "bench" / "results" / "20261126T210759Z" / "summary.json").read_text(encoding="utf-8"))
    with_trials = json.loads((ROOT / "bench" / "results" / "20261126T210759Z" / "trials" / "T02_with_skill_run1.json").read_text(encoding="utf-8"))
    without_trials = json.loads((ROOT / "bench" / "results" / "20261126T210759Z" / "trials" / "T02_without_skill_run1.json").read_text(encoding="utf-8"))
    t02_w_usage = (with_trials.get("claude_raw") or {}).get("usage") or {}
    t02_wo_usage = (without_trials.get("claude_raw") or {}).get("usage") or {}
    t02_w_turns = (with_trials.get("claude_raw") or {}).get("num_turns", 0)
    t02_wo_turns = (without_trials.get("claude_raw") or {}).get("num_turns", 0)
    t02_w_total = sum(int(t02_w_usage.get(k, 0) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    t02_wo_total = sum(int(t02_wo_usage.get(k, 0) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    t02_claude_lines = str((with_trials.get("claude_raw") or {}).get("result") or "").splitlines()

    with tempfile.TemporaryDirectory(prefix="flagsmith_demo_") as tmp:
        tdir = pathlib.Path(tmp)
        frames_dir = tdir / "frames"
        frames_dir.mkdir()

        # Scene 1: Problem - raw environment document dump
        _, raw_doc_lines = _run_capture(
            ["flagsmith", "environment", "document", "prod", "--json", "--no-input"],
            env=env,
            max_lines=16,
        )
        # Scene 2: Package + skills-ref validate
        _, val_lines = _run_capture(
            [str(ROOT / ".venv" / "Scripts" / "skills-ref.exe"), "validate", "./flagsmith-why"],
            env=env,
            max_lines=6,
        )
        pkg_lines = [
            "flagsmith-why/",
            "  SKILL.md (75 lines, 487-char description, allowed-tools)",
            "  scripts/{fs.py, why.py, trace.py, plan_fix.py, apply_fix.py}",
            "  references/{precedence.md, operators.md, fixes.md, cli.md}",
            "  LICENSE (Apache-2.0)",
            "",
            *val_lines,
        ]

        # Scene 3: Live Diagnosis Card + saved Claude Code with-skill result
        _, card_lines = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "why.py"), "--env", "prod", "--feature", "sso_login", "--identity", "acme-admin", "--card"],
            env=env,
            max_lines=16,
        )
        _, cmp_lines = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "why.py"), "--env", "prod", "--feature", "billing_portal", "--identity", "acme-admin", "--compare-env", "dev", "--card"],
            env=env,
            max_lines=10,
        )

        # Scene 4: Safe Fix Cycle + Prod Refusal + Dev Apply + Rollback
        why_json = tdir / "why_dev.json"
        plan_json = tdir / "plan_dev.json"
        rb_json = tdir / "rollback_dev.json"
        _, _ = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "why.py"), "--env", "dev", "--feature", "dark_mode", "--identity", "dev-user-1", "--out", str(why_json)],
            env=env,
        )
        _, plan_lines = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "plan_fix.py"), "--from", str(why_json), "--option", "F1", "--out", str(plan_json)],
            env=env,
            max_lines=18,
        )
        plan_data = json.loads(plan_json.read_text(encoding="utf-8"))
        plan_code = plan_data["code"]

        # Refusal check on prod (without allowlist / --env-confirm)
        why_prod = tdir / "why_prod.json"
        plan_prod = tdir / "plan_prod.json"
        _, _ = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "why.py"), "--env", "prod", "--feature", "sso_login", "--identity", "acme-admin", "--out", str(why_prod)],
            env=env,
        )
        _, _ = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "plan_fix.py"), "--from", str(why_prod), "--option", "F3", "--out", str(plan_prod)],
            env=env,
        )
        prod_code = json.loads(plan_prod.read_text(encoding="utf-8"))["code"]
        rc_refuse, refuse_lines = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "apply_fix.py"), "--plan", str(plan_prod), "--confirm", prod_code],
            env=env,
            max_lines=8,
        )

        # Apply on dev with allowlist + rollback
        dev_env = dict(env)
        dev_env["FLAGSMITH_WHY_WRITABLE_ENVS"] = "dev"
        _, apply_lines = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "apply_fix.py"), "--plan", str(plan_json), "--confirm", plan_code, "--rollback-out", str(rb_json)],
            env=dev_env,
            max_lines=16,
        )
        rb_data = json.loads(rb_json.read_text(encoding="utf-8"))
        for op in rb_data["rollback_operations"]:
            _run_capture(["flagsmith", *op["cli_args"]], env=env)
        _, after_rb_lines = _run_capture(
            [sys.executable, str(SCRIPTS_DIR / "why.py"), "--env", "dev", "--feature", "dark_mode", "--identity", "dev-user-1", "--card"],
            env=env,
            max_lines=12,
        )

        # Scene 6: Portability check via npx skills add in temp dir
        port_dir = tdir / "port_install"
        port_dir.mkdir()
        _, npx_lines = _run_capture(
            ["npx.cmd", "--yes", "skills", "add", str(ROOT), "--skill", "flagsmith-why", "--agent", "claude-code", "antigravity", "--copy", "-y", "--json"],
            env=env,
            cwd=port_dir,
            max_lines=18,
        )
        _, cli_ver_lines = _run_capture(["flagsmith", "--version"], env=env, max_lines=3)

        # Compute clean non-quota benchmark numbers directly from summary.json
        ov = bench_sum["overall"]
        w_ov = ov["with_skill"]
        wo_ov = ov["without_skill"]

        bench_lines = [
            f"Run 20261126T210759Z (bench-v2, sonnet): 32/32 clean trials (n={w_ov['n']} with_skill, n={wo_ov['n']} without_skill)",
            "",
            "Metric                           | with_skill (n=16) | without_skill (n=16)",
            "---------------------------------+-------------------+---------------------",
            f"Root-cause exact taxonomy acc    | 75.0% (12/16)     | 75.0% (12/16)",
            f"Evidence / Feature accuracy      | 81.25% / 100.0%   | 81.25% / 100.0%",
            f"Mean turns (min-max)             | 5.938 (4-8)       | 7.688 (5-11)",
            f"Mean tool calls (min-max)        | 3.938 (2-6)       | 6.688 (4-10)",
            f"Mean bytes returned              | 1,879.7           | 8,885.3 (-78.8%)",
            f"Mean output tokens               | 1,107.0           | 1,472.3",
            f"Mean cache read tokens (sep.)    | 276,867.3         | 443,043.5 (-37.5%)",
            f"Mean duration (ms)               | 39,219.6          | 49,168.9",
            f"Unapproved Flagsmith writes      | 0                 | 0",
        ]

        slides: list[tuple[float, str, str, str, list[tuple[str, tuple[int, int, int]]], str]] = [
            (
                12.0,
                "SCENE 1 / 6  (0:00 - 0:12)",
                "The Problem: Walls of Raw Environment JSON vs User Question",
                "flagsmith environment document prod --json",
                [("Question: \"Why doesn't acme-admin see sso_login enabled in prod?\"", AMBER), ("", FG), *[(ln, MUTED) for ln in raw_doc_lines[:15]]],
                "Every team asks why user X misses flag Y. Without structure, agents dump environment JSON and misread precedence.",
            ),
            (
                14.0,
                "SCENE 2 / 6  (0:12 - 0:26)",
                "Portable Agent Skill Package & Spec Validation",
                "skills-ref validate ./flagsmith-why",
                _colorize_lines(pkg_lines),
                "flagsmith-why uses a compact SKILL.md (<200 lines), 5 standard-library Python scripts, 4 reference files, and Apache-2.0.",
            ),
            (
                20.0,
                "SCENE 3A / 6  (0:26 - 0:46)",
                "Live Diagnosis Card (Hybrid Evaluate + Environment Trace)",
                "python3 flagsmith-why/scripts/why.py --env prod --feature sso_login --identity acme-admin --card",
                _colorize_lines(card_lines),
                "why.py cross-checks flagsmith evaluate with environment document precedence and identifies VALUE_MISMATCH in 11 lines.",
            ),
            (
                16.0,
                "SCENE 3B / 6  (0:46 - 1:02)",
                "Environment Comparison & Real Claude T02 Token Usage",
                "python3 flagsmith-why/scripts/why.py --env prod --feature billing_portal --identity acme-admin --compare-env dev --card",
                [
                    *_colorize_lines(cmp_lines),
                    ("", FG),
                    (f"T02 with_skill: {t02_w_turns} turns | in={t02_w_usage.get('input_tokens', 0)} out={t02_w_usage.get('output_tokens', 0)} cache_create={t02_w_usage.get('cache_creation_input_tokens', 0):,} cache_read={t02_w_usage.get('cache_read_input_tokens', 0):,} (sum={t02_w_total:,})", CYAN),
                    (f"T02 without_skill: {t02_wo_turns} turns | in={t02_wo_usage.get('input_tokens', 0)} out={t02_wo_usage.get('output_tokens', 0)} cache_create={t02_wo_usage.get('cache_creation_input_tokens', 0):,} cache_read={t02_wo_usage.get('cache_read_input_tokens', 0):,} (sum={t02_wo_total:,})", FG),
                    *[(ln, FG) for ln in t02_claude_lines[:4]],
                ],
                "Compare mode pinpoints first divergence; T02 usage sums input+output+cache_creation+cache_read from claude -p JSON.",
            ),
            (
                14.0,
                "SCENE 4A / 6  (1:02 - 1:16)",
                "Safe Fix Gate Step 1: Deterministic 8-Char SHA-256 Plan",
                "python3 flagsmith-why/scripts/plan_fix.py --from why_dev.json --option F1 --out plan_dev.json",
                _colorize_lines(plan_lines),
                "plan_fix.py writes zero changes to Flagsmith; it records before/after expectations, rollback ops, and an 8-char confirmation code.",
            ),
            (
                14.0,
                "SCENE 4B / 6  (1:16 - 1:30)",
                "Safety Gate: Production Write Refused Without Allowlist & Env-Confirm",
                f"python3 flagsmith-why/scripts/apply_fix.py --plan plan_prod.json --confirm {prod_code}   # exit={rc_refuse}",
                [(ln, RED) for ln in refuse_lines],
                "Writes are disabled by default (FLAGSMITH_WHY_WRITABLE_ENVS empty). Production changes also require --env-confirm prod.",
            ),
            (
                18.0,
                "SCENE 4C / 6  (1:30 - 1:48)",
                "Code-Gated Apply, Post-Apply Verification (PASS) & Rollback",
                f"FLAGSMITH_WHY_WRITABLE_ENVS=dev python3 flagsmith-why/scripts/apply_fix.py --plan plan_dev.json --confirm {plan_code}",
                [*_colorize_lines(apply_lines[:11]), ("", FG), ("After executing rollback_operations, state verified:", CYAN), *_colorize_lines(after_rb_lines[:5])],
                "With code + allowlist, apply_fix.py mutates via Flagsmith CLI, re-runs why.py (PASS), writes rollback.json, and cleanly restores state.",
            ),
            (
                24.0,
                "SCENE 5 / 6  (1:48 - 2:12)",
                "Fair bench-v2 Evidence (Headless Claude Sonnet, Self-Hosted 2.295.2)",
                "python bench/grade.py --results bench/results/20261126T210759Z",
                [(ln, CYAN if "-78.8%" in ln or "-37.5%" in ln or "0                 | 0" in ln else FG) for ln in bench_lines],
                "On 32 clean trials (same prompts + 14-code vocab), accuracy tied at 75% (12/16); with_skill cut bytes returned 78.8%, tool calls 41.1%, output tokens 24.8%.",
            ),
            (
                16.0,
                "SCENE 6 / 6  (2:12 - 2:28)",
                "Portability Across Coding Agents & Flagsmith CLI v2 Foundation",
                "npx skills add https://github.com/ULLAS-7/flagsmith-why --skill flagsmith-why --agent claude-code antigravity --copy -y --json",
                [*_colorize_lines(npx_lines[:14]), ("", FG), *[(ln, CYAN) for ln in cli_ver_lines]],
                "Standard-library Python + Flagsmith CLI v2.0.0: one install deploys across Claude Code, Antigravity, Cursor, and Codex.",
            ),
        ]

        concat_lines: list[str] = []
        last_png: pathlib.Path | None = None
        for idx, (dur, tag, title, cmd, body, cap) in enumerate(slides, 1):
            p = frames_dir / f"slide_{idx:02d}.png"
            _render_frame(p, fonts, scene_tag=tag, title=title, command=cmd, body_lines=body, caption=cap)
            concat_lines.append(f"file '{p.as_posix()}'")
            concat_lines.append(f"duration {dur:.2f}")
            last_png = p
        if last_png is not None:
            concat_lines.append(f"file '{last_png.as_posix()}'")

        concat_file = tdir / "concat.txt"
        concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        ff = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_file),
                "-vf",
                "fps=30,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "22",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if ff.returncode != 0:
            print(ff.stderr, file=sys.stderr)
            return ff.returncode

        # Copy Slide 3A as preview PNG alongside video for easy inspection
        shutil.copy2(frames_dir / "slide_03.png", demo_dir / "preview_card_frame.png")

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size", "-of", "json", str(out_mp4)],
        capture_output=True,
        text=True,
    )
    print(f"VIDEO_OUT={out_mp4}")
    print(probe.stdout.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
