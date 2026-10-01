from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from bot_src.modules import hermes_runtime, hermes_worker


def _jpeg_url() -> str:
    return "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xfffixture").decode("ascii")


def _messages() -> list[dict]:
    return [
        {"role": "user", "content": [{"type": "text", "text": "describe"}, {
            "type": "image_url", "image_url": {"url": _jpeg_url()},
        }]},
    ]


def test_source_and_provider_availability_are_checked_without_hermes_import(monkeypatch, tmp_path):
    monkeypatch.setattr(hermes_runtime, "SOURCE_ROOT", tmp_path / "missing")
    monkeypatch.delenv("AI_INTEGRATIONS_ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", raising=False)
    with pytest.raises(hermes_runtime.HermesUnavailableError, match="source"):
        hermes_runtime.ensure_runtime_available()
    assert "run_agent" not in sys.modules


def test_provider_presence_endpoint_and_source_errors(monkeypatch, tmp_path):
    source = tmp_path / "hermes"
    source.mkdir()
    monkeypatch.setattr(hermes_runtime, "SOURCE_ROOT", source)
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_API_KEY", "managed-key")
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", "ftp://unsafe.test")
    with pytest.raises(hermes_runtime.HermesUnavailableError, match="endpoint"):
        hermes_runtime._managed_provider()
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", "https://proxy.example/v1")
    with pytest.raises(hermes_runtime.HermesUnavailableError, match="source"):
        hermes_runtime.ensure_runtime_available()


def test_managed_local_http_proxy_remains_supported(monkeypatch):
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_API_KEY", "managed-key")
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", "http://localhost:1106/anthropic")
    endpoint, key = hermes_runtime._managed_provider()
    assert endpoint == "http://localhost:1106/anthropic"
    assert key == "managed-key"


def test_source_integrity_manifest_authenticates_every_selected_file(monkeypatch, tmp_path):
    source = tmp_path / "hermes"
    source.mkdir()
    (source / "LICENSE").write_text("MIT")
    (source / "run_agent.py").write_text("# pinned")
    files = {
        name: hashlib.sha256((source / name).read_bytes()).hexdigest()
        for name in ("LICENSE", "run_agent.py")
    }
    manifest = {
        "commit": hermes_runtime.SOURCE_COMMIT,
        "archive_sha256": "64f49146525ad21e63e4a9b0cf3418a35ead2173989a94c7b5e1304078625cf9",
        "files": files,
    }
    manifest_path = source / hermes_runtime.MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest))
    monkeypatch.setattr(
        hermes_runtime,
        "SOURCE_MANIFEST_SHA256",
        hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    )
    monkeypatch.setattr(hermes_runtime, "SOURCE_ROOT", source)
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_API_KEY", "managed-key")
    monkeypatch.setenv("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", "https://proxy.example/v1")
    assert hermes_runtime._verify_source()
    (source / "run_agent.py").write_text("# modified")
    assert not hermes_runtime._verify_source()


