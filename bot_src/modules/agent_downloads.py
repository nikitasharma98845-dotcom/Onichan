"""Strict parsing and in-memory downloads for generated source-code bundles."""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass


# Parsing also supports bounded JSON escaping overhead. The runtime transport
# applies its own smaller response limit before this helper is ever called.
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_FILES = 8
MAX_FILE_BYTES = 128 * 1024
MAX_TOTAL_FILE_BYTES = 512 * 1024
MAX_SUMMARY_CHARS = 1600
MAX_PATH_LENGTH = 240
MAX_PATH_DEPTH = 8
MAX_SEGMENT_LENGTH = 64

_FENCED_JSON_RE = re.compile(
    r"\s*```json[ \t]*\r?\n([\s\S]*?)\r?\n```[ \t]*\s*",
    re.IGNORECASE,
)
_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
_SUPPORTED_EXTENSIONS = {
    ".bash", ".c", ".cc", ".cfg", ".conf", ".cpp", ".css", ".cs", ".cjs",
    ".go", ".graphql", ".gql", ".h", ".hpp", ".htm", ".html", ".ini",
    ".java", ".js", ".json", ".jsonc", ".jsx", ".kt", ".kts", ".less",
    ".md", ".mjs", ".php", ".py", ".rb", ".rs", ".rst", ".sass", ".scala",
    ".scss", ".sh", ".sql", ".swift", ".ts", ".tsx", ".txt", ".toml",
    ".vue", ".xml", ".yaml", ".yml", ".zsh", ".svelte",
}
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


class CodeOutputError(ValueError):
    """Raised when generated code output is invalid or unsafe to download."""


@dataclass(frozen=True)
class CodeFile:
    name: str
    content: str


@dataclass(frozen=True)
class CodeBundle:
    summary: str
    files: tuple[CodeFile, ...]


@dataclass(frozen=True)
class CodeDownload:
    filename: str
    data: bytes
    mime_type: str


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise CodeOutputError("JSON contains a duplicate object key.")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise CodeOutputError(f"JSON contains invalid constant {value}.")


def _validate_name(name: str) -> None:
    if type(name) is not str or not name:
        raise CodeOutputError("File names must be non-empty strings.")
    try:
        name.encode("ascii")
    except UnicodeEncodeError as exc:
        raise CodeOutputError("File names must contain only ASCII characters.") from exc

    if len(name) > MAX_PATH_LENGTH:
        raise CodeOutputError("File path is too long.")
    if name.startswith("/") or "\\" in name or ":" in name:
        raise CodeOutputError("File path must be a safe relative path.")

    segments = name.split("/")
    if len(segments) > MAX_PATH_DEPTH:
        raise CodeOutputError("File path has too many segments.")
    if any(not segment or segment in {".", ".."} for segment in segments):
        raise CodeOutputError("File path contains an unsafe traversal segment.")

    for segment in segments:
        if (
            len(segment) > MAX_SEGMENT_LENGTH
            or not _SEGMENT_RE.fullmatch(segment)
            or segment.startswith(".")
            or ".." in segment
            or segment.endswith(".")
        ):
            raise CodeOutputError("File path contains an unsafe segment.")
        reserved_stem = segment.split(".", 1)[0].upper()
        if reserved_stem in _WINDOWS_RESERVED_NAMES:
            raise CodeOutputError("File path contains a Windows reserved name.")

    if segments[-1].lower().startswith(".env"):
        raise CodeOutputError("Hidden .env files are not accepted.")
    extension = "." + segments[-1].rsplit(".", 1)[-1].lower() if "." in segments[-1] else ""
    if extension not in _SUPPORTED_EXTENSIONS:
        raise CodeOutputError("File extension is not supported.")


