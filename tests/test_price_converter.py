import unittest
from unittest.mock import AsyncMock, patch

from modules import price_converter as pc


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self, **_):
        return self.payload


class FakeKrakenSession:
    def __init__(self):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def get(self, url, *, params, **_):
        self.calls.append((url, params))
        if url.endswith("/Ticker"):
            return FakeResponse({
                "error": [],
                "result": {"XXBTZUSD": {"c": ["70000", "0.01"], "o": "65000"}},
            })
        return FakeResponse({
            "error": [],
            "result": {
                "XXBTZUSD": [
                    [1_700_000_000, "65000", "66000", "64000", "65500", "65000", "10", 100],
                    [1_700_003_600, "65500", "71000", "65000", "70000", "68000", "20", 200],
                ],
                "last": 1_700_007_200,
            },
        })


class PriceConverterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pc._PRICE_CACHE.clear()

    async def test_kraken_fallback_supplies_quote_and_chart_history(self):
        session = FakeKrakenSession()
        data = await pc._fetch_kraken_price(session, "btc", "BTC", "Bitcoin")

        self.assertEqual(data["source"], "Kraken")
        self.assertEqual(data["price"], 70000)
        self.assertAlmostEqual(data["change_24h_pct"], (70000 - 65000) / 65000 * 100)
        self.assertEqual(data["history"], [(1_700_000_000.0, 65500.0), (1_700_003_600.0, 70000.0)])
        self.assertEqual(len(session.calls), 2)

    async def test_unsupported_symbol_does_not_make_provider_requests(self):
        session = FakeKrakenSession()

        self.assertIsNone(await pc._fetch_kraken_price(session, "unknowncoin"))
        self.assertEqual(session.calls, [])

    async def test_coingecko_failure_uses_kraken_without_slow_same_provider_retry(self):
        sample = {
            "kind": "crypto",
            "source": "Kraken",
            "id": "ton",
            "symbol": "TON",
            "name": "Toncoin",
            "price": 1.25,
            "change_24h_pct": 2.0,
            "market_cap": None,
            "volume_24h": None,
            "vs": "usd",
            "history": [],
        }
        fake_session = FakeKrakenSession()
        with (
            patch.object(pc.aiohttp, "ClientSession", return_value=fake_session),
            patch.object(pc, "_resolve_crypto_id", new=AsyncMock(return_value=("the-open-network", "TON", "Toncoin"))),
            patch.object(pc, "_fetch_crypto_price", new=AsyncMock(return_value=None)) as cg_fetch,
            patch.object(pc, "_fetch_kraken_price", new=AsyncMock(return_value=sample)) as kraken_fetch,
        ):
            data = await pc.fetch_quote("ton", "usd")

        self.assertEqual(data, sample)
        cg_fetch.assert_awaited_once()
        kraken_fetch.assert_awaited_once()

    async def test_caption_names_the_actual_quote_provider(self):
        caption = pc.format_caption(2, "usd", {
            "kind": "crypto",
            "source": "Kraken",
            "symbol": "BTC",
            "name": "Bitcoin",
            "price": 10,
            "change_24h_pct": None,
            "vs": "usd",
            "history": [],
        })

        self.assertIn("powered by Kraken", caption)


if __name__ == "__main__":
    unittest.main()
