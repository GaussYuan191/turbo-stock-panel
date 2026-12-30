"""Pluggable local CLI AI adapters (Claude Code CLI & Gemini CLI).

Design matches the existing Codex CLI sandbox contract in ``app.services.ai_provider``:
- Fixed command allowlist (``claude`` / ``gemini``), no arbitrary executable paths.
- Isolated empty temporary working directory per call, cleaned up on exit.
- Minimal environment allowlist passing only OS/proxy/cert vars and the target
  provider's own auth variables.
- Host filesystem / shell / network tools disabled where the CLI supports it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from app import secrets_store
from app.config import settings

logger = logging.getLogger(__name__)

CLAUDE_CLI_PROVIDER = "claude_cli"
GEMINI_CLI_PROVIDER = "gemini_cli"
CLAUDE_DEFAULT_COMMAND = "claude"
GEMINI_DEFAULT_COMMAND = "gemini"
CLI_MIN_TIMEOUT_SECONDS = 600.0

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL | re.IGNORECASE)
_AUTH_FAILURE_RE = re.compile(
    r"\b401\b|\bunauthorized\b|\bnot logged in\b|\blogin required\b|\bauthentication\b|\bapi key\b|\bcredentials\b",
    re.IGNORECASE,
)

_COMMON_ENV_ALLOWLIST = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "TEMP",
    "TMP",
    "TMPDIR",
    "SHELL",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
)

_PROVIDER_ENV_ALLOWLIST: dict[str, tuple[str, ...]] = {
    CLAUDE_CLI_PROVIDER: (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CONFIG_DIR",
    ),
    GEMINI_CLI_PROVIDER: (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_APPLICATION_CREDENTIALS",
    ),
}

_PROVIDER_AUTH_HINTS: dict[str, str] = {
    CLAUDE_CLI_PROVIDER: "请先在终端执行 claude login 完成登录，或检查本机 Claude Code 凭证",
    GEMINI_CLI_PROVIDER: "请先在终端执行 gemini 完成 Google 登录，或配置 GEMINI_API_KEY 后重试",
}

_stale_sweep_done: set[str] = set()


def normalize_claude_command(command: str | None, *, strict: bool = True) -> str:
    value = (command or "").strip()
    if not value or value.lower() == CLAUDE_DEFAULT_COMMAND:
        return CLAUDE_DEFAULT_COMMAND
    if strict:
        raise ValueError("Claude Code CLI 仅支持使用默认 claude 命令自动解析, 不支持自定义可执行路径")
    return CLAUDE_DEFAULT_COMMAND


def normalize_gemini_command(command: str | None, *, strict: bool = True) -> str:
    value = (command or "").strip()
    if not value or value.lower() == GEMINI_DEFAULT_COMMAND:
        return GEMINI_DEFAULT_COMMAND
    if strict:
        raise ValueError("Gemini CLI 仅支持使用默认 gemini 命令自动解析, 不支持自定义可执行路径")
    return GEMINI_DEFAULT_COMMAND


def _command_for_provider(provider: str) -> str:
    if provider == CLAUDE_CLI_PROVIDER:
        return normalize_claude_command(
            secrets_store.get_ai_config("ai_claude_command", settings.ai_claude_command),
            strict=False,
        )
    if provider == GEMINI_CLI_PROVIDER:
        return normalize_gemini_command(
            secrets_store.get_ai_config("ai_gemini_command", settings.ai_gemini_command),
            strict=False,
        )
    raise ValueError(f"Unsupported CLI provider: {provider}")


def _model_for_provider(provider: str) -> str:
    if provider == CLAUDE_CLI_PROVIDER:
        return str(secrets_store.load().get("ai_claude_model") or "").strip()
    if provider == GEMINI_CLI_PROVIDER:
        return str(secrets_store.load().get("ai_gemini_model") or "").strip()
    return ""


def _resolve_cli_command(command: str) -> str | None:
    if command not in {CLAUDE_DEFAULT_COMMAND, GEMINI_DEFAULT_COMMAND}:
        return None

    resolved = shutil.which(command)
    if sys.platform == "win32" and resolved:
        resolved_path = Path(resolved)
        if not resolved_path.suffix:
            cmd_path = resolved_path.with_suffix(".cmd")
            if cmd_path.exists():
                return str(cmd_path)
    if not resolved and sys.platform == "win32":
        for ext in (".cmd", ".exe", ".bat", ".ps1"):
            candidate = shutil.which(f"{command}{ext}")
            if candidate:
                resolved = candidate
                break
    if not resolved and sys.platform == "win32":
        resolved = _resolve_windows_cli_command(command)
    if not resolved and sys.platform == "darwin":
        resolved = _resolve_macos_cli_command(command)
    return resolved


def _resolve_windows_cli_command(command: str) -> str | None:
    names = [f"{command}.cmd", f"{command}.exe", f"{command}.bat", f"{command}.ps1", command]
    dirs: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        dirs.append(Path(appdata) / "npm")
    dirs.append(Path.home() / "AppData" / "Roaming" / "npm")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        dirs.append(Path(local_appdata) / "Programs")
    dirs.append(Path.home() / ".local" / "bin")
    for directory in dirs:
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return None


def _resolve_macos_cli_command(command: str) -> str | None:
    candidates = [
        Path.home() / ".local" / "bin" / command,
        Path("/opt/homebrew/bin") / command,
        Path("/usr/local/bin") / command,
    ]
    for candidate in candidates:
        try:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        except OSError:
            continue
    return None


def _base_command(provider: str) -> list[str]:
    command = _command_for_provider(provider)
    resolved = _resolve_cli_command(command)
    if not resolved:
        raise RuntimeError(f"未找到 CLI 命令: {command}，请先安装对应 CLI")
    if sys.platform == "win32" and resolved.lower().endswith(".ps1"):
        return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", resolved]
    return [resolved]


def cli_available(provider: str) -> bool:
    """Check whether the fixed CLI binary exists and responds to ``--version``."""
    try:
        base = _base_command(provider)
    except RuntimeError:
        return False
    try:
        proc = subprocess.run(
            [*base, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _cli_process_env(provider: str) -> dict[str, str]:
    env: dict[str, str] = {}
    seen: set[str] = set()
    allowlist = (*_COMMON_ENV_ALLOWLIST, *_PROVIDER_ENV_ALLOWLIST.get(provider, ()))
    for name in allowlist:
        key = name.casefold() if os.name == "nt" else name
        if key in seen:
            continue
        value = os.environ.get(name)
        if value:
            env[name] = value
            seen.add(key)
    env["NO_COLOR"] = "1"
    return env


def _build_cli_prompt(
    messages: Sequence[dict],
    *,
    max_tokens: int | None,
    provider_label: str,
) -> str:
    parts = [
        f"You are Turbo Stock Panel's local AI provider ({provider_label}).",
        "This is a text-generation task. The working directory is intentionally empty.",
        "Use only the user-provided prompt content below; do not inspect or modify local files, run shell commands, or access the network.",
        "Return only the final requested content; do not include execution logs.",
    ]
    if max_tokens:
        parts.append(f"Keep the final answer within about {max_tokens} output tokens.")
    for message in messages:
        role = str(message.get("role", "user"))
        content = str(message.get("content", ""))
        parts.append(f"\n<{role}>\n{content}\n</{role}>")
    return "\n".join(parts)


def _clean_text(raw: bytes | str) -> str:
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    return _ANSI_RE.sub("", text).strip()


def strip_json_code_fence(text: str) -> str:
    match = _CODE_FENCE_RE.match(text or "")
    if match:
        return match.group(1).strip()
    return (text or "").strip()


def _sweep_stale_run_dirs(provider: str, *, max_age_s: float = 3600.0) -> None:
    if provider in _stale_sweep_done:
        return
    _stale_sweep_done.add(provider)
    prefix = f"tickflow-{provider}-run-"
    try:
        cutoff = time.time() - max_age_s
        for path in Path(tempfile.gettempdir()).glob(f"{prefix}*"):
            try:
                if path.is_dir() and path.stat().st_mtime < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                continue
    except OSError:
        pass


def _run_subprocess(
    args: Sequence[str],
    prompt: str,
    env: dict[str, str],
    cwd: Path,
    timeout: float,
    provider_label: str,
) -> tuple[int, bytes, bytes]:
    started = time.monotonic()
    try:
        proc = subprocess.run(
            list(args),
            input=prompt.encode("utf-8"),
            capture_output=True,
            env=env,
            cwd=str(cwd),
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        logger.warning(
            "%s CLI timed out: elapsed_s=%.1f timeout_s=%g prompt_chars=%d",
            provider_label, time.monotonic() - started, timeout, len(prompt),
        )
        raise RuntimeError(
            f"{provider_label} CLI 调用超时({timeout:g} 秒), 本轮生成已终止。可重试或切换模型后继续。"
        ) from exc
    logger.info(
        "%s CLI completed: elapsed_s=%.1f timeout_s=%g prompt_chars=%d returncode=%d",
        provider_label, time.monotonic() - started, timeout, len(prompt), proc.returncode,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _format_cli_error(provider: str, provider_label: str, detail: str) -> str:
    msg = f"{provider_label} CLI 调用失败: {detail[-1200:]}"
    if _AUTH_FAILURE_RE.search(detail):
        hint = _PROVIDER_AUTH_HINTS.get(provider, "")
        if hint:
            msg = f"{msg}\n{hint}"
    return msg


def _parse_claude_output(out: str, err: str, returncode: int, *, structured: bool) -> str:
    payload: dict | None = None
    if out:
        try:
            parsed = json.loads(out)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = None

    if payload and payload.get("is_error"):
        detail = str(payload.get("result") or payload.get("error") or err or out)
        raise RuntimeError(_format_cli_error(CLAUDE_CLI_PROVIDER, "Claude Code", detail))

    if returncode != 0:
        detail = err or out or f"exit code {returncode}"
        lower = detail.lower()
        if any(flag in lower for flag in ("--json-schema", "--no-session-persistence")) and any(
            hint in lower for hint in ("unknown option", "unexpected argument", "unrecognized")
        ):
            raise RuntimeError(
                f"请升级本机 Claude Code CLI: 当前版本不支持所需参数 ({detail[-400:]})"
            )
        raise RuntimeError(_format_cli_error(CLAUDE_CLI_PROVIDER, "Claude Code", detail))

    if payload is not None:
        if structured and "structured_output" in payload and payload["structured_output"] is not None:
            val = payload["structured_output"]
            return val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
        result = payload.get("result")
        if isinstance(result, str) and result.strip():
            return strip_json_code_fence(result) if structured else result.strip()

    if out:
        return strip_json_code_fence(out) if structured else out
    raise RuntimeError("Claude Code CLI 未返回内容")


def _parse_gemini_output(out: str, err: str, returncode: int, *, structured: bool) -> str:
    payload: dict | None = None
    if out:
        try:
            parsed = json.loads(out)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = None

    if payload and payload.get("error"):
        raw_err = payload["error"]
        detail = raw_err.get("message") if isinstance(raw_err, dict) else str(raw_err)
        raise RuntimeError(_format_cli_error(GEMINI_CLI_PROVIDER, "Gemini", str(detail or err or out)))

    if returncode != 0:
        detail = err or out or f"exit code {returncode}"
        raise RuntimeError(_format_cli_error(GEMINI_CLI_PROVIDER, "Gemini", detail))

    if payload is not None:
        response = payload.get("response")
        if isinstance(response, str) and response.strip():
            return strip_json_code_fence(response) if structured else response.strip()

    if out:
        return strip_json_code_fence(out) if structured else out
    raise RuntimeError("Gemini CLI 未返回内容")


async def run_cli_provider(
    provider: str,
    messages: Sequence[dict],
    *,
    max_tokens: int | None = None,
    timeout: float = CLI_MIN_TIMEOUT_SECONDS,
    model_override: str | None = None,
    output_schema: dict | None = None,
    mcp_readonly: bool = False,
    tsp_base_url: str | None = None,
) -> str:
    """Run Claude Code CLI or Gemini CLI in an isolated empty workspace.

    When ``mcp_readonly=True`` on Claude Code CLI, mints a short-lived in-memory
    read-only token (``read:market,read:analysis,read:trading``), writes a
    temporary ``mcp-config.json`` mounting ``tsp-mcp-server``, disables all host
    shell/file/web tools, and unconditionally revokes the token on exit.
    """
    if provider not in {CLAUDE_CLI_PROVIDER, GEMINI_CLI_PROVIDER}:
        raise ValueError(f"Unsupported CLI provider: {provider}")

    label = "Claude Code" if provider == CLAUDE_CLI_PROVIDER else "Gemini"
    base_cmd = _base_command(provider)
    model = (_model_for_provider(provider) if model_override is None else model_override).strip()
    prompt = _build_cli_prompt(messages, max_tokens=max_tokens, provider_label=label)
    if provider == GEMINI_CLI_PROVIDER and output_schema is not None:
        prompt += (
            "\n\nReturn ONLY a raw JSON object (no markdown fences) matching this JSON Schema:\n"
            + json.dumps(output_schema, ensure_ascii=False)
        )

    _sweep_stale_run_dirs(provider)
    run_path = Path(tempfile.mkdtemp(prefix=f"tickflow-{provider}-run-"))
    ephemeral_token: str | None = None
    try:
        workspace = run_path / "workspace"
        workspace.mkdir()
        if provider == CLAUDE_CLI_PROVIDER:
            args = [
                *base_cmd,
                "-p",
                "--output-format",
                "json",
                "--no-session-persistence",
            ]
            if mcp_readonly:
                from app.services import api_tokens

                scopes = ("read:market", "read:analysis", "read:trading")
                ephemeral_token = api_tokens.mint_ephemeral_token(scopes, ttl_seconds=300.0)
                base_url = (tsp_base_url or f"http://127.0.0.1:{settings.port}").rstrip("/")
                mcp_cfg_path = run_path / "mcp-config.json"
                mcp_dir = str(Path(__file__).resolve().parents[3] / "mcp-server")
                mcp_cfg = {
                    "mcpServers": {
                        "turbo-stock-panel": {
                            "command": "uv",
                            "args": ["--directory", mcp_dir, "run", "--frozen", "tsp-mcp-server"],
                            "env": {
                                "TSP_BASE": base_url,
                                "TSP_TOKEN": ephemeral_token,
                                "TSP_SCOPES": ",".join(scopes),
                            },
                        }
                    }
                }
                mcp_cfg_path.write_text(json.dumps(mcp_cfg, ensure_ascii=False), encoding="utf-8")
                args.extend([
                    "--mcp-config",
                    str(mcp_cfg_path),
                    "--disallowedTools",
                    "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch",
                ])
            else:
                args.extend(["--tools", ""])
            if model:
                args.extend(["--model", model])
            if output_schema is not None:
                args.extend(["--json-schema", json.dumps(output_schema, ensure_ascii=False)])
        else:
            args = [
                *base_cmd,
                "-p",
                "Follow the instructions provided on standard input.",
                "--output-format",
                "json",
            ]
            if model:
                args.extend(["-m", model])

        env = _cli_process_env(provider)
        returncode, stdout, stderr = await asyncio.to_thread(
            _run_subprocess,
            args,
            prompt,
            env,
            workspace,
            max(timeout, CLI_MIN_TIMEOUT_SECONDS),
            label,
        )
        out = _clean_text(stdout)
        err = _clean_text(stderr)
        if provider == CLAUDE_CLI_PROVIDER:
            return _parse_claude_output(out, err, returncode, structured=output_schema is not None)
        return _parse_gemini_output(out, err, returncode, structured=output_schema is not None)
    finally:
        if ephemeral_token:
            from app.services import api_tokens

            api_tokens.revoke_ephemeral_token(ephemeral_token)
        await asyncio.to_thread(shutil.rmtree, run_path, True)


async def probe_cli_provider(
    provider: str,
    *,
    model: str = "",
    timeout: float = 90.0,
) -> str:
    label = "Claude Code" if provider == CLAUDE_CLI_PROVIDER else "Gemini"
    if not cli_available(provider):
        raise RuntimeError(f"{label} CLI 不可用: 未找到可运行的命令，请先安装 {label} CLI")
    return await run_cli_provider(
        provider,
        [{"role": "user", "content": "Reply exactly: OK"}],
        max_tokens=16,
        timeout=timeout,
        model_override=model,
    )
