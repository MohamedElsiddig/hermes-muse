# Permissions, approval cards and scoped grants (design only)

**Muse executes no grants today.** It has no grant table, grant action, approval gateway or external write path, and it
never sends messages, books, buys, signs up, deletes external data or spends money. This page records how such a
feature would have to work. Nothing here may be built without an owner policy decision and a contract change in
[AGENTS.md](../AGENTS.md) (sections 1 and 2.2).

## What exists today

A rule the user writes in `muse/RULES.md` is standing authorization to start the user's own executor for a matching
event, with no further question. The rule's `authority` (`read`, `draft` or `write`) says what the user expects; the
real permissions live in the executor's configuration, and a `write` executor can push code without another question.
Muse itself still runs no command and sends nothing externally.

The other approval-like thing is a question notice: `kind=ask` with 2–4 `options` and a `recommendation`, delivered as
text. The user's reply is recorded with `muse_manage feedback` value `answered`, which accepts only a sent question and
needs a `choice`, a `note` or both; when the notice has options a `choice` must be one of them, but a note alone is also
accepted. An answer is a record of what the user wants. It authorizes no external act by Muse.

## Tiers

| Tier | Examples | Approval |
| --- | --- | --- |
| read | read authorized sources, search the web | the user's connector setup |
| prepare | draft, compare, fill a form without submitting, write a Muse note | none |
| commit | send, post, book, buy, sign up, delete, spend | a grant or an approved card (not available) |

## Grant

`(grant_id, profile_id, action_type, resource_scope, constraints, payload_binding, max_uses, expires_at,
created_from_message_ref, revoked_at)`

- `resource_scope` is required; there is no unscoped grant.
- `payload_binding` is a hash of the exact payload shown to the user. A material change (recipient, amount, content,
  time, attachment) voids it; a cosmetic change does not.
- Lifetime: one-shot 24h; standing 30–90 days; a scheduled preapproval ends with its job. `max_uses` defaults to 1.
- `created_from_message_ref` points at the private user message that granted it.
- Revocation is immediate and logged. Deleting the owning job or goal revokes its grants.

## Approval card

Fields: what, who or where, the exact preview, cost, scope and expiry. Choices: approve, decline, edit (an edit makes a
new payload and needs a new approval). Silence is never approval. An expired card means not done: the item returns to a
prepared artifact.

## Never pre-approvable

Credential disclosure; first contact carrying a sensitive payload; irreversible deletion; an amount or recipient
outside the grant; a changed payload; another profile's data.

## Record and recovery

Events: `grant_created`, `card_shown` (payload hash), `approved`, `declined`, `expired`, `revoked`, `executed` (result
ref), `execution_failed`. Every commit traces to a card or a grant. An unknown outcome is checked before any retry.
Without permission a commit candidate is downgraded to prepare (`permission_missing`); Muse's own actions are read-only towards
the outside world, so no commit candidate exists and no such gate is implemented.

## Host surfaces

- Muse's buttons and routes change Muse state only (feedback, answer, close). They cannot approve an external commit.
- Hermes `register_approval_transport` serves host-owned approvals inside a turn, chosen by the user. Muse does not use it.
- `ctx.ask_choice` works only in synchronous slash commands.
- Hermes renders no approval card outside a turn.

A future grant UI may reuse Muse's cards and routes only after the policy and contract changes above.
