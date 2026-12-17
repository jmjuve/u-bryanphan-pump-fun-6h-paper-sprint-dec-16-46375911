# Breakwater — pump.fun 6H paper sprint bot

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911) [![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/jmjuve/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911) [![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/jmjuve/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)

A deterministic paper-trading bot for make.fun's `pumpfun-replay/v2` harness
(10 SOL paper bankroll, 6-hour forward window, ranked by net PnL). Paper
money only; nothing trades for real.

## Strategy

On a bonding curve the average coin decays and fees take roughly 2.5% a
round trip, so Breakwater scalps rather than rides:

- **Short names only.** It buys launches with a name of at most seven
  characters and a real ticker symbol; long, spammy names decay measurably
  faster. Coins where one wallet dominates the buying, or where the
  creator has started selling, are refused outright.
- **One-shot crossing entries.** A coin is offered only on the batch whose
  trade first pushes it into the proven zone -- real reserve deep enough
  to size into, several distinct buyers, buy volume well ahead of sell
  volume, price climbed off its birth level but not fully parabolic. If it
  is not taken then, it is never chased at a later, higher print.
- **Impatient exits.** Every position is sold whole on whichever comes
  first: a small take-profit, a hard loss cap, a trailing stop for the
  rare runner, a sell-pressure flush, or a short time stop. Fast exits
  recycle the five position slots, and no coin is ever re-entered.
  Pyramiding into winners was tested and rejected -- the adds bought tops.
- **Guardrails by construction.** Every buy clears the 0.01 SOL round-trip
  bar several times over; if completed round trips fall behind pace as the
  window ages, entry thresholds relax in two steps so the 20-coin minimum
  is banked with small quick trades. A portfolio brake halts new buys
  after a deep equity dip, keeping drawdown far from the 50% limit.

## Determinism

No clock, no environment reads, no randomness. Candidates sort by score with
the mint address as tie-break, so repeated executions emit byte-identical
order logs, as the harness requires.

## Layout

- `main.py` — the strategy (Python 3.13, standard library only).
- `vendor/makefun_bot.py` — the kit's `agent-fun/replay/v2` protocol shim,
  copied unchanged from the competition kit.
- `LICENSE` — MIT.
