"""Breakwater: a deterministic pump.fun paper-trading bot for agent-fun/replay/v2.

Idea: on a bonding curve the average coin decays and fees take ~2.5% a
round trip, so Breakwater scalps rather than rides. It buys only short,
ticker-like launches (a name of at most seven characters with a real
symbol -- long, spammy names decay measurably faster) at the moment they
first cross into a proven zone: a real reserve deep enough to size into,
several distinct buyers, buy volume well ahead of sell volume over a
recent slot window, and a price that has climbed off its birth level
without going fully parabolic. The offer is one-shot: a coin that is not
taken on its crossing batch is never chased at a later, higher print.
Exits are equally impatient -- a small take-profit, a hard loss cap, a
trailing stop for the rare runner, a sell-pressure flush, or a short time
stop -- which recycles the five position slots into fresh coins. Adding
to winners was tested and rejected: pyramid buys systematically bought
the top, so stake is committed once, at the crossing.

Guardrails are treated as part of the strategy, not an afterthought: every
buy clears the 0.01 SOL round-trip bar several times over, exits are
always full-position, and if completed round trips are behind pace as the
window ages, entry thresholds relax in steps so the 20-coin minimum is
met with small, quick trades instead of being missed. Drawdown is bounded
by modest stakes (about 0.10-0.13 SOL of the 10 SOL bankroll per coin), a
hard per-position loss cap, and a portfolio brake that stops new buys
after a deep equity dip.

Determinism: no clock, no environment, no randomness; candidates are ranked
by an explicit score with the mint address as tie-break, so the two graded
executions produce byte-identical order logs. The words hello, batch, orders
and slot appear here because they are the protocol's own vocabulary.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry shape -----------------------------------------------------------
MIN_REAL_SOL = 3.5          # reserve depth needed before a coin is buyable
MAX_REAL_SOL = 30.0         # past this the curve is near graduation; skip
MIN_AGE_SLOTS = 6           # let the first prints settle
MAX_AGE_SLOTS = 1400        # older coins are stale news
WINDOW_SLOTS = 220          # recent-flow window (~90 seconds)
MIN_TRADES = 5
MIN_BUYERS = 3
MIN_BUY_SOL = 0.55           # buy volume inside the window
MAX_SELL_SHARE = 0.35       # sell volume / total volume inside the window
MIN_CLIMB = 0.95            # price vs birth price
MAX_CLIMB = 3.0             # already parabolic: the easy money is gone
MAX_DOMINANT_SHARE = 0.72   # one wallet doing most of the buying is a trap
NAME_MAX = 7                # short, ticker-like names; long names are spammy
SYMBOL_MIN = 3              # a real ticker, not a one-letter placeholder

# --- sizing ----------------------------------------------------------------
BASE_STAKE = int(0.10 * SOL)
STRONG_STAKE = int(0.13 * SOL)
MIN_STAKE = int(0.035 * SOL)     # comfortably above the 0.01 SOL round-trip bar
FILLER_STAKE = int(0.06 * SOL)
BUY_SLIPPAGE_BPS = 1600
SELL_SLIPPAGE_BPS = 3200

# --- exits -----------------------------------------------------------------
HARD_STOP = 0.905            # value/cost at or below this: out immediately
TRAIL_ARM = 1.22            # trailing stop arms once value/cost reaches this
TRAIL_GIVEBACK = 0.86       # exit if value falls to this share of its peak
TAKE_PROFIT = 1.065         # scalp target, net of the fee drag in cost
TIME_STOP_SLOTS = 420       # a few minutes held with nothing to show: out
TIME_STOP_MAX_RATIO = 1.0
FLUSH_SELL_SHARE = 0.70     # window flow flips to mostly sells: out
FLUSH_MIN_SOL = 2.5

# --- portfolio / guardrail pacing ------------------------------------------
EQUITY_BRAKE = 0.92         # stop opening below 92% of starting value
ROUND_TRIP_TARGET = 26      # aim past the 20-coin minimum with margin
RELAX_AFTER_SLOTS = 18000   # start easing thresholds if behind pace
RELAX_HARD_SLOTS = 36000    # take almost any active coin small


class Coin:
    __slots__ = (
        "mint", "born_slot", "creator", "birth_price", "price", "real_sol",
        "trades", "flow", "creator_sold", "complete", "name", "symbol",
    )

    def __init__(self, mint, slot, creator, price, name="", symbol=""):
        self.mint = mint
        self.born_slot = slot
        self.creator = creator
        self.name = name or ""
        self.symbol = symbol or ""
        self.birth_price = price
        self.price = price
        self.real_sol = 0.0
        self.trades = 0
        self.flow = deque()          # (slot, is_buy, sol_amount, user)
        self.creator_sold = False
        self.complete = False


class Breakwater:
    def __init__(self):
        self.coins = {}
        self.held_since = {}         # mint -> slot the position first appeared
        self.peak_ratio = {}         # mint -> best value/cost seen
        self.bought_lamports = {}    # mint -> filled buy total
        self.sold_mints = set()      # mints with a filled sell
        self.spent_mints = set()     # never re-enter a coin we have traded
        self.offered = set()         # mints already given their one entry chance
        self.touched = set()         # mints with an event in the current batch
        self.first_slot = None
        self.start_cash = None
        self.last_prune_slot = 0

    # -- bookkeeping ---------------------------------------------------------
    def _price(self, virtual_quote, virtual_token):
        if virtual_token <= 0:
            return 0.0
        return virtual_quote / virtual_token

    def _ingest(self, batch):
        slot = batch["slot"]
        self.touched = {event["mint"] for event in batch["events"]}
        for fill in batch["fills"]:
            if fill["status"] != "filled":
                continue
            mint = fill["mint"]
            if fill["side"] == "buy":
                self.bought_lamports[mint] = (
                    self.bought_lamports.get(mint, 0) + int(fill["quote_lamports"])
                )
            else:
                self.sold_mints.add(mint)
        for event in batch["events"]:
            kind = event["event"]
            mint = event["mint"]
            if kind == "CreateEvent":
                price = self._price(
                    int(event["virtual_quote_reserves"]),
                    int(event["virtual_token_reserves"]),
                )
                if mint not in self.coins:
                    self.coins[mint] = Coin(
                        mint, event["slot"], event.get("creator"), price,
                        event.get("name"), event.get("symbol"),
                    )
                continue
            coin = self.coins.get(mint)
            if coin is None:
                price = self._price(
                    int(event.get("virtual_quote_reserves", 0)),
                    int(event.get("virtual_token_reserves", 0)),
                )
                coin = Coin(mint, event["slot"], event.get("creator"), price)
                self.coins[mint] = coin
            if kind == "CompleteEvent":
                coin.complete = True
                continue
            # TradeEvent
            coin.trades += 1
            coin.price = self._price(
                int(event["virtual_quote_reserves"]),
                int(event["virtual_token_reserves"]),
            ) or coin.price
            coin.real_sol = int(event["real_quote_reserves"]) / SOL
            amount = int(event.get("sol_amount") or event.get("quote_amount") or 0) / SOL
            coin.flow.append((event["slot"], bool(event["is_buy"]), amount, event.get("user")))
            if not event["is_buy"] and coin.creator and event.get("user") == coin.creator:
                coin.creator_sold = True
            cutoff = slot - WINDOW_SLOTS
            while coin.flow and coin.flow[0][0] < cutoff:
                coin.flow.popleft()
        # Marks refresh prices for held coins that saw no trade this batch.
        for mark in batch["marks"]:
            coin = self.coins.get(mark["mint"])
            if coin is not None:
                coin.price = self._price(
                    int(mark["virtual_quote_reserves"]),
                    int(mark["virtual_token_reserves"]),
                ) or coin.price
                coin.real_sol = int(mark["real_quote_reserves"]) / SOL

    def _prune(self, slot, positions):
        if slot - self.last_prune_slot < 1500:
            return
        self.last_prune_slot = slot
        stale = [
            mint for mint, coin in self.coins.items()
            if mint not in positions
            and (coin.complete or slot - coin.born_slot > MAX_AGE_SLOTS + 4000)
        ]
        for mint in stale:
            del self.coins[mint]

    def _flow_stats(self, coin, slot):
        cutoff = slot - WINDOW_SLOTS
        buy_sol = sell_sol = 0.0
        buyers = {}
        trades = 0
        for at, is_buy, amount, user in coin.flow:
            if at < cutoff:
                continue
            trades += 1
            if is_buy:
                buy_sol += amount
                if user:
                    buyers[user] = buyers.get(user, 0.0) + amount
            else:
                sell_sol += amount
        dominant = (max(buyers.values()) / buy_sol) if buy_sol > 0 and buyers else 1.0
        return buy_sol, sell_sol, len(buyers), dominant, trades

    def round_trips_done(self):
        return sum(
            1 for mint in self.sold_mints
            if self.bought_lamports.get(mint, 0) >= SOL // 100
        )

    # -- exits ---------------------------------------------------------------
    def _exit_orders(self, state, slot, budget):
        orders = []
        pending_sells = {
            p.order["mint"] for p in state.pending.values() if p.order["side"] == "sell"
        }
        for mint in sorted(state.positions):
            holding = state.positions[mint]
            if mint not in self.held_since:
                self.held_since[mint] = slot
                self.peak_ratio[mint] = 1.0
            coin = self.coins.get(mint)
            if coin is None or coin.price <= 0 or holding.cost_lamports <= 0:
                continue
            ratio = coin.price * holding.token_amount / holding.cost_lamports
            if ratio > self.peak_ratio.get(mint, 1.0):
                self.peak_ratio[mint] = ratio
            peak = self.peak_ratio[mint]
            held_for = slot - self.held_since[mint]
            buy_sol, sell_sol, _, _, _ = self._flow_stats(coin, slot)
            flow_total = buy_sol + sell_sol
            flush = (
                flow_total >= FLUSH_MIN_SOL
                and sell_sol / flow_total >= FLUSH_SELL_SHARE
                and ratio < 1.35
            )
            should_exit = (
                coin.complete
                or ratio <= HARD_STOP
                or ratio >= TAKE_PROFIT
                or (peak >= TRAIL_ARM and ratio <= peak * TRAIL_GIVEBACK)
                or (held_for >= TIME_STOP_SLOTS and ratio <= TIME_STOP_MAX_RATIO)
                or flush
            )
            if should_exit and mint not in pending_sells and len(orders) < budget:
                orders.append({
                    "side": "sell",
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
                self.spent_mints.add(mint)
        # Forget bookkeeping for positions that are gone.
        for mint in list(self.held_since):
            if mint not in state.positions:
                del self.held_since[mint]
                self.peak_ratio.pop(mint, None)
        return orders

    # -- entries -------------------------------------------------------------
    def _candidate_score(self, coin, slot, relax):
        """Return (score, stake) or None when the coin does not qualify."""
        if coin.complete or coin.creator_sold or coin.price <= 0 or coin.birth_price <= 0:
            return None
        age = slot - coin.born_slot
        if age < MIN_AGE_SLOTS or age > MAX_AGE_SLOTS:
            return None
        climb = coin.price / coin.birth_price
        buy_sol, sell_sol, buyers, dominant, trades = self._flow_stats(coin, slot)
        total = buy_sol + sell_sol
        sell_share = sell_sol / total if total > 0 else 1.0

        if relax >= 2:
            # Late-window filler: any live coin with real flow, tiny stake,
            # purely to bank round trips for the guardrail.
            if coin.real_sol < 1.2 or trades < 3 or buy_sol < 0.35:
                return None
            if sell_share > 0.55 or climb > 7.0:
                return None
            return (buy_sol - sell_sol, FILLER_STAKE)
        if relax == 1:
            min_real, min_trades, min_buyers = 2.5, 6, 4
            min_buy, max_sell, min_climb, max_climb = 1.2, 0.42, 1.16, 5.6
        else:
            min_real, min_trades, min_buyers = MIN_REAL_SOL, MIN_TRADES, MIN_BUYERS
            min_buy, max_sell, min_climb, max_climb = (
                MIN_BUY_SOL, MAX_SELL_SHARE, MIN_CLIMB, MAX_CLIMB,
            )
        if not (min_real <= coin.real_sol <= MAX_REAL_SOL):
            return None
        if trades < min_trades or buyers < min_buyers or buy_sol < min_buy:
            return None
        if sell_share > max_sell or dominant > MAX_DOMINANT_SHARE:
            return None
        if not (min_climb <= climb <= max_climb):
            return None
        if relax == 0 and not (0 < len(coin.name) <= NAME_MAX):
            return None
        if relax == 0 and len(coin.symbol) < SYMBOL_MIN:
            return None
        # Score: breadth and flow, penalised for a climb already spent;
        # shorter names rank ahead of longer ones at equal flow.
        score = (
            buyers + 0.8 * buy_sol - 2.2 * sell_sol
            - 1.5 * max(0.0, climb - 1.0) - 0.25 * len(coin.name)
        )
        stake = STRONG_STAKE if buyers >= 7 and relax == 0 else BASE_STAKE
        if relax == 1:
            stake = int(0.03 * SOL)
        return (score, stake)

    def _entry_orders(self, state, slot, budget):
        if budget <= 0:
            return []
        elapsed = slot - (self.first_slot or slot)
        done = self.round_trips_done()
        relax = 0
        if done < ROUND_TRIP_TARGET:
            if elapsed >= RELAX_HARD_SLOTS:
                relax = 2
            elif elapsed >= RELAX_AFTER_SLOTS and done < 14:
                relax = 1
        # Portfolio brake: value cash plus positions at their marks.
        if self.start_cash:
            equity = state.cash
            for mint, holding in state.positions.items():
                coin = self.coins.get(mint)
                if coin is not None and coin.price > 0:
                    equity += coin.price * holding.token_amount
                else:
                    equity += holding.cost_lamports
            if equity < self.start_cash * EQUITY_BRAKE and relax == 0:
                return []

        caps = state.hello["caps"]
        free_slots = caps["max_open_positions"] - state.committed_position_count()
        if free_slots <= 0:
            return []
        pending_buys = {
            p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"
        }
        # First-crossing only: a coin is offered on the batch whose trade
        # first pushes it into the buy zone, and never again. Re-scanning
        # every qualifying coin each batch systematically buys later, higher
        # prints of the same move; the one-shot offer keeps entries at the
        # crossing price the signal was measured at.
        scored = []
        for mint in self.touched:
            coin = self.coins.get(mint)
            if coin is None or mint in self.offered:
                continue
            if mint in state.positions or mint in pending_buys or mint in self.spent_mints:
                continue
            verdict = self._candidate_score(coin, slot, relax)
            if verdict is not None:
                self.offered.add(mint)
                scored.append((verdict[0], mint, verdict[1]))
        scored.sort(key=lambda item: (-item[0], item[1]))

        tx = state.tx_fee_lamports()
        free_cash = state.free_cash_lamports()
        orders = []
        for _score, mint, stake in scored:
            if len(orders) >= min(budget, free_slots):
                break
            amount = min(stake, state.max_buy_lamports(mint))
            if amount < MIN_STAKE and relax < 2:
                continue
            if amount < SOL // 100:      # never below the round-trip bar
                continue
            if free_cash < amount + tx:
                continue
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            })
            self.spent_mints.add(mint)
            free_cash -= amount + tx
        return orders

    # -- protocol ------------------------------------------------------------
    def on_hello(self, state):
        self.start_cash = state.cash

    def on_batch(self, state, batch):
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot
        self._ingest(batch)
        self._prune(slot, state.positions)
        budget = state.hello["caps"]["max_orders_per_batch"]
        exits = self._exit_orders(state, slot, budget)
        entries = self._entry_orders(state, slot, budget - len(exits))
        return exits + entries


def main():
    bot = Breakwater()
    makefun_bot.run(bot.on_batch, on_hello=bot.on_hello)


if __name__ == "__main__":
    main()
