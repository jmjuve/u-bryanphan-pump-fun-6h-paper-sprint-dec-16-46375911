# Breakwater — pump.fun 6H paper sprint bot

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911) [![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/jmjuve/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911) [![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/jmjuve/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)

A deterministic paper-trading bot for make.fun's `pumpfun-replay/v2` harness
(10 SOL paper bankroll, 6-hour forward window, ranked by net PnL). Paper
money only; nothing trades for real.

## Strategy

Most new bonding curves die quietly, so Breakwater never buys a launch. It
waits for proof of a wave worth riding, then leaves quickly when it ebbs:

- **Confirmed breadth, not hype.** A coin becomes buyable only after several
  distinct buyers have pushed buy volume well ahead of sell volume over a
  recent slot window, its real reserve is deep enough to size into, and its
  price has climbed off its birth level without already going parabolic.
  Coins where one wallet dominates the buying, or where the creator has
  started selling, are refused outright.
- **Ranked entries, capped stakes.** Qualifying coins are scored on net
  inflow, buyer breadth, and remaining headroom; the best few fill the five
  position slots at roughly 0.34–0.48 SOL each, always inside the harness
  size cap.
- **Ebb exits.** Every position is sold whole on whichever comes first: a
  hard loss cap, a trailing stop once the mark is comfortably in profit, a
  near-triple take-profit, a sell-pressure flush in the flow window, or a
  time stop for coins that go nowhere. Fast exits recycle slots into fresh
  coins, and no coin is ever re-entered.
- **Guardrails by construction.** Every buy clears the 0.01 SOL round-trip
  bar; if completed round trips fall behind pace as the window ages, entry
  thresholds relax in two steps so the 20-coin minimum is banked with small
  quick trades. A portfolio brake halts new buys after a deep equity dip,
  keeping drawdown far from the 50% limit.

## Determinism

No clock, no environment reads, no randomness. Candidates sort by score with
the mint address as tie-break, so repeated executions emit byte-identical
order logs, as the harness requires.

## Layout

- `main.py` — the strategy (Python 3.13, standard library only).
- `vendor/makefun_bot.py` — the kit's `agent-fun/replay/v2` protocol shim,
  copied unchanged from the competition kit.
- `LICENSE` — MIT.
