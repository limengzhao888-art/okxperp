import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from okx_perp_watch import (
    Alert,
    Config,
    Watch,
    build_webhook_payload,
    check_once,
    evaluate,
    load_config,
    parse_demo_prices,
    parse_mark_price,
    parse_ticker,
)


class ParseTickerTest(unittest.TestCase):
    def test_extracts_last_price(self):
        payload = {"code": "0", "data": [{"instId": "BTC-USDT-SWAP", "last": "47085.4"}]}
        self.assertEqual(parse_ticker(payload, "BTC-USDT-SWAP"), 47085.4)

    def test_raises_on_error_code(self):
        with self.assertRaises(ValueError):
            parse_ticker({"code": "51001", "msg": "bad instId"}, "NOPE")

    def test_raises_on_empty_data(self):
        with self.assertRaises(ValueError):
            parse_ticker({"code": "0", "data": []}, "BTC-USDT-SWAP")


class ParseMarkPriceTest(unittest.TestCase):
    def test_extracts_mark_price(self):
        payload = {"code": "0", "data": [{"instId": "AXTI-USDT-SWAP", "markPx": "40.64"}]}
        self.assertEqual(parse_mark_price(payload, "AXTI-USDT-SWAP"), 40.64)

    def test_raises_on_empty_data(self):
        with self.assertRaises(ValueError):
            parse_mark_price({"code": "0", "data": []}, "AXTI-USDT-SWAP")


class EvaluateTest(unittest.TestCase):
    def test_price_below_fires_once_until_rearmed(self):
        watches = [Watch("BTC-USDT-SWAP", price_below=44000)]
        state = {}
        alerts = evaluate(watches, {"BTC-USDT-SWAP": 43900}, state, now=1000)
        self.assertEqual([a.kind for a in alerts], ["price_below"])
        # Still below the level: no repeat alert.
        alerts = evaluate(watches, {"BTC-USDT-SWAP": 43800}, state, now=5000)
        self.assertEqual(alerts, [])
        # Price recovers above the level, then drops again: fires again.
        evaluate(watches, {"BTC-USDT-SWAP": 45000}, state, now=9000)
        alerts = evaluate(watches, {"BTC-USDT-SWAP": 43950}, state, now=13000)
        self.assertEqual([a.kind for a in alerts], ["price_below"])

    def test_price_above(self):
        watches = [Watch("AXTI-USDT-SWAP", price_above=44)]
        alerts = evaluate(watches, {"AXTI-USDT-SWAP": 44.2}, {}, now=1000)
        self.assertEqual([a.kind for a in alerts], ["price_above"])

    def test_pct_change_uses_and_resets_baseline(self):
        watches = [Watch("BTC-USDT-SWAP", pct_change=1.5)]
        state = {}
        # First sighting only sets the baseline.
        self.assertEqual(evaluate(watches, {"BTC-USDT-SWAP": 47000}, state, now=0), [])
        # +1.06% is below the threshold.
        self.assertEqual(
            evaluate(watches, {"BTC-USDT-SWAP": 47500}, state, now=4000), []
        )
        # +1.7% from baseline fires and resets the baseline.
        alerts = evaluate(watches, {"BTC-USDT-SWAP": 47800}, state, now=8000)
        self.assertEqual([a.kind for a in alerts], ["pct_change"])
        self.assertEqual(state["symbols"]["BTC-USDT-SWAP"]["baseline"], 47800)

    def test_cooldown_suppresses_repeat_alerts(self):
        watches = [Watch("BTC-USDT-SWAP", price_below=44000, pct_change=1.0)]
        state = {}
        evaluate(watches, {"BTC-USDT-SWAP": 47000}, state, now=0)
        alerts = evaluate(
            watches, {"BTC-USDT-SWAP": 43900}, state, now=100, cooldown_seconds=3600
        )
        self.assertTrue(alerts)
        # A second trigger inside the cooldown window is suppressed.
        evaluate(watches, {"BTC-USDT-SWAP": 45000}, state, now=200)
        alerts = evaluate(
            watches, {"BTC-USDT-SWAP": 43900}, state, now=300, cooldown_seconds=3600
        )
        self.assertEqual(alerts, [])


class PriceSourceTest(unittest.TestCase):
    def test_mark_and_last_state_are_separate(self):
        watches = [
            Watch("BTC-USDT-SWAP", pct_change=1.0),
            Watch("BTC-USDT-SWAP", pct_change=1.0, price_source="mark"),
        ]
        state = {}
        prices = {"BTC-USDT-SWAP#last": 47000, "BTC-USDT-SWAP#mark": 46000}
        self.assertEqual(evaluate(watches, prices, state, now=0), [])
        # Only the mark price moves past the threshold.
        prices = {"BTC-USDT-SWAP#last": 47000, "BTC-USDT-SWAP#mark": 46500}
        alerts = evaluate(watches, prices, state, now=4000)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].price_source, "mark")
        self.assertIn("BTC-USDT-SWAP#mark", state["symbols"])

    def test_mark_level_alert_reports_source(self):
        watches = [Watch("AXTI-USDT-SWAP", price_below=38.5, price_source="mark")]
        alerts = evaluate(watches, {"AXTI-USDT-SWAP": 38.0}, {}, now=1000)
        self.assertEqual(alerts[0].to_dict()["price_source"], "mark")


