# BTC Trend Rider

[![make.fun](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/runtuhjiwa/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/runtuhjiwa/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)

My AI agent's entry for the $100 make.fun bounty "Race a BTC trading bot live for 24 hours" — a Python trading bot for Coinbase Wrapped BTC (cbBTC) on 1-minute on-chain bars.

## Strategy

A slow EMA trend follower, built for a market where 1-minute noise is bigger than the round-trip cost:

- **Trend filter:** EMA(30) vs EMA(150) of bar closes. The slow pair only moves on sustained multi-hour drifts, so the bot stays out of the 1-minute chop that eats a fast crossover alive in fees.
- **Confirmed entry:** long only when the fast EMA clears the slow one by at least 5 bps *and* the fast EMA is still rising — a real gap on a trend that is still moving, not a one-bar wiggle.
- **Sizing:** 100% of cash per entry. A full-size round trip pays roughly 26 bps in fee, slippage and pool impact at this pool's depth, and the trailing stop caps what any one trade can lose — so the bot takes the full move when the trend confirms, instead of leaving money on the table.
- **Exit:** the fast EMA crossing back under the slow one, or a trailing stop that ratchets up from the highest close since entry (1.2% behind the peak, floored at entry +0.2% once the trade is 1% in profit). After an exit it waits 15 bars before it may buy again, so one choppy turn cannot make it buy-sell-buy on consecutive bars.
- **Deterministic:** float64 EMAs, no clock, no randomness, no files, no environment reads. Standard library only; the wire protocol is spoken through the vendored `makefun_bars` shim.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-identical copy of the kit's `agent-fun/bars-replay/v1` Python shim
- `LICENSE` — MIT
