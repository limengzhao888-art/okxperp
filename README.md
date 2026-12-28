# okx-perp-watch

Read-only price alerts for OKX perpetual swaps. No API key, no account, no
orders — it only reads OKX's public ticker endpoint and tells you when a
price crosses a level you set, or moves by a percentage you set.

Built for people who keep a limit order or a watch level on a perpetual
(including stock perpetuals like `AXTI-USDT-SWAP`) and want a quiet watcher
instead of staring at the app: it alerts once when your level is hit, stays
silent while price sits there, and re-arms when price leaves the zone.

## Features

- **Level alerts** — `price_below` / `price_above`, fired once per crossing
  with automatic re-arm, so no alert spam.
- **Movement alerts** — `pct_change` since the last alert (baseline resets
  when an alert fires).
- **Last or mark price** — per symbol, watch the last traded price
  (default) or the mark price OKX uses for TP/SL triggers
  (`"price_source": "mark"`).
- **Cooldown** — per-symbol minimum gap between alerts.
- **Webhook** — optional POST of alerts as JSON to any URL (chat bots,
  home automation, your own server), with built-in Telegram / Feishu /
  DingTalk bot presets (`"webhook_preset"`).
- **Zero dependencies** — Python 3.10+ standard library only.
- **Demo mode** — try it offline with sample prices.

> Monitoring only. This tool cannot trade and is not financial advice.
> By default prices are OKX's last traded price from the public API; set
> `"price_source": "mark"` per symbol to watch the mark price used for
> liquidation or TP/SL triggers instead. Either way, always confirm fills
> in your account before acting.

## Quick start

```bash
git clone https://github.com/limengzhao888-art/okxperp.git
cd okxperp
cp examples/config.example.json config.json   # edit levels to yours
python3 okx_perp_watch.py --config config.json            # check once
python3 okx_perp_watch.py --config config.json --interval 300   # poll every 5 min
```

Try it without network access:

```bash
python3 okx_perp_watch.py --config examples/config.example.json --demo
python3 okx_perp_watch.py --config examples/config.example.json --demo \
  --demo-prices BTC-USDT-SWAP=43900
```

## Config

```json
{
  "symbols": [
    { "inst_id": "BTC-USDT-SWAP", "price_below": 44000, "pct_change": 1.5 },
    { "inst_id": "AXTI-USDT-SWAP", "price_below": 38.5, "price_above": 44.0,
      "price_source": "mark" }
  ],
  "webhook_url": null,
  "webhook_preset": "generic",
  "state_file": ".okx-perp-watch-state.json",
  "cooldown_seconds": 3600
}
```

| Field | Meaning |
|---|---|
| `inst_id` | OKX instrument id, e.g. `BTC-USDT-SWAP` |
| `price_below` | alert when last price is at or below this level |
| `price_above` | alert when last price is at or above this level |
| `pct_change` | alert when price moved this many percent since the last alert |
| `price_source` | `last` (default) or `mark` — which public price to watch |
| `webhook_url` | optional URL that receives alerts as JSON POST |
| `webhook_preset` | `generic` (default, structured JSON), `telegram`, `feishu`, or `dingtalk` — chat-bot text format |
| `webhook_chat_id` | Telegram only: chat id your bot messages (required for the `telegram` preset) |
| `state_file` | where baselines / re-arm state are kept between runs |
| `cooldown_seconds` | minimum seconds between alerts for one symbol |

Each symbol needs at least one of `price_below`, `price_above`, `pct_change`.

### Webhook presets

With `"webhook_preset": "generic"` (the default) alerts are POSTed as one
structured JSON object. The chat presets send the same alerts as a single
plain-text message in each platform's bot format:

- **Telegram** — set `webhook_url` to
  `https://api.telegram.org/bot<your-bot-token>/sendMessage`,
  `"webhook_preset": "telegram"`, and `"webhook_chat_id"` to the chat your
  bot should message. Keep the token in your local config only.
- **Feishu** — set `webhook_url` to your custom bot's webhook URL and
  `"webhook_preset": "feishu"`.
- **DingTalk** — set `webhook_url` to your custom bot's webhook URL and
  `"webhook_preset": "dingtalk"`. (If your DingTalk bot uses keyword
  security, add the keyword rule to match the message text, which starts
  with `okx-perp-watch alert(s):`.)

Run it under cron for a check every 5 minutes:

```cron
*/5 * * * * cd /path/to/okx-perp-watch && python3 okx_perp_watch.py --config config.json >> watch.log 2>&1
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Roadmap

- [x] Telegram / Feishu / DingTalk webhook presets
- [x] Mark-price mode (in addition to last price)
- [ ] Funding-rate alerts
- [ ] Multiple configs / watchlists in one run

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## 中文说明

okx-perp-watch 是一个只读的价格盯盘提醒工具：不需要 API 密钥、不登录账号、
不会下单，只读取 OKX 公开行情，在价格跌破/涨破你设的价位、或相对上次提醒
变动达到你设的百分比时提醒你。同一价位只提醒一次，价格离开触发区后自动
重新武装，不会刷屏；提醒可以打印到控制台，也可以 POST 到你自己的 webhook，
或用内置预设发到 Telegram / 飞书 / 钉钉机器人（`webhook_preset`，
Telegram 还需填 `webhook_chat_id`）。

适合挂了限价单、设了观察价位（包括 AXTI 这类股票永续）又不想一直盯盘的人。

注意：默认行情是公开接口的最新成交价；给某个品种加
`"price_source": "mark"` 可改看标记价（OKX 止盈止损触发用的价格）。
是否成交请以账户记录为准。本工具不构成投资建议。

## License

[MIT](LICENSE)
