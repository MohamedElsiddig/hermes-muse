# Conversation review

Each night Muse offers every unjudged turn from the last three days of private conversations, oldest first,
in fixed batches until all are reviewed. No language or keyword filter excludes a turn. The current
exchange includes all assistant messages plus the preceding user message and response when available.
When an excerpt omits text, read the original through the packet: review reads include the user and
all assistant messages up to the next user turn. Missing excerpts are not evidence of missing work.
Unretried tool failures are additional hints.

To verify a claim or a promised later action, read the session's tool calls and outputs with `session_search` (`role_filter` tool); the Telegram topic catalog from `list_topics` can be many hours stale and proves neither presence nor deletion.

The model judges each pick:
- `agent_gap`: the assistant fell short. It claimed work it did not do, dropped a failure, or missed what the user meant. This opens a finding for 14 days.
- `friction`: the user corrected or redid something a skill or rule could have settled. This opens a finding tagged `friction`, counted in the weekly digest. It is a suggestion: nothing changes a rule or skill by itself.
- `latent_need`: the user showed a need nobody recorded. This becomes an idea candidate.
- `fine`: nothing needs attention.

`reason` is one sentence that names the evidence: the claim, the failed tool, or the user's words.

Findings appear in nightly and briefing summaries and are never pushed to the user right away. Open findings with the same verdict, tag and first pick rule collapse to the newest; older duplicates are dismissed as `superseded` and link to it with `superseded_by`. In the main conversation, `read(kind=finding)` lists the open ones. When the user reacts, `feedback(kind=finding, value=useful)` resolves it. A finding that suggests a fix becomes a goal only after the user accepts it.

The final batch combines its verdicts with `context.review_results` from earlier batches, groups
recurring themes and updates the daily dream and alignment. Unreported results can wake a summary-only
batch even after all turns are judged; a failed run leaves them pending. Observations and suggestions
remain distinct from user-confirmed preferences, and do not automatically change memory, rules or skills.

## Workflow opportunities

Over the last 30 days code also mines recurring workflow friction into workflow opportunities, at most three per night, ordered by confidence, count and subject: findings of the same fingerprint at least twice (subject `verdict:rule`), skipped or duplicate patrol candidates of the same rule, source or notice key at least five times, and failed, stalled or lost assignments of one executor at least twice. Groups already recorded, dismissed or forgotten are never offered again. Each item carries only refs, counts, confidence and up to three redacted samples; the model records a concrete suggestion (title, what to change and where, area `skill`/`rule`/`automation`/`preference`, benefit and effort `low`/`medium`/`high`) or dismisses it with an optional reason. Both write one opportunity, keyed permanently by trigger and subject, open for 30 days and then expired. Suggestions never edit skills, rules, preferences, AGENTS.md, DECISIONS.md or config, and never create goals, assignments or notices. The user accepts one in the main conversation (`read(kind=opportunity)` lists all newest first; `read(kind=status)` counts open ones), then `feedback(kind=opportunity, value=useful)` marks it accepted, while `not_useful` or `stop` dismisses it. `forget(kind=opportunity)` scrubs its text and evidence and leaves a tombstone; forgetting a signal whose review turn was evidence scrubs the derived opportunity too. The weekly digest lists up to five open suggestions.
