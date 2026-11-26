"""Flagsmith CLI wrapper for flagsmith-why.

This is the only module in flagsmith-why that executes the `flagsmith` CLI.
It enforces timeouts, JSON output, optional `--jq` filtering, typed errors,
and secret redaction on every error message.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.parse
from typing import Any

DEFAULT_TIMEOUT = 20
DEFAULT_API_URL = "https://api.flagsmith.com"

_SECRET_PATTERNS = [
    re.compile(r"(?i)(api[-_ ]?key\s*[:=]\s*)([\"']?)([^\s\"',;]+)\2"),
    re.compile(r"(?i)(authorization\s*[:=]\s*(?:api-key|token|bearer)\s+)([^\s\"',;]+)"),
    re.compile(r"\bser\.[A-Za-z0-9._-]{8,}\b"),
    re.compile(r"\bfs_[A-Za-z0-9._-]{8,}\b"),
]


class CLIError(Exception):
    """Base error raised by Flagsmith CLI invocations."""

    exit_code: int = 1

    def __init__(self, message: str, exit_code: int | None = None) -> None:
        super().__init__(redact(message))
        if exit_code is not None:
            self.exit_code = exit_code


class CliMissingError(CLIError):
    exit_code = 2


class AuthError(CLIError):
    exit_code = 2


class ApiUnreachableError(CLIError):
    exit_code = 3


class NotFoundError(CLIError):
    exit_code = 1

    def __init__(self, message: str, candidates: list[str] | None = None) -> None:
        super().__init__(message, exit_code=1)
        self.candidates = candidates or []


def redact(text: str) -> str:
    """Scrub secret values and API keys from error messages or logs."""
    if not text:
        return text
    out = text
    for key, val in os.environ.items():
        if val and len(val) >= 6 and any(
            key.upper().startswith(p)
            for p in ("FLAGSMITH_API_KEY", "FLAGSMITH_ACCESS_TOKEN", "FLAGSMITH_ENVIRONMENT_KEY")
        ):
            out = out.replace(val, "<REDACTED>")
    for pat in _SECRET_PATTERNS:
        out = pat.sub(lambda m: f"{m.group(1)}<REDACTED>" if m.lastindex and m.lastindex >= 1 else "<REDACTED>", out)
    return out


def find_cli() -> str:
    """Locate the Flagsmith CLI executable or raise CliMissingError."""
    override = os.environ.get("FLAGSMITH_CLI_BIN")
    if override and pathlib.Path(override).is_file():
        return override
    found = shutil.which("flagsmith")
    if found:
        return found
    # Check workspace-local .tools/bin fallback if present
    here = pathlib.Path(__file__).resolve()
    for parent in [pathlib.Path.cwd(), *pathlib.Path.cwd().parents, *here.parents]:
        for name in ("flagsmith.exe", "flagsmith"):
            candidate = parent / ".tools" / "bin" / name
            if candidate.is_file():
                return str(candidate)
    raise CliMissingError(
        "Flagsmith CLI not found. Install v2: https://docs.flagsmith.com/integrating-with-flagsmith/CLI"
    )


def find_flagsmith_config(start: pathlib.Path | None = None) -> tuple[pathlib.Path | None, dict[str, Any]]:
    """Walk upward from start (or CWD) to load flagsmith.json if present."""
    env_cfg = os.environ.get("FLAGSMITH_CONFIG_PATH")
    if env_cfg:
        p = pathlib.Path(env_cfg)
        if p.is_file():
            try:
                return p, json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return p, {}
    cur = (start or pathlib.Path.cwd()).resolve()
    for directory in [cur, *cur.parents]:
        candidate = directory / "flagsmith.json"
        if candidate.is_file():
            try:
                return candidate, json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return candidate, {}
    return None, {}


def scoped_env_name(base: str, raw_url: str) -> str:
    """Compute host-scoped credential variable name matching Flagsmith CLI v2 rules."""
    parsed = urllib.parse.urlparse(raw_url)
    host = (parsed.netloc or raw_url.strip("/")).lower()
    host = host.replace("[", "").replace("]", "")
    host = host.replace("-", "__").replace(".", "_").replace(":", "_")
    return f"{base}_{host}"


def resolve_api_url(explicit_url: str | None = None) -> str:
    if explicit_url:
        return explicit_url.rstrip("/")
    if os.environ.get("FLAGSMITH_API_URL"):
        return os.environ["FLAGSMITH_API_URL"].rstrip("/")
    _, cfg = find_flagsmith_config()
    if cfg.get("apiUrl"):
        return str(cfg["apiUrl"]).rstrip("/")
    return DEFAULT_API_URL


def build_env(api_url: str | None = None) -> dict[str, str]:
    """Prepare non-interactive environment for Flagsmith CLI subprocesses."""
    env = os.environ.copy()
    env["FLAGSMITH_NO_INPUT"] = "1"
    resolved_url = resolve_api_url(api_url)
    # If caller set unscoped FLAGSMITH_API_KEY against a non-default URL, map to host-scoped var
    default_host = urllib.parse.urlparse(DEFAULT_API_URL).netloc.lower()
    target_host = urllib.parse.urlparse(resolved_url).netloc.lower()
    if target_host and target_host != default_host:
        scoped_api = scoped_env_name("FLAGSMITH_API_KEY", resolved_url)
        if env.get("FLAGSMITH_API_KEY") and not env.get(scoped_api):
            env[scoped_api] = env["FLAGSMITH_API_KEY"]
        scoped_tok = scoped_env_name("FLAGSMITH_ACCESS_TOKEN", resolved_url)
        if env.get("FLAGSMITH_ACCESS_TOKEN") and not env.get(scoped_tok):
            env[scoped_tok] = env["FLAGSMITH_ACCESS_TOKEN"]
    return env


def _classify_failure(stderr: str, stdout: str, api_url: str) -> CLIError:
    combined = redact((stderr or "") + "\n" + (stdout or "")).strip()
    low = combined.lower()
    if any(
        tok in low
        for tok in (
            "not logged in",
            "no credentials",
            "flagsmith login",
            "401 unauthorized",
            "403 forbidden",
            "invalid token",
            "authentication credentials were not provided",
        )
    ):
        return AuthError(
            "Flagsmith CLI is not authenticated. Run 'flagsmith init' or set FLAGSMITH_API_KEY (or host-scoped key)."
        )
    if any(
        tok in low
        for tok in (
            "connection refused",
            "dial tcp",
            "no such host",
            "timed out",
            "context deadline exceeded",
            "actively refused",
            "eof",
            "unreachable",
        )
    ):
        return ApiUnreachableError(f"Flagsmith API unreachable at {api_url}: {combined.splitlines()[0] if combined else 'connection error'}")
    first_line = combined.splitlines()[0] if combined else "Flagsmith CLI command failed"
    return CLIError(first_line, exit_code=1)


def run_cli(
    args: list[str],
    *,
    json_output: bool = True,
    jq: str | None = None,
    api_url: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> Any:
    """Execute a Flagsmith CLI command with timeout and optional --json / --jq."""
    exe = find_cli()
    resolved_url = resolve_api_url(api_url)
    cmd = [exe, *args]
    if api_url and "--api-url" not in cmd:
        cmd.extend(["--api-url", resolved_url])
    if jq:
        if "--jq" not in cmd:
            cmd.extend(["--jq", jq])
    elif json_output and "--json" not in cmd:
        cmd.append("--json")
    if "--no-input" not in cmd:
        cmd.append("--no-input")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=build_env(resolved_url),
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ApiUnreachableError(
            f"Flagsmith CLI timed out after {timeout}s reaching {resolved_url}"
        ) from exc
    except OSError as exc:
        raise CliMissingError(f"Unable to run Flagsmith CLI: {redact(str(exc))}") from exc

    if proc.returncode != 0:
        raise _classify_failure(proc.stderr, proc.stdout, resolved_url)

    out = proc.stdout.strip()
    if not json_output and not jq:
        return out
    if not out:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out


def list_environments(project: str | None = None, api_url: str | None = None) -> list[dict[str, Any]]:
    args = ["environment", "list"]
    if project:
        args.extend(["-p", project])
    res = run_cli(args, json_output=True, api_url=api_url)
    return res if isinstance(res, list) else []


def get_environment_document(env_name: str | None = None, api_url: str | None = None) -> dict[str, Any]:
    args = ["environment", "document"]
    if env_name:
        args.append(env_name)
    res = run_cli(args, json_output=True, api_url=api_url)
    if not isinstance(res, dict):
        raise CLIError("Unexpected environment document response from CLI")
    return res


def evaluate_flag(
    feature: str | None,
    *,
    identity: str | None = None,
    traits: list[str] | None = None,
    env_key: str | None = None,
    api_url: str | None = None,
) -> dict[str, Any]:
    args = ["evaluate"]
    if feature:
        args.append(feature)
    if identity:
        args.extend(["--identity", identity])
    for t in traits or []:
        args.extend(["--trait", t])
    if env_key:
        args.extend(["-e", env_key])
    res = run_cli(args, json_output=True, api_url=api_url)
    return res if isinstance(res, dict) else {}


def list_features_compact(api_url: str | None = None) -> list[dict[str, Any]]:
    res = run_cli(
        ["feature", "list"],
        jq="[.[] | {id, name, type, enabled}]",
        api_url=api_url,
    )
    return res if isinstance(res, list) else []


def _parse_stored_trait_value(row: dict[str, Any]) -> Any:
    vtype = str(row.get("value_type") or "").lower()
    if vtype in ("int", "integer"):
        return row.get("integer_value")
    if vtype in ("float",):
        return row.get("float_value")
    if vtype in ("bool", "boolean"):
        return row.get("boolean_value")
    if row.get("string_value") is not None:
        return row.get("string_value")
    for k in ("integer_value", "float_value", "boolean_value"):
        if row.get(k) is not None:
            return row.get(k)
    return None


def get_identity_state(
    env_key: str,
    identifier: str,
    *,
    api_url: str | None = None,
) -> tuple[bool, dict[str, Any], list[dict[str, Any]]]:
    """Return (identity_found, stored_traits_dict, identity_featurestates_list)."""
    encoded = urllib.parse.quote(identifier, safe="")
    try:
        ident_res = run_cli(
            ["api", f"api/v1/environments/{env_key}/identities/?identifier={encoded}"],
            json_output=False,
            api_url=api_url,
        )
        ident_json = json.loads(ident_res) if isinstance(ident_res, str) and ident_res else {}
    except (CLIError, json.JSONDecodeError):
        return False, {}, []

    results = ident_json.get("results") if isinstance(ident_json, dict) else ident_json
    if not results:
        return False, {}, []
    exact = next((r for r in results if r.get("identifier") == identifier), None)
    if not exact:
        return False, {}, []
    ident_id = exact["id"]

    traits: dict[str, Any] = {}
    try:
        traits_res = run_cli(
            ["api", f"api/v1/environments/{env_key}/identities/{ident_id}/traits/"],
            json_output=False,
            api_url=api_url,
        )
        traits_json = json.loads(traits_res) if isinstance(traits_res, str) and traits_res else {}
        for row in traits_json.get("results", []):
            key = row.get("trait_key")
            if key:
                traits[key] = _parse_stored_trait_value(row)
    except (CLIError, json.JSONDecodeError):
        pass

    overrides: list[dict[str, Any]] = []
    try:
        fs_res = run_cli(
            ["api", f"api/v1/environments/{env_key}/identities/{ident_id}/featurestates/"],
            json_output=False,
            api_url=api_url,
        )
        fs_json = json.loads(fs_res) if isinstance(fs_res, str) and fs_res else {}
        overrides = fs_json if isinstance(fs_json, list) else fs_json.get("results", [])
    except (CLIError, json.JSONDecodeError):
        pass

    return True, traits, overrides


def list_identity_overrides_for_feature(
    feature: str,
    env_key: str,
    *,
    api_url: str | None = None,
) -> list[dict[str, Any]]:
    try:
        res = run_cli(
            ["flag", "list", "--feature", feature, "--identities", "-e", env_key],
            json_output=True,
            api_url=api_url,
        )
        return res if isinstance(res, list) else []
    except CLIError:
        return []


def list_segment_overrides_for_feature(
    feature: str,
    env_key: str,
    *,
    api_url: str | None = None,
) -> list[dict[str, Any]]:
    try:
        res = run_cli(
            ["flag", "list", "--feature", feature, "-e", env_key],
            json_output=True,
            api_url=api_url,
        )
        return res if isinstance(res, list) else []
    except CLIError:
        return []


def get_segment(segment_ref: str | int, *, api_url: str | None = None) -> dict[str, Any]:
    res = run_cli(["segment", "get", str(segment_ref)], json_output=True, api_url=api_url)
    return res if isinstance(res, dict) else {}


def run_write(args: list[str], *, api_url: str | None = None) -> Any:
    """Execute a mutating Flagsmith CLI command. Only apply_fix.py should call this."""
    cmd = list(args)
    if "--yes" not in cmd and not cmd[0] == "api":
        cmd.append("--yes")
    return run_cli(cmd, json_output=True, api_url=api_url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fs.py",
        description="Flagsmith CLI wrapper (health/auth check and safe subprocess runner).",
    )
    parser.add_argument("--check", action="store_true", help="Verify CLI binary and auth status.")
    parser.add_argument("--api-url", help="Override Flagsmith API base URL.")
    args = parser.parse_args(argv)
    if not args.check:
        parser.print_help()
        return 0
    try:
        exe = find_cli()
        out = run_cli(["auth", "status"], json_output=False, api_url=args.api_url)
        cfg_path, _ = find_flagsmith_config()
        print(
            json.dumps(
                {
                    "cli": pathlib.Path(exe).name,
                    "api_url": resolve_api_url(args.api_url),
                    "config": str(cfg_path) if cfg_path else None,
                    "auth_ok": bool(out),
                }
            )
        )
        return 0
    except CLIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
