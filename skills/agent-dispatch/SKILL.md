---
name: agent-dispatch
description: >-
  Dispatch tasks to locally registered CLI coding agents via agents.json (default: picode).
  Use whenever the user says "派出 agent", "派 agent", "安排一个 agent", "让 agent 执行",
  "dispatch agent", or names a locally registered agent (such as picode). Do NOT substitute
  a built-in subagent or launch another Orca agent (e.g. antigravity/claude/codex) unless
  the user explicitly asks for that specific agent.
---

# Local Agent Dispatch

All local agents and the default target live in a single registry:

- Registry: `~/.agents/skills/agent-dispatch/agents.json`
- Runner: `~/.agents/skills/agent-dispatch/dispatch.py`

## Rules

1. When the user says **"派出 agent" / "派 agent" / "安排一个 agent" / "让 agent …" / "dispatch agent"** without naming another agent (even when combined with `/orca-cli`), dispatch the `default` agent from `agents.json` (currently `picode`, running headless `-p` with `--permission-mode bypassPermissions`).
2. **Fire-and-forget by default**: `dispatch.py` defaults to `orca-terminal` mode, which opens an independent Orca background terminal tab (falling back to a detached process if Orca is unreachable) and exits immediately. Once `dispatch.py` returns the terminal handle/title, report it briefly and **end your turn immediately** so the main chat stays responsive. Only pass `--sync` when the user explicitly asks you to wait for completion and summarize the output.
3. When the user names an agent or alias registered in `agents.json`, pass `--agent <name>`.
4. Never fall back to a built-in subagent or `orca agent launch` / `orca orchestration worker-start` / `orca worktree create --agent` for these requests unless the user explicitly names an external agent (such as Claude, Codex, Antigravity) or asks for a built-in subagent (e.g. "用内置 subagent").
5. If `AGENT_DISPATCH_ACTIVE_AGENT` is already set in the environment, you are already running inside a dispatched agent—do not recursively dispatch the same task unless explicitly instructed.

## Commands

### List registered agents

```bash
~/.agents/skills/agent-dispatch/dispatch.py --list
```

### Fire-and-forget dispatch to the default agent (`picode`, opens an independent Orca background terminal tab)

```bash
~/.agents/skills/agent-dispatch/dispatch.py --prompt "Your task description"
```

### Dispatch to a specific agent, title, or working directory

```bash
~/.agents/skills/agent-dispatch/dispatch.py \
  --agent picode \
  --cwd "/path/to/workspace" \
  --title "picode: fix tests" \
  --prompt "Your task description"
```

### Execution modes

- Default (`--orca-terminal`): opens an independent Orca background terminal tab without stealing focus and exits immediately (falls back to `--detach` if Orca is unavailable).
- `--detach`: spawns a detached background process writing logs to `~/.cache/agent-dispatch/runs/<run-id>.log` and exits immediately.
- `--sync`: blocks until the agent exits and prints its stdout (use only when the user explicitly wants you to wait and summarize).

### Multiline prompt (avoids shell escaping issues)

```bash
~/.agents/skills/agent-dispatch/dispatch.py --agent picode --prompt-file - <<'EOF'
Write multiline task instructions, context file paths, and acceptance criteria here.
EOF
```

### Pass extra CLI flags to the underlying agent

Place extra flags after `--`:

```bash
~/.agents/skills/agent-dispatch/dispatch.py --agent picode --prompt "Check build errors" -- --max-turns 5 --effort high
```

### Parallel dispatch

When the user asks to dispatch multiple independent tasks, run one `dispatch.py` command per task in parallel, report all created terminal handles/titles, and end your turn immediately (only pass `--sync` if the user explicitly asks to wait and summarize).

## Adding a New Agent

Edit `~/.agents/skills/agent-dispatch/agents.json` and add an entry under `"agents"`:

```json
"my-agent": {
  "aliases": ["my-agent", "ma"],
  "command": "~/.local/bin/my-agent",
  "args": ["-p", "{prompt}"],
  "description": "One-line description"
}
```

- `{prompt}` is substituted with the task text; if omitted, the prompt is appended as the last argument (or sent via stdin when `"stdin_prompt": true`).
- `~` in `"command"` is expanded automatically at runtime.
- Optional `"env": {"KEY": "VALUE"}` sets extra environment variables for that agent.
- Change `"default"` to switch the default agent across the skill and hooks automatically.
