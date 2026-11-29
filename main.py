#!/usr/bin/env python3
"""BTC Race 4h bot — bars-replay/v1.

Long-only impulse scalper for 1-minute bars. A round trip costs the 4 bps
fee + 2 bps slippage on each side plus pool impact, so the bot only enters
when a short burst of momentum is large enough to plausibly clear those
costs, and it leaves on a fixed take-profit, stop-loss, time stop, or a
trend break. Pure stdlib, deterministic: the orders are a function of the
bar sequence alone.
"""

import json
import sys

# --- tunables (all in basis points unless noted) -------------------------
# Tuned on the frozen dev window with a fill model that charges the 4 bps
# fee, 2 bps slippage and constant-product pool impact per fill. Two
# lessons from that tuning: oversizing is fatal (impact grows with the
# order, so the bot trades a small fixed slice of equity), and on a quiet
# day extra trades only add cost, so the impulse bar is set high enough
# that the bot trades rarely and only into real momentum.
IMPULSE_WINDOW = 6      # bars over which momentum is measured
IMPULSE_BPS = 24.0      # momentum needed to consider an entry
TP_BPS = 34.0           # take profit above average entry
SL_BPS = 26.0           # stop loss below average entry
MAX_HOLD_BARS = 24      # time stop
MIN_TREND_BARS = 5      # bars before a trend-break exit may fire
COOLDOWN_BARS = 3       # bars to sit out after an exit
FAST_SPAN = 5
SLOW_SPAN = 20
SLIPPAGE_BPS = 150      # max slippage we accept on our own orders
SIZE_FRACTION = 0.10    # share of equity per position (impact control)
MIN_BUY_QUOTE = 100     # competition minimum per buy, in whole quote units


class Ema:
    def __init__(self, span):
        self.k = 2.0 / (span + 1.0)
        self.value = None

    def push(self, x):
        if self.value is None:
            self.value = x
        else:
            self.value = x * self.k + self.value * (1.0 - self.k)
        return self.value


class Bot:
    def __init__(self, hello):
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.caps = hello.get("caps", {})
        self.max_weight_bps = self.caps.get("max_weight_bps", 10000)
        self.state = {}
        self.order_seq = 0

    def sym_state(self, symbol):
        st = self.state.get(symbol)
        if st is None:
            st = {
                "closes": [],
                "fast": Ema(FAST_SPAN),
                "slow": Ema(SLOW_SPAN),
                "bars_seen": 0,
                "entry_bar": None,
                "last_exit_bar": -10 ** 9,
            }
            self.state[symbol] = st
        return st

    def price(self, symbol, raw):
        scale = self.symbols[symbol]["price_scale"]
        return int(raw) / (10 ** scale)

    def next_id(self, prefix):
        self.order_seq += 1
        return "%s%d" % (prefix, self.order_seq)

    def on_batch(self, msg):
        account = msg["account"]
        positions = {p["symbol"]: p for p in account["positions"]}
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        quote_unit = 10 ** self.quote_scale
        orders = []

        for bar in msg["bars"]:
            symbol = bar["symbol"]
            if symbol not in self.symbols:
                continue
            st = self.sym_state(symbol)
            close = self.price(symbol, bar["c"])
            st["closes"].append(close)
            if len(st["closes"]) > 64:
                st["closes"].pop(0)
            fast = st["fast"].push(close)
            slow = st["slow"].push(close)
            st["bars_seen"] += 1
            now = st["bars_seen"]

            pos = positions.get(symbol)
            held_qty = int(pos["qty"]) if pos else 0

            if held_qty > 0:
                if st["entry_bar"] is None:
                    st["entry_bar"] = now
                qty_scale = self.symbols[symbol]["qty_scale"]
                qty_whole = held_qty / (10 ** qty_scale)
                cost_whole = int(pos["cost_quote_units"]) / quote_unit
                entry_price = cost_whole / qty_whole if qty_whole > 0 else close
                pnl_bps = (close / entry_price - 1.0) * 10000.0 if entry_price > 0 else 0.0
                held_bars = now - st["entry_bar"]
                exit_now = (
                    pnl_bps >= TP_BPS
                    or pnl_bps <= -SL_BPS
                    or held_bars >= MAX_HOLD_BARS
                    or (held_bars >= MIN_TREND_BARS and fast < slow)
                )
                if exit_now:
                    orders.append({
                        "side": "sell",
                        "client_id": self.next_id("s"),
                        "symbol": symbol,
                        "qty": str(held_qty),
                        "max_slippage_bps": SLIPPAGE_BPS,
                    })
                    st["entry_bar"] = None
                    st["last_exit_bar"] = now
                continue

            # flat: look for an impulse entry
            st["entry_bar"] = None
            if len(st["closes"]) <= IMPULSE_WINDOW or now - st["last_exit_bar"] < COOLDOWN_BARS:
                continue
            ret_bps = (st["closes"][-1] / st["closes"][-1 - IMPULSE_WINDOW] - 1.0) * 10000.0
            if ret_bps < IMPULSE_BPS or fast <= slow:
                continue
            # size: a small fixed slice of equity (pool impact grows with
            # order size), never below the competition's $100 minimum when
            # cash allows it, and never above the position weight cap
            cap_units = equity * self.max_weight_bps // 10000
            target = int(equity * SIZE_FRACTION)
            notional = min(cash, cap_units, max(target, MIN_BUY_QUOTE * quote_unit))
            if notional < MIN_BUY_QUOTE * quote_unit:
                continue
            orders.append({
                "side": "buy",
                "client_id": self.next_id("b"),
                "symbol": symbol,
                "notional_quote_units": str(notional),
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            st["entry_bar"] = now + 1  # fills at next bar's open

        return {"type": "reply", "seq": msg["seq"], "orders": orders}


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            reply = bot.on_batch(msg)
            out.write(json.dumps(reply) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
