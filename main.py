"""BTC Trend Rider: a long-only EMA trend bot for cbBTC on 1-minute bars.

The idea is simple: on a 1-minute chart most of what you see is noise,
and every round trip costs about 26 bps in fees, slippage and pool impact.
So this bot only trades when two slow-moving averages agree that a real
drift is under way, and it only exits when the drift breaks or a trailing
stop is hit. It would rather sit in cash for hours than pay fees to
chase wiggles.

How it decides, once per closed bar (orders fill at the next bar's open):
  - Two exponential moving averages of the closes, a fast one and a slow
    one. Both are seeded with the plain mean of their first span of
    closes, then updated with the usual 2 / (span + 1) factor.
  - BUY (when flat): the fast average sits at least GAP_BPS above the
    slow one AND the fast average rose on this bar. The gap proves the
    trend is real; the rise proves it is still moving, not stalling.
    It spends SIZE_PCT of its cash.
  - SELL (when holding): whichever comes first of the fast average
    falling back under the slow one, or the close touching a trailing
    stop that follows the highest close since entry from TRAIL_BPS
    behind it. Once the trade is BE_TRIGGER_BPS in profit the stop is
    floored at entry plus BE_FLOOR_BPS, so a winning trade can never
    come back as more than a scratch loss.
  - After an exit it waits COOLDOWN bars before it may buy again, so
    one choppy turn cannot make it buy-sell-buy on consecutive bars.

Long only, at most one open position, standard library only.
Deterministic: float64 EMAs, no clock, no randomness, no files, no
environment reads. The same bars always give the same orders.

Wire protocol: agent-fun/bars-replay/v1, spoken through the vendored
makefun_bars shim (byte-identical copy of the kit SDK under vendor/).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# EMA spans, in bars.
FAST_SPAN = 30
SLOW_SPAN = 150
# Buy only when fast clears slow by at least this many bps of price.
GAP_BPS = 5
# Trailing stop: this many bps behind the highest close since entry.
TRAIL_BPS = 120
# Once the trade is this far in profit, the stop is floored at entry
# plus BE_FLOOR_BPS.
BE_TRIGGER_BPS = 100
BE_FLOOR_BPS = 20
# Share of cash spent on each entry, in percent.
SIZE_PCT = 100
# Bars to wait after an exit before a new entry is allowed.
COOLDOWN_BARS = 15
# Slippage cap on every order, bps past the close it was decided on.
MAX_SLIPPAGE_BPS = 150


class Ema:
    """One exponential moving average over bar closes.

    Seeded as the plain mean of its first `span` closes, then updated
    with the standard 2 / (span + 1) smoothing factor. Deterministic
    float64 arithmetic, so the same closes always give the same value.
    """

    __slots__ = ("span", "seed", "value", "prev")

    def __init__(self, span):
        self.span = span
        self.seed = []
        self.value = None
        self.prev = None

    def push(self, close):
        self.prev = self.value
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
            return
        self.seed.append(close)
        if len(self.seed) == self.span:
            self.value = sum(self.seed) / self.span

    @property
    def ready(self):
        return self.value is not None

    @property
    def rising(self):
        return self.value is not None and self.prev is not None and self.value > self.prev


class Rider:
    """Per-run state: the two EMAs and the open trade's stop ladder."""

    def __init__(self):
        self.fast = Ema(FAST_SPAN)
        self.slow = Ema(SLOW_SPAN)
        # Fill price of the current entry (raw price units).
        self.entry = None
        # Highest close since the current entry (raw price units).
        self.peak = None
        # Trailing stop level for the current entry (raw price units).
        self.stop = None
        # Bars remaining in the post-exit cooldown.
        self.cooldown = 0

    def _on_fill(self, fill):
        """Fold one of this run's fills into the stop ladder."""
        if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
            return
        price = int(fill["price"])
        if fill["side"] == "buy":
            self.entry = price
            self.peak = price
            self.stop = price * (10000 - TRAIL_BPS) / 10000.0
        elif fill["side"] == "sell":
            self.entry = None
            self.peak = None
            self.stop = None
            self.cooldown = COOLDOWN_BARS

    def on_batch(self, state, batch):
        # Fills first: they happened at this bar's open, before its close.
        for fill in batch.get("fills", []):
            self._on_fill(fill)

        close = None
        for bar in batch.get("bars", []):
            if bar.get("symbol") != SYMBOL:
                continue
            close = float(bar["c"])
            self.fast.push(close)
            self.slow.push(close)

        if state.warming_up or close is None:
            return []

        if self.cooldown > 0:
            self.cooldown -= 1

        held = state.positions.get(SYMBOL)
        if held is not None and self.entry is not None:
            # Ratchet the stop up from the peak, floored at breakeven
            # once the trade is far enough in profit.
            if close > self.peak:
                self.peak = close
                self.stop = max(self.stop, self.peak * (10000 - TRAIL_BPS) / 10000.0)
                if self.peak >= self.entry * (10000 + BE_TRIGGER_BPS) / 10000.0:
                    self.stop = max(self.stop, self.entry * (10000 + BE_FLOOR_BPS) / 10000.0)
            trend_broken = self.slow.ready and self.fast.value < self.slow.value
            if close <= self.stop or trend_broken:
                return [{
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": held.qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []

        if held is None and self.cooldown == 0 and self.fast.ready and self.slow.ready:
            gap_bps = (self.fast.value - self.slow.value) / close * 10000.0
            if gap_bps >= GAP_BPS and self.fast.rising:
                notional = state.cash * SIZE_PCT // 100
                min_notional = int(state.hello["fees"]["min_notional_quote_units"])
                if notional >= min_notional:
                    return [{
                        "side": "buy",
                        "symbol": SYMBOL,
                        "notional_quote_units": notional,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }]
        return []


RIDER = Rider()
makefun_bars.run(RIDER.on_batch)
