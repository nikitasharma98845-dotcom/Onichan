"""Tests for the owner-only VPS reachability command; no external sockets."""

import socket
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot_src"))
from modules import vps_checker


class VpsCheckerParsingTests(unittest.TestCase):
    def test_command_and_document_caption_handlers_are_registered(self):
        class FakeApplication:
            def __init__(self):
                self.handlers = []

            def add_handler(self, handler, group=0):
                self.handlers.append((handler, group))

        application = FakeApplication()
        vps_checker.register_vps_handlers(application, owner_id=12345)
        self.assertEqual(len(application.handlers), 2)
        self.assertTrue(all(group == 0 for _, group in application.handlers))
        self.assertEqual(application.handlers[0][0].commands, {"vps"})

    def test_urls_private_hosts_duplicates_and_credentials_are_filtered(self):
        text = "\n".join((
            "# VPS inventory",
            "1.1.1.1",
            "1.1.1.1 # duplicate",
            "1.1.1.1:2222:root:do-not-return",
            "https://example.net/path",
            "www.example.org",
            "127.0.0.1",
            "not a host",
        ))
        targets, stats = vps_checker.parse_input(text)
        self.assertEqual(targets, [("1.1.1.1", 22), ("1.1.1.1", 2222)])
        self.assertEqual(stats["duplicates"], 1)
        self.assertEqual(stats["urls_removed"], 2)
        self.assertEqual(stats["private"], 1)
        self.assertEqual(stats["invalid"], 1)

    def test_domains_ports_and_bracketed_ipv6_are_supported(self):
        targets, _ = vps_checker.parse_input(
            "vps01.example\n[2001:4860:4860::8888]:2222\n"
        )
        self.assertEqual(
            targets,
            [("vps01.example", 22), ("2001:4860:4860::8888", 2222)],
        )

    def test_credentials_are_recognized_but_not_retained_or_echoed(self):
        targets, stats = vps_checker.parse_input(
            "1.1.1.1:22:root:p@ss/word?x:y#z\n"
        )
        self.assertEqual(targets, [("1.1.1.1", 22)])
        self.assertEqual(stats["credential_rows"], 1)
        self.assertNotIn("p@ss", repr((targets, stats)))

    def test_private_addresses_require_explicit_opt_in(self):
        public_only, stats = vps_checker.parse_input("127.0.0.1\n10.0.0.8")
        opted_in, _ = vps_checker.parse_input(
            "127.0.0.1\n10.0.0.8", allow_private=True
        )
        self.assertEqual(public_only, [])
        self.assertEqual(stats["private"], 2)
        self.assertEqual(
            opted_in, [("127.0.0.1", 22), ("10.0.0.8", 22)]
        )
        self.assertFalse(vps_checker._address_allowed("224.0.0.1", True))
        self.assertFalse(vps_checker._address_allowed("0.0.0.0", True))
        self.assertTrue(vps_checker._address_allowed("1.1.1.1", False))

    def test_ipv6_endpoints_are_formatted_unambiguously(self):
        self.assertEqual(
            vps_checker._format_endpoint("2001:4860:4860::8888", 2222),
            "[2001:4860:4860::8888]:2222",
        )

    def test_more_than_one_hundred_targets_is_rejected_by_parser(self):
        text = "\n".join(f"vps{i:03}.example" for i in range(101))
        targets, stats = vps_checker.parse_input(text)
        self.assertEqual(len(targets), 101)
        self.assertTrue(stats["limit_exceeded"])

    def test_options_reject_invalid_or_ambiguous_ports(self):
        self.assertEqual(
            vps_checker._parse_options(["2222", "private"]), (2222, True)
        )
        for args in (["0"], ["65536"], ["22", "80"], ["unknown"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                vps_checker._parse_options(args)


class VpsCheckerHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.payload = b"1.1.1.1:2222:root:never-return-this\n127.0.0.1\n"
        self.telegram_file = SimpleNamespace(
            download_as_bytearray=AsyncMock(
                return_value=bytearray(self.payload)
            )
        )
        self.document = SimpleNamespace(
            file_name="hosts.txt",
            file_size=len(self.payload),
            get_file=AsyncMock(return_value=self.telegram_file),
        )
        self.status = SimpleNamespace(edit_text=AsyncMock())
        self.message = SimpleNamespace(
            reply_to_message=SimpleNamespace(document=self.document),
            document=None,
            caption=None,
            reply_text=AsyncMock(return_value=self.status),
            reply_document=AsyncMock(),
        )
        self.update = SimpleNamespace(
            effective_user=SimpleNamespace(id=12345),
            effective_chat=SimpleNamespace(type="private"),
            effective_message=self.message,
        )
        self.context = SimpleNamespace(args=[])

    async def test_command_is_owner_only_and_private_chat_only(self):
        self.update.effective_user.id = 999
        await vps_checker.handle_vps(self.update, self.context, owner_id=12345)
        self.document.get_file.assert_not_awaited()
        self.message.reply_text.assert_not_awaited()

        self.update.effective_user.id = 12345
        self.update.effective_chat.type = "group"
        await vps_checker.handle_vps(self.update, self.context, owner_id=12345)
        self.document.get_file.assert_not_awaited()

    async def test_owner_reply_checks_targets_and_returns_only_active_endpoints(self):
        with patch.object(
            vps_checker,
            "run_checks",
            new=AsyncMock(return_value=([("1.1.1.1", 2222)], 0)),
        ) as check:
            await vps_checker.handle_vps(self.update, self.context, owner_id=12345)

        check.assert_awaited_once()
        self.assertEqual(
            check.await_args.args[0], [("1.1.1.1", 2222)]
        )
        output = self.message.reply_document.await_args.kwargs["document"]
        self.assertEqual(output.getvalue(), b"1.1.1.1:2222")
        self.assertNotIn(b"never-return-this", output.getvalue())
        self.assertIn(
            "Login credentials: not tested",
            self.status.edit_text.await_args.args[0],
        )
        self.assertEqual(
            self.message.reply_document.await_args.kwargs["filename"],
            "active_vps.txt",
        )
        self.assertFalse(vps_checker._active_scans)

    async def test_attached_file_caption_allows_explicit_private_option(self):
        self.payload = b"127.0.0.1\n"
        self.telegram_file.download_as_bytearray.return_value = bytearray(self.payload)
        self.document.file_size = len(self.payload)
        self.message.reply_to_message = None
        self.message.document = self.document
        self.message.caption = "/vps private"

        with patch.object(
            vps_checker,
            "run_checks",
            new=AsyncMock(return_value=([("127.0.0.1", 22)], 0)),
        ) as check:
            await vps_checker.handle_vps(self.update, self.context, owner_id=12345)

        self.assertTrue(check.await_args.args[1])

    async def test_target_limit_stops_before_any_network_check(self):
        self.payload = "\n".join(
            f"vps{i:03}.example" for i in range(101)
        ).encode()
        self.telegram_file.download_as_bytearray.return_value = bytearray(self.payload)
        self.document.file_size = len(self.payload)
        with patch.object(vps_checker, "run_checks", new=AsyncMock()) as check:
            await vps_checker.handle_vps(self.update, self.context, owner_id=12345)
        check.assert_not_awaited()
        self.message.reply_text.assert_awaited_once()
        self.assertIn("nothing was scanned", self.message.reply_text.await_args.args[0])

    async def test_unsupported_file_is_rejected_without_download(self):
        self.document.file_name = "hosts.csv"
        await vps_checker.handle_vps(self.update, self.context, owner_id=12345)
        self.document.get_file.assert_not_awaited()
        self.assertEqual(
            self.message.reply_text.await_args.args[0], "Please use a .txt file."
        )


class VpsCheckerNetworkGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_dns_results_are_blocked_before_connecting(self):
        class FakeLoop:
            async def getaddrinfo(self, *_args, **_kwargs):
                return [
                    (
                        socket.AF_INET,
                        socket.SOCK_STREAM,
                        socket.IPPROTO_TCP,
                        "",
                        ("10.0.0.25", 22),
                    )
                ]

        with (
            patch.object(
                vps_checker.asyncio, "get_running_loop", return_value=FakeLoop()
            ),
            patch.object(
                vps_checker.asyncio, "open_connection", new=AsyncMock()
            ) as connect,
        ):
            result = await vps_checker._check_target("owned.example", 22, False)

        self.assertEqual(result, (False, True))
        connect.assert_not_awaited()

    async def test_domain_connect_uses_the_filtered_resolved_ip(self):
        class FakeLoop:
            def time(self):
                return 0.0

            async def getaddrinfo(self, *_args, **_kwargs):
                return [
                    (
                        socket.AF_INET,
                        socket.SOCK_STREAM,
                        socket.IPPROTO_TCP,
                        "",
                        ("1.1.1.1", 22),
                    )
                ]

        reader = SimpleNamespace(readline=AsyncMock(return_value=b"SSH-2.0-OpenSSH\r\n"))
        writer = SimpleNamespace(close=lambda: None, wait_closed=AsyncMock())
        with (
            patch.object(
                vps_checker.asyncio, "get_running_loop", return_value=FakeLoop()
            ),
            patch.object(
                vps_checker.asyncio,
                "open_connection",
                new=AsyncMock(return_value=(reader, writer)),
            ) as connect,
        ):
            result = await vps_checker._check_target("owned.example", 22, False)

        self.assertEqual(result, (True, False))
        connect.assert_awaited_once_with("1.1.1.1", 22, family=socket.AF_INET)

    async def test_open_non_ssh_port_is_not_reported_active(self):
        class FakeLoop:
            async def getaddrinfo(self, *_args, **_kwargs):
                return [
                    (
                        socket.AF_INET,
                        socket.SOCK_STREAM,
                        socket.IPPROTO_TCP,
                        "",
                        ("1.1.1.1", 8080),
                    )
                ]

        reader = SimpleNamespace(readline=AsyncMock(return_value=b"HTTP/1.1 200 OK\r\n"))
        writer = SimpleNamespace(close=lambda: None, wait_closed=AsyncMock())
        with (
            patch.object(
                vps_checker.asyncio, "get_running_loop", return_value=FakeLoop()
            ),
            patch.object(
                vps_checker.asyncio,
                "open_connection",
                new=AsyncMock(return_value=(reader, writer)),
            ),
        ):
            result = await vps_checker._check_target("web.example", 8080, False)

        self.assertEqual(result, (False, False))


if __name__ == "__main__":
    unittest.main()