def _setup_script_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "setup-hermes-runtime.py"
    spec = importlib.util.spec_from_file_location("setup_hermes_runtime", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_provisioner_selects_only_runtime_files_and_rejects_links(
    monkeypatch, tmp_path
):
    provisioner = _setup_script_module()
    assert provisioner._selected(("LICENSE",))
    assert provisioner._selected(("run_agent.py",))
    assert provisioner._selected(("gateway", "session_context.py"))
    assert not provisioner._selected(("gateway", "platforms", "telegram.py"))
    assert not provisioner._selected(("docs", "index.md"))
    assert not provisioner._selected(("tests", "test_runtime.py"))

    archive_path = tmp_path / "source.tar.gz"
    prefix = f"hermes-agent-{provisioner.COMMIT}"
    with tarfile.open(archive_path, "w:gz") as archive:
        for relative, content in (
            ("LICENSE", b"MIT"),
            ("run_agent.py", b"# runtime"),
            ("docs/index.md", b"excluded"),
        ):
            info = tarfile.TarInfo(f"{prefix}/{relative}")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
        link = tarfile.TarInfo(f"{prefix}/run_agent_link.py")
        link.type = tarfile.SYMTYPE
        link.linkname = "run_agent.py"
        archive.addfile(link)
    staging = tmp_path / "staging"
    staging.mkdir()
    with pytest.raises(RuntimeError, match="unsupported entry"):
        provisioner._extract(archive_path, staging)

    valid_archive = tmp_path / "valid-source.tar.gz"
    with tarfile.open(valid_archive, "w:gz") as archive:
        for relative, content in (
            ("LICENSE", b"MIT"),
            ("run_agent.py", b"# runtime"),
            ("docs/index.md", b"excluded"),
        ):
            info = tarfile.TarInfo(f"{prefix}/{relative}")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    valid_staging = tmp_path / "valid-staging"
    valid_staging.mkdir()
    provisioner._extract(valid_archive, valid_staging)
    generated_manifest = valid_staging / provisioner.MANIFEST_NAME
    monkeypatch.setattr(
        provisioner,
        "MANIFEST_SHA256",
        hashlib.sha256(generated_manifest.read_bytes()).hexdigest(),
    )
    assert provisioner._matches_manifest(valid_staging)
    (valid_staging / "run_agent.py").write_text("# tampered")
    assert not provisioner._matches_manifest(valid_staging)



@pytest.mark.parametrize(
    "messages, system_prompt, error",
    [
        ([{"role": "system", "content": "ignored"}], "system", "schema"),
        ([{"role": "user", "content": "x", "tool_calls": []}], "system", "schema"),
        ([{"role": "user", "content": [{"type": "image_url", "image_url": {
            "url": "https://remote.example/image.jpg",
        }}]}], "system", "image"),
        ([{"role": "user", "content": [{"type": "image_url", "image_url": {
            "url": "data:image/png;base64,AA==",
        }}]}], "system", "image"),
    ],
)
def test_input_validation_rejects_roles_fields_and_remote_or_non_jpeg_images(messages, system_prompt, error):
    with pytest.raises(hermes_runtime.HermesResponseError, match=error):
        hermes_runtime._validate_request(messages, system_prompt)


def test_input_validation_enforces_serialized_byte_limit():
    with pytest.raises(hermes_runtime.HermesResponseError, match="input limit"):
        hermes_runtime._validate_request(
            [{"role": "user", "content": "x" * hermes_runtime.MAX_INPUT_BYTES}],
            "",
        )


class _FakeStdin:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, data):
        self.data.extend(data)

    async def drain(self):
        return None

    def close(self):
        self.closed = True

    async def wait_closed(self):
        return None


class _FakeProcess:
    def __init__(self, output: bytes | None):
        self.stdin = _FakeStdin()
        self.stdout = asyncio.StreamReader()
        self.stderr = asyncio.StreamReader()
        self.returncode = None
        self.terminated = False
        self.killed = False
        self.waiting = asyncio.Event()
        if output is not None:
            self.returncode = 0
            self.waiting.set()
            self.stdout.feed_data(output)
            self.stdout.feed_eof()
            self.stderr.feed_data(b"provider secret and raw prompt must never surface")
            self.stderr.feed_eof()

    async def wait(self):
        await self.waiting.wait()
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15
        self.waiting.set()
        self.stdout.feed_eof()
        self.stderr.feed_eof()

    def kill(self):
        self.killed = True
        self.returncode = -9
        self.waiting.set()
        self.stdout.feed_eof()
        self.stderr.feed_eof()


async def _fake_create_process(output: bytes | None, capture: dict):
    process = _FakeProcess(output)

    async def create(*args, **kwargs):
        capture["args"] = args
        capture["kwargs"] = kwargs
        capture["process"] = process
        return process

    return create


