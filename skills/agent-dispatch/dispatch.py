#!/usr/bin/env python3
"""Data-driven dispatcher for local CLI agents configured in agents.json.

Default execution mode (`orca-terminal`, configurable via `default_mode` in agents.json):
- Opens an independent Orca background terminal tab (`orca terminal create`) running the agent
  and exits immediately so the calling agent session is never blocked.
- Falls back to `detach` (new-session background process with log file) if Orca is unavailable.
- Pass `--sync` to wait for completion and return the agent's stdout directly.
"""

import argparse
import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_CONFIG_PATH = SCRIPT_DIR / "agents.json"
CACHE_DIR = Path.home() / ".cache" / "agent-dispatch"
PROMPTS_DIR = CACHE_DIR / "prompts"
RUNS_DIR = CACHE_DIR / "runs"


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


def resolve_mode(args: argparse.Namespace, config: Dict[str, Any], spec: Dict[str, Any]) -> str:
    if args.sync:
        return "sync"
    if args.detach:
        return "detach"
    if args.orca_terminal:
        return "orca-terminal"
    if args.mode:
        return args.mode
    return str(spec.get("mode") or config.get("default_mode") or "orca-terminal")


def resolve_orca_cli() -> Optional[str]:
    env_cmd = os.environ.get("ORCA_CLI_COMMAND", "").strip()
    if env_cmd and os.path.isfile(env_cmd) and os.access(env_cmd, os.X_OK):
        return env_cmd

    mac_app = "/Applications/Orca.app/Contents/Resources/bin/orca"
    if os.path.isfile(mac_app) and os.access(mac_app, os.X_OK):
        return mac_app

    if sys.platform.startswith("linux"):
        return shutil.which("orca-ide")
    return shutil.which("orca")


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