def _validate_bundle(bundle: CodeBundle, *, allow_empty: bool = False) -> tuple[CodeFile, ...]:
    if type(bundle) is not CodeBundle:
        raise CodeOutputError("Expected a CodeBundle.")
    if type(bundle.summary) is not str:
        raise CodeOutputError("Bundle summary must be a string.")
    if len(bundle.summary) > MAX_SUMMARY_CHARS:
        raise CodeOutputError("Bundle summary exceeds the allowed length.")
    minimum_files = 0 if allow_empty else 1
    if type(bundle.files) is not tuple or not minimum_files <= len(bundle.files) <= MAX_FILES:
        raise CodeOutputError(
            f"Bundle must contain between {minimum_files} and {MAX_FILES} files."
        )

    seen_names: set[str] = set()
    total_bytes = 0
    for code_file in bundle.files:
        if type(code_file) is not CodeFile:
            raise CodeOutputError("Bundle files must be CodeFile values.")
        _validate_name(code_file.name)
        name_key = code_file.name.casefold()
        if name_key in seen_names:
            raise CodeOutputError("Bundle contains duplicate file names.")
        seen_names.add(name_key)

        if type(code_file.content) is not str or not code_file.content:
            raise CodeOutputError("File contents must be non-empty strings.")
        try:
            content_bytes = code_file.content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise CodeOutputError("File contents must be valid UTF-8 text.") from exc
        if len(content_bytes) > MAX_FILE_BYTES:
            raise CodeOutputError("File contents exceed the per-file byte limit.")
        total_bytes += len(content_bytes)
        if total_bytes > MAX_TOTAL_FILE_BYTES:
            raise CodeOutputError("Bundle contents exceed the total byte limit.")

    return bundle.files


def parse_code_bundle(text: str, *, allow_empty: bool = False) -> CodeBundle:
    """Parse a bounded JSON code bundle, rejecting ambiguous or unsafe output."""
    if type(allow_empty) is not bool:
        raise CodeOutputError("allow_empty must be a boolean.")
    if type(text) is not str:
        raise CodeOutputError("Code output must be text.")
    try:
        raw_bytes = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise CodeOutputError("Code output must be valid UTF-8 text.") from exc
    if len(raw_bytes) > MAX_OUTPUT_BYTES:
        raise CodeOutputError("Code output exceeds the allowed byte limit.")

    match = _FENCED_JSON_RE.fullmatch(text)
    json_text = match.group(1) if match else text
    try:
        parsed = json.loads(
            json_text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except CodeOutputError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise CodeOutputError("Code output is not a complete valid JSON bundle.") from exc

    if type(parsed) is not dict or set(parsed) != {"summary", "files"}:
        raise CodeOutputError("Bundle JSON must contain only summary and files.")
    summary = parsed["summary"]
    files = parsed["files"]
    if type(summary) is not str:
        raise CodeOutputError("Bundle summary must be a string.")
    if len(summary) > MAX_SUMMARY_CHARS:
        raise CodeOutputError("Bundle summary exceeds the allowed length.")
    minimum_files = 0 if allow_empty else 1
    if type(files) is not list or not minimum_files <= len(files) <= MAX_FILES:
        raise CodeOutputError(
            f"Bundle must contain between {minimum_files} and {MAX_FILES} files."
        )

    code_files: list[CodeFile] = []
    for item in files:
        if type(item) is not dict or set(item) != {"name", "content"}:
            raise CodeOutputError("Each file must contain only name and content.")
        name = item["name"]
        content = item["content"]
        if type(name) is not str or type(content) is not str:
            raise CodeOutputError("File name and content must be strings.")
        code_files.append(CodeFile(name=name, content=content))

    bundle = CodeBundle(summary=summary, files=tuple(code_files))
    _validate_bundle(bundle, allow_empty=allow_empty)
    return bundle


def build_download(bundle: CodeBundle) -> CodeDownload:
    """Build a source-text or ZIP download entirely in memory."""
    files = _validate_bundle(bundle)
    if len(files) == 1:
        code_file = files[0]
        filename = code_file.name.rsplit("/", 1)[-1]
        return CodeDownload(
            filename=filename,
            data=code_file.content.encode("utf-8"),
            mime_type="text/plain",
        )

    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for code_file in files:
            archive.writestr(code_file.name, code_file.content.encode("utf-8"))
    return CodeDownload(
        filename="hermes-code.zip",
        data=output.getvalue(),
        mime_type="application/zip",
    )