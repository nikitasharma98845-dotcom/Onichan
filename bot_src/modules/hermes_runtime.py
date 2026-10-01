"""Isolated generation-only adapter for the pinned Hermes Agent runtime."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

MODEL = "claude-sonnet-5"
MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 256 * 1024
REQUEST_TIMEOUT_SECONDS = 150

SOURCE_COMMIT = "e8c97320ac8691d4de92af49f98459f9ef9ddb08"
SOURCE_MANIFEST_SHA256 = "4f3604747ddf142d309a8a8a68002215358b159c5abb715cfc3cd77d235bf9be"
SOURCE_ROOT = Path(__file__).resolve().parents[2] / "runtime" / "hermes"
MANIFEST_NAME = ".source-manifest.json"

_ACTIVE_PROCESSES: set[asyncio.subprocess.Process] = set()
_CLEANUP_TASKS: set[asyncio.Task] = set()
_SHUTTING_DOWN = False
_RUNTIME_GENERATION = 0
_B64_RE = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")


class HermesRuntimeError(Exception):
    """Base class for safe Hermes adapter failures."""


class HermesUnavailableError(HermesRuntimeError):
    """Raised when the pinned source or its managed provider credentials are absent."""


class HermesResponseError(HermesRuntimeError):
    """Raised when the isolated worker fails or returns an invalid response."""


def _managed_provider() -> tuple[str, str]:
    """Return only the integration-managed Anthropic endpoint and key."""
    key = os.environ.get("AI_INTEGRATIONS_ANTHROPIC_API_KEY", "").strip()
    base_url = os.environ.get("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", "").strip()
    if not key or not base_url:
        raise HermesUnavailableError("Hermes provider credentials are unavailable.")
    try:
        parsed = urlsplit(base_url)
        if (
            # This value comes only from the managed integration, never model
            # input. Replit's local provider proxy may legitimately use HTTP.
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError
        _ = parsed.port
    except (TypeError, ValueError):
        raise HermesUnavailableError("Hermes provider endpoint is unavailable.") from None
    return base_url.rstrip("/"), key


def _verify_source() -> bool:
    try:
        manifest_path = SOURCE_ROOT / MANIFEST_NAME
        import hashlib

        if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != SOURCE_MANIFEST_SHA256:
            return False
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return False
        if (
            manifest.get("commit") != SOURCE_COMMIT
            or manifest.get("archive_sha256")
            != "64f49146525ad21e63e4a9b0cf3418a35ead2173989a94c7b5e1304078625cf9"
            or not (SOURCE_ROOT / "LICENSE").is_file()
            or not (SOURCE_ROOT / "run_agent.py").is_file()
        ):
            return False
        expected = manifest.get("files")
        if not isinstance(expected, dict) or not expected:
            return False
        expected_paths = set(expected)
        actual_paths = {
            p.relative_to(SOURCE_ROOT).as_posix()
            for p in SOURCE_ROOT.rglob("*")
            if p.is_file() and p.name != MANIFEST_NAME
        }
        if expected_paths != actual_paths:
            return False
        for relative, digest in expected.items():
            if (
                not isinstance(relative, str)
                or relative.startswith("/")
                or ".." in Path(relative).parts
                or not isinstance(digest, str)
            ):
                return False
            if hashlib.sha256((SOURCE_ROOT / relative).read_bytes()).hexdigest() != digest:
                return False
        return True
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def ensure_runtime_available() -> None:
    """Check integrity of the provisioned source and managed provider, without importing it."""
    if not _verify_source():
        raise HermesUnavailableError("Pinned Hermes runtime source is unavailable.")
    _managed_provider()


def _validate_content(content: object) -> object:
    if isinstance(content, str):
        return content
    if not isinstance(content, list) or not content or len(content) > 256:
        raise HermesResponseError("Invalid Hermes request schema.")
    result: list[dict[str, object]] = []
    for block in content:
        if not isinstance(block, dict):
            raise HermesResponseError("Invalid Hermes request schema.")
        if block.get("type") == "text" and set(block) == {"type", "text"} and isinstance(block["text"], str):
            result.append({"type": "text", "text": block["text"]})
            continue
        if block.get("type") == "image_url" and set(block) == {"type", "image_url"}:
            image = block["image_url"]
            if not isinstance(image, dict) or set(image) != {"url"} or not isinstance(image["url"], str):
                raise HermesResponseError("Invalid Hermes request schema.")
            url = image["url"]
            if not url.startswith("data:image/jpeg;base64,"):
                raise HermesResponseError("Invalid Hermes image input.")
            encoded = url.partition(",")[2]
            if len(encoded) > 2 * 1024 * 1024 or not _B64_RE.fullmatch(encoded):
                raise HermesResponseError("Invalid Hermes image input.")
            try:
                decoded = base64.b64decode(encoded, validate=True)
            except (ValueError, base64.binascii.Error):
                raise HermesResponseError("Invalid Hermes image input.") from None
            if not decoded or len(decoded) > 2 * 1024 * 1024 or not decoded.startswith(b"\xff\xd8\xff"):
                raise HermesResponseError("Invalid Hermes image input.")
            result.append({"type": "image_url", "image_url": {"url": url}})
            continue
        raise HermesResponseError("Invalid Hermes request schema.")
    return result


def _validate_request(messages: object, system_prompt: object) -> dict[str, object]:
    if (
        not isinstance(messages, list)
        or not messages
        or len(messages) > 128
        or not isinstance(system_prompt, str)
    ):
        raise HermesResponseError("Invalid Hermes request schema.")
    safe_messages: list[dict[str, object]] = []
    for message in messages:
        if (
            not isinstance(message, dict)
            or set(message) != {"role", "content"}
            or message.get("role") not in {"user", "assistant"}
        ):
            raise HermesResponseError("Invalid Hermes request schema.")
        content = _validate_content(message["content"])
        if message["role"] == "assistant" and not isinstance(content, str):
            raise HermesResponseError("Invalid Hermes request schema.")
        safe_messages.append({"role": message["role"], "content": content})
    if not any(item["role"] == "user" for item in safe_messages):
        raise HermesResponseError("Invalid Hermes request schema.")
    payload = {"messages": safe_messages, "system_prompt": system_prompt}
    try:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, UnicodeError):
        raise HermesResponseError("Invalid Hermes request schema.") from None
    if len(encoded) > MAX_INPUT_BYTES:
        raise HermesResponseError("Hermes request exceeds the input limit.")
    return payload


def _child_environment(home: str, cwd: str, provider_url: str, api_key: str) -> dict[str, str]:
    allowed = {
        "LD_LIBRARY_PATH",
        "LANG",
        "LC_ALL",
        "TZ",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "SYSTEMROOT",
        "WINDIR",
    }
    env = {key: os.environ[key] for key in allowed if os.environ.get(key)}
    env.update(
        HOME=home,
        HERMES_HOME=os.path.join(home, ".hermes"),
        XDG_CONFIG_HOME=os.path.join(home, ".config"),
        XDG_CACHE_HOME=os.path.join(home, ".cache"),
        TMPDIR=cwd,
        TMP=cwd,
        TEMP=cwd,
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        HERMES_SAFE_MODE="1",
        HERMES_IGNORE_USER_CONFIG="1",
        HERMES_IGNORE_RULES="1",
        ANTHROPIC_API_KEY=api_key,
        ANTHROPIC_BASE_URL=provider_url,
    )
    return env


async def _terminate_and_reap(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), timeout=1.0)
        except asyncio.TimeoutError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is None:
            continue
        try:
            stream.close()
        except (AttributeError, OSError, RuntimeError):
            pass
        wait_closed = getattr(stream, "wait_closed", None)
        if callable(wait_closed):
            try:
                await wait_closed()
            except (AttributeError, OSError, RuntimeError):
                pass


async def _drain_stderr(stream: asyncio.StreamReader) -> None:
    while await stream.read(8192):
        pass


async def _read_bounded_stdout(stream: asyncio.StreamReader) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        # StreamReader.read(n) may return fewer than n bytes before EOF. Keep
        # reading until EOF, but never retain more than the configured limit.
        chunk = await stream.read(min(8192, MAX_OUTPUT_BYTES + 1 - total))
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > MAX_OUTPUT_BYTES:
            raise HermesResponseError("Hermes response exceeds the output limit.")
        chunks.append(chunk)


async def _run_worker(payload: dict[str, object], provider_url: str, api_key: str) -> str:
    if _SHUTTING_DOWN:
        raise HermesRuntimeError("Hermes runtime is shutting down.")
    generation = _RUNTIME_GENERATION
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_INPUT_BYTES:
        raise HermesResponseError("Hermes request exceeds the input limit.")
    with tempfile.TemporaryDirectory(prefix="hermes-generation-") as isolated:
        home = os.path.join(isolated, "home")
        cwd = os.path.join(isolated, "work")
        os.makedirs(home, mode=0o700)
        os.makedirs(cwd, mode=0o700)
        env = _child_environment(home, cwd, provider_url, api_key)
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-B",
                str(Path(__file__).with_name("hermes_worker.py")),
                str(SOURCE_ROOT),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
        except (OSError, asyncio.SubprocessError):
            raise HermesResponseError("Hermes worker could not be started.") from None
        _ACTIVE_PROCESSES.add(process)
        try:
            if _SHUTTING_DOWN or generation != _RUNTIME_GENERATION:
                raise HermesRuntimeError("Hermes runtime is shutting down.")
            assert process.stdin and process.stdout and process.stderr
            stderr_task = asyncio.create_task(_drain_stderr(process.stderr))
            stdout_task = asyncio.create_task(_read_bounded_stdout(process.stdout))

            async def communicate() -> bytes:
                process.stdin.write(encoded)
                await process.stdin.drain()
                process.stdin.close()
                await process.stdin.wait_closed()
                stdout, _, _ = await asyncio.gather(
                    stdout_task,
                    process.wait(),
                    stderr_task,
                )
                return stdout

            try:
                raw_output = await asyncio.wait_for(
                    communicate(),
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                raise HermesResponseError("Hermes request timed out.") from None
            if process.returncode != 0:
                raise HermesResponseError("Hermes worker failed.")
            try:
                response = json.loads(raw_output)
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise HermesResponseError("Hermes worker returned an invalid response.") from None
            if not isinstance(response, dict) or response.get("ok") is not True:
                code = response.get("code") if isinstance(response, dict) else None
                if code == "tool_call_rejected":
                    raise HermesResponseError("Hermes rejected an unexpected tool call.")
                if code == "provider_error":
                    raise HermesResponseError("Hermes provider request failed.")
                if code == "runtime_error":
                    raise HermesResponseError("Hermes generation failed.")
                raise HermesResponseError("Hermes worker returned an invalid response.")
            text = response.get("text")
            if not isinstance(text, str) or not text.strip():
                raise HermesResponseError("Hermes worker returned no text response.")
            if len(text.encode("utf-8")) > MAX_OUTPUT_BYTES:
                raise HermesResponseError("Hermes response exceeds the output limit.")
            return text
        except asyncio.CancelledError:
            cleanup = asyncio.create_task(_terminate_and_reap(process))
            _CLEANUP_TASKS.add(cleanup)
            cleanup.add_done_callback(_CLEANUP_TASKS.discard)
            try:
                await asyncio.shield(cleanup)
            finally:
                raise
        except HermesRuntimeError:
            await _terminate_and_reap(process)
            raise
        except (OSError, asyncio.SubprocessError, BrokenPipeError):
            await _terminate_and_reap(process)
            raise HermesResponseError("Hermes worker could not be started.") from None
        except BaseException:
            await _terminate_and_reap(process)
            raise HermesResponseError("Hermes worker failed.") from None
        finally:
            _ACTIVE_PROCESSES.discard(process)


async def generate(messages: list[dict], system_prompt: str) -> str:
    """Generate one response with a fresh, restricted Hermes worker process."""
    ensure_runtime_available()
    payload = _validate_request(messages, system_prompt)
    provider_url, api_key = _managed_provider()
    return await _run_worker(payload, provider_url, api_key)


async def close_runtime() -> None:
    """Terminate and reap every in-flight generation subprocess."""
    global _RUNTIME_GENERATION, _SHUTTING_DOWN
    _RUNTIME_GENERATION += 1
    _SHUTTING_DOWN = True
    processes = tuple(_ACTIVE_PROCESSES)
    await asyncio.gather(*(_terminate_and_reap(p) for p in processes), return_exceptions=True)
    tasks = tuple(_CLEANUP_TASKS)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _SHUTTING_DOWN = False