def make_run_id(agent_name: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    short = uuid.uuid4().hex[:6]
    return "{}-{}-{}".format(agent_name, stamp, short)


def make_tab_title(agent_name: str, prompt: str, explicit_title: Optional[str]) -> str:
    if explicit_title:
        return explicit_title.strip()
    compact = " ".join(prompt.split())
    if len(compact) > 28:
        compact = compact[:27] + "…"
    return "{}: {}".format(agent_name, compact) if compact else agent_name


def write_prompt_file(run_id: str, prompt: str) -> Path:
    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    path = PROMPTS_DIR / "{}.txt".format(run_id)
    path.write_text(prompt, encoding="utf-8")
    return path


def build_runner_argv(
    config_path: Path,
    agent_name: str,
    cwd: str,
    prompt_file: Path,
    verbose: bool,
    banner: bool,
    extra_args: List[str],
) -> List[str]:
    argv = [
        sys.executable or "python3",
        str(SCRIPT_PATH),
        "--sync",
        "--config",
        str(config_path),
        "--agent",
        agent_name,
        "--cwd",
        cwd,
        "--prompt-file",
        str(prompt_file),
        "--cleanup-prompt-file",
    ]
    if verbose:
        argv.append("--verbose")
    if banner:
        argv.append("--banner")
    if extra_args:
        argv.append("--")
        argv.extend(extra_args)
    return argv


def list_agents(config: Dict[str, Any], as_json: bool) -> int:
    default_name = config.get("default")
    default_mode = config.get("default_mode", "orca-terminal")
    agents = config.get("agents", {})
    if as_json:
        print(
            json.dumps(
                {"default": default_name, "default_mode": default_mode, "agents": agents},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print("Default agent: {} (default mode: {})".format(default_name or "(none)", default_mode))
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
    parser.add_argument(
        "--config", default=os.environ.get("AGENT_DISPATCH_CONFIG", str(DEFAULT_CONFIG_PATH))
    )
    parser.add_argument("--list", action="store_true", help="List registered agents")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument(
        "-a", "--agent", default=None, help="Agent name or alias (default from agents.json)"
    )
    parser.add_argument("-p", "--prompt", default=None, help="Task prompt text")
    parser.add_argument(
        "--prompt-file", default=None, help="Read prompt from file path (or '-' for stdin)"
    )
    parser.add_argument("--cwd", default=None, help="Working directory for the agent")
    parser.add_argument(
        "--mode",
        choices=["orca-terminal", "detach", "sync"],
        default=None,
        help="Execution mode (default from agents.json: orca-terminal)",
    )
    parser.add_argument(
        "--orca-terminal",
        action="store_true",
        help="Launch in an independent Orca background terminal tab (fire-and-forget)",
    )
    parser.add_argument(
        "--detach",
        action="store_true",
        help="Launch as a detached background process with a log file (fire-and-forget)",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Run synchronously and wait for the agent to finish",
    )
    parser.add_argument(
        "--worktree",
        default=None,
        help="Orca worktree selector for orca-terminal mode (defaults to matching --cwd or current)",
    )
    parser.add_argument("--title", default=None, help="Terminal tab title for orca-terminal mode")
    parser.add_argument(
        "--focus", action="store_true", help="Focus the created Orca terminal tab (default: background)"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Stream agent stderr logs live")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved action without executing")
    parser.add_argument("--banner", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--cleanup-prompt-file", action="store_true", help=argparse.SUPPRESS)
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


def launch_detached(
    config_path: Path,
    agent_name: str,
    cwd: str,
    prompt: str,
    verbose: bool,
    extra_args: List[str],
    depth: int,
    as_json: bool,
    fallback_reason: Optional[str] = None,
) -> int:
    run_id = make_run_id(agent_name)
    prompt_file = write_prompt_file(run_id, prompt)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = RUNS_DIR / "{}.log".format(run_id)

    runner_argv = build_runner_argv(
        config_path=config_path,
        agent_name=agent_name,
        cwd=cwd,
        prompt_file=prompt_file,
        verbose=verbose,
        banner=True,
        extra_args=extra_args,
    )

    env = os.environ.copy()
    env["AGENT_DISPATCH_DEPTH"] = str(depth)
    with log_path.open("w", encoding="utf-8") as log_f:
        proc = subprocess.Popen(
            runner_argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    info: Dict[str, Any] = {
        "ok": True,
        "mode": "detach",
        "agent": agent_name,
        "runId": run_id,
        "pid": proc.pid,
        "cwd": cwd,
        "logFile": str(log_path),
    }
    if fallback_reason:
        info["fallbackReason"] = fallback_reason

    if as_json:
        print(json.dumps(info, ensure_ascii=False))
    else:
        print("Dispatched {} in detached background process.".format(agent_name))
        print("  runId:   {}".format(run_id))
        print("  pid:     {}".format(proc.pid))
        print("  cwd:     {}".format(cwd))
        print("  logFile: {}".format(log_path))
        if fallback_reason:
            print("  note:    fell back from orca-terminal ({})".format(fallback_reason))
    return 0


def try_orca_terminal_create(
    orca_bin: str,
    worktree_selector: str,
    title: str,
    command_str: str,
    focus: bool,
) -> Tuple[bool, Dict[str, Any], str]:
    orca_cmd = [
        orca_bin,
        "terminal",
        "create",
        "--environment",
        "local",
        "--worktree",
        worktree_selector,
        "--title",
        title,
        "--command",
        command_str,
        "--keep-open",
        "--json",
    ]
    if focus:
        orca_cmd.append("--focus")

    proc = subprocess.run(orca_cmd, capture_output=True, text=True)
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    if proc.returncode != 0:
        return False, {}, stderr or stdout or "exit {}".format(proc.returncode)

    try:
        parsed = json.loads(stdout)
    except Exception:
        return True, {"raw": stdout}, ""
    if isinstance(parsed, dict) and parsed.get("ok") is False:
        err = parsed.get("error") or parsed
        return False, {}, json.dumps(err, ensure_ascii=False)
    return True, parsed if isinstance(parsed, dict) else {"raw": parsed}, ""


def launch_orca_terminal(
    config_path: Path,
    agent_name: str,
    cwd: str,
    prompt: str,
    args: argparse.Namespace,
    extra_args: List[str],
    depth: int,
) -> int:
    orca_bin = resolve_orca_cli()
    if not orca_bin:
        return launch_detached(
            config_path=config_path,
            agent_name=agent_name,
            cwd=cwd,
            prompt=prompt,
            verbose=args.verbose,
            extra_args=extra_args,
            depth=depth,
            as_json=args.json,
            fallback_reason="orca CLI not found",
        )

    run_id = make_run_id(agent_name)
    prompt_file = write_prompt_file(run_id, prompt)
    title = make_tab_title(agent_name, prompt, args.title)

    runner_argv = build_runner_argv(
        config_path=config_path,
        agent_name=agent_name,
        cwd=cwd,
        prompt_file=prompt_file,
        verbose=args.verbose,
        banner=True,
        extra_args=extra_args,
    )
    command_str = " ".join(shlex.quote(part) for part in runner_argv)

    selectors: List[str] = []
    if args.worktree:
        selectors.append(args.worktree)
    else:
        if args.cwd and os.path.abspath(cwd) != os.path.abspath(os.getcwd()):
            selectors.append("path:{}".format(os.path.abspath(cwd)))
        selectors.append("current")

    last_err = ""
    for selector in selectors:
        ok, data, err = try_orca_terminal_create(
            orca_bin=orca_bin,
            worktree_selector=selector,
            title=title,
            command_str=command_str,
            focus=args.focus,
        )
        if ok:
            res = data.get("result", data) if isinstance(data, dict) else {}
            terminal_obj = res.get("terminal") if isinstance(res, dict) and isinstance(res.get("terminal"), dict) else {}
            handle = (
                res.get("terminalHandle")
                or res.get("handle")
                or terminal_obj.get("handle")
                if isinstance(res, dict)
                else None
            )
            worktree_id = (
                res.get("worktreeId") or terminal_obj.get("worktreeId")
                if isinstance(res, dict)
                else None
            )
            info = {
                "ok": True,
                "mode": "orca-terminal",
                "agent": agent_name,
                "runId": run_id,
                "title": title,
                "cwd": cwd,
                "worktreeSelector": selector,
                "worktreeId": worktree_id,
                "terminalHandle": handle,
            }
            if args.json:
                print(json.dumps(info, ensure_ascii=False))
            else:
                print("Dispatched {} in Orca background terminal tab.".format(agent_name))
                print("  title:    {}".format(title))
                print("  cwd:      {}".format(cwd))
                if worktree_id:
                    print("  worktree: {}".format(worktree_id))
                if handle:
                    print("  handle:   {}".format(handle))
                print("  runId:    {}".format(run_id))
            return 0
        last_err = err

    try:
        prompt_file.unlink()
    except OSError:
        pass
    return launch_detached(
        config_path=config_path,
        agent_name=agent_name,
        cwd=cwd,
        prompt=prompt,
        verbose=args.verbose,
        extra_args=extra_args,
        depth=depth,
        as_json=args.json,
        fallback_reason=last_err or "orca terminal create failed",
    )


def run_sync(
    agent_name: str,
    spec: Dict[str, Any],
    cwd: str,
    prompt: str,
    args: argparse.Namespace,
    extra_args: List[str],
    depth: int,
) -> int:
    cmd, stdin_data = build_command(spec, prompt, extra_args)
    env = os.environ.copy()
    env["AGENT_DISPATCH_DEPTH"] = str(depth + 1)
    env["AGENT_DISPATCH_ACTIVE_AGENT"] = agent_name
    for k, v in spec.get("env", {}).items():
        env[str(k)] = str(v)

    if args.banner:
        preview = " ".join(prompt.split())
        if len(preview) > 120:
            preview = preview[:119] + "…"
        print("[agent-dispatch] agent={} cwd={}".format(agent_name, cwd), flush=True)
        print("[agent-dispatch] task={}".format(preview), flush=True)
        print("-" * 60, flush=True)

    try:
        if args.verbose:
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                env=env,
                input=stdin_data,
                text=True if stdin_data is not None else False,
            )
            rc = proc.returncode
        else:
            # Stream stdout live; capture stderr and show it only if the agent fails.
            stderr_tmp = tempfile.NamedTemporaryFile(
                mode="w+", prefix="agent-dispatch-", suffix=".stderr", delete=False
            )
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
                rc = proc.returncode
                if rc != 0:
                    err_text = Path(stderr_path).read_text(encoding="utf-8", errors="replace").strip()
                    if err_text:
                        print(err_text, file=sys.stderr)
            finally:
                try:
                    os.unlink(stderr_path)
                except OSError:
                    pass

        if args.banner:
            print("-" * 60, flush=True)
            print("[agent-dispatch] finished (exit={})".format(rc), flush=True)
        return rc
    finally:
        if args.cleanup_prompt_file and args.prompt_file and args.prompt_file != "-":
            try:
                Path(args.prompt_file).expanduser().unlink()
            except OSError:
                pass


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

    mode = resolve_mode(args, config, spec)
    cwd = os.path.expanduser(args.cwd) if args.cwd else os.getcwd()
    cmd, stdin_data = build_command(spec, prompt, extra_args)

    if args.dry_run:
        info = {
            "agent": agent_name,
            "mode": mode,
            "cwd": cwd,
            "orcaCli": resolve_orca_cli() if mode == "orca-terminal" else None,
            "title": make_tab_title(agent_name, prompt, args.title) if mode == "orca-terminal" else None,
            "cmd": cmd,
            "stdin_prompt": stdin_data is not None,
        }
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print("agent: {}".format(agent_name))
            print("mode:  {}".format(mode))
            print("cwd:   {}".format(cwd))
            if mode == "orca-terminal":
                print("orca:  {}".format(info["orcaCli"] or "(not found -> detach fallback)"))
                print("title: {}".format(info["title"]))
            print("cmd:   {}".format(json.dumps(cmd, ensure_ascii=False)))
        return 0

    if mode == "orca-terminal":
        return launch_orca_terminal(
            config_path=config_path,
            agent_name=agent_name,
            cwd=cwd,
            prompt=prompt,
            args=args,
            extra_args=extra_args,
            depth=depth,
        )
    if mode == "detach":
        return launch_detached(
            config_path=config_path,
            agent_name=agent_name,
            cwd=cwd,
            prompt=prompt,
            verbose=args.verbose,
            extra_args=extra_args,
            depth=depth,
            as_json=args.json,
        )
    return run_sync(
        agent_name=agent_name,
        spec=spec,
        cwd=cwd,
        prompt=prompt,
        args=args,
        extra_args=extra_args,
        depth=depth,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
