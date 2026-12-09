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
2. When the user names an agent or alias registered in `agents.json`, pass `--agent <name>`.
3. Never fall back to a built-in subagent or `orca agent launch` / `orca orchestration worker-start` / `orca worktree create --agent` for these requests unless the user explicitly names an external agent (such as Claude, Codex, Antigravity) or asks for a built-in subagent (e.g. "用内置 subagent").
4. If `AGENT_DISPATCH_ACTIVE_AGENT` is already set in the environment, you are already running inside a dispatched agent—do not recursively dispatch the same task unless explicitly instructed.

## Commands

### List registered agents

```bash
~/.agents/skills/agent-dispatch/dispatch.py --list
```

### Dispatch to the default agent (`picode`)

```bash
~/.agents/skills/agent-dispatch/dispatch.py --prompt "Your task description"
```

### Dispatch to a specific agent or working directory

```bash
~/.agents/skills/agent-dispatch/dispatch.py \
  --agent picode \
  --cwd "/path/to/workspace" \
  --prompt "Your task description"
```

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

When the user asks to dispatch multiple independent tasks, run one `dispatch.py` command per task in parallel and summarize all results once they finish.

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