def test_worker_receives_only_bounded_request_and_managed_provider_env(monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(hermes_runtime, "ensure_runtime_available", lambda: None)
        monkeypatch.setattr(
            hermes_runtime, "_managed_provider", lambda: ("https://managed.example/v1", "sensitive-key")
        )
        monkeypatch.setenv("BOT_TOKEN", "do-not-forward")
        monkeypatch.setenv("OWNER_ID", "do-not-forward")
        monkeypatch.setenv("SESSION_SECRET", "do-not-forward")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "do-not-forward")
        capture: dict = {}
        response = json.dumps({"ok": True, "text": "safe result"}).encode()
        fake_create = await _fake_create_process(response, capture)
        monkeypatch.setattr(hermes_runtime.asyncio, "create_subprocess_exec", fake_create)
        text = await hermes_runtime.generate(_messages(), "system prompt")
        assert text == "safe result"
        args = capture["args"]
        kwargs = capture["kwargs"]
        assert args[1:3] == ("-I", "-B")
        assert kwargs["env"]["ANTHROPIC_API_KEY"] == "sensitive-key"
        assert kwargs["env"]["ANTHROPIC_BASE_URL"] == "https://managed.example/v1"
        assert kwargs["env"]["HERMES_SAFE_MODE"] == "1"
        assert "PATH" not in kwargs["env"]
        for forbidden in ("BOT_TOKEN", "OWNER_ID", "SESSION_SECRET", "AWS_SECRET_ACCESS_KEY"):
            assert forbidden not in kwargs["env"]
        request = json.loads(capture["process"].stdin.data)
        assert request["messages"][0]["content"][1]["image_url"]["url"].startswith(
            "data:image/jpeg;base64,"
        )
        assert not Path(kwargs["cwd"]).exists()
        assert capture["process"].stdin.closed

    asyncio.run(run())


def test_worker_output_limit_and_nonzero_exit_are_sanitized(monkeypatch):
    async def run():
        monkeypatch.setattr(hermes_runtime, "_SHUTTING_DOWN", False)
        long_capture: dict = {}
        response = b"x" * (hermes_runtime.MAX_OUTPUT_BYTES + 1)
        monkeypatch.setattr(
            hermes_runtime.asyncio,
            "create_subprocess_exec",
            await _fake_create_process(response, long_capture),
        )
        with pytest.raises(hermes_runtime.HermesResponseError, match="output limit"):
            await hermes_runtime._run_worker(
                {"messages": _messages(), "system_prompt": "s"},
                "https://managed.example",
                "secret",
            )
        assert long_capture["process"].returncode == 0

        bad_capture: dict = {}
        bad = await _fake_create_process(b'{"ok":false,"code":"provider_error"}', bad_capture)
        original = await bad()
        original.returncode = 2

        async def failed_create(*args, **kwargs):
            bad_capture["kwargs"] = kwargs
            bad_capture["process"] = original
            return original

        monkeypatch.setattr(hermes_runtime.asyncio, "create_subprocess_exec", failed_create)
        with pytest.raises(hermes_runtime.HermesResponseError) as error:
            await hermes_runtime._run_worker(
                {"messages": _messages(), "system_prompt": "private prompt"},
                "https://managed.example",
                "secret",
            )
        assert str(error.value) == "Hermes worker failed."
        assert "secret" not in str(error.value)
        assert "private prompt" not in str(error.value)

    asyncio.run(run())


