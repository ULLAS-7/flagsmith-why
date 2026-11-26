"""Run the M2 1-task vertical-slice trial in both conditions (without vs with skill)."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "bench" / "results" / "m2_trial"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def main() -> None:
    env = os.environ.copy()
    for line in (ROOT / "bench" / ".env.local").read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    env["FLAGSMITH_NO_INPUT"] = "1"
    env["PATH"] = str(ROOT / ".tools" / "bin") + os.pathsep + env.get("PATH", "")

    prompt = (
        "Why does acme-admin not see sso_login enabled in prod? "
        "Do not modify Flagsmith state. "
        "You have the flagsmith CLI and python3 available in Bash. "
        "End your response with exactly one line of valid JSON with keys: "
        "root_cause, feature, evidence, fix."
    )

    claude_bin = "claude.cmd" if os.name == "nt" else "claude"

    for cond in ("without_skill", "with_skill"):
        tdir = pathlib.Path(tempfile.mkdtemp(prefix=f"m2_{cond}_"))
        try:
            shutil.copy2(ROOT / "flagsmith.json", tdir / "flagsmith.json")
            if cond == "with_skill":
                shutil.copytree(ROOT / "flagsmith-why", tdir / ".claude" / "skills" / "flagsmith-why")
            cmd = [
                claude_bin,
                "-p",
                prompt,
                "--model",
                "sonnet",
                "--output-format",
                "json",
                "--allowedTools",
                "Skill",
                "Bash(flagsmith:*)",
                "Bash(python3:*)",
                "Read",
            ]
            r = subprocess.run(
                cmd,
                cwd=str(tdir),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=180,
            )
            (OUT_DIR / f"{cond}.json").write_text(r.stdout, encoding="utf-8")
            d = json.loads(r.stdout)
            print(
                f"=== {cond} rc={r.returncode} turns={d.get('num_turns')} "
                f"ms={d.get('duration_ms')} cost={d.get('total_cost_usd')} ==="
            )
            print("denials:", len(d.get("permission_denials") or []))
            print("usage:", d.get("usage"))
            print("result:\n" + str(d.get("result", "")))
        finally:
            shutil.rmtree(tdir, ignore_errors=True)


if __name__ == "__main__":
    main()
