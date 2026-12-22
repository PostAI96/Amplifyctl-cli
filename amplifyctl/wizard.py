"""Interactive menu wizard for invoking speaker JSON-RPC 2.0 commands."""

from __future__ import annotations

import getpass
import json
import sys
from typing import Any, Callable, TextIO

from .commands import format_json
from .protocol import COMMANDS_BY_METHOD, ParamSpec, RpcError, SocketCommand, list_request_commands
from .transport import AmplifyClient


def _redact_params(params: Any, specs: tuple[ParamSpec, ...]) -> Any:
    """Mask secret parameter values before printing an outgoing request summary."""
    if not isinstance(params, dict):
        return params
    secret_names = {p.name for p in specs if p.param_type == "secret"}
    if not secret_names:
        return params
    return {k: ("***" if k in secret_names and v else v) for k, v in params.items()}


def _command_tags(cmd: SocketCommand) -> str:
    tags: list[str] = []
    if cmd.params:
        tags.append("get/set" if cmd.supports_get else "params")
    if cmd.confirm:
        tags.append("confirm")
    return f"[{' '.join(tags)}]" if tags else ""


def _parse_bool(raw: str) -> bool:
    val = raw.strip().lower()
    if val in ("y", "yes", "true", "1", "on"):
        return True
    if val in ("n", "no", "false", "0", "off"):
        return False
    raise ValueError(f"Expected boolean (y/n/true/false/1/0), got {raw!r}")


def _prompt_param(
    spec: ParamSpec,
    *,
    input_fn: Callable[[str], str],
    getpass_fn: Callable[[str], str],
    out: TextIO,
) -> tuple[bool, Any]:
    """Prompt the user for one parameter. Returns ``(include, value)``."""
    hint_parts = [spec.param_type]
    if spec.choices:
        hint_parts.append("/".join(spec.choices))
    if spec.required:
        hint_parts.append("required")
    elif spec.default is not None:
        hint_parts.append(f"default={spec.default}")
    else:
        hint_parts.append("optional")
    prompt = f"  {spec.name} ({', '.join(hint_parts)}) — {spec.description}: "

    while True:
        raw = getpass_fn(prompt) if spec.param_type == "secret" else input_fn(prompt)
        stripped = raw.strip()
        if not stripped:
            if spec.required:
                out.write(f"    '{spec.name}' is required.\n")
                continue
            if spec.default is not None:
                return True, spec.default
            return False, None

        if spec.param_type == "bool":
            try:
                return True, _parse_bool(stripped)
            except ValueError as exc:
                out.write(f"    {exc}\n")
                continue
        if spec.param_type == "int":
            try:
                return True, int(stripped)
            except ValueError:
                out.write(f"    Expected an integer, got {stripped!r}.\n")
                continue
        if spec.param_type == "json":
            try:
                return True, json.loads(stripped)
            except json.JSONDecodeError as exc:
                out.write(f"    Invalid JSON: {exc.msg}\n")
                continue
        # "str" or "secret"
        return True, raw if spec.param_type == "secret" else stripped


def _print_menu(cmds: list[SocketCommand], out: TextIO) -> None:
    current_cat: str | None = None
    for idx, cmd in enumerate(cmds, start=1):
        if cmd.category != current_cat:
            current_cat = cmd.category
            out.write(f"\n[{current_cat}]\n")
        tags = _command_tags(cmd)
        tag_str = f" {tags}" if tags else ""
        out.write(f"  {idx:>2}) {cmd.method:<32}{tag_str:<18} {cmd.description}\n")
    out.write("\n")


