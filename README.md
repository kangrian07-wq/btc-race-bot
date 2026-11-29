# btc-race-bot

Paper-trading bot for the make.fun **BTC Race 4h** (bars-replay/v1): a
long-only impulse scalper for Coinbase Wrapped BTC (cbBTC) on 1-minute bars,
starting from $1,000 of paper money. Simulation only — no real funds are
traded.

## Strategy

A round trip pays a 4 bps fee plus 2 bps slippage on each side, plus the
order's own price impact on the pool, so the bot is deliberately selective
and small:

- **Entry** — the last 6 bars must show at least +24 bps of momentum with
  the fast EMA (5) above the slow EMA (20); orders fill at the next bar's
  open.
- **Size** — a fixed 10% slice of equity per position. Impact grows with
  order size, so small orders keep the round-trip drag close to the bare
  fee + slippage.
- **Exit** — take profit at +34 bps, stop loss at −26 bps, a 24-bar time
  stop, or a fast/slow EMA cross down after at least 5 bars held.
- **Risk** — long-only, one position at a time, 3-bar cooldown after an
  exit; maximum drawdown on the frozen dev window was under 0.1%.

## Running

The bot is a single stdlib-only Python 3 file, `main.py`. It reads
newline-delimited JSON (hello / batch / done) on stdin and answers each
batch with one reply line carrying its orders, per the bars-replay/v1
protocol. It is deterministic: the same bar sequence always produces the
same orders.

## Dev-window result

Graded locally with the official kit harness on the frozen 24-hour dev
window: net PnL **+$0.0098** on $1,000 (16 trades, 0 rejected) — above the
dev gate of a positive net PnL, with drawdown far below the 25% cap.

## License

MIT — see `LICENSE`.
