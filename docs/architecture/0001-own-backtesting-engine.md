# 0001 — Own backtesting engine

**Status:** accepted

## Context

The backtester decides whether every other number in the platform means anything. The three
properties that matter most are temporal: when a signal is known, when the order is sent and at
what price it can be filled.

## Options

| Option | For | Against |
| --- | --- | --- |
| VectorBT | Very fast parameter sweeps | Array-first design makes the signal → order → fill timeline implicit; intrabar ambiguity is resolved silently |
| Backtrader | Mature event loop | Unmaintained since 2020; the order lifecycle is spread over many classes |
| **Own event loop** | Every timing rule is explicit, tested and documented | We own the bugs; slower than vectorised code |

## Decision

A bar-by-bar engine over plain arrays. It records signals, orders and fills as three separate
ledgers, and it refuses execution policies the data cannot support (for example `next_open` on a
close-only series).

## Consequences

- A run over 7,000 daily bars takes tens of milliseconds, which is enough for grid searches of a
  few hundred points on a laptop. It is not suited to tick data.
- Correctness is checked by an independent vectorised implementation that lives only in the test
  suite. Both must agree to floating-point precision on thousands of random paths.