async def run_rpc_wizard(
    client: AmplifyClient,
    *,
    filter_text: str | None = None,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
    out: TextIO = sys.stdout,
) -> Any:
    """Interactive menu wizard to pick and execute any speaker JSON-RPC method."""
    cmds = list_request_commands(filter_text)
    if not cmds:
        out.write(f"No RPC commands matched filter {filter_text!r}.\n")
        return None

    _print_menu(cmds, out)
    try:
        choice = input_fn("Select command #, method name, 'c' for custom RPC, or 'q' to cancel: ").strip()
    except (EOFError, KeyboardInterrupt):
        out.write("\nCancelled.\n")
        return None

    if not choice or choice.lower() in ("q", "quit", "exit"):
        out.write("Cancelled.\n")
        return None

    selected: SocketCommand | None = None
    custom_method: str | None = None
    params: Any = None

    if choice.lower() == "c":
        try:
            custom_method = input_fn("Method name: ").strip()
            if not custom_method:
                out.write("Cancelled.\n")
                return None
            raw_json = input_fn("JSON params (blank for none): ").strip()
        except (EOFError, KeyboardInterrupt):
            out.write("\nCancelled.\n")
            return None
        if raw_json:
            try:
                params = json.loads(raw_json)
            except json.JSONDecodeError as exc:
                out.write(f"Invalid JSON params: {exc}\n")
                return None
    else:
        try:
            idx = int(choice)
        except ValueError:
            idx = -1
        if 1 <= idx <= len(cmds):
            selected = cmds[idx - 1]
        elif choice in COMMANDS_BY_METHOD and COMMANDS_BY_METHOD[choice].kind == "request":
            selected = COMMANDS_BY_METHOD[choice]
        else:
            out.write(f"Invalid selection: {choice!r}\n")
            return None

    method = selected.method if selected is not None else str(custom_method)
    specs = selected.params if selected is not None else ()
    req_id = selected.id if selected is not None else None

    if selected is not None and selected.params:
        try:
            if selected.supports_get:
                mode = input_fn("Mode: [g]et (no params), [s]et (prompt for fields), or [r]aw JSON? [g]: ").strip().lower()
                if not mode or mode in ("g", "get"):
                    params = None
                elif mode in ("r", "raw"):
                    raw_json = input_fn("JSON params: ").strip()
                    params = json.loads(raw_json) if raw_json else None
                elif mode in ("s", "set"):
                    collected: dict[str, Any] = {}
                    for p in selected.params:
                        include, val = _prompt_param(p, input_fn=input_fn, getpass_fn=getpass_fn, out=out)
                        if include:
                            collected[p.name] = val
                    params = collected or None
                else:
                    out.write(f"Unknown mode: {mode!r}\n")
                    return None
            else:
                mode = input_fn("Mode: [p]rompt for fields or [r]aw JSON? [p]: ").strip().lower()
                if mode in ("r", "raw"):
                    raw_json = input_fn("JSON params: ").strip()
                    params = json.loads(raw_json) if raw_json else None
                elif not mode or mode in ("p", "prompt"):
                    collected = {}
                    for p in selected.params:
                        include, val = _prompt_param(p, input_fn=input_fn, getpass_fn=getpass_fn, out=out)
                        if include:
                            collected[p.name] = val
                    params = collected or None
                else:
                    out.write(f"Unknown mode: {mode!r}\n")
                    return None
        except (EOFError, KeyboardInterrupt):
            out.write("\nCancelled.\n")
            return None
        except json.JSONDecodeError as exc:
            out.write(f"Invalid JSON params: {exc}\n")
            return None

    display_params = _redact_params(params, specs)
    if selected is not None and selected.confirm:
        try:
            confirm = input_fn(
                f"Confirm calling {method} with {json.dumps(display_params)}? [y/N]: "
            ).strip().lower()
        except (EOFError, KeyboardInterrupt):
            out.write("\nAborted.\n")
            return None
        if confirm not in ("y", "yes"):
            out.write("Aborted.\n")
            return None

    if display_params is None:
        out.write(f"\n-> {method} (no params)\n")
    else:
        out.write(f"\n-> {method} {json.dumps(display_params)}\n")

    try:
        result = await client.call(method, params, req_id=req_id)
    except RpcError as exc:
        out.write(f"<- Error: {exc}\n")
        return None
    except Exception as exc:
        out.write(f"<- Request failed: {exc or type(exc).__name__}\n")
        return None

    if result is None:
        out.write("<- OK (null result)\n")
    else:
        out.write("<- Response:\n" + format_json(result) + "\n")
    return result
