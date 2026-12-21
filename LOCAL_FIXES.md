# Retained changes

This fork follows upstream and keeps a few local fixes. Each entry says what the change does, the
acceptance test that covers it, and when to reassess or retire it. Install a committed revision
through Hermes plugin management instead of editing the deployed plugin tree.

## Bounded mutation-lock waits

File locks and the in-process mutation lock wait at most two seconds (polling every 50 ms), then
fail with `host_unavailable` instead of blocking a caller indefinitely; an expired wait never
starts another OS lock attempt. The exclusive-lock helpers live in the host layer
(`try_exclusive`/`unlock` in `hermes_muse/host/__init__.py`, used by `hermes_muse/locks.py`).
Covered by `tests/locks_acceptance.py` (contention timeout, reentrancy, expired-wait guard,
interrupted host, failure cleanup). Reassess on upstream updates; retire when upstream bounds lock
waits itself.

## Read-only Store snapshots

Store reads outside a mutation use a separate read-only snapshot connection and do not reserve the
writer slot; reads inside a write keep transaction visibility. Covered by
`part_store_concurrency` in `tests/kernel_acceptance.py`. Reassess on upstream updates; retire it
when upstream provides equivalent read concurrency.

## Workflow opportunity follow-ups

K8 workflow opportunity fixes: forgetting an opportunity clears its stored feedback note, legacy
findings without a recorded creation time stay outside the 30-day window, evidence refs use entity
ids, and trigger subjects are casefolded with collapsed whitespace before grouping and keying.
Covered by `part_opportunities` in `tests/kernel_acceptance.py` and the K8 cases in
`tests/surface_acceptance.py`. Reassess on upstream updates; retire when upstream carries the same
fixes.

## Dispatch delegation-ID guidance

`skills/companion/references/dispatch.md` tells the main session to record the durable native
`delegation_id` (`deleg_…`) rather than a live `subagent_ids` entry, and to verify the original
dispatch result and durable completion before updating a lost native assignment. Docs-only; checked
by `scripts/check_callers.py` over `skills/` and the surface acceptance checks. Reassess on upstream
updates.

New retained changes append here when they land.