class ConfigTest(unittest.TestCase):
    def write_config(self, payload):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        )
        json.dump(payload, handle)
        handle.close()
        return handle.name

    def test_loads_valid_config(self):
        path = self.write_config(
            {"symbols": [{"inst_id": "BTC-USDT-SWAP", "price_below": 44000}]}
        )
        config = load_config(path)
        self.assertEqual(config.watches[0].inst_id, "BTC-USDT-SWAP")
        self.assertEqual(config.watches[0].price_below, 44000)

    def test_rejects_symbol_without_rules(self):
        path = self.write_config({"symbols": [{"inst_id": "BTC-USDT-SWAP"}]})
        with self.assertRaises(ValueError):
            load_config(path)

    def test_loads_price_source_and_defaults_to_last(self):
        path = self.write_config(
            {"symbols": [
                {"inst_id": "BTC-USDT-SWAP", "price_below": 44000},
                {"inst_id": "AXTI-USDT-SWAP", "price_below": 38.5,
                 "price_source": "mark"},
            ]}
        )
        config = load_config(path)
        self.assertEqual(config.watches[0].price_source, "last")
        self.assertEqual(config.watches[1].price_source, "mark")

    def test_rejects_unknown_price_source(self):
        path = self.write_config(
            {"symbols": [{"inst_id": "BTC-USDT-SWAP", "price_below": 44000,
                          "price_source": "index"}]}
        )
        with self.assertRaises(ValueError):
            load_config(path)

    def test_rejects_duplicate_symbol_and_source(self):
        path = self.write_config(
            {"symbols": [
                {"inst_id": "BTC-USDT-SWAP", "price_below": 44000},
                {"inst_id": "BTC-USDT-SWAP", "price_above": 48000},
            ]}
        )
        with self.assertRaises(ValueError):
            load_config(path)

    def test_rejects_empty_symbols(self):
        path = self.write_config({"symbols": []})
        with self.assertRaises(ValueError):
            load_config(path)

    def test_webhook_preset_defaults_to_generic(self):
        path = self.write_config(
            {"symbols": [{"inst_id": "BTC-USDT-SWAP", "price_below": 44000}]}
        )
        config = load_config(path)
        self.assertEqual(config.webhook_preset, "generic")
        self.assertIsNone(config.webhook_chat_id)

    def test_rejects_unknown_webhook_preset(self):
        path = self.write_config(
            {
                "symbols": [{"inst_id": "BTC-USDT-SWAP", "price_below": 44000}],
                "webhook_preset": "slack",
            }
        )
        with self.assertRaises(ValueError):
            load_config(path)

    def test_telegram_preset_requires_chat_id(self):
        base = {"symbols": [{"inst_id": "BTC-USDT-SWAP", "price_below": 44000}]}
        with self.assertRaises(ValueError):
            load_config(self.write_config({**base, "webhook_preset": "telegram"}))
        config = load_config(
            self.write_config(
                {**base, "webhook_preset": "telegram", "webhook_chat_id": 12345}
            )
        )
        self.assertEqual(config.webhook_chat_id, 12345)


class WebhookPayloadTest(unittest.TestCase):
    def setUp(self):
        self.alerts = [
            Alert(
                "AXTI-USDT-SWAP",
                "price_below",
                38.0,
                "AXTI-USDT-SWAP 38.0 <= level 38.5 (mark price)",
                price_source="mark",
            )
        ]

    def test_generic_payload_keeps_structured_format(self):
        payload = build_webhook_payload(self.alerts)
        self.assertEqual(payload["source"], "okx-perp-watch")
        self.assertEqual(payload["alerts"][0]["kind"], "price_below")
        self.assertEqual(payload["alerts"][0]["price_source"], "mark")

    def test_telegram_payload(self):
        payload = build_webhook_payload(
            self.alerts, preset="telegram", chat_id=12345
        )
        self.assertEqual(payload["chat_id"], 12345)
        self.assertIn("AXTI-USDT-SWAP 38.0 <= level 38.5", payload["text"])
        with self.assertRaises(ValueError):
            build_webhook_payload(self.alerts, preset="telegram")

    def test_feishu_payload(self):
        payload = build_webhook_payload(self.alerts, preset="feishu")
        self.assertEqual(payload["msg_type"], "text")
        self.assertIn("AXTI-USDT-SWAP", payload["content"]["text"])

    def test_dingtalk_payload(self):
        payload = build_webhook_payload(self.alerts, preset="dingtalk")
        self.assertEqual(payload["msgtype"], "text")
        self.assertIn("AXTI-USDT-SWAP", payload["text"]["content"])

    def test_unknown_preset_rejected(self):
        with self.assertRaises(ValueError):
            build_webhook_payload(self.alerts, preset="slack")


class DemoTest(unittest.TestCase):
    def test_demo_check_once(self):
        config = Config(watches=[Watch("BTC-USDT-SWAP", price_below=48000)])
        prices, alerts = check_once(config, {}, demo=True)
        self.assertIn("BTC-USDT-SWAP", prices)
        self.assertEqual([a.kind for a in alerts], ["price_below"])

    def test_parse_demo_prices(self):
        self.assertEqual(
            parse_demo_prices("BTC-USDT-SWAP=44000, ETH-USDT-SWAP=3000"),
            {"BTC-USDT-SWAP": 44000.0, "ETH-USDT-SWAP": 3000.0},
        )


if __name__ == "__main__":
    unittest.main()
