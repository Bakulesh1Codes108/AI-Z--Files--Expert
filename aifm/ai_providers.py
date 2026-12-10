"""Unified AI provider adapters (local offline, Ollama, Claude Code, Gemini CLI, Antigravity, OpenRouter, APIs)."""

import json
import os
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from aifm.context_pack import build_context_pack
from aifm.nsfw_guard import assert_non_nsfw
from aifm.organizer import generate_file_suggestions, interpret_organizer_command

PROVIDER_REGISTRY: List[Dict[str, Any]] = [
    {
        "id": "local_offline",
        "name": "Local Offline Engine",
        "kind": "local",
        "requires_external_consent": False,
        "env_key": "",
        "cli_bin": "",
        "description": "100% offline fuzzy organizer + filename grounding (zero network).",
    },
    {
        "id": "ollama",
        "name": "Ollama (Local Loopback)",
        "kind": "local_http",
        "requires_external_consent": False,
        "env_key": "",
        "cli_bin": "ollama",
        "default_url": "http://127.0.0.1:11434",
        "description": "Local Llama / Qwen / Moondream on 127.0.0.1:11434.",
    },
    {
        "id": "claude_code",
        "name": "Claude Code CLI",
        "kind": "local_cli",
        "requires_external_consent": True,
        "env_key": "ANTHROPIC_API_KEY",
        "cli_bin": "claude",
        "description": "Invokes local claude CLI using compact AI_CONTEXT.md (external API).",
    },
    {
        "id": "gemini_cli",
        "name": "Gemini CLI",
        "kind": "local_cli",
        "requires_external_consent": True,
        "env_key": "GEMINI_API_KEY",
        "cli_bin": "gemini",
        "description": "Invokes local gemini CLI using compact AI_CONTEXT.md (external API).",
    },
    {
        "id": "antigravity",
        "name": "Antigravity (agy)",
        "kind": "local_cli",
        "requires_external_consent": False,
        "env_key": "",
        "cli_bin": "agy",
        "description": "Prepares compact AI_CONTEXT.md + BLUEPRINT.md handoff for Antigravity.",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter API",
        "kind": "external_api",
        "requires_external_consent": True,
        "env_key": "OPENROUTER_API_KEY",
        "cli_bin": "",
        "default_url": "https://openrouter.ai/api/v1/chat/completions",
        "description": "Connect any model via OpenRouter (requires explicit approval + env/session key).",
    },
    {
        "id": "anthropic_api",
        "name": "Anthropic Messages API",
        "kind": "external_api",
        "requires_external_consent": True,
        "env_key": "ANTHROPIC_API_KEY",
        "cli_bin": "",
        "default_url": "https://api.anthropic.com/v1/messages",
        "description": "Direct Claude API using compact AI_CONTEXT.md (explicit approval required).",
    },
    {
        "id": "gemini_api",
        "name": "Google Gemini API",
        "kind": "external_api",
        "requires_external_consent": True,
        "env_key": "GEMINI_API_KEY",
        "cli_bin": "",
        "default_url": "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
        "description": "Direct Gemini API using compact AI_CONTEXT.md (explicit approval required).",
    },
    {
        "id": "openai_compatible",
        "name": "OpenAI / LM Studio Compatible",
        "kind": "external_api",
        "requires_external_consent": True,
        "env_key": "OPENAI_API_KEY",
        "cli_bin": "",
        "default_url": "http://127.0.0.1:1234/v1/chat/completions",
        "description": "LM Studio, vLLM, or OpenAI-compatible chat endpoint.",
    },
]


def _is_loopback_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost", "::1")


