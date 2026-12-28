# Changelog

## 0.3.0 - 2026-12-28

- Webhook presets: `webhook_preset` (`"generic"` by default, unchanged
  structured JSON) or `"telegram"` / `"feishu"` / `"dingtalk"` to send
  alerts as a plain-text message in that platform's bot format. Telegram
  also takes `webhook_chat_id`; the bot token stays in `webhook_url`.
- Config validation: unknown `webhook_preset` values are rejected, and the
  Telegram preset without `webhook_chat_id` is rejected with a clear error.

## 0.2.0 - 2026-12-21

- Mark-price mode: per-symbol `price_source` (`"last"` by default, or
  `"mark"` for the mark price OKX uses for TP/SL triggers), read from the
  public mark-price endpoint. Last/mark state is kept separate, and alerts
  report which price source fired.
- Config validation: unknown `price_source` values and duplicate
  symbol+source entries are rejected with a clear error.

## 0.1.0 - 2026-12-20

- Initial release.
- Level alerts (`price_below` / `price_above`) with fire-once and re-arm.
- Percentage-movement alerts with a resetting baseline.
- Per-symbol alert cooldown and persistent state file.
- Optional JSON webhook delivery.
- Demo mode with sample prices; zero dependencies (Python 3.10+ stdlib).
