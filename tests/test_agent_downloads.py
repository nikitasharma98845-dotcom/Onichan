"""Focused tests for safe code-bundle parsing and in-memory downloads."""

import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot_src"))
from modules.agent_downloads import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_SUMMARY_CHARS,
    MAX_TOTAL_FILE_BYTES,
    CodeBundle,
    CodeFile,
    CodeOutputError,
    build_download,
    parse_code_bundle,
)


def bundle_json(summary="A small project.", files=None):
    if files is None:
        files = [{"name": "main.py", "content": "print('hello')\n"}]
    return json.dumps({"summary": summary, "files": files})


class AgentDownloadsTests(unittest.TestCase):
    def test_parses_plain_and_whole_fenced_json(self):
        raw = bundle_json()
        expected = parse_code_bundle(raw)
        self.assertEqual(expected.summary, "A small project.")
        self.assertEqual(expected.files, (CodeFile("main.py", "print('hello')\n"),))
        self.assertEqual(parse_code_bundle(f"```json\n{raw}\n```"), expected)

    def test_rejects_duplicate_keys_unknown_fields_wrong_types_and_truncation(self):
        invalid_outputs = (
            '{"summary":"a","summary":"b","files":[{"name":"x.py","content":"x"}]}',
            '{"summary":"a","files":[],"extra":true}',
            '{"summary":"a","files":[{"name":"x.py","content":"x","extra":true}]}',
            '{"summary":4,"files":[{"name":"x.py","content":"x"}]}',
            '{"summary":"a","files":[{"name":"x.py","content":4}]}',
            '{"summary":"a","files":[{"name":"x.py","content":"x"}]',
            "```json\n{}",
            '{"summary":NaN,"files":[{"name":"x.py","content":"x"}]}',
        )
        for text in invalid_outputs:
            with self.subTest(text=text):
                with self.assertRaises(CodeOutputError):
                    parse_code_bundle(text)

    def test_allow_empty_is_opt_in_and_empty_downloads_are_rejected(self):
        text = bundle_json(files=[])
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(text)
        empty_bundle = parse_code_bundle(text, allow_empty=True)
        self.assertEqual(empty_bundle.files, ())
        with self.assertRaises(CodeOutputError):
            build_download(empty_bundle)
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(text, allow_empty=1)

    def test_rejects_unsafe_paths_and_unsupported_extensions(self):
        bad_names = (
            "../main.py", "src/../main.py", "src/./main.py", "src//main.py",
            "/main.py", "C:\\main.py", "C:main.py", "src\\main.py",
            ".env", ".env.local", "src/.env", "src/.env.production",
            "CON.py", "src/NUL.txt", "aux.js", "folder/....py",
            "bad:name.py", "bad name.py", "café.py", "main.exe",
            "a" * 65 + ".py", "a/" * 8 + "main.py",
        )
        for name in bad_names:
            with self.subTest(name=name):
                with self.assertRaises(CodeOutputError):
                    parse_code_bundle(bundle_json(files=[{"name": name, "content": "x"}]))

    def test_rejects_case_insensitive_duplicate_names_and_empty_content(self):
        for files in (
            [{"name": "Src/Main.py", "content": "x"}, {"name": "src/main.PY", "content": "y"}],
            [{"name": "main.py", "content": ""}],
        ):
            with self.subTest(files=files):
                with self.assertRaises(CodeOutputError):
                    parse_code_bundle(bundle_json(files=files))

    def test_file_count_summary_and_byte_bounds(self):
        valid_files = [
            {"name": f"file{number}.txt", "content": "x"}
            for number in range(MAX_FILES)
        ]
        self.assertEqual(len(parse_code_bundle(bundle_json(files=valid_files)).files), MAX_FILES)
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(bundle_json(files=valid_files + [{"name": "extra.txt", "content": "x"}]))

        self.assertEqual(
            len(parse_code_bundle(bundle_json(summary="s" * MAX_SUMMARY_CHARS)).summary),
            MAX_SUMMARY_CHARS,
        )
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(bundle_json(summary="s" * (MAX_SUMMARY_CHARS + 1)))

        exact_file = "x" * MAX_FILE_BYTES
        self.assertEqual(
            len(parse_code_bundle(bundle_json(files=[{"name": "large.txt", "content": exact_file}])).files[0].content),
            MAX_FILE_BYTES,
        )
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(
                bundle_json(files=[{"name": "large.txt", "content": exact_file + "x"}])
            )

        total_files = [
            {"name": f"part{number}.txt", "content": "x" * (MAX_TOTAL_FILE_BYTES // 4)}
            for number in range(4)
        ]
        self.assertEqual(len(parse_code_bundle(bundle_json(files=total_files)).files), 4)
        total_files[-1]["content"] += "x"
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(bundle_json(files=total_files))

    def test_rejects_oversized_output_and_invalid_top_level(self):
        with self.assertRaises(CodeOutputError):
            parse_code_bundle(" " * (2 * 1024 * 1024 + 1))
        for text in ("[]", '"string"', "null", "", "prefix " + bundle_json()):
            with self.subTest(text=text[:20]):
                with self.assertRaises(CodeOutputError):
                    parse_code_bundle(text)

    def test_single_file_download_preserves_source_text(self):
        source = "print('not executed')\n# keep exact UTF-8: café\n"
        bundle = CodeBundle("one file", (CodeFile("src/main.py", source),))
        download = build_download(bundle)
        self.assertEqual(download.filename, "main.py")
        self.assertEqual(download.mime_type, "text/plain")
        self.assertEqual(download.data, source.encode("utf-8"))

    def test_multiple_files_are_written_to_an_in_memory_zip(self):
        files = (
            CodeFile("src/main.py", "print('safe')\n"),
            CodeFile("README.md", "# Generated text\n"),
        )
        download = build_download(CodeBundle("two files", files))
        self.assertEqual(download.filename, "hermes-code.zip")
        self.assertEqual(download.mime_type, "application/zip")
        with zipfile.ZipFile(io.BytesIO(download.data)) as archive:
            self.assertEqual(set(archive.namelist()), {"src/main.py", "README.md"})
            self.assertEqual(archive.read("src/main.py"), b"print('safe')\n")
            self.assertEqual(archive.read("README.md"), b"# Generated text\n")

    def test_build_download_defensively_revalidates(self):
        invalid = CodeBundle("bundle", (CodeFile("../escape.py", "x"),))
        with self.assertRaises(CodeOutputError):
            build_download(invalid)


if __name__ == "__main__":
    unittest.main()