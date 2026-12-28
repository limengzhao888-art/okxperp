#!/usr/bin/env python3
"""okx-perp-watch: read-only price alerts for OKX perpetual swaps.

Watches public OKX tickers (no API key, no account, never places orders) and
alerts when a price crosses a level you set, or moves by a percentage you set
since the last alert. Alerts go to the console and, optionally, to a webhook.

This tool is for monitoring only. It is not financial advice and it cannot
trade: it only reads OKX's public market-data endpoint.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

__version__ = "0.3.0"

OKX_TICKER_URL = "https://www.okx.com/api/v5/market/ticker?instId={inst_id}"
OKX_MARK_PRICE_URL = (
    "https://www.okx.com/api/v5/public/mark-price?instType=SWAP&instId={inst_id}"
)
PRICE_SOURCES = ("last", "mark")
WEBHOOK_PRESETS = ("generic", "telegram", "feishu", "dingtalk")
# OKX's public endpoint rejects requests without a browser-like User-Agent.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 okx-perp-watch/"
    + __version__
)

DEMO_PRICES = {
    "BTC-USDT-SWAP": 47085.4,
    "ETH-USDT-SWAP": 3120.5,
    "AXTI-USDT-SWAP": 41.24,
}


@dataclass
class Watch:
    inst_id: str
    price_below: float | None = None
    price_above: float | None = None
    pct_change: float | None = None
    # "last" = last traded price; "mark" = mark price (the price OKX uses
    # for TP/SL triggers and liquidation checks).
    price_source: str = "last"


@dataclass
class Alert:
    inst_id: str
    kind: str  # "price_below" | "price_above" | "pct_change"
    price: float
    detail: str
    price_source: str = "last"

    def to_dict(self) -> dict:
        return {
            "inst_id": self.inst_id,
            "kind": self.kind,
            "price": self.price,
            "detail": self.detail,
            "price_source": self.price_source,
        }


@dataclass
class Config:
    watches: list[Watch]
    webhook_url: str | None = None
    # "generic" posts the structured JSON payload; the chat presets format
    # the same alerts as a plain-text message for that platform's bot API.
    webhook_preset: str = "generic"
    # Telegram only: the chat the bot should message. The bot token stays
    # in webhook_url (https://api.telegram.org/bot<token>/sendMessage).
    webhook_chat_id: str | int | None = None
    state_file: str = ".okx-perp-watch-state.json"
    cooldown_seconds: int = 3600


def load_config(path: str | Path) -> Config:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    watches = []
    seen: set[tuple[str, str]] = set()
    for item in raw.get("symbols", []):
        inst_id = item.get("inst_id")
        if not inst_id:
            raise ValueError("each symbol needs an inst_id, e.g. BTC-USDT-SWAP")
        price_source = item.get("price_source", "last")
        if price_source not in PRICE_SOURCES:
            raise ValueError(
                f"{inst_id}: price_source must be one of {PRICE_SOURCES}, "
                f"got {price_source!r}"
            )
        if (inst_id, price_source) in seen:
            raise ValueError(f"{inst_id}: duplicate symbol with price_source={price_source}")
        seen.add((inst_id, price_source))
        watch = Watch(
            inst_id=inst_id,
            price_below=item.get("price_below"),
            price_above=item.get("price_above"),
            pct_change=item.get("pct_change"),
            price_source=price_source,
        )
        if (
            watch.price_below is None
            and watch.price_above is None
            and watch.pct_change is None
        ):
            raise ValueError(
                f"{inst_id}: set at least one of price_below, price_above, pct_change"
            )
        watches.append(watch)
    if not watches:
        raise ValueError("config has no symbols to watch")
    webhook_preset = raw.get("webhook_preset", "generic")
    if webhook_preset not in WEBHOOK_PRESETS:
        raise ValueError(
            f"webhook_preset must be one of {WEBHOOK_PRESETS}, "
            f"got {webhook_preset!r}"
        )
    webhook_chat_id = raw.get("webhook_chat_id")
    if webhook_preset == "telegram" and webhook_chat_id is None:
        raise ValueError(
            "webhook_preset 'telegram' needs webhook_chat_id "
            "(the chat your bot should message)"
        )
    return Config(
        watches=watches,
        webhook_url=raw.get("webhook_url"),
        webhook_preset=webhook_preset,
        webhook_chat_id=webhook_chat_id,
        state_file=raw.get("state_file", ".okx-perp-watch-state.json"),
        cooldown_seconds=int(raw.get("cooldown_seconds", 3600)),
    )


def parse_ticker(payload: dict, inst_id: str) -> float:
    """Extract the last traded price from an OKX ticker response."""
    if payload.get("code") != "0":
        raise ValueError(f"OKX error for {inst_id}: {payload.get('msg')}")
    data = payload.get("data") or []
    if not data:
        raise ValueError(f"OKX returned no ticker data for {inst_id}")
    return float(data[0]["last"])


def parse_mark_price(payload: dict, inst_id: str) -> float:
    """Extract the mark price from an OKX mark-price response."""
    if payload.get("code") != "0":
        raise ValueError(f"OKX error for {inst_id}: {payload.get('msg')}")
    data = payload.get("data") or []
    if not data:
        raise ValueError(f"OKX returned no mark-price data for {inst_id}")
    return float(data[0]["markPx"])


def fetch_price(
    inst_id: str,
    timeout: float = 10.0,
    retries: int = 2,
    price_source: str = "last",
) -> float:
    """Fetch a price from OKX's public endpoints (no API key needed).

    price_source="last" reads the last traded price from the ticker
    endpoint; "mark" reads the mark price OKX uses for TP/SL triggers.
    """
    if price_source not in PRICE_SOURCES:
        raise ValueError(f"price_source must be one of {PRICE_SOURCES}")
    if price_source == "mark":
        url = OKX_MARK_PRICE_URL.format(inst_id=inst_id)
        parse = parse_mark_price
    else:
        url = OKX_TICKER_URL.format(inst_id=inst_id)
        parse = parse_ticker
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return parse(payload, inst_id)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(1 + attempt)
    raise RuntimeError(f"failed to fetch {inst_id}: {last_error}")


def evaluate(
    watches: list[Watch],
    prices: dict[str, float],
    state: dict,
    now: float | None = None,
    cooldown_seconds: int = 3600,
) -> list[Alert]:
    """Compare prices against watch rules, updating `state` in place.

    Level alerts (price_below / price_above) fire once when price enters the
    zone and re-arm only after price leaves it, so a price sitting below your
    level does not spam you every poll. Percentage alerts measure movement
    since the last alert (or first sighting) and reset that baseline when
    they fire. A per-symbol cooldown suppresses repeat alerts of any kind.
    """
    now = time.time() if now is None else now
    alerts: list[Alert] = []
    symbols_state = state.setdefault("symbols", {})

    for watch in watches:
        price = prices.get(f"{watch.inst_id}#{watch.price_source}")
        if price is None:
            price = prices.get(watch.inst_id)
        if price is None:
            continue
        # Keep last-price and mark-price state apart: baselines and re-arm
        # flags from one source must not trigger alerts for the other.
        # The plain key stays for "last" so old state files keep working.
        state_key = (
            watch.inst_id
            if watch.price_source == "last"
            else f"{watch.inst_id}#{watch.price_source}"
        )
        entry = symbols_state.setdefault(state_key, {})
        last_alert_at = entry.get("last_alert_at")
        in_cooldown = (
            last_alert_at is not None and now - last_alert_at < cooldown_seconds
        )
        fired: list[Alert] = []

        if watch.price_below is not None:
            inside = price <= watch.price_below
            if inside and not entry.get("below_active"):
                fired.append(
                    Alert(
                        watch.inst_id,
                        "price_below",
                        price,
                        f"{watch.inst_id} {price} <= level {watch.price_below}"
                        f" ({watch.price_source} price)",
                        price_source=watch.price_source,
                    )
                )
            entry["below_active"] = inside

        if watch.price_above is not None:
            inside = price >= watch.price_above
            if inside and not entry.get("above_active"):
                fired.append(
                    Alert(
                        watch.inst_id,
                        "price_above",
                        price,
                        f"{watch.inst_id} {price} >= level {watch.price_above}"
                        f" ({watch.price_source} price)",
                        price_source=watch.price_source,
                    )
                )
            entry["above_active"] = inside

        if watch.pct_change is not None:
            baseline = entry.get("baseline")
            if baseline is None:
                entry["baseline"] = price
            else:
                change = (price - baseline) / baseline * 100
                if abs(change) >= watch.pct_change:
                    fired.append(
                        Alert(
                            watch.inst_id,
                            "pct_change",
                            price,
                            f"{watch.inst_id} moved {change:+.2f}% "
                            f"from {baseline} to {price}"
                            f" ({watch.price_source} price)",
                            price_source=watch.price_source,
                        )
                    )
                    entry["baseline"] = price

        entry["last_price"] = price
        entry["last_check_at"] = now
        if fired and not in_cooldown:
            alerts.extend(fired)
            entry["last_alert_at"] = now

    return alerts


def load_state(path: str | Path) -> dict:
    state_path = Path(path)
    if state_path.exists():
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(path: str | Path, state: dict) -> None:
    Path(path).write_text(
        json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def build_webhook_payload(
    alerts: list[Alert],
    preset: str = "generic",
    chat_id: str | int | None = None,
) -> dict:
    """Format alerts for a webhook target.

    "generic" (the default, unchanged since 0.1.0) is a structured JSON
    object for your own server. The chat presets wrap the same alerts as
    one plain-text message in each platform's bot format:

    - telegram: Bot API sendMessage; webhook_url carries the bot token,
      chat_id says which chat to message.
    - feishu:   custom-bot text message (msg_type/content.text).
    - dingtalk: custom-bot text message (msgtype/text.content).
    """
    if preset not in WEBHOOK_PRESETS:
        raise ValueError(f"webhook_preset must be one of {WEBHOOK_PRESETS}")
    if preset == "generic":
        return {
            "source": "okx-perp-watch",
            "version": __version__,
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "alerts": [alert.to_dict() for alert in alerts],
        }
    text = "okx-perp-watch alert(s):\n" + "\n".join(
        f"- {alert.detail}" for alert in alerts
    )
    if preset == "telegram":
        if chat_id is None:
            raise ValueError("telegram webhook preset needs a chat_id")
        return {"chat_id": chat_id, "text": text}
    if preset == "feishu":
        return {"msg_type": "text", "content": {"text": text}}
    return {"msgtype": "text", "text": {"content": text}}  # dingtalk


def send_webhook(
    url: str,
    alerts: list[Alert],
    timeout: float = 10.0,
    preset: str = "generic",
    chat_id: str | int | None = None,
) -> None:
    body = json.dumps(
        build_webhook_payload(alerts, preset=preset, chat_id=chat_id)
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read()


def check_once(
    config: Config,
    state: dict,
    demo: bool = False,
    demo_prices: dict[str, float] | None = None,
) -> tuple[dict[str, float], list[Alert]]:
    prices: dict[str, float] = {}
    for watch in config.watches:
        if demo:
            sample = dict(DEMO_PRICES)
            if demo_prices:
                sample.update(demo_prices)
            if watch.inst_id not in sample:
                raise ValueError(
                    f"no demo price for {watch.inst_id}; "
                    "pass --demo-prices INST=PRICE,..."
                )
            price = sample[watch.inst_id]
        else:
            price = fetch_price(watch.inst_id, price_source=watch.price_source)
        # evaluate() looks prices up by inst_id; when the same symbol is
        # watched on both sources the later fetch would win, so key dual
        # entries by source as well and let evaluate fall back per watch.
        prices[watch.inst_id] = price
        prices[f"{watch.inst_id}#{watch.price_source}"] = price
    alerts = evaluate(
        config.watches, prices, state, cooldown_seconds=config.cooldown_seconds
    )
    return prices, alerts


def parse_demo_prices(text: str | None) -> dict[str, float]:
    result: dict[str, float] = {}
    if not text:
        return result
    for pair in text.split(","):
        inst_id, _, value = pair.partition("=")
        result[inst_id.strip()] = float(value)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="okx-perp-watch",
        description="Read-only price alerts for OKX perpetual swaps (no API key).",
    )
    parser.add_argument("--config", required=True, help="path to a JSON config file")
    parser.add_argument(
        "--interval",
        type=int,
        default=0,
        help="poll every N seconds (default: check once and exit)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="use built-in sample prices instead of calling OKX",
    )
    parser.add_argument(
        "--demo-prices",
        help="override demo prices, e.g. BTC-USDT-SWAP=44000,ETH-USDT-SWAP=3000",
    )
    parser.add_argument("--json", action="store_true", help="print alerts as JSON")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    demo_prices = parse_demo_prices(args.demo_prices)
    while True:
        state = load_state(config.state_file)
        try:
            prices, alerts = check_once(
                config, state, demo=args.demo, demo_prices=demo_prices
            )
        except (RuntimeError, ValueError) as exc:
            print(f"check failed: {exc}", file=sys.stderr)
            if not args.interval:
                return 1
            time.sleep(args.interval)
            continue
        save_state(config.state_file, state)

        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        if args.json:
            print(
                json.dumps(
                    {
                        "checked_at": stamp,
                        "prices": {
                            k: v for k, v in prices.items() if "#" not in k
                        },
                        "alerts": [alert.to_dict() for alert in alerts],
                    },
                    ensure_ascii=False,
                )
            )
        else:
            summary = ", ".join(
                f"{k} {v}" for k, v in prices.items() if "#" not in k
            )
            print(f"[{stamp}] {summary}")
            for alert in alerts:
                print(f"  ALERT {alert.detail}")

        if alerts and config.webhook_url:
            try:
                send_webhook(
                    config.webhook_url,
                    alerts,
                    preset=config.webhook_preset,
                    chat_id=config.webhook_chat_id,
                )
            except (urllib.error.URLError, TimeoutError) as exc:
                print(f"webhook failed: {exc}", file=sys.stderr)

        if not args.interval:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
