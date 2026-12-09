#!/usr/bin/env python3
"""Data-driven dispatcher for local CLI agents configured in agents.json."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR / "agents.json"


def load_config(config_path: Path) -> Dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def resolve_agent(config: Dict[str, Any], requested: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    agents = config.get("agents", {})
    if not agents:
        raise ValueError("No agents configured in agents.json")

    name = (requested or config.get("default") or "").strip()
    if not name:
        raise ValueError("No agent specified and no default configured in agents.json")

    if name in agents:
        return name, agents[name]

    lower = name.lower()
    for agent_name, spec in agents.items():
        if agent_name.lower() == lower:
            return agent_name, spec
        for alias in spec.get("aliases", []):
            if str(alias).lower() == lower:
                return agent_name, spec

    available = ", ".join(sorted(agents.keys()))
    raise ValueError("Unknown agent '{}'. Available agents: {}".format(name, available))


def build_command(
    spec: Dict[str, Any], prompt: str, extra_args: List[str]
) -> Tuple[List[str], Optional[str]]:
    cmd = [os.path.expanduser(str(spec["command"]))]
    raw_args = [str(a) for a in spec.get("args", [])]
    stdin_prompt = bool(spec.get("stdin_prompt", False))

    replaced = False
    for arg in raw_args:
        if "{prompt}" in arg:
            cmd.append(arg.replace("{prompt}", prompt))
            replaced = True
        else:
            cmd.append(arg)

    if not replaced and not stdin_prompt:
        cmd.append(prompt)

    if extra_args:
        cmd.extend(extra_args)

    stdin_data = prompt if stdin_prompt else None
    return cmd, stdin_data


def list_agents(config: Dict[str, Any], as_json: bool) -> int:
    default_name = config.get("default")
    agents = config.get("agents", {})
    if as_json:
        print(json.dumps({"default": default_name, "agents": agents}, ensure_ascii=False, indent=2))
        return 0

    print("Default agent: {}".format(default_name or "(none)"))
    for name, spec in agents.items():
        marker = " [default]" if name == default_name else ""
        aliases = ", ".join(spec.get("aliases", []))
        desc = spec.get("description", "")
        print("- {}{}".format(name, marker))
        if aliases:
            print("    aliases: {}".format(aliases))
        print("    command: {} {}".format(spec.get("command", ""), " ".join(spec.get("args", []))))
        if desc:
            print("    desc:    {}".format(desc))
    return 0


def parse_args(argv: List[str]) -> Tuple[argparse.Namespace, List[str]]:
    extra_args: List[str] = []
    if "--" in argv:
        idx = argv.index("--")
        extra_args = argv[idx + 1 :]
        argv = argv[:idx]

    parser = argparse.ArgumentParser(
        description="Dispatch a task to a local agent registered in agents.json."
    )
    parser.add_argument("--config", default=os.environ.get("AGENT_DISPATCH_CONFIG", str(DEFAULT_CONFIG_PATH)))
    parser.add_argument("--list", action="store_true", help="List registered agents")
    parser.add_argument("--json", action="store_true", help="JSON output for --list or --dry-run")
    parser.add_argument("-a", "--agent", default=None, help="Agent name or alias (default from agents.json)")
    parser.add_argument("-p", "--prompt", default=None, help="Task prompt text")
    parser.add_argument("--prompt-file", default=None, help="Read prompt from file path (or '-' for stdin)")
    parser.add_argument("--cwd", default=None, help="Working directory for the agent")
    parser.add_argument("-v", "--verbose", action="store_true", help="Stream agent stderr logs live")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved command without executing")
    parser.add_argument("positional_prompt", nargs="*", help="Task prompt if --prompt is not passed")

    args = parser.parse_args(argv)
    return args, extra_args


def read_prompt(args: argparse.Namespace) -> str:
    if args.prompt is not None:
        return args.prompt
    if args.prompt_file is not None:
        if args.prompt_file == "-":
            return sys.stdin.read()
        return Path(args.prompt_file).expanduser().read_text(encoding="utf-8")
    if args.positional_prompt:
        return " ".join(args.positional_prompt)
    raise ValueError("Missing prompt. Provide --prompt, --prompt-file, or positional text.")


def main(argv: List[str]) -> int:
    args, extra_args = parse_args(argv)
    config_path = Path(args.config).expanduser()

    try:
        config = load_config(config_path)
    except Exception as exc:
        print("Failed to load config {}: {}".format(config_path, exc), file=sys.stderr)
        return 2

    if args.list:
        return list_agents(config, args.json)

    try:
        agent_name, spec = resolve_agent(config, args.agent)
        prompt = read_prompt(args)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    depth = int(os.environ.get("AGENT_DISPATCH_DEPTH", "0") or "0")
    if depth >= 3:
        print(
            "Refusing to dispatch '{}': AGENT_DISPATCH_DEPTH={} (recursion guard).".format(
                agent_name, depth
            ),
            file=sys.stderr,
        )
        return 3

    cmd, stdin_data = build_command(spec, prompt, extra_args)
    cwd = os.path.expanduser(args.cwd) if args.cwd else os.getcwd()

    if args.dry_run:
        info = {"agent": agent_name, "cwd": cwd, "cmd": cmd, "stdin_prompt": stdin_data is not None}
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print("agent: {}".format(agent_name))
            print("cwd:   {}".format(cwd))
            print("cmd:   {}".format(json.dumps(cmd, ensure_ascii=False)))
        return 0

    env = os.environ.copy()
    env["AGENT_DISPATCH_DEPTH"] = str(depth + 1)
    env["AGENT_DISPATCH_ACTIVE_AGENT"] = agent_name
    for k, v in spec.get("env", {}).items():
        env[str(k)] = str(v)

    if args.verbose:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            input=stdin_data,
            text=True if stdin_data is not None else False,
        )
        return proc.returncode

    # Stream stdout live; capture stderr and show it only if the agent fails.
    stderr_tmp = tempfile.NamedTemporaryFile(mode="w+", prefix="agent-dispatch-", suffix=".stderr", delete=False)
    stderr_path = stderr_tmp.name
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            input=stdin_data,
            text=True if stdin_data is not None else False,
            stderr=stderr_tmp,
        )
        stderr_tmp.close()
        if proc.returncode != 0:
            err_text = Path(stderr_path).read_text(encoding="utf-8", errors="replace").strip()
            if err_text:
                print(err_text, file=sys.stderr)
        return proc.returncode
    finally:
        try:
            os.unlink(stderr_path)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
