# Memory

Native memory (or the configured provider) holds what the user said about themselves. Muse does not keep a second
user profile, and it never rewrites SOUL, USER or MEMORY.

Intake: each hour the job sees new private user messages as short excerpts. Save stated facts, preferences, decisions
and corrections with the native memory tool, and record them as `saved` with `facts`. Mark what matters only for that
conversation as `context`, and small talk or material with no decision as `ignored`. Decide pasted attachments and
data dumps from their head and tail. Never save secrets: excerpts are redacted, so keep them that way.
Do not save guesses or summaries Muse produced itself as if the user said them.
When a store is nearly full, make room in the same batch that saves the fact: merge duplicates or shorten verbose
entries until the store has freed its `free` characters (that brings it to 80%), keeping what the user still holds true; with
`cleanup` true and no new fact, one such batch alone is offered once a day (Muse does not refuse a second, so keep to one). Never delete an entry outright; Muse refuses that write and records
every change in the day's note and the nightly dream, so the user can restore it. A fact that still does not fit
waits for the next hour.

A preference about one domain (shopping, travel, food) takes the subject `domain:<name>`, which is what the nightly domain
view is built from; only what the user stated, and nothing is bought or booked from it.

Claims: a `saved` item may carry one `claim`, a lasting fact or preference the user stated about themselves or their
world, with their own words, containing the value as written, as `quote`. One value per subject and predicate is current; use the same names for the same
thing so a newer statement replaces the older one. Never from pasted or quoted mail or pages, never inferred, never a
sensitive topic (health, money, beliefs, sexuality, origin, legal status, identity documents, secrets); Muse drops
those without saying. A forgotten claim is stored again only when the user states it anew. Claims are not native memory: forgetting one leaves native memory and the original message.

Nightly may also add claims from saved messages and Feed articles. `source_type` says how much to trust one:
`user_stated` is the user's own words; `source_read` comes from an article and `model_inferred` is a guess. Never tell
the user the last two as something they said; say where they come from, and ask when it matters. They expire
(90 and 14 days), never replace what the user stated, and a `conflicts_with` one is a question, not a correction.

Memory receipts: when a native memory write fails or waits for approval, Muse shows it once in the next turn, with its
cause. Tell the user only when it matters to them. A write the provider accepted without confirmation is not reported.
- Staged: nothing is saved yet, and writing it again only stages another. The user approves with `/memory approve <id>`,
  drops it with `/memory reject <id>`, and `/memory pending` lists them. An added fact still applies after a cleanup if
  the store has room then. A patch or remove is pinned to the exact entry it matched: once a cleanup changed that entry,
  approval is refused, so reject it and make the change again.
- Store full: merge or shorten entries toward `free` in one batch together with the new fact, or once a day alone while `cleanup` is true.
- Wrong arguments: correct them and write once more. Turned off in the config: only the user can change that.

Forgetting: on the user's request, `forget` removes what Muse holds:
- a captured message (`signal`, also never captured again, with the claims it stated), a claim, an interest, an idea
  or a Feed article;
- a note, dream or goal file, which needs its revision from `read`. A forgotten person or group page is not written
  again by a job run, and Muse's derived maintenance summaries are deleted with any forget. Forgetting a person page also clears
  the keep-in-touch notes and daily brief lines that named them.
Native memory is forgotten with the native memory tool. Say exactly what was removed and what remains, for example
the original conversation, which Hermes keeps.

## Keep in touch and decision review

Two helpers the user can turn on; both only read what the user wrote and each sends at most one note a day.
- **Keep in touch** (`keep_in_touch`): a person page may carry a `Cadence: every 2 weeks` line (also weekly, monthly; 3 to 365 days; group pages are
  not read). When the user has not mentioned that person, tapped "talked", or edited the page for longer than that, Muse nudges once and offers an open loop
  with them as a way in. Add or change the line with `content_write` in the user's own turn. A Sensitive page is never used. "Talked", Snooze and Drop
  in the follow-ups list tell Muse how it went; do not ask the user to repeat that.
  Without a `Cadence:` line, someone the user mentions often (4 different days in 6 months) gets their usual rhythm learned from the user's own messages; when it has
  been much longer (at most one such note a week) the note says so in words, mentions a birthday within 14 days, and has buttons: a reminder to reach out (set on
  tap), "We talked recently" and "Not now". In chat put exactly those labels to the user (see the briefing offers line) and record the pick with feedback
  `answered`; never explain the rhythm or say "cadence". Nothing about people is ever stored beyond counts and times.
- **Decision review** (`decision_review`): an entry in DECISIONS.md with a `Review: YYYY-MM-DD` line is asked about on that day ("Still right?"). With the
  switch on, a decision written afterwards is also asked about 30 days after its date; older entries never are. When the user says it still holds, nothing
  changes; when it does not, update DECISIONS.md yourself through `content_write kind=decisions`, in the user's words, never from a job run. When you record
  a decision the user wants revisited, add its `Review:` line.