def list_providers(ollama_url: str = "http://127.0.0.1:11434") -> List[Dict[str, Any]]:
    """Return available AI provider metadata without exposing any secret keys."""
    out: List[Dict[str, Any]] = []
    for p in PROVIDER_REGISTRY:
        pid = p["id"]
        cli_bin = p.get("cli_bin") or ""
        env_key = p.get("env_key") or ""
        cli_ok = bool(cli_bin and shutil.which(cli_bin))
        key_ok = bool(env_key and os.environ.get(env_key))
        ready = (
            pid in ("local_offline", "antigravity")
            or (pid == "ollama" and _is_loopback_url(ollama_url))
            or cli_ok
            or key_ok
        )
        out.append({
            "id": pid,
            "name": p["name"],
            "kind": p["kind"],
            "requires_external_consent": bool(p["requires_external_consent"]),
            "cli_detected": cli_ok,
            "env_key_configured": key_ok,
            "env_key_name": env_key,
            "ready": ready,
            "default_url": p.get("default_url", ""),
            "description": p["description"],
        })
    return out


def _build_safe_prompt(
    message: str,
    public_files: List[Dict[str, Any]],
    graph: Dict[str, Any],
    learned_rules: List[Dict[str, Any]],
    vault_count: int,
    aifm_dir: Path,
) -> Dict[str, Any]:
    for item in public_files:
        assert_non_nsfw(item)
    ctx = build_context_pack(
        public_files,
        graph or {},
        learned_rules or [],
        vault_count,
        aifm_dir,
        token_budget=900,
        query=message,
    )
    prompt = (
        "You are AI-Z Files Expert assistant. User rules override AI. Never access NSFW files.\n"
        "Compact Workspace Context (%d tokens, %.1f%% saved):\n%s\n\n"
        "User message: %s\n"
        "Reply concisely with practical organization advice."
        % (ctx["compact_tokens"], ctx["savings_pct"], ctx["markdown"], message)
    )
    return {"prompt": prompt, "context_stats": ctx}