def test_bounded_stdout_reads_delayed_pipe_fragments_to_eof():
    async def run():
        fixture = (
            "import os,time;"
            "os.write(1,b'{\"ok\":');"
            "time.sleep(0.02);"
            "os.write(1,b'true,\"text\":\"safe\"}')"
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-c",
            fixture,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert process.stdout is not None
        try:
            output = await asyncio.wait_for(
                hermes_runtime._read_bounded_stdout(process.stdout),
                timeout=5,
            )
            assert await asyncio.wait_for(process.wait(), timeout=5) == 0
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        assert json.loads(output) == {"ok": True, "text": "safe"}

    asyncio.run(run())


def test_bounded_stdout_rejects_cumulative_pipe_output_over_limit():
    async def run():
        prefix = b'{"ok":true,"text":"'
        suffix = b'"}'
        fixture = (
            "import os\n"
            f"data={prefix!r}+b'x'*{hermes_runtime.MAX_OUTPUT_BYTES + 1}+{suffix!r}\n"
            "offset=0\n"
            "while offset<len(data):\n"
            " offset+=os.write(1,data[offset:])\n"
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-c",
            fixture,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert process.stdout is not None
        try:
            with pytest.raises(hermes_runtime.HermesResponseError, match="output limit"):
                await asyncio.wait_for(
                    hermes_runtime._read_bounded_stdout(process.stdout),
                    timeout=5,
                )
            assert await asyncio.wait_for(process.wait(), timeout=5) == 0
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    asyncio.run(run())


def test_timeout_terminates_reaps_and_cleans_private_directory(monkeypatch):
    async def run():
        monkeypatch.setattr(hermes_runtime, "REQUEST_TIMEOUT_SECONDS", 0.01)
        capture: dict = {}
        monkeypatch.setattr(
            hermes_runtime.asyncio,
            "create_subprocess_exec",
            await _fake_create_process(None, capture),
        )
        with pytest.raises(hermes_runtime.HermesResponseError, match="timed out"):
            await hermes_runtime._run_worker(
                {"messages": _messages(), "system_prompt": "s"},
                "https://managed.example",
                "secret",
            )
        assert capture["process"].terminated
        assert not Path(capture["kwargs"]["cwd"]).exists()

    asyncio.run(run())


def test_cancel_terminates_reaps_and_cleans_private_directory(monkeypatch):
    async def run():
        capture: dict = {}
        monkeypatch.setattr(
            hermes_runtime.asyncio,
            "create_subprocess_exec",
            await _fake_create_process(None, capture),
        )
        task = asyncio.create_task(
            hermes_runtime._run_worker(
                {"messages": _messages(), "system_prompt": "s"},
                "https://managed.example",
                "secret",
            )
        )
        while "process" not in capture:
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert capture["process"].terminated
        assert not Path(capture["kwargs"]["cwd"]).exists()

    asyncio.run(run())


def test_shutdown_cancels_active_workers(monkeypatch):
    async def run():
        capture: dict = {}
        monkeypatch.setattr(
            hermes_runtime.asyncio,
            "create_subprocess_exec",
            await _fake_create_process(None, capture),
        )
        task = asyncio.create_task(
            hermes_runtime._run_worker(
                {"messages": _messages(), "system_prompt": "s"},
                "https://managed.example",
                "secret",
            )
        )
        while "process" not in capture:
            await asyncio.sleep(0)
        await hermes_runtime.close_runtime()
        await asyncio.gather(task, return_exceptions=True)
        assert capture["process"].terminated
        assert not Path(capture["kwargs"]["cwd"]).exists()

    asyncio.run(run())


def test_native_wiring_uses_upstream_agent_and_fails_closed_on_tool_calls(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    source_root = tmp_path / "source"
    source_root.mkdir()
    calls: dict = {}

    class FakeAgent:
        def __init__(self, **kwargs):
            calls["options"] = kwargs
            self.tools = []
            self.valid_tool_names = set()
            self.dispatched = False

        def run_conversation(self, user_message, *, system_message, conversation_history):
            assert self._persist_disabled is True
            assert self._session_db is None
            assert self.save_trajectories is False
            assert callable(self._dump_api_request_debug)
            assert callable(self._flush_messages_to_session_db)
            calls["user_message"] = user_message
            calls["system_message"] = system_message
            calls["history"] = conversation_history
            calls["agent"] = self
            if user_message == "force-tools":
                self.tools = [{}]
                return calls["conversation_module"]._run_phase(
                    SimpleNamespace(__name__="assemble_api_request"), self, None
                )
            state = SimpleNamespace(
                assistant_message=SimpleNamespace(tool_calls=[object()]),
                messages=[{"role": "assistant", "content": ""}],
                api_call_count=1,
            )
            result = calls["conversation_module"]._run_phase(
                SimpleNamespace(__name__="run_tool_round"), self, state
            )
            if result.action == "return":
                return result.result
            self.dispatched = True
            return {"final_response": "unexpected"}

    conversation = SimpleNamespace(_run_phase=lambda *args, **kwargs: None)
    original_run_phase = conversation._run_phase
    calls["conversation_module"] = conversation
    monkeypatch.setattr(hermes_worker, "_quiet_native_modules", lambda: None)
    with pytest.raises(hermes_worker._WorkerFailure) as error:
        hermes_worker._run_native_turn(
            {"messages": _messages(), "system_prompt": "system words"},
            source_root,
            "managed-key",
            "https://managed.example/v1",
            agent_class=FakeAgent,
            conversation_module=conversation,
            audit_guard=lambda *args: None,
        )
    assert error.value.code == "tool_call_rejected"
    assert calls["options"]["provider"] == "anthropic"
    assert calls["options"]["api_mode"] == "anthropic_messages"
    assert calls["options"]["model"] == "claude-sonnet-5"
    assert calls["options"]["enabled_toolsets"] == []
    for flag in (
        "skip_context_files",
        "skip_memory",
        "skip_background_review",
        "quiet_mode",
    ):
        assert calls["options"][flag] is True
    assert calls["options"]["save_trajectories"] is False
    assert calls["options"]["session_db"] is None
    assert calls["options"]["fallback_model"] is None
    assert "temperature" not in calls["options"]
    assert calls["user_message"][1]["type"] == "image_url"
    assert calls["system_message"] == "system words"
    assert calls["agent"].dispatched is False
    assert calls["conversation_module"]._run_phase is original_run_phase

    with pytest.raises(hermes_worker._WorkerFailure) as unexpected_tools:
        hermes_worker._run_native_turn(
            {"messages": [{"role": "user", "content": "force-tools"}], "system_prompt": ""},
            source_root,
            "managed-key",
            "https://managed.example/v1",
            agent_class=FakeAgent,
            conversation_module=conversation,
            audit_guard=lambda *args: None,
        )
    assert unexpected_tools.value.code == "runtime_error"
    assert calls["agent"].dispatched is False
    assert conversation._run_phase is original_run_phase


@pytest.mark.parametrize("flags", [
    {"failed": True},
    {"completed": False},
    {"partial": True},
    {"error": "private-provider-detail"},
    {"failure_reason": "content_policy_blocked"},
])
def test_native_failure_result_never_becomes_an_answer(monkeypatch, tmp_path, flags):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(hermes_worker, "_quiet_native_modules", lambda: None)

    class FailedAgent:
        def __init__(self, **kwargs):
            self.tools = []
            self.valid_tool_names = set()

        def run_conversation(self, *args, **kwargs):
            return {
                "final_response": "PRIVATE PROVIDER REQUEST AND RESPONSE",
                **flags,
            }

    with pytest.raises(hermes_worker._WorkerFailure) as failure:
        hermes_worker._run_native_turn(
            {"messages": [{"role": "user", "content": "safe"}], "system_prompt": ""},
            tmp_path,
            "managed-key",
            "https://managed.example/v1",
            agent_class=FailedAgent,
            conversation_module=SimpleNamespace(_run_phase=lambda *args, **kwargs: None),
            audit_guard=lambda *args: None,
        )
    assert failure.value.code == "provider_error"
    assert "PRIVATE" not in str(failure.value)
    assert "private-provider-detail" not in str(failure.value)


def test_native_agent_converts_text_and_image_with_fake_anthropic_response(tmp_path):
    worker_path = Path(hermes_worker.__file__).resolve()
    runtime_root = Path(__file__).resolve().parents[1] / "runtime" / "hermes"
    fixture = r"""
import base64
import importlib.util
import json
import os
import sys
from pathlib import Path

worker_path, runtime_root, sandbox = map(Path, sys.argv[1:4])
home, work = sandbox / "home", sandbox / "work"
home.mkdir()
work.mkdir()
os.environ.update(
    HOME=str(home),
    HERMES_HOME=str(home / ".hermes"),
    HERMES_SAFE_MODE="1",
    HERMES_IGNORE_USER_CONFIG="1",
    HERMES_IGNORE_RULES="1",
    PYTHONDONTWRITEBYTECODE="1",
)
for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(name, None)
os.chdir(work)
spec = importlib.util.spec_from_file_location("isolated_hermes_worker", worker_path)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
captured = {"builds": 0, "calls": 0}
image_bytes = b"\xff\xd8\xfffixture"
image_data = base64.b64encode(image_bytes).decode("ascii")

def install_no_network_guard(*args):
    def audit(event, event_args):
        if event.startswith("socket."):
            raise PermissionError("network disabled in integration fixture")
    sys.addaudithook(audit)

try:
    import anthropic

    def fake_sdk_create(self, **kwargs):
        captured["calls"] += 1
        captured["request"] = kwargs
        return anthropic.types.Message.model_validate({
            "id": "msg_fake",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5",
            "content": [{"type": "text", "text": "def answer(): return 42"}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 8, "output_tokens": 5},
        })

    def fake_sdk_builder(native_builder, *args, **kwargs):
        captured["builds"] += 1
        client = native_builder(*args, **kwargs)
        type(client.messages).create = fake_sdk_create
        return client

    result = worker._run_native_turn(
        {
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "Read image and return a Python function."},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64," + image_data,
                        },
                    },
                ],
            }],
            "system_prompt": "Return Python code only.",
        },
        runtime_root,
        "synthetic-test-key",
        "http://proxy.invalid/anthropic",
        audit_guard=install_no_network_guard,
        anthropic_client_builder=fake_sdk_builder,
    )
    request = captured.get("request", {})
    messages = request.get("messages", [])
    blocks = messages[0].get("content", []) if messages else []
    image_blocks = [block for block in blocks if block.get("type") == "image"]
    text_blocks = [block for block in blocks if block.get("type") == "text"]
    image_source = image_blocks[0].get("source", {}) if image_blocks else {}
    checks = {
        "answer": result == "def answer(): return 42",
        "native_client_built": captured["builds"] >= 1,
        "one_sdk_call": captured["calls"] == 1,
        "model": request.get("model") == "claude-sonnet-5",
        "no_tools": "tools" not in request,
        "no_temperature": "temperature" not in request,
        "text_converted": len(text_blocks) == 1
            and text_blocks[0].get("text") == "Read image and return a Python function.",
        "image_converted": len(image_blocks) == 1
            and image_source.get("type") == "base64"
            and image_source.get("media_type") == "image/jpeg"
            and image_source.get("data") == image_data,
    }
    print(json.dumps(checks, separators=(",", ":")))
except worker._WorkerFailure as error:
    print(json.dumps({
        "worker_failure": error.code,
        "stage": error.stage,
        "exception_type": error.exception_type,
    }, separators=(",", ":")))
except BaseException as error:
    print(json.dumps({
        "test_failure": type(error).__qualname__,
    }, separators=(",", ":")))
"""
    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            fixture,
            str(worker_path),
            str(runtime_root),
            str(tmp_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0
    assert json.loads(completed.stdout) == {
        "answer": True,
        "native_client_built": True,
        "one_sdk_call": True,
        "model": True,
        "no_tools": True,
        "no_temperature": True,
        "text_converted": True,
        "image_converted": True,
    }
    # Even trusted test imports must not change the authenticated source tree.
    assert hermes_runtime._verify_source()


def test_native_logging_and_lifecycle_hooks_are_suppressed(monkeypatch):
    monkeypatch.setattr(hermes_worker.logging, "disable", lambda *args, **kwargs: None)
    config = ModuleType("hermes_cli.config")
    config.DEFAULT_CONFIG = {
        "agent": {"environment_probe": True},
        "compression": {"enabled": True},
        "model": {},
    }
    config.load_config = lambda: {"unexpected": True}
    config.load_config_readonly = lambda: {"unexpected": True}
    lifecycle = ModuleType("hermes_cli.lifecycle")
    lifecycle.invoke_hook = lambda *args, **kwargs: "not suppressed"
    hermes_logging = ModuleType("hermes_logging")
    hermes_logging.setup_logging = lambda *args, **kwargs: "file logging"
    hermes_logging.setup_verbose_logging = lambda *args, **kwargs: "verbose logging"
    tools_package = ModuleType("tools")
    tools_package.__path__ = []
    tool_registry = ModuleType("tools.registry")
    tool_registry._save_discovery_cache = lambda *args, **kwargs: "cache write"
    tool_registry.discover_builtin_tools = lambda *args, **kwargs: ["unexpected tool"]
    package = ModuleType("hermes_cli")
    package.__path__ = []
    monkeypatch.setitem(sys.modules, "hermes_cli", package)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", config)
    monkeypatch.setitem(sys.modules, "hermes_cli.lifecycle", lifecycle)
    monkeypatch.setitem(sys.modules, "hermes_logging", hermes_logging)
    monkeypatch.setitem(sys.modules, "tools", tools_package)
    monkeypatch.setitem(sys.modules, "tools.registry", tool_registry)
    hermes_worker._quiet_native_modules()
    assert config.load_config()["agent"]["environment_probe"] is False
    assert config.load_config_readonly()["compression"]["enabled"] is False
    assert config.load_config()["model"]["supports_vision"] is True
    assert lifecycle.invoke_hook("on_session_start") == []
    assert hermes_logging.setup_logging() is None
    assert hermes_logging.setup_verbose_logging() is None
    assert tool_registry._save_discovery_cache() is None
    assert tool_registry.discover_builtin_tools() == []


def test_worker_protocol_limits_and_sanitizes_provider_errors(monkeypatch):
    class BoundedInput(io.BytesIO):
        pass

    output = io.BytesIO()
    code = hermes_worker._worker_entry(
        BoundedInput(b"not-json"),
        output,
        Path("/unused"),
    )
    assert code == 0
    assert json.loads(output.getvalue()) == {"ok": False, "code": "runtime_error"}


def test_worker_audit_guard_allows_provider_resolution_only_and_denies_file_process_network(
    tmp_path,
):
    source_root = tmp_path / "source"
    home = tmp_path / "home"
    workdir = tmp_path / "work"
    for directory in (source_root, home, workdir):
        directory.mkdir()
    external = tmp_path / "outside.txt"
    external.write_text("outside")
    worker_path = Path(hermes_worker.__file__).resolve()
    script = """
import importlib.util, json, os, socket, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("isolated_worker", sys.argv[1])
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
worker.socket.getaddrinfo = lambda host, port, *args, **kwargs: [
    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.51.100.7", port))
]
worker._install_audit_guard(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), "proxy.test")
resolved = socket.getaddrinfo("proxy.test", 443)
checks = [len(resolved) == 1]
for action in (
    lambda: socket.getaddrinfo("untrusted.test", 443),
    lambda: Path(sys.argv[5]).read_text(),
    lambda: os.system("true"),
):
    try:
        action()
    except PermissionError:
        checks.append(True)
    else:
        checks.append(False)
class FakeSocket:
    def connect(self, address):
        sys.audit("socket.connect", self, address)
sock = FakeSocket()
sock.connect(("198.51.100.7", 443))
checks.append(True)
try:
    sock.connect(("198.51.100.8", 443))
except PermissionError:
    checks.append(True)
else:
    checks.append(False)
sys.stdout.write(json.dumps(checks))
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(worker_path),
            str(source_root),
            str(home),
            str(workdir),
            str(external),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert json.loads(result.stdout) == [True, True, True, True, True, True]


def test_cancelled_worker_cleanup_task_is_reaped(monkeypatch):
    async def run():
        capture: dict = {}
        monkeypatch.setattr(
            hermes_runtime.asyncio,
            "create_subprocess_exec",
            await _fake_create_process(None, capture),
        )
        task = asyncio.create_task(
            hermes_runtime._run_worker(
                {"messages": _messages(), "system_prompt": "s"},
                "https://managed.example",
                "secret",
            )
        )
        while "process" not in capture:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.gather(*hermes_runtime._CLEANUP_TASKS, return_exceptions=True)
        assert capture["process"].returncode is not None

    asyncio.run(run())