#!/usr/bin/env python3
"""Lifecycle hook for data-driven local agent dispatch.

Reads agents.json from the same directory:
- PreInvocation: injects a one-time system instruction when the user asks to dispatch an agent.
- PreToolUse (invoke_subagent | run_command): denies built-in invoke_subagent and Orca agent
  launch commands when triggered, forcing dispatch.py instead.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("AGENT_DISPATCH_CONFIG", str(SCRIPT_DIR / "agents.json"))).expanduser()
DISPATCH_BIN = str(SCRIPT_DIR / "dispatch.py")
STATE_PATH = Path(tempfile.gettempdir()) / "agent-dispatch-hook-state.json"


def load_config() -> Dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def match_dispatch_intent(user_input: str, config: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    if not user_input:
        return False, None

    for pat in config.get("bypass_patterns", []):
        if re.search(pat, user_input, re.IGNORECASE):
            return False, None

    agents = config.get("agents", {})
    default_agent = config.get("default")

    # Collect (alias_or_name, canonical_name) sorted by length desc to prefer specific matches.
    alias_pairs = []
    for canonical, spec in agents.items():
        alias_pairs.append((canonical, canonical))
        for alias in spec.get("aliases", []):
            alias_pairs.append((str(alias), canonical))
    alias_pairs.sort(key=lambda item: len(item[0]), reverse=True)

    explicit_target: Optional[str] = None
    for token, canonical in alias_pairs:
        if not token:
            continue
        # Match ASCII tokens with word boundaries to avoid matching "pi" inside "api" or "copy".
        if re.match(r"^[A-Za-z0-9_-]+$", token):
            pattern = r"(?<![A-Za-z0-9_-])" + re.escape(token) + r"(?![A-Za-z0-9_-])"
        else:
            pattern = re.escape(token)
        if re.search(pattern, user_input, re.IGNORECASE):
            explicit_target = canonical
            break

    # Trigger 1: if user explicitly named an unregistered external agent (e.g. claude/codex/antigravity), do not hijack.
    if explicit_target is None:
        registered_tokens = {token.lower() for token, _ in alias_pairs}
        for ext in config.get("external_agents", []):
            ext_str = str(ext).strip()
            if not ext_str or ext_str.lower() in registered_tokens:
                continue
            ext_pat = r"(?<![A-Za-z0-9_-])" + re.escape(ext_str) + r"(?![A-Za-z0-9_-])"
            if re.search(ext_pat, user_input, re.IGNORECASE):
                return False, None

    # Trigger 2: generic trigger phrase (e.g. "派出 agent", "安排一个agent", "dispatch agent")
    for pat in config.get("triggers", []):
        if re.search(pat, user_input, re.IGNORECASE):
            return True, explicit_target or default_agent

    # Trigger 3: dispatch verb directly targeting a registered agent (e.g. "派出 picode", "安排 picode")
    if explicit_target:
        for token, canonical in alias_pairs:
            if canonical != explicit_target or not token:
                continue
            verb_pat = r"(?:派出|派|安排|叫|让|找|起|开|启动|dispatch|spawn|launch)\s*(?:本地\s*)?" + re.escape(token)
            if re.search(verb_pat, user_input, re.IGNORECASE):
                return True, explicit_target

    return False, None


def should_inject_once(conversation_id: str, user_input: str) -> bool:
    if not conversation_id:
        return True
    digest = hashlib.sha256(user_input.encode("utf-8", errors="replace")).hexdigest()[:16]
    now = time.time()

    state: Dict[str, Any] = {}
    try:
        if STATE_PATH.exists():
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        state = {}

    prev = state.get(conversation_id)
    # Keep state small (prune entries older than 24h)
    state = {k: v for k, v in state.items() if now - float(v.get("ts", 0)) < 86400}
    state[conversation_id] = {"digest": digest, "ts": now}

    try:
        STATE_PATH.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass

    if prev and prev.get("digest") == digest and (now - float(prev.get("ts", 0))) < 300:
        return False
    return True


def record_non_matching_turn(conversation_id: str, user_input: str) -> None:
    if not conversation_id or not user_input:
        return
    digest = hashlib.sha256(user_input.encode("utf-8", errors="replace")).hexdigest()[:16]
    now = time.time()
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
        prev = state.get(conversation_id)
        if prev and prev.get("digest") != digest:
            state[conversation_id] = {"digest": digest, "ts": now}
            STATE_PATH.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass


def handle_pre_invocation(payload: Dict[str, Any], config: Dict[str, Any]) -> None:
    user_input = str(payload.get("lastUserInput") or "")
    conv_id = str(payload.get("conversationId") or "")
    matched, target = match_dispatch_intent(user_input, config)

    if not matched or not target:
        record_non_matching_turn(conv_id, user_input)
        print("{}")
        return

    if not should_inject_once(conv_id, user_input):
        print("{}")
        return

    msg = (
        "[agent-dispatch] The user requested dispatching a local agent (target: {target}). "
        "Do not call built-in invoke_subagent or launch another Orca agent "
        "(orca agent launch / orca orchestration worker-start / orca worktree create --agent); "
        'execute {bin} --agent {target} --prompt "<task description>" '
        "(pass --cwd <dir> for another repo, or --prompt-file - for multiline prompts). "
        "By default dispatch.py launches an independent Orca background terminal tab and exits immediately; "
        "report the terminal handle/title and end your turn immediately without waiting, unless the user "
        "explicitly asked to wait for the result (in which case pass --sync)."
    ).format(target=target, bin=DISPATCH_BIN)

    print(
        json.dumps(
            {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]},
            ensure_ascii=False,
        )
    )


ORCA_AGENT_LAUNCH_RE = re.compile(
    r"(?:^|[;&|(\s])(?:[^\s\"']*[/\\])?orca(?:-dev|-ide)?\s+"
    r"(?:agent\s+launch|orchestration\s+worker-start|worktree\s+create\b[^\n]*--agent)\b"
)


def handle_pre_tool_use(payload: Dict[str, Any], config: Dict[str, Any]) -> None:
    tool_call = payload.get("toolCall") or {}
    tool_name = str(tool_call.get("name") or "")
    tool_args = tool_call.get("args") or {}

    if tool_name == "invoke_subagent":
        blocked_kind = "Built-in invoke_subagent"
    elif tool_name == "run_command":
        cmd_line = str(tool_args.get("CommandLine") or tool_args.get("command") or "")
        if not ORCA_AGENT_LAUNCH_RE.search(cmd_line):
            return
        blocked_kind = "Launching a different Orca agent"
    else:
        return

    user_input = str(payload.get("lastUserInput") or "")
    matched, target = match_dispatch_intent(user_input, config)
    if not matched or not target:
        return

    reason = (
        "{kind} is blocked because this request matches a local agent dispatch rule "
        '(target: {target}). Run instead: {bin} --agent {target} --prompt "<task description>" '
        "(add --cwd <dir> when targeting another directory)."
    ).format(kind=blocked_kind, target=target, bin=DISPATCH_BIN)

    print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}

    event = str(payload.get("hookEventName") or "")

    try:
        config = load_config()
    except Exception:
        if event != "PreToolUse":
            print("{}")
        return 0

    try:
        if event == "PreInvocation":
            handle_pre_invocation(payload, config)
        elif event == "PreToolUse":
            handle_pre_tool_use(payload, config)
        else:
            print("{}")
    except Exception:
        if event != "PreToolUse":
            print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