def _call_http_json(url: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: int = 20) -> Dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=dict({"Content-Type": "application/json"}, **headers),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def invoke_ai_assistant(
    provider_id: str,
    message: str,
    root: Path,
    aifm_dir: Path,
    public_files: List[Dict[str, Any]],
    graph: Optional[Dict[str, Any]] = None,
    learned_rules: Optional[List[Dict[str, Any]]] = None,
    vault_count: int = 0,
    external_approved: bool = False,
    model_name: str = "",
    endpoint_url: str = "",
    api_key: str = "",
) -> Dict[str, Any]:
    """Route user prompt through selected AI provider while honoring NSFW + external consent gates."""
    spec = next((p for p in PROVIDER_REGISTRY if p["id"] == provider_id), None)
    if not spec:
        raise ValueError("Unsupported AI provider: %s" % provider_id)

    for item in public_files:
        assert_non_nsfw(item)

    # Always derive structured permission-gated file actions locally so UI can preview & ask confirmation
    local_plan = interpret_organizer_command(message, public_files, root)
    sugs = generate_file_suggestions(public_files, root)
    bundle = _build_safe_prompt(
        message,
        public_files,
        graph or {},
        learned_rules or [],
        vault_count,
        aifm_dir,
    )
    ctx_stats = {
        "raw_tokens": bundle["context_stats"]["raw_tokens"],
        "compact_tokens": bundle["context_stats"]["compact_tokens"],
        "savings_pct": bundle["context_stats"]["savings_pct"],
    }

    target_url = (endpoint_url or spec.get("default_url") or "").strip()
    is_loopback = bool(target_url and _is_loopback_url(target_url))

    if spec["requires_external_consent"] and not external_approved and not is_loopback:
        raise PermissionError(
            "Explicit external AI consent required before sending workspace context to %s." % spec["name"]
        )

    reply_text = local_plan["formatted_command"]
    live_used = False

    if provider_id == "local_offline":
        live_used = True
    elif provider_id == "antigravity":
        reply_text = (
            "Prepared compact AI_CONTEXT.md (%d tokens, %.1f%% saved) for Antigravity.\n%s"
            % (ctx_stats["compact_tokens"], ctx_stats["savings_pct"], local_plan["formatted_command"])
        )
        live_used = True
    elif provider_id == "ollama":
        base = target_url or "http://127.0.0.1:11434"
        if not _is_loopback_url(base):
            raise PermissionError("Ollama URL must be loopback (127.0.0.1 / localhost)")
        try:
            res = _call_http_json(
                base.rstrip("/") + "/api/generate",
                {"model": model_name or "llama3.2", "prompt": bundle["prompt"], "stream": False},
                headers={},
                timeout=15,
            )
            if res.get("response"):
                reply_text = str(res["response"]).strip()
                live_used = True
        except Exception as exc:
            reply_text = "Ollama offline (%s). Local fallback: %s" % (exc, local_plan["formatted_command"])
    elif provider_id in ("claude_code", "gemini_cli"):
        cli_bin = spec["cli_bin"]
        if shutil.which(cli_bin):
            try:
                proc = subprocess.run(
                    [cli_bin, "-p", bundle["prompt"]],
                    cwd=str(root),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=25,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    reply_text = proc.stdout.strip()[:2400]
                    live_used = True
                else:
                    reply_text = "%s fallback (%s): %s" % (spec["name"], proc.stderr.strip()[:120] or "no output", local_plan["formatted_command"])
            except Exception as exc:
                reply_text = "%s unavailable (%s). Local fallback: %s" % (spec["name"], exc, local_plan["formatted_command"])
        else:
            reply_text = "`%s` CLI not found on PATH. Local fallback: %s" % (cli_bin, local_plan["formatted_command"])
    elif provider_id in ("openrouter", "openai_compatible"):
        secret = (api_key or os.environ.get(spec["env_key"], "")).strip()
        if not secret and not is_loopback:
            raise ValueError("Missing API key (%s) for %s" % (spec["env_key"], spec["name"]))
        hdrs = {"Authorization": "Bearer " + secret} if secret else {}
        res = _call_http_json(
            target_url,
            {
                "model": model_name or ("openai/gpt-4o-mini" if provider_id == "openrouter" else "local-model"),
                "messages": [{"role": "user", "content": bundle["prompt"]}],
            },
            headers=hdrs,
            timeout=25,
        )
        choices = res.get("choices") or []
        if choices:
            reply_text = str(((choices[0].get("message") or {}).get("content")) or reply_text).strip()
            live_used = True
    elif provider_id == "anthropic_api":
        secret = (api_key or os.environ.get("ANTHROPIC_API_KEY", "")).strip()
        if not secret:
            raise ValueError("Missing ANTHROPIC_API_KEY")
        res = _call_http_json(
            target_url,
            {
                "model": model_name or "claude-3-5-haiku-latest",
                "max_tokens": 512,
                "messages": [{"role": "user", "content": bundle["prompt"]}],
            },
            headers={"x-api-key": secret, "anthropic-version": "2023-06-01"},
            timeout=25,
        )
        blocks = res.get("content") or []
        if blocks and isinstance(blocks[0], dict):
            reply_text = str(blocks[0].get("text") or reply_text).strip()
            live_used = True
    elif provider_id == "gemini_api":
        secret = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not secret:
            raise ValueError("Missing GEMINI_API_KEY")
        sep = "&" if "?" in target_url else "?"
        res = _call_http_json(
            target_url + sep + "key=" + urllib.parse.quote(secret),
            {"contents": [{"parts": [{"text": bundle["prompt"]}]}]},
            headers={},
            timeout=25,
        )
        cands = res.get("candidates") or []
        if cands:
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            if parts:
                reply_text = str(parts[0].get("text") or reply_text).strip()
                live_used = True

    return {
        "provider": provider_id,
        "provider_name": spec["name"],
        "live_used": live_used,
        "reply": reply_text,
        "formatted_command": local_plan["formatted_command"],
        "corrected_terms": local_plan["corrected_terms"],
        "matched_files": local_plan["matched_files"],
        "proposed_operations": local_plan["proposed_operations"],
        "requires_permission": True,
        "recommendations": [{"id": s["id"], "title": s["title"], "operations": s["operations"]} for s in sugs[:3]],
        "autocomplete_hints": local_plan["autocomplete_hints"],
        "context_stats": ctx_stats,
    }
