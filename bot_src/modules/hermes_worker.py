"""Restricted subprocess entry point for a single native Hermes generation turn."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import socket
import sys
import types
import traceback
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 256 * 1024
_TOOL_REJECTED = "tool_call_rejected"
_BASE64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")


class _WorkerFailure(Exception):
    def __init__(
        self,
        code: str,
        *,
        stage: str | None = None,
        exception_type: str | None = None,
        diagnostic_frames: tuple[tuple[str, str, int], ...] = (),
    ):
        super().__init__(code)
        self.code = code
        # Internal, symbolic diagnostics only. Never serialized or logged: upstream
        # exceptions can contain request bodies, credentials, or endpoint details.
        self.stage = stage
        self.exception_type = exception_type
        self.diagnostic_frames = diagnostic_frames


def _install_isolated_import_shims(runtime_root: Path) -> None:
    """Disable bootstrap/package-manager and optional browser imports for this worker.

    The provisioned source intentionally omits the PM and plugins trees. The
    generation child already runs in its pinned Python environment, and it must
    not activate environments, install packages, or import tools. `run_agent`
    imports its normal bootstrap and browser teardown modules at module scope,
    so provide narrow inert boundaries for those unused paths.
    """
    bootstrap = types.ModuleType("hermes_bootstrap")
    bootstrap.__doc__ = "Hermes bootstrap is disabled in the isolated generation worker."
    def deny_unmocked_connect(*args, **kwargs):
        raise PermissionError("unmocked network connections are disabled in the generation worker")

    bootstrap._happy_eyeballs_create_connection = deny_unmocked_connect
    sys.modules["hermes_bootstrap"] = bootstrap

    def disabled_package_operation(*args, **kwargs):
        raise ImportError("package management is disabled in the isolated generation worker")

    pm = types.ModuleType("pm")
    pm.__path__ = []
    pm.install_hint = lambda *args, **kwargs: "optional package installation is disabled"
    pm.ensure_import = disabled_package_operation
    sys.modules["pm"] = pm

    environments = types.ModuleType("pm.environments")
    environments.__path__ = []
    environments.install_key = lambda path: hashlib.sha256(
        str(Path(path).resolve()).encode("utf-8")
    ).hexdigest()[:16]
    environments.installs_root = lambda: Path(os.environ["HOME"]) / ".hermes" / "installs"
    pm.environments = environments
    sys.modules["pm.environments"] = environments

    paths = types.ModuleType("pm.paths")
    paths.__path__ = []
    paths.install_root = lambda: Path(runtime_root).resolve()
    paths.repo_root = lambda: Path(runtime_root).resolve()
    paths.install_stamp_path = lambda root: Path(root) / "install-stamp.json"
    pm.paths = paths
    sys.modules["pm.paths"] = paths

    browser_lifecycle = types.ModuleType("tools.browser_tool_lifecycle")
    browser_lifecycle.cleanup_browser = lambda *args, **kwargs: None
    sys.modules["tools.browser_tool_lifecycle"] = browser_lifecycle
    tools_package = sys.modules.get("tools")
    if tools_package is not None:
        tools_package.browser_tool_lifecycle = browser_lifecycle


class _QuietTextSink:
    """Discard all upstream console output without retaining unbounded text in memory."""

    encoding = "utf-8"

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


def _valid_messages(messages: object, system_prompt: object) -> bool:
    if not isinstance(messages, list) or not messages or len(messages) > 128:
        return False
    if not isinstance(system_prompt, str):
        return False
    has_user = False
    for message in messages:
        if (
            not isinstance(message, dict)
            or set(message) != {"role", "content"}
            or message.get("role") not in {"user", "assistant"}
        ):
            return False
        role, content = message["role"], message["content"]
        has_user |= role == "user"
        if isinstance(content, str):
            continue
        if not isinstance(content, list) or not content or len(content) > 256:
            return False
        if role == "assistant":
            return False
        for block in content:
            if not isinstance(block, dict):
                return False
            if block.get("type") == "text" and set(block) == {"type", "text"} and isinstance(block["text"], str):
                continue
            if block.get("type") != "image_url" or set(block) != {"type", "image_url"}:
                return False
            image = block["image_url"]
            if not isinstance(image, dict) or set(image) != {"url"} or not isinstance(image["url"], str):
                return False
            url = image["url"]
            if not url.startswith("data:image/jpeg;base64,"):
                return False
            encoded = url.partition(",")[2]
            if len(encoded) > 2 * 1024 * 1024 or not _BASE64.fullmatch(encoded):
                return False
            try:
                decoded = base64.b64decode(encoded, validate=True)
            except (ValueError, base64.binascii.Error):
                return False
            if not decoded or len(decoded) > 2 * 1024 * 1024 or not decoded.startswith(b"\xff\xd8\xff"):
                return False
    return has_user


def _install_audit_guard(runtime_root: Path, home: Path, workdir: Path, provider_host: str) -> None:
    """Deny process execution, non-provider network, and reads/writes outside safe roots."""
    import sysconfig

    read_roots = {
        Path(runtime_root).resolve(),
        Path(home).resolve(),
        Path(workdir).resolve(),
        Path(sys.prefix).resolve(),
        Path(sys.base_prefix).resolve(),
    }
    for entry in sys.path:
        if entry:
            with _suppress_oserror():
                read_roots.add(Path(entry).resolve())
    for entry in sysconfig.get_paths().values():
        if entry:
            with _suppress_oserror():
                read_roots.add(Path(entry).resolve())
    read_roots.update(
        Path(path)
        for path in (
            "/etc/ssl",
            "/etc/pki",
            "/usr/share/ca-certificates",
            "/usr/share/zoneinfo",
            "/usr/lib/ssl",
            "/etc/hosts",
            "/etc/resolv.conf",
            "/dev/null",
        )
    )
    for name in (
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
    ):
        cert_path = os.environ.get(name)
        if cert_path:
            read_roots.add(Path(cert_path).resolve())
    write_roots = {Path(home).resolve(), Path(workdir).resolve()}
    allowed_ips: set[str] = set()
    allowed_host = provider_host.lower().rstrip(".")
    original_getaddrinfo = socket.getaddrinfo
    write_flags = (
        os.O_WRONLY
        | os.O_RDWR
        | os.O_CREAT
        | os.O_TRUNC
        | os.O_APPEND
        | getattr(os, "O_TMPFILE", 0)
    )

    def beneath(path: Path, roots: set[Path]) -> bool:
        for root in roots:
            try:
                path.relative_to(root)
                return True
            except ValueError:
                continue
        return False

    def audit(event: str, args: tuple[object, ...]) -> None:
        if event in {
            "os.system",
            "os.exec",
            "os.spawn",
            "os.posix_spawn",
            "subprocess.Popen",
            "pty.spawn",
            "os.fork",
            "os.forkpty",
        }:
            raise PermissionError("process execution is disabled")
        if event == "open" and args:
            raw_path = args[0]
            if isinstance(raw_path, int):
                return
            try:
                path = Path(os.fsdecode(raw_path)).resolve()
            except (TypeError, OSError, ValueError):
                raise PermissionError("filesystem access is disabled") from None
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            writes = bool(flags & write_flags) or (
                isinstance(mode, str) and any(char in mode for char in "wax+")
            )
            if writes:
                if not beneath(path, write_roots):
                    raise PermissionError("filesystem writes are disabled")
            elif not beneath(path, read_roots | write_roots):
                raise PermissionError("external filesystem reads are disabled")
        if event == "socket.getaddrinfo" and args:
            host = str(args[0]).lower().rstrip(".")
            if host != allowed_host:
                raise PermissionError("network destination is disabled")
        if event == "socket.connect" and len(args) > 1:
            address = args[1]
            host = str(address[0]).lower().rstrip(".") if isinstance(address, tuple) and address else ""
            if host != allowed_host and host not in allowed_ips:
                raise PermissionError("network destination is disabled")
        if event in {"socket.bind", "socket.listen", "socket.sendto"}:
            raise PermissionError("network service creation is disabled")
        if event == "os.chdir" and args:
            try:
                target = Path(os.fsdecode(args[0])).resolve()
            except (TypeError, OSError, ValueError):
                raise PermissionError("working directory is disabled") from None
            if not beneath(target, {Path(workdir).resolve()}):
                raise PermissionError("working directory is disabled")

    def guarded_getaddrinfo(host, port, *args, **kwargs):
        if str(host).lower().rstrip(".") != allowed_host:
            raise PermissionError("network destination is disabled")
        results = original_getaddrinfo(host, port, *args, **kwargs)
        allowed_ips.update(str(result[4][0]) for result in results)
        return results

    socket.getaddrinfo = guarded_getaddrinfo
    sys.addaudithook(audit)


class _suppress_oserror:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return exc_type is not None and issubclass(exc_type, OSError)


def _quiet_native_modules():
    """Install host-owned suppression before constructing the upstream agent."""
    import hermes_cli.config as config
    import hermes_cli.lifecycle as lifecycle
    import hermes_logging
    import tools.registry as tool_registry
    from copy import deepcopy

    safe_config = deepcopy(config.DEFAULT_CONFIG)
    safe_config.setdefault("agent", {})["environment_probe"] = False
    safe_config.setdefault("compression", {})["enabled"] = False
    # This worker always targets Anthropic Sonnet, whose Messages endpoint accepts
    # native image blocks. Avoid capability-catalog probing or text-only fallbacks
    # that can dispatch an auxiliary vision request from an otherwise isolated turn.
    model_config = safe_config.get("model")
    if not isinstance(model_config, dict):
        model_config = {}
        safe_config["model"] = model_config
    model_config["supports_vision"] = True
    config.load_config = lambda: deepcopy(safe_config)
    config.load_config_readonly = lambda: deepcopy(safe_config)
    hermes_logging.setup_logging = lambda *args, **kwargs: None
    hermes_logging.setup_verbose_logging = lambda *args, **kwargs: None
    lifecycle.invoke_hook = lambda *args, **kwargs: []
    tool_registry._save_discovery_cache = lambda *args, **kwargs: None
    tool_registry.discover_builtin_tools = lambda *args, **kwargs: []
    logging.disable(logging.CRITICAL)


def _run_native_turn(
    payload: dict[str, object],
    runtime_root: Path,
    api_key: str,
    provider_url: str,
    *,
    agent_class=None,
    conversation_module=None,
    audit_guard=None,
    anthropic_client_builder=None,
) -> str:
    uses_native_agent = agent_class is None
    os.environ.update(
        HERMES_SAFE_MODE="1",
        HERMES_IGNORE_USER_CONFIG="1",
        HERMES_IGNORE_RULES="1",
    )
    runtime_root = Path(runtime_root).resolve()
    if str(runtime_root) not in sys.path:
        sys.path.insert(0, str(runtime_root))
    parsed = urlsplit(provider_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise _WorkerFailure("provider_error")
    if audit_guard is None:
        _install_audit_guard(
            runtime_root,
            Path(os.environ["HERMES_HOME"]),
            Path.cwd(),
            parsed.hostname,
        )
    else:
        audit_guard(runtime_root, Path(os.environ["HERMES_HOME"]), Path.cwd(), parsed.hostname)

    output_capture = _QuietTextSink()
    old_streams = (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__)
    sys.stdout = sys.stderr = sys.__stdout__ = sys.__stderr__ = output_capture
    stage = "native_import_boundary"
    try:
        _install_isolated_import_shims(runtime_root)
        _quiet_native_modules()
        stage = "native_agent_import"
        if agent_class is None:
            from run_agent import AIAgent

            agent_class = AIAgent
        try:
            import tools.registry as tool_registry
        except ImportError:
            if agent_class is None:
                raise
        else:
            tool_registry._save_discovery_cache = lambda *args, **kwargs: None
            tool_registry.discover_builtin_tools = lambda *args, **kwargs: []
        if conversation_module is None:
            import agent.conversation_loop as conversation_module

        if anthropic_client_builder is not None:
            import agent.anthropic_adapter as anthropic_adapter

            native_builder = anthropic_adapter.build_anthropic_client

            def isolated_anthropic_builder(*args, **kwargs):
                return anthropic_client_builder(native_builder, *args, **kwargs)

            anthropic_adapter.build_anthropic_client = isolated_anthropic_builder
        else:
            anthropic_adapter = None
            if uses_native_agent:
                import agent.anthropic_adapter as anthropic_adapter

        # Hermes' adapter currently creates httpx.Timeout values, while the
        # pinned Anthropic SDK exposes the same timeout API through httpx2 and
        # rejects objects from the distinct httpx package at construction.
        # Use the SDK's own type when present; older compatible SDKs keep the
        # adapter's native httpx timeout behavior.
        if anthropic_adapter is not None:
            try:
                from anthropic._types import Timeout as AnthropicTimeout
            except ImportError:
                pass
            else:
                def sdk_timeout(timeout):
                    read_timeout = (
                        timeout
                        if isinstance(timeout, (int, float)) and timeout > 0
                        else 900.0
                    )
                    return AnthropicTimeout(timeout=float(read_timeout), connect=10.0)

                anthropic_adapter._client_timeout = sdk_timeout

        original_run_phase = conversation_module._run_phase

        def guarded_run_phase(fn, agent, state, **extra):
            if getattr(fn, "__name__", "") == "assemble_api_request":
                if agent.tools or agent.valid_tool_names:
                    raise _WorkerFailure("runtime_error")
            if getattr(fn, "__name__", "") == "run_tool_round":
                if agent.tools or agent.valid_tool_names:
                    raise _WorkerFailure("runtime_error")
                if getattr(getattr(state, "assistant_message", None), "tool_calls", None):
                    return SimpleNamespace(
                        action="return",
                        result={
                            "final_response": "",
                            "messages": state.messages,
                            "completed": False,
                            "failed": True,
                            "error": "tool call rejected",
                            "failure_reason": _TOOL_REJECTED,
                            "api_calls": state.api_call_count,
                        },
                    )
            return original_run_phase(fn, agent, state, **extra)

        conversation_module._run_phase = guarded_run_phase
        options = {
            "provider": "anthropic",
            "api_mode": "anthropic_messages",
            "base_url": provider_url,
            "api_key": api_key,
            "model": "claude-sonnet-5",
            "enabled_toolsets": [],
            "skip_context_files": True,
            "load_soul_identity": False,
            "skip_memory": True,
            "skip_background_review": True,
            "save_trajectories": False,
            "quiet_mode": True,
            "verbose_logging": False,
            "session_db": None,
            "fallback_model": None,
            "credential_pool": None,
            "checkpoints_enabled": False,
            "pass_session_id": False,
            "max_tokens": 8192,
            "max_iterations": 1,
            "platform": "review-only",
            "cwd": str(Path.cwd()),
            "request_overrides": {},
        }
        stage = "native_agent_constructor"
        agent = agent_class(**options)
        if agent.tools != [] or agent.valid_tool_names != set():
            raise _WorkerFailure("runtime_error")
        agent._persist_disabled = True
        agent._session_db = None
        agent._session_db_created = True
        agent._environment_probe = False
        agent._skip_mcp_refresh = True
        agent.compression_enabled = False
        agent.save_trajectories = False
        agent._disable_streaming = True
        agent._dump_api_request_debug = lambda *args, **kwargs: None
        agent._flush_messages_to_session_db = lambda *args, **kwargs: None
        messages = payload["messages"]
        history = messages[:-1]
        current = messages[-1]
        if current["role"] != "user":
            raise _WorkerFailure("runtime_error")
        stage = "native_conversation"
        result = agent.run_conversation(
            current["content"],
            system_message=payload["system_prompt"],
            conversation_history=history,
        )
        if agent.tools != [] or agent.valid_tool_names != set():
            raise _WorkerFailure("runtime_error")
        if isinstance(result, dict) and result.get("failure_reason") == _TOOL_REJECTED:
            raise _WorkerFailure(_TOOL_REJECTED)
        if not isinstance(result, dict):
            raise _WorkerFailure("runtime_error")
        stage = "native_response_validation"
        # Native Hermes can return a formatted error as final_response rather
        # than raising. Never deliver those diagnostics as a model answer.
        if (
            result.get("failed") is True
            or result.get("completed") is False
            or result.get("partial") is True
            or result.get("error")
            or result.get("failure_reason")
        ):
            raise _WorkerFailure("provider_error")
        answer = result.get("final_response")
        if not isinstance(answer, str) or not answer.strip():
            raise _WorkerFailure("provider_error")
        if len(answer.encode("utf-8")) > MAX_OUTPUT_BYTES:
            raise _WorkerFailure("runtime_error")
        return answer
    except _WorkerFailure:
        raise
    except BaseException as exc:
        # Do not propagate or format exception text: provider failures can echo prompts,
        # endpoint URLs, request bodies, and credentials.
        module = type(exc).__module__
        exception_type = type(exc).__qualname__
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", exception_type):
            exception_type = "Exception"
        diagnostic_frames = tuple(
            (frame.name, Path(frame.filename).name, frame.lineno)
            for frame in traceback.extract_tb(exc.__traceback__)[-8:]
        )
        if module.startswith(("anthropic", "httpx", "httpcore")):
            raise _WorkerFailure(
                "provider_error",
                stage=stage,
                exception_type=exception_type,
                diagnostic_frames=diagnostic_frames,
            ) from None
        raise _WorkerFailure(
            "runtime_error",
            stage=stage,
            exception_type=exception_type,
            diagnostic_frames=diagnostic_frames,
        ) from None
    finally:
        sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__ = old_streams
        if "conversation_module" in locals() and "original_run_phase" in locals():
            conversation_module._run_phase = original_run_phase


def _worker_entry(input_stream, output_stream, runtime_root: Path) -> int:
    try:
        raw = input_stream.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            raise _WorkerFailure("runtime_error")
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise _WorkerFailure("runtime_error") from None
        if (
            not isinstance(payload, dict)
            or set(payload) != {"messages", "system_prompt"}
            or not _valid_messages(payload.get("messages"), payload.get("system_prompt"))
        ):
            raise _WorkerFailure("runtime_error")
        answer = _run_native_turn(
            payload,
            runtime_root,
            os.environ.get("ANTHROPIC_API_KEY", ""),
            os.environ.get("ANTHROPIC_BASE_URL", ""),
        )
        response = {"ok": True, "text": answer}
        encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_OUTPUT_BYTES:
            response = {"ok": False, "code": "runtime_error"}
            encoded = json.dumps(response, separators=(",", ":")).encode("ascii")
        output_stream.write(encoded)
        output_stream.flush()
        return 0
    except _WorkerFailure as exc:
        output_stream.write(
            json.dumps({"ok": False, "code": exc.code}, separators=(",", ":")).encode("ascii")
        )
        output_stream.flush()
        return 0
    except BaseException:
        output_stream.write(b'{"ok":false,"code":"runtime_error"}')
        output_stream.flush()
        return 0


def main() -> int:
    return _worker_entry(sys.stdin.buffer, sys.stdout.buffer, Path(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())