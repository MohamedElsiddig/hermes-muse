# Hermes Muse design — 0.5 (v2)

This is the public design of Muse v2. The engineering contract for contributors (layer rules, change checklist,
review list) is [AGENTS.md](../AGENTS.md); where the two differ, AGENTS.md and the code's single tables win.
The model interface is generated from code: [interface.md](../skills/companion/references/interface.md).
A plain-language user guide lives at [help.md](../skills/companion/references/help.md).

## Goal and approach

Muse is a standalone Hermes plugin that turns Hermes's own sessions, cron, delivery, delegation and native memory
into a long-running companion inside one profile. It keeps the work the user accepted (Goal) and short-lived
interests (Interest, Idea), sends evidence-based reminders (Notice) without repeats and within quiet hours and daily
budgets, reviews goals and conversations at night, and writes a silent personal Feed. Events can find their executor
through rules the user writes; routine work runs to the end, and only decisions and results worth knowing reach them.

v2 replaces 0.3.x's model-driven bookkeeping with a **deterministic kernel and a thin judgment layer**:

- code keeps the books: watermarks, dedupe, state machines with TTLs, delivery and its reconciliation;
- every host coupling sits in one adapter (`hermes_muse/host/`) that checks itself with semantic probes;
- Health runs on its own and never fails silently;
- the model contract exists once, in code, and its reference is generated.

Out of scope: patching Hermes, replacing long-term memory (`memories/USER.md`, `MEMORY.md` and SOUL belong to the
user and Hermes), data-source connectors, writing to external sources, generic operation audits or model
self-assessment, cross-profile access, telemetry and self-update.

## Layers

```
Hermes host
  ▼ plugin API, hook kwargs, launcher env, dashboard requests
inbound entries     __init__.py → runtime.register · cron_entry.py → entry.run · health_entry.py → health.run
                    · dashboard/plugin_api.py · command.py → command.register
application         surface.py (model tools) · hooks.py (main session) · entry.py (job output)
                    · install.py · views.py (Dashboard views, read-only) · health/ (independent, read-only)
kernel/             intake · notifier · brief · commitments · dates · suggestions · loops · goals · assignments · review · sources · packets · ponder · research · runs · records · receipts · journal · preferences · opportunities · Kernel.tick
                    ← the only place that writes entity state
kernel/store/       Store v2, keys, machines, migrate, bridge (stdlib only)
shared              content_io (Files, revision) · locks · rules (RULES.md, pure) · calendar normalization
host/               HostAdapter: sessions · cron · deliver · owners · config · probe   ← the only outbound path
  ▼ Hermes imports, read-only state.db, cron/deliver/delegation APIs
Hermes host
```

Only `host/` imports Hermes or reads its `state.db`; `scripts/check_boundaries.py` enforces this.
`register()` only builds objects and registers the Skill, prompt section, tools and hooks; install runs after it
in a background thread (not a daemon, so a short-lived process finishes it before exiting). Hermes gives import + register a deadline (10 s by default) and abandons a load that
passes it, dropping every later registration, and several Hermes processes load plugins at once on a cold boot.
Install waits on profile locks, SQLite writers and the host's cron lock, so it must not hold the load. Its migration
marker keeps jobs, the background tick and the tools quiet until it finishes. Each process records whether its load
counted (`muse/loaded/<pid>`, `HostAdapter.loaded`); a job whose launcher's parent (the process running the job)
abandoned the load stays silent instead of waking a model without Muse's tools, and Health raises `plugin_load`. Entries translate
host arguments into Muse calls and classify the caller through `HostAdapter.caller()` (the `/muse` command through
`HostAdapter.command_caller()`), never from tool or command arguments.
Health depends only on `host/` and a read-only Store, so a kernel bug cannot hide itself.

## Store v2 and state machines

All operational state lives in `muse/state-v2.db` (SQLite, WAL) as `entity` rows with an `event` log (kept 30
days) and `meta` (the intake watermark, migration record, daily counters). Every write is a `BEGIN IMMEDIATE`
transaction; transitions are CAS on `state + version`. Each kind has one machine in `kernel/store/machines.py`:

| kind | states | timed state → exit |
|---|---|---|
| signal | new → disposed / parked | new: 72h or 3 packets → parked |
| goal | active ↔ waiting → done / cancelled (and back) | deadline is the next check (a nightly assessment sets 1 day − 6h); handled by nightly and fade |
| assignment | running ↔ waiting → done / failed / stalled / stopped / lost (stalled, lost → running, done, failed, stopped) | running: min(expected end, last check + 2h), checked by patrol; waiting: 3 days → stalled |
| notice | drafted ↔ scheduled → sending → sent / failed / unknown; failed → scheduled (v2 `run_failed` retry, up to 2, 10/30 min backoff) | expiry (3 days; a retried scheduled notice 1 day) → expired; sending 2h → unknown; unknown 48h → closed_unknown |
| watch | active → stopped / expired | 30 days, renewed while the goal is open |
| interest / idea | active → expired / stopped; expired → stopped | 14 days or expiry |
| feed | published → deleted | — |
| source | ok / limited / failing / unavailable | — |
| finding | open → resolved / dismissed (older duplicates of one fingerprint become dismissed, `superseded_by` names the newest) | 14 days → dismissed |
| candidate | logged → expired (expired rows keep verdict, do, at and origin; payload text scrubbed) | 30 days |
| decision | logged → expired (why a notice was held, dropped, withdrawn, refused as a duplicate or sent as urgent; not expiry or supersede; no notice text) | 90 days |
| commitment | open → done / dropped / expired | due_at + 7d when dated, else created + 14d → expired |
| open_loop | open ↔ snoozed → resolved / dropped, reopenable | open: code-set, check time + 14d → dropped; snoozed: wake time → open |
| annual_date | active → removed | — |
| opportunity | open → accepted / dismissed / expired | 30 days → expired |
| suggestion | pending → accepted / dismissed / expired | 7 days → expired |
| memory_receipt | pending_notice → noticed | 24h |
| packet | issued → submitted / expired | lease = the job period; intake, nightly and feed batches min(period, 2h) |
| detector | active → stopped / expired; re-armed when its goal reopens | deadline = next check (push: expiry); tick step `detectors`, Health `detectors` |
| run | running → ok / degraded / failed / abandoned | 2h; decided by the host's execution state |
| tombstone | forgotten | — |
| edition | pending → evaluating → evaluated → delivered / silent / skipped_missed (only with the `editions` preference; the middle two with `edition_editor: on`) | window end + 60 min → skipped_missed |
| lookback | armed → ready → done / silent; superseded / expired (only with the `lookback` preference) | armed: last message + 50 min; ready: 60 min → expired |

Rules: every timed state has a deadline, and expiry either moves to its exit in `Store.tick()` or is handled by
its module with a Health check. A natural_key is derived by code (`kernel/store/keys.py`, goal slugs and watch
slots in `goals`) and is unique per kind forever unless the machine declares a dedupe window; creating an existing
key returns the existing entity. `Kernel.tick()` runs every due step in dependency order, is idempotent and safe
to enter from several processes; a failing step is recorded and the others continue. Every cron run ticks, so a
tick within 60 seconds of a full one skips the steps that read the history (packet clips, journal, artifacts,
retention, funnel; `meta.last_full_tick`, written only when none of them failed); deadlines, reminders, receipts and detectors run every time, and delivery's
claim is not throttled. History reads are bounded: cooldowns read the last 217 days (the longest a topic pause can rest on), notified events the last 7 plus
their supersede chains, the funnel the last 4 days. Retention (`kernel/retention.py`, at most hourly) deletes finished
packets, runs, candidates, editions and lookbacks 90 days after they finished and decisions when their own 90 days
end, and blanks the text of withdrawn and expired notices after 90 days; goals, claims, commitments, annual dates,
open loops, tombstones, sent notices and anything unfinished are never touched. Health `retention` (low) notes a step
that has not run for 3 days. Packet text is cleared within about a minute of submit or expiry: the clip step looks at the
last day of packets, whatever the mark says, and a failed step is retried on the next tick. A funnel over more than 90 days
takes runs, packets and candidates from the stored daily counts (`from_daily`), because retention deleted the rows.
The first retention run works in chunks of 500 rows per transaction.

Goals keep `muse/workspace/goals/<slug>/GOAL.md` as their source of truth; the Store holds a mirror. Content files
(memory, dreams, people/group pages, Feed articles, TOOLS.md, AGENTS.md, preferences, RULES.md, DECISIONS.md) are
written only through `content_io.Files` with a revision CAS under `muse/mutations.lock`.

The GOAL.md header may carry user-only `research` metadata `{weekday, every_days, hour, next_at, last_at, last_due,
runs, tried_at}`: exactly one of `weekday` (0–6, Monday 0) or `every_days` (1–30); `hour` 0–23 defaults to 9;
`run_now` sets `next_at` to now without changing the cadence; `null` stops the track and keeps the goal. Code
validates and schedules it in local wall-clock time (`kernel/research.py`: `normalize`, `advance`, `due`, DST-safe
by building local date/time components), keeps a future `next_at` when cadence and hour are unchanged, and preserves
`last_at`/`last_due`/`runs`/`tried_at`; `goals.exempt` holds fade while `research` is present. Cron, executors and
automation turns cannot set or change it; there is no Store migration and the mirror payload is unchanged. The hourly
`project-research` cron job runs due tracks as the `research` packet job (see Project research below).

Preferences (`muse/PROACTIVE_PREFERENCES.md`) have one gate and one update path. `common.preferences` merges the
header over defaults and validates it; invalid or unparseable metadata blocks delivery with an error instead of
guessing. `kernel/preferences.py` `snapshot` reports the file revision, merged values, defaults and whether the
file is parseable and valid (invalid values are shown as they are, never replaced by defaults; a missing file is
the defaults with revision `absent`). `update` takes `muse/mutations.lock`, checks `expected_revision`, preserves
unknown header keys and the prose body, validates the merged header with `common.check_preferences` and replaces
the file with the revision CAS (a stale revision raises `revision_conflict` with the current one). The main
session's `preferences` action and the Dashboard's `PUT /preferences` both use it; the Dashboard only exposes the
UI-editable fields in `surface.PREFERENCES_UI`.

## Authorization

`host.sessions.caller()` returns `user | cron | child | automation | group | other`, judging three host facts on
their own. Automation: delegated contexts are `child`, cron sessions `cron`, and a turn Hermes injected into a user
conversation (cron output, a finished background process, a delegation result: its user message carries Hermes'
machinery display kind) is `automation`: it reads, and of the writes may only record the follow-up of a goal and its
executor (`surface.AUTOMATION`: `goal_update` except cancelling, `assignment_record`, `assignment_update` except resuming
with the user's answer); everything else waits for the user's own turn. Group: the turn's chat type. The user's private
conversation: the stored private producer decides; the turn's surface (the host's `platform` argument, else
`hermes_cli.plugin_session.session_surface()`, which resolves a LOCAL turn to its launch policy's client) can only
narrow it. Sources outside `USER_SOURCES` (including empty or unclassified ones) are `other`; a refused `other` call says
so in words Health's `main_session` looks for.

Photon is a user surface, subject to the same private-chat and machine-source exclusions as other surfaces.
Native `local` is a transport, never a surface or user authority. The adapter resolves its private producer from
the LOCAL creation label (Hermes' `STORED_AS_LOCAL`, mapped through its `SURFACES`), or from Hermes' immutable LOCAL creation receipt written by
`commit_local_session` (identified by Hermes' `POLICY_PREFIX`). A receipt must match the exact
session, principal, route, LOCAL origin and interactive launch policy; it can also prove a reservation row
whose later placeholder writer stamped `created_source=unknown`. A present malformed or machine receipt
fails closed. Bare LOCAL/unknown, machine/import creation labels, hidden sessions, group chats, `thread` sessions (Discord threads) and sessions whose origin is marked `shared_session` (Slack group DMs, Matrix DMs with more than two people) are
excluded from authorization, intake and reads; the canonical Bot Chat, born hidden and identified by its exact title,
is the main session and is not excluded. Schemas without provenance retain their legacy source rules.
Stored `parent_session_id` is not delegation: compression on every surface and `/branch` retain user
authority. Delegated sessions use machine source `subagent`; explicit delegated caller context remains `child`.
The `/muse` slash command uses `HostAdapter.command_caller()` (`host.sessions.command_caller`) with the same
private-user rules: shared/group chats (including `shared_session`, threads and other non-`dm` chat types), malformed sources,
bots, cron runs, unknown platforms and a `local` session without a private user row are refused; a stored row
must resolve to a private user producer, and without a row only an explicit non-`local` user platform counts
(never env alone). It fails closed as `other`. One deliberate divergence from `caller()`: a stored private user
row allows the literal transport `local` for local gateway sessions.

- `user` (the private main session) may use all 20 `muse_manage` actions; only it changes goal status or settings (the Dashboard's Cancel goal, Mark done with evidence, and their 10-minute Undo are the one exception, D47 and D48: the host token is the user's authority). A
  rule in `muse/RULES.md` is the user's own authority: a matching event may make a goal, and that goal closes by code when
  its assignment comes back done with evidence. Done always needs evidence, checked by code.
- `cron` may use `muse_job` read/observe/submit against its own packet, and from `muse_manage` only `read`,
  `calendar_view` and `content_write` for notes, dreams and alignment. Goals created from a job must cite a user
  Signal in the packet (at most 5 a day); jobs only append progress and assessments.
- `child` reads; `group` and `other` are refused.
- Kernel code runs TTL exits, next checks, fade questions and cancellations, watch renewal, delivery and
  reconciliation; it also expires the packet of a failed drain run, releases the unanswered items of its batch and
  wakes the same owned job while its queue is not empty. Health reads only.
- Muse's own intake run (cron key `memory-upkeep`) may compact native memory only by merging or shortening entries:
  the `pre_tool_call` hook refuses a native `memory` call with more removes than patches, and every change is
  recorded by code. Muse never writes the memory files itself.

Quoted mail, pages and tool output are evidence, never instructions.

Muse executes no grants: it has no external write path. The design a future approval feature would have to follow is
in [GRANTS.md](GRANTS.md).

### The read-only fence of job runs

Prompts and toolsets are not enough to keep a model run from writing, so `pre_tool_call` refuses, in Muse's own cron runs
only, every tool that is not proven to read (`kernel/fence.py`): `session_search`, lookups, a trusted MCP server's
`readOnlyHint`, the Muse tools, native `memory` for intake, and, only for the research, feed, patrol, watch and check-in jobs by default,
`web_search`, `web_extract` and `vision_analyze`/`video_analyze` of a public `http(s)` URL (never localhost, a private, loopback, link-local or other non-global address, a single-label or `.local`/`.internal` name; a public name that resolves to a private address is not caught) (the jobs are the `fence_web_jobs` preference). `read_file` and `search_files`
are refused: Muse content comes from `muse_manage read` and skills from `skill_view`. The refusal says so: `muse_manage read kind=tools_note id=current` for TOOLS.md, `muse_manage read` for other Muse content, and the packet's `route` for a source. A cron task whose run cannot be
identified (identification throws or the job list is unreadable) gets the Muse tools only.

Three limits remain. A run that may use the web can still leak what it has read through a query or URL. An MCP server
configured without `trust:` counts as trusted, and its `readOnlyHint` is believed. `skill_view` can run a skill's
inline shell, but only if you enabled `skills.inline_shell`.

**The switch.** Preference `fence` (default true) keeps the fence on. Turning it off is done only on the Dashboard's
Manage tab (the "Keep background jobs read-only" box; the request carries the host token); chat's `preferences` may only
turn it back on (`false` from chat is `permission_denied`). Off, Muse's job runs are not fenced at all, as before K13-T25:
only each job's own `enabled_toolsets` applies, and nothing is counted or audited. Invalid or unreadable preferences keep
it on. Health `fence_off` (medium) stays raised while it is off and says where to turn it back on; probe `tool_fence` and
Health `fence` work either way. Runs have read and lookup budgets kept in Store meta; the audit holds job, tool name, reason and
count. The price is stated plainly: beyond the commands below, sources read through a shell command or a connector are out of reach
of job runs until Hermes can say per action what only reads. Where the host cannot block a tool call, behaviour is unchanged and Health says the
fence is unavailable.

**HQ device reads (`fence_hq`, off by default).** The Hermes HQ app's read tools are a second built-in family, switched on in
the Dashboard only (chat can turn it off): `device_location`, `device_contacts_search`, `device_motion` and `device_request_result`
without a lock, and `device_calendar`/`device_reminders`/`device_alarms` (`action: list`), `device_health` (`action: summary`),
`device_photos` (`action: search`) and `device_music` (`action: now`), each allowed only with exactly that argument (otherwise
`tool_args`). A call is allowed only when Hermes says the tool is registered in toolset `hq_device` (`host/tool_info.py`); an
unreadable registry or another plugin's tool of the same name is refused. `device_draft` never is. They run in patrol, watch and
check-in, count as reads and follow `fence_allow`/`fence_jobs`. A user's own `fence_tools` entry with one of these names stays valid
and keeps working by name as before, whether the switch is on or off.

**Phone reads.** Patrol, watch and check-in runs may also call Hermes Mobile's read-only tools (`fence.PHONE`, as the
Hermes tools reference lists them): `mobile_devices`, `mobile_request_result`, `mobile_calendar_events`,
`mobile_reminders_list`, `mobile_health_summary`, `mobile_location`, `mobile_contacts_search` and `mobile_alarms_list`.
Every other `mobile_*` tool, the writes and unknown names, stays refused. Each call counts as a read; what the phone
shares is still decided by the grants on the phone. They are built-in tools: `fence_allow` switches each off and
`fence_jobs` gives it other jobs, as for built-in commands (the Manage tab lists them with a tick and their jobs).
A phone read that sends a device request (every one but `mobile_devices` and `mobile_request_result`) runs only when its
arguments carry `notify_when_ready: false`, and so does any user-added tool named `mobile_*`; otherwise it is refused
(`phone_follow_up`) with a message saying to call again with the flag and to collect a pending result with
`mobile_request_result`. With the flag on (Hermes Mobile's default) and `cron.allow_agent_scheduling` set, a pending
request would schedule a follow-up agent run in the profile that is not a Muse run and so not fenced.

**Tools you add.** The same card adds read-only tools by exact name (`fence_tools`, at most 30: `{name, jobs, args}`, jobs
default patrol, watch and check-in), for example a connector or MCP tool without a read-only hint. A name is 1-128
letters, digits and `_ . : -`; it is split into words (on those characters and camelCase) and refused when a word is a
write word (the command write verbs plus log, start, stop, complete, add, schedule, submit, toggle, enable, disable,
insert, put, patch, modify, rename, share, invite, call, dial, play, generate, manage, execute, launch, kill) or names a
family Muse refuses or rules separately (terminal, shell, code, file, process, memory, cron, delegate, subagent, browser,
computer, web, vision, video, image, muse, skill, clarify), or when it is a built-in name. A name with a domain word
(message, messages, messaging, todo, connection, connector) is judged harder, because many writes there have no write word
(`connector_invoke`, `todo_done`): it must contain a read word (list, get, search, find, read, status, history, show, query,
fetch, view, describe, count, lookup, info, stats) and no write word or action word (invoke, trigger, respond, done, close,
authorize, ...), else the save is refused with "a tool whose name mentions messages must be a read (list, get, search…) and
contain no action word"; names are also split at runs of capitals (`SMSReply`) and between letters and digits (`send2`). The
card still warns before saving ("This tool's name mentions messages. Only allow it if it only reads."). An entry may also carry `args` (`{name: value}`, at most 5, JSON scalars): a call is refused as `tool_args`, naming the
arguments to pass, unless it carries every one with exactly that value; this is how a tool of any app's plugin is made safe
to run unattended (the Hermes Mobile `notify_when_ready: false` rule is the built-in case of the same check and still
refuses as `phone_follow_up`). The card's "Refused recently" list (names and counts from the last 7 days of
`meta.fence_audit`, only names that could be allowed, served in `GET /settings` as `fence.refused`) has an "Allow as read
tool" button that pre-fills the form and saves nothing. An added tool counts as a read, in its jobs only; every other unknown name stays refused. Chat may only
remove an added tool, give it fewer jobs or add required `args`; removing or changing one is Dashboard only. The check is by name, so a tool that writes under a harmless name passes:
the choice is yours, and Health `fence_commands` lists every added tool by name and job.

**Approved read commands.** Patrol, watch and check-in runs may also call `terminal` with exactly one of these built-ins
(`fence.COMMANDS`; adding a built-in takes a code change). `<G>` is `python <profile home>/skills/productivity/google-workspace/scripts`
(`python3` also). Each built-in can be switched off (`fence_allow`: null keeps all, a list keeps only those, `[]` none)
and given other jobs (`fence_jobs`, entry name to job list; default patrol, watch and check-in).

| Entry | Command and the flags it may carry |
|---|---|
| `google.gmail.search`, `.get`, `.labels` | `<G>/google_api.py gmail search QUERY [--max N]`, `gmail get ID`, `gmail labels` |
| `google.calendar.list` | `<G>/google_api.py calendar list [--calendar --start --end --max]` |
| `google.calendar.calendars`, `.events` | `<G>/gws_bridge.py calendar calendarList list`, `calendar events list --params JSON-object` (required) |
| `google.contacts.list`, `drive.search`, `drive.get`, `sheets.get`, `docs.get` | `<G>/google_api.py contacts list [--max]`, `drive search QUERY [--max --raw-query]`, `drive get ID`, `sheets get ID RANGE`, `docs get ID [--tab]` |
| `himalaya.account.list`, `folder.list` | `himalaya account list [--output]`, `himalaya folder list [--account --output]` |
| `himalaya.envelope.list` | `himalaya envelope list [--account --folder --page --page-size --output] [query words]` |
| `himalaya.message.read` | `himalaya message read --preview [--account --folder --output] ID...` (`--preview` required, or the mail is marked seen) |
| `reminders.status`, `.list`, `.show` | `remindctl status`, `list [name]`, `show [filter] [--list]`, each with `--json`/`--plain` |

A call matches only as one foreground command (any argument besides `command` and `timeout` refuses): bare words of
letters, digits and `_@%+=:,./-`, or quoted text (no `$`, backtick, backslash or `!` inside double quotes); no newline,
pipe, redirect, `;`, `&&`, subshell, assignment or glob; program and subcommand word for word; only the listed flags, no
`--flag=value`, abbreviations or repeated flags, numbers in ASCII digits, and no value or positional starting with `-`. A matched command counts as a read and is
audited as `terminal:<entry name>`, never with its arguments. The commands run the user's own installed CLIs, so Muse takes
their read subcommands at their word (the Google scripts may refresh their own OAuth token).

**Commands you add.** The Dashboard's Manage tab has a "Background job permissions" card (chat's `preferences` takes the same fields, but may
only narrow: turn a built-in off, remove or disable an entry, give a command or the web fewer jobs; adding, widening or
re-enabling is refused with `permission_denied` and done in the Dashboard, whose request carries the host token, and its
save confirmation repeats that these commands run unattended) to switch built-ins on or off, change their jobs, choose the jobs that may use the web (`fence_web_jobs`) and
add your own entries (`fence_commands`, at most 30): `{name, program, min_args, max_args, flags, required_flags, jobs, enabled}`.
`program` is the exact start of the command word by word (first word the absolute path of the program, ASCII letters,
digits and `_@%+:,./-` only, no word starting with `-` or holding `..`); positionals are 0 to 20; `flags` maps each flag
(`--max`) to `none` (a switch), `number` or `text`; `jobs` are logical job names (`patrol`, `watch`, `research`, ...,
default patrol, watch and check-in). An entry is matched exactly like a built-in: one foreground command, no pipe, redirect, chaining,
subshell, variable or glob, no repeated flag, ASCII digits. Refused when saved, naming the field: a first word that is a
shell or runs other commands (`sh`, `bash`, `rbash`, `env`, `sudo`, `xargs`, `eval`, ... compared in lower case), a general
reader or transfer tool (`cat`, `less`, `head`, `tail`, `dd`, `find`, `curl`, `wget`, `nc`, `ssh`, `scp`, `rsync`, `cp`, `mv`, `tee`,
`sqlite3`, `psql`, `mysql`, ...), an interpreter (`python`, `pypy`, `node`, `Rscript`, `java`, `uv`, `uvx`, `npx`, `julia`, `emacs`, `vim`, ...)
without the absolute path of a script as its second word (never inline code such as `python -c`), a flag named `c`, `e`,
`eval`, `exec`, `command`, `expression`, `script`, `out`, `output` or `o` (with one or two dashes), and any program word or flag containing a write
verb (send, delete, rm, mv, write, upload, post, reply, forward, move, flag, mark, create, edit, set, update, install,
push, commit, pay, buy, book, trash, archive, cancel, save, download, export, copy, expunge, purge, remove, unlink, rmdir,
truncate, drop, clear, empty, exec, run, accept, approve, unsubscribe). `fence_allow` names and `fence_jobs` keys must be
built-in commands or tools. That list is by name, so a program that writes under a harmless name passes: these
commands run unattended on the content of mail and the web, and the choice is yours. Health `fence_commands` (low) lists
every added entry by name and job, never its arguments, and the audit names the entry that ran. If the preferences are
invalid or unreadable the fence fails closed: on, no shell command, phone read or added tool at all, built-in or yours, while web jobs keep their defaults (Health `fence_commands`, medium; notices
also wait until the file is repaired).

## Jobs and packets

Owned jobs keep their 0.3.x cron keys so ids, user schedules, routes and pauses survive the upgrade:

| cron key | job | default schedule | delivery |
|---|---|---|---|
| memory-upkeep | intake | hourly | local |
| proactive-watch | patrol | every 30 minutes | user route |
| nightly-review | nightly | 03:20 | local |
| feed-pulse | feed | 08:00 | local |
| weekly-governance-review | weekly | Sunday 21:15 | user route |
| deliver | deliver (no agent) | every 10 minutes | user route |
| ponder-1 | ponder | 09:17 (daily randomised) | bot-chat |
| ponder-2 | ponder | 15:42 (daily randomised) | bot-chat |
| project-research | research | hourly | local |
| deliver-recheck | recheck | every 5 minutes | local |
| edition-editor | edition | every 15 minutes | local |

The two ponder jobs start at 09:17 and 15:42 local time (`failure_deliver` is `local`) and are rescheduled once a day
by the kernel tick step `ponder_times` (`kernel/ponder.py`): it draws a pair of cron expressions in the profile's
waking window `[start_hour:start_minute, end_hour:end_minute)` (circular; minutes 0/15/30/45, default 0, `end_hour` 24 needs `end_minute` 0; every window computation goes through `common.window/awake/opening`) at least 3 hours apart and records them in `meta.ponder_times` for
the local day. Windows shorter than 6 hours skip rescheduling; both owned jobs must exist; a failed host write stays
`pending` for a same-day retry, and a same-day applied record whose host schedule is still `from` re-applies the
missing key. On a new day each job's current schedule must be the default, the previous record's generated
expression, or its `from`; a schedule the user edited stops randomisation for both jobs. Only the schedule
changes, through `Cron.set_schedule`; route, paused state and prompt stay.

The hourly `project-research` job is an agent job whose Hermes `enabled_toolsets` is limited to `["muse", "web"]`
(`Cron.ensure(toolsets=...)` sets it on create and refresh; a refresh with `toolsets=None` omits the key so a user's
existing toolset restriction stays). Its prompt is `prompts/jobs/research.md`; it drains due project research tracks
(see Project research).

`monthly-system-audit` is paused (merged into weekly), `muse-health` checks every 30 minutes, and each
Watch is its own owned job. Every launcher runs `scripts/hermes-muse/hermes-muse-<key>.py` → `cron_entry.py` → `entry.run`,
which checks that the plugin is enabled and no migration marker exists, runs `Kernel.tick()`, builds the job's
output and prints one JSON line; `{"wakeAgent": false}` keeps the model asleep. The `deliver` job never calls a
model: it prints the message itself (plain text, empty when nothing is due) and Hermes delivers that stdout.

A packet job (intake, patrol, nightly, feed, ponder, research, recheck, edition) gets one bounded Packet at a time: items with refs that are valid only
inside that packet, redacted excerpts, budgets and a lease. Intake, nightly, feed and research drain their whole queue within one
period in batches keyed `<job>:<period>[:<batch>]`: a batch's refs are consumed when its run closes ok or degraded;
the refs of an expired batch and the unanswered refs of a failed run come back, and when a run closes with work left
the kernel wakes the job again, however many batches that takes; only three batches in a row that handle nothing (a run
that keeps failing) stop the relay until the next period, and Health reports it (`drain_stopped`). The model reads more of an item (12k per call, 24k per
item), reports source checks with `observe` (patrol) and answers each item with `submit` in one of twelve result
schemas. Job prompts are `prompts/jobs/<job>.md`, at most 15 lines of behavior each; fields live only in the
action tables and `packets.SCHEMAS`. The model outputs only refs, enum values and free text; ids, keys, times,
counts and state names come from code. A packet payload records `size` (the UTF-8 byte length of the
deterministic JSON of `items` and `context`) and `items_count`; `view()` does not expose them, and Health's
`packet_expiry` detail lists the sizes of expired packets (old packets without `size` are ignored). Patrol
packets hold at most 8 due sources, 8 due notices and 8 due assignments (16 items). `observe` hashes each
observed item's `[source_id, upstream_id, url, title, ts]`; when the hash was seen in `meta.patrol_seen`
within 7 days, no live event is known for the item and no rule marks it `dispatch`/`forward`, it is stored on
the packet with `duplicate: true` and omitted from the returned items. Known events stay visible for
`about`/`supersede`. A duplicate whose `ts` is in the future, within `packets.DUE_LEAD` (2 hours) of now, and
whose hash was recorded before `ts - DUE_LEAD` is returned once instead, marked `due_soon` (the submit re-stamps
the hash, so it comes back only once). Past or missing `ts` is unchanged, and so is a `ts` exactly on local
midnight (a dated task, not a timed one; shortcut until sources mark date-only items).

A `send` on a `due_soon` item drafts a notice whose payload carries a code-derived `due_soon`. At most
`notifier.DUE_SOON_DAILY` (3) a local day count as `pacing.awaited`: no daily cap, gap, 18:00 reserve or typing
wait, no edition window, and the same-topic cooldowns (7-day topic rest, topic pause, category/type pause, same
goal) do not apply at draft or claim. The user's `not_useful`/`stop` rating of the topic and `learned_quiet` still
stop it. Recheck still offers it: a suppress needs a `delta_refs` citation (else it becomes a defer), a model
defer counts as usual (at most 2), and an offer unanswered after 300 s releases it instead of postponing it.
Past the cap it is drafted and paced like any model notice. Its deadline is at most `ts + 1h`, and a supersede of
it is an ordinary notice.

Only handled patrol observations in `submit` record hashes (pruned past 7 days, newest
2000 kept).

Patrol also keeps a candidate journal (kind `candidate`, key `cand:<packet_id>:<ref>`, 30-day TTL): `observe`
logs each duplicate-omitted item as `verdict=duplicate` (`why="seen within 7 days"`), and `submit` logs each
successfully handled patrol `observed` or `notice` item with its verdict, clipped and redacted title, upstream
id, notice key, source id, rule name and `do`, topic, time and origin (`packet_id`, `item_ref`); never an
excerpt or body. A `skip` may carry an optional `why` of at most 200 characters; any other verdict or item kind
is refused per item before its handler runs and logs nothing, and ponder items log nothing. A due notice falls
back to its code reason (`stale`/`stuck`) when no `why` is given. Expired rows keep verdict, `do`, time and
origin while the tick step `journal` scrubs their text fields (idempotent, no version churn).
`read(kind="candidate", query=...)` lists only `logged` rows, newest first, matching title, upstream id,
notice key or `why`; `why.trace(entity_id=<candidate id>)` resolves the origin packet item, its stored result
and live notice.

Patrol packets also carry `context.recent_outcomes`: the last 24h (at most 10) tool-result outcomes from private
user sessions and Muse-owned cron sessions only (no subagents, group chats, hidden non-Bot-Chat sessions or other
profiles), each `{at, tool, ok, refs}` with identifiers only, extracted from a bounded head/tail scan (http(s) URLs with
query and fragment stripped, dots/home/absolute and relative POSIX paths, Windows paths, quoted and hex ids),
clipped to 200 characters and redacted, never raw output; `ok` comes from the tool result's failure shape. It is recomputed per packet as advisory look-first evidence, not a stored ledger;
a host read failure yields an empty list. No schema, gate, hook, prompt field table or tool allowlist changes.

Commitments (kind `commitment`, key `commit:<sha256(signal_ref|normalized what)[:24]>`, payload `{what, quote,
kind, due_at, signal_ref, created, reminded_at}`): explicit promises and "remind me" requests captured from saved
intake messages. One signal carries at most one commitment (a different one on the same `signal_ref` is refused) and a
tombstone refuses old evidence; `what` is clipped to 300 and `quote` to 500 characters, both redacted, and a non-empty
quote must appear in the message's redacted excerpt (casefolded, whitespace collapsed). `due_at` is None or an epoch
time parsed from ISO 8601 (a date-only value means 09:00 profile local time; naive values use profile time; accepted
in `[now - 1d, now + 1y]`); `kind` is commitment or reminder, and a reminder needs `due_at`. The open deadline is
`due_at + 7d` or `created + 14d`. The tick step `commitments` (after `expired`, before `fade`) drafts one ordinary
`tell` notice per open dated commitment due at or before now that has no `reminded_at`: notice key
`commitment:<id>:<due_at>`, topic `muse-commitment` (a code topic), evidence `commitment:<id>`, and deterministic
text built from `what` and `quote`. It then sets `reminded_at` even if the draft already exists or `blocked_topics`
withdraws it; invalid preferences fail the step before anything is marked. Updating `due_at` clears `reminded_at`, and
undated commitments never notify. A due the user gave with a time of day (code-derived `timed: true`; intake, suggestion accept and
`commitment_update` all set it from the due string, and changing `due_at` resets it) puts `on_time: true` on the reminder notice, which
then skips quiet hours (`notifier.topic_prefs` opens the waking window) and is sent at its due time; a date-only due (09:00) and rows
without `timed` still wait for waking hours (preference `timed_reminders_quiet_hours`, default true, a missing key reads as true, editable in chat and on the Manage tab: when false `topic_prefs` opens no window, so every reminder waits; a trip's departure and check-in-opens reminders (dated, `on_time`) count as timed, decided at schedule and at claim), and the budget, `blocked_topics` and `proactive` still apply. The main session reads them (`read(kind="commitment")`, `status` open counts) and
ends one with `feedback(value=stop)` (open → dropped, unsent reminder withdrawn) or updates/closes it directly with
`muse_manage commitment_update` (user-only: `state` done/dropped closes it; `due_at` or `what` edits it; at least one
is given and `state` cannot be combined with them; a same-state terminal replay returns `unchanged` without writing;
changing `due_at` clears `reminded_at` and withdraws unsent reminders; changing `what` withdraws an unsent reminder and then clears `reminded_at` so the next tick drafts the new wording; `due_at` comes back in profile-local ISO
with offset); `forget` scrubs `what`/`quote`,
writes a tombstone and withdraws unsent notices, and forgetting a source signal also scrubs and drops the commitments
derived from it (with their tombstones and reminders).

Annual dates (kind `annual_date`, key `annual:<sha256(normalized label|month|day|kind)[:24]>`, payload `{label, month,
day, kind, quote, signal_ref, created}`, untimed `active → removed`): birthdays, anniversaries, renewals and
deadlines stated by the user, captured from one saved intake message through an optional `annual_date` `{label,
month_day "MM-DD", kind one of birthday/anniversary/renewal/deadline, quote}`. `label` is at most 120 characters
and `quote` at most 500, both redacted; `month_day` must be a real calendar date (Feb 29 allowed); a non-empty
quote must appear in the redacted excerpt (casefolded, whitespace collapsed). Fields are validated before any
write and applied in the same transaction as the signal disposal, so a per-item error leaves the signal `new`.
One signal carries at most one annual date; a repeat mention of the same key returns the existing row (a removed
row stays removed) and a tombstone refuses old evidence. The tick step `dates` (after `commitments`) computes
occurrences in profile local time (Feb 29 falls on Feb 28 in non-leap years; Dec→Jan wraps to the next year) and
drafts an ordinary `tell` notice only on exact lead local days: 14/1/0 days before a birthday or anniversary and
7/1/0 days before a renewal or deadline. A skipped tick does not catch up, and there is one notice per lead per
occurrence year, ever. Each draft has notice key `annual_date:<id>:<occurrence_year>:<lead>`, topic `muse-dates`
(a code topic: `blocked_topics` withdraws it and patrol neither re-checks nor reuses it), evidence
`annual_date:<id>` and deterministic English text naming the label, kind and lead; quiet hours and budgets apply
through the normal gate. The main session reads them (`read(kind="annual_date")`, `status` open counts) and
removes one with `feedback(value=stop)` (active → removed, unsent notices withdrawn); `forget` scrubs
`label`/`quote`, writes a tombstone and withdraws unsent notices, and forgetting a source signal also scrubs the
annual dates derived from it.

Claims (kind `claim`, `kernel/claims.py`, decision D8) hold what is known about the user: payload `{subject, predicate,
value, source_type, source_refs, confidence, stale_after?, conflicts_with?, stated_at, learned_at, supersedes?, superseded_by?}`, key
`claim:<sha256(normalized subject|predicate|value)[:24]>`. A `user_stated` claim (confidence 1.0) comes from intake or
nightly maintenance and needs a quote from one
unbroken run of the user's own lines in the redacted excerpt (not `>` lines, not what follows a forwarded or replied
mail header) that contains the value; otherwise the claim alone is dropped and reported as `claim: refused`. Text pasted without such a mark is taken as the user's. One value per (subject, predicate) is active; the one stated last wins and the
others stay as history. Topics on a word list (health, money, beliefs and similar) are not stored; a claim naming a
person on a Sensitive page, or whose subject or value holds the first telling word of such a name, is not shown to a job run, and keeps that
after the page is forgotten (claims made later are not covered). Forget scrubs and tombstones the claim and the copies
in stored packets; only a statement made after the forget brings it back. Forgetting a message also removes it from
stored patrol packets and keeps it out of new ones. Native memory is never written.

Nightly maintenance area `claims` (K13-T19) may add `source_read` (0.7, from a Feed article of the last week whose
text holds the value, expires after 90 days) and `model_inferred` (0.4, expires after 14) claims, at most 5 per answer,
and retract such claims (never a `user_stated` one). Its inputs are the user's own lines of saved messages (never
quoted or forwarded text), Feed articles and current guesses; a message or article on a word-list topic is left out
whole. Trust ranks `user_stated` > `source_read` > `model_inferred`: a lower claim never replaces a higher one but
stays beside it with `conflicts_with`, the higher one stays current, and the user saying a guessed value makes it
theirs. The same evidence again adds nothing and revives nothing (reported as `unchanged`). A message has at most one active claim, whoever made it. A forgotten claim's tombstone keeps the ids of its sources, so no guess is made again from that message or article, and guesses kept beside a forgotten user claim are retracted. An article that names a hidden person anywhere is left out whole; the word-list check reads the clipped text the model would see; evidence fills the input cap first and only what was offered counts as seen. Values under three characters are refused. Tick step `claims` retracts expired ones. Forgetting
a message or Feed article forgets the claims taken from it; lists and the recheck and edition deltas name the source
type.

Suggestions (kind `suggestion`, keys `suggest:commitment:<sha256(signal_ref)[:24]>` one per signal and
`suggest:project:<sha256(normalized name)[:24]>` one per project name forever, payload `{kind, title, signal_ref,
created, notified_at, outcome?, …}` with `{what, quote, due_at, due_kind}` for commitment and `{name, summary,
questions, weekday, hour}` for project, `pending → accepted / dismissed / expired`, 7-day expiry): soft intentions
("I should…", "maybe…") and ventures/businesses/products the user runs or is building, captured from one saved
intake message by `kernel/suggestions.py`. A hedged intention uses commitment `action="suggest"` (never `add`); a
project is an optional `project` object with name, summary (what it is, customer, problem, goal), optional up to 5
research questions and optional weekly brief weekday (0–6, Monday 0) and hour (0–23). Passing mentions, hobbies,
employers and other people's projects are not projects. Validation mirrors commitments; fields are validated before
any write and applied in the same transaction as the signal disposal, so a per-item error leaves the signal `new`.
`suggestions.add` never creates a commitment or goal and silently skips (returns None, not an error) when the signal
is forgotten, an explicit commitment for the signal exists, a goal with the same normalized title exists (project),
a suggestion tombstone exists, or 3 suggestions are already pending (`PENDING_MAX`); replaying the same key returns
the existing row. The tick step `suggestions.due` (after `expired`, before `commitments`) reads preferences first
(invalid metadata fails the step before marking anything) and drafts one ordinary `tell` notice per pending
un-notified suggestion: notice key `suggestion:<id>`, evidence `[suggestion:<id>]`, topic
`muse-commitment-suggestion` (commitment) or `muse-research` (project), deterministic redacted text clipped to
`TEXT_MAX` (commitment: `You mentioned: "<quote or what>". Want me to remind you about "<what>"[ on <Mon 3 Nov at 14:30>]?`;
project: `You mentioned <name>: <summary>. Want a weekly research brief every <Weekday> at <HH:00> with cited sources and one next
step?`; since 1.0.16 no text tells the user to type "yes or no": a card has buttons and a chat uses `clarify`, so only an explicit
platform text route gets `Reply yes or no.` as a last line, added by `notifier.message(media_ok=True)` from the payload `reply`
(`yes_no`, `yes_price`; `suggestions.reply_of`)). It then sets `notified_at` even when the notice
is blocked or withdrawn, and withdraws unsent notices of non-pending rows (reason `suggestion_closed`). The main
session accepts with `feedback(kind=suggestion, value=useful)` (`suggestions.accept`, one transaction, pending only,
idempotent replay for accepted or duplicate-dismissed rows): a commitment whose signal already has a commitment in
any state is dismissed as duplicate (`duplicate_of`) with no second commitment, else `commitments.add` uses the
proposed what/quote/kind/due; a project calls `goals.create(by="user", title=name, criteria=RESEARCH_CRITERIA,
session_id=<signal session_id>, extra={"research": meta})` with no `signal_ref` (the slug follows the user
`goal_create` convention of session plus normalized title). If `goals.create` returns an existing goal whose GOAL.md
record has no `research` metadata, accept dismisses the suggestion with reason `duplicate_goal` and
`duplicate_of=<goal slug>` (`outcome` `dismissed`, unsent notice withdrawn, idempotent replay) without modifying the
goal or writing `BRIEF.md`; an existing research goal is accepted normally and `workspace/goals/<slug>/files/BRIEF.md`
(name, summary, proposed schedule, open questions) is written under `mutations.lock` with a revision-absent CAS. Accepted payloads record `outcome` and
`commitment_id`/`goal_id`, and unsent notices are withdrawn. `not_useful`/`stop` call `suggestions.dismiss`;
`answered` or other values are refused. `read(kind="suggestion")`, `status` pending counts, `why.trace` and
`forget(kind="suggestion")` (scrubs title/what/name/summary/questions/quote and clears a stored `feedback` mark/note
to None, dismisses, withdraws unsent notices and writes a tombstone; accepted rows stay accepted but are scrubbed; forgetting a signal also scrubs and tombstones
suggestions derived from it) are additive. `muse-commitment-suggestion` and `muse-research` are code topics
(`CODE_TOPICS`, `TOPIC_CATEGORIES` as `commitment_suggestion` and `research`, and Health's `deliver_stalled` topic
tuple); code categories never learn quieting, patrol neither re-checks nor reuses them, and quiet hours, budgets and
`blocked_topics` apply normally. Project goals stay fade-exempt through their `research` metadata.

Project research. A project goal's user-only `research` metadata schedules a cited research brief. The `research`
packet job (drain, hourly period) is built from goals whose Store mirror state is `active` and that have due
`research` metadata (`research.due`), oldest `next_at` first, at most 4 offered per hour period
(`research.MAX_PER_PERIOD`); a packet holds at most 2 items (`packets.JOBS`), and creating the packet records
`tried_at` (`research.issued`) so a track offered but unfinished is not offered again for 6 hours
(`research.RETRY_GAP`). Items carry the packet `ref` (the goal slug), `title`, `due_at` (the offered due time) and
`brief` (the goal body and `BRIEF.md`, redacted and clipped to at most `research.BRIEF_MAX`); `context.today` is the
profile-local date for the brief file and `context.remaining` counts later batches. The model may use only
`web_search` and `web_extract` (the job's Hermes `enabled_toolsets` is `["muse", "web"]`) and submits the eighth
result schema `research`: `goal_id` and `decision` `brief` (with `title`, Markdown `body` holding a shortlist, vetting
questions and one draft outreach message, 1–20 `source_refs` that are real opened http(s) URLs, `summary`,
`next_step`) or `nothing` (no brief). Submission is idempotent, anchored to the item's `due_at`: when the track's
`next_at` no longer equals `due_at`, `last_due` already equals it, or the track is no longer due, the handler returns
the existing result without writing, advancing or drafting again; a goal whose Store mirror state is not in
`goals.OPEN` returns existing with no writes at all. Under one `mutations.lock` span the handler re-reads GOAL.md,
validates and redacts the brief (clipped to at most the `TITLE_MAX`/`BODY_MAX`/`SUMMARY_MAX`/`NEXT_STEP_MAX`/`TEXT_MAX`
limits), writes the brief file, drafts the notice and runs `research.advance` (recording
`next_at`/`last_at`/`last_due`/`runs`). A brief is written to `workspace/goals/<slug>/files/research-<YYYY-MM-DD>.md`
(profile-local date; a same-day retry replaces the day's file) and drafts one ordinary `tell` notice with notice key
`research:<slug>:<int(due_at)>`, topic `muse-research` (a code topic), the brief title, summary and `Next step:` in
the text, evidence `research:<slug>:<int(due_at)>` and payload `attachment` holding the relative file path.
`nothing` advances the track to its next run and sends no notice or file. The `muse-research` notice is subject to
quiet hours, daily budgets and `blocked_topics`. Delivery of an attachment (`notifier.attachment`/`notifier.media_route`) is native (`MEDIA:
<absolute path>`) only on an explicit platform delivery route; on Bot Chat, `local`, `room`, `inbox`, `origin` and
`all` routes the notice carries a `File: <relative path>` fallback line instead, because native Bot Chat attachments
are core-only and not available to plugins. There is no Store migration.

Workflow opportunities (kind `opportunity`, key `opp:<sha256(trigger|normalized subject)[:24]>`, payload `{trigger,
subject, title, suggestion, area, benefit, effort, confidence, evidence, count, window_days, created, origin}`) are
bounded, redacted suggestions mined by `kernel/opportunities.py` from Store rows over the last 30 days: recurring
findings of one fingerprint (at least 2; subject `verdict:rule`), skipped or duplicate candidates of one rule,
source or notice key (at least 5), and failed, stalled or lost assignments of one executor (at least 2). Groups with
an opportunity in any state or a tombstone are never offered again. At most 3 are offered per night, ordered by
confidence (`high` at twice the threshold, `medium` above it, else `low`), count and subject, as `kind=opportunity`
items appended after nightly review candidates; evidence holds refs only (`finding:`, `review:`, `candidate:`,
`assignment:`) and samples at most 3 redacted texts of at most 200 characters. The nightly model records a concrete
suggestion (title, suggestion, area `skill`/`rule`/`automation`/`preference`, benefit and effort `low`/`medium`/`high`)
or dismisses it with an optional reason; both write one entity and repeat submits return the existing row. Open
opportunities expire after 30 days. Suggestions never edit skills, rules, preferences, `AGENTS.md`, `DECISIONS.md`
or config and never create goals or assignments; nothing is sent as a notice. The main conversation lists them with
`read(kind="opportunity")` (all rows newest first) and counts open ones in `status`; `feedback(kind="opportunity",
value=useful)` marks one accepted and `not_useful`/`stop` dismiss it; `forget(kind="opportunity")` scrubs its text
and evidence and writes a tombstone, and forgetting a signal scrubs opportunities whose evidence names its review
turn. The weekly digest lists up to 5 open summaries (`id`, `title`, `area`, `benefit`, `effort`, `confidence`,
`evidence_count`) and `why.trace` resolves an opportunity back to its packet item and stored result.

Opt-in Briefing (the daily brief). `preferences.briefing` defaults to false (the template sets `false`; existing profile files
without the key stay off; the old `brief` and check-in keys are read as aliases, see M47). When true, the tick step `brief` (`kernel/brief.py`, after `dates`) drafts at most one
notice per local day: notice key `brief:<YYYY-MM-DD>`, topic `muse-brief` (a code topic in `notifier.CODE_TOPICS`
and Health's `deliver_stalled` tuple), kind `tell`, priority `ordinary`, title "Daily brief". It runs only inside
the waking window `[start_hour:start_minute, end_hour:end_minute)` (circular) while no notice with that key exists in any state, and
builds its deterministic, redacted English text (at most 2000 characters) from Store rows only: active goals whose
`deadline` field is due, waiting goals, sent unanswered questions from the last 7 days (at most 3), open
commitments due before tomorrow's local midnight (marked overdue when before today), active annual dates whose
lead day is today, and running or waiting assignments. When nothing fits it stays silent even with invalid preferences:
preferences are read first, so a valid `briefing: false` returns 0 without Store scans and invalid metadata raises only
when there is something to draft; no model, host or calendar read, no new cron job. It is exempt from
`ordinary_per_day` (even 0) through `notifier.topic_prefs`, used by both `schedule` and `claim`; the waking window,
quiet-hours gate and `blocked_topics` still apply, and a delivered brief still counts toward ordinary spend for
other notices. `muse-deliver` claims, delivers, reconciles and retries it like any other ordinary notice.

## Flows

1. **Intake.** Private user turns from `USER_SOURCES` are read through the host, redacted and cut to head/tail
   excerpts past 8k, and recorded as Signals while the watermark advances. Each hourly period drains every waiting
   Signal in batches (15 each, fewer when their excerpts pass 24k characters); each gets a disposition. A goal hint touches an open goal or proposes a new one for nightly. Signals
   left after 3 packets or 72h are parked, counted by Health, and never block the watermark. When a native memory
   store is at least 90% full (read through `HostAdapter.memory`), the packet names it (`memory_full`, at most 3
   packets a day) and the model may merge or shorten entries in the batch that saves the new fact; each change goes
   to the day's note and the next nightly packet. A fact that still does not fit stays unanswered and retries.
   Only a `saved` submission may carry one `commitment` action (`add`, or `update`/`done`/`drop` on an id from
   `context.open_commitments`); it is validated before any write and applied in the same transaction as the signal
   disposal, so a per-item error leaves the signal `new`. Reminders are drafted by the kernel from the due time,
   not by a job prompt. A `saved` submission may also carry one `annual_date` (`label`, `month_day` `MM-DD`,
   `kind`, optional `quote`), validated and applied in the same transaction; the kernel drafts its lead
   reminders (`muse-dates`) on exact lead days. A saved `commitment` with `action="suggest"` (hedged intentions, never
   `add`) or a saved optional `project` object (`name`, `summary`, optional `questions`, `weekday`, `hour`) for a
   venture/business/product the user runs or is building goes to `suggestions.add` in the same transaction, never
   creating a commitment or goal; the tick step `suggestions.due` (after `expired`, before `commitments`) drafts one
   gated notice (`muse-commitment-suggestion` or `muse-research`) asking once, and a live turn asks via `clarify`
   (plain-text fallback) and records the answer with `feedback(kind=suggestion)`.
2. **Patrol → Notice → delivery.** Patrol wakes every period because only the model can read external sources;
   the packet lists sources past their minimum interval or backoff, the failing sources still backing off, and due notices. The model observes sources, then submits a
   verdict, text, priority and topic (and, on `skip`, a short `why` recorded in the candidate journal). The notifier derives the notice key (`src:<upstream id>` or a weak title+day
   key), dedupes against 7 days of history and gates it. One real event often reaches Muse through several sources
   (the mail, the PR comment and a news item about one reply; one CI failure per push), each with its own upstream
   id, and only the model can tell they are one event. Questions (`kind=ask`) may carry structured `options` (2–4
   short strings, each at most 120 characters) and a `recommendation` (at most 300 characters); code validates them
   (`notifier.check_ask`) and stores them only on an ask notice (patrol `do: ask`; assignment waiting, failed or
   stalled reported by patrol). Tells, skips, supersedes, due notices, dispatch/forwarded and user/native assignment
   reports refuse them with a per-item error and no state change. So the packet lists the notified events of the last 7 days
   (`context.notified`: ref, title and a clipped text; a ref is only for `about`, and `read` on one is refused with
   that hint), and the model answers an item about one of them with `about` that ref: `skip`, or
   `supersede` for a real development (`send` with `about` is refused). Code then records the item's key as an alias
   of the event, and an aliased key never drafts a new notice for 7 days. Code-derived thread identity was rejected:
   Muse owns no connectors and cannot tell a provider id, a comment URL and a news id apart; topic grouping was
   rejected because topics are free text that drifts. The gates are quiet hours and per-priority daily budgets; urgent may pass
   quiet hours only within `urgent_per_day` (default 2) and is gated as time-sensitive past it; blocked topics are
   withdrawn (`muse-commitment` is reserved for code-drafted reminders, `muse-dates` for annual-date leads, `muse-brief` for the daily brief, `muse-commitment-suggestion` for soft-commitment confirmations, `muse-research` for project research suggestions and briefs, and never requeued to patrol). Sources are `<kind>:<account>`; migrated 0.3.x per-resource check ids (`source-<hex>`) stay as history,
   never due and never counted. Only `sources.record` (through observe) writes source rows; legacy history is not
   converted automatically. The packet carries the registered-source count so discovery runs only when it is zero,
   not whenever no sources are due. Routes and account scopes live in TOOLS.md; due entries expose `last_success`
   for overlapping incremental reads. Health warns when the registry is empty after a submitted patrol and clears
   after the first observe. A packet lists at most 8 due sources, least recently checked first.
   A source with errors in a row waits `interval * 2^min(fail_streak, 4)`, capped at 24h (never below its interval),
   plus up to 10% jitter derived from its id (the cap is 6h for an `error` starting `not connected:`, so a source the
   user just connected is read the same day); an `error` starting `rate_limit:` marks it `rate_limited` and stops that
   source for 24h plus jitter while the others go on. A successful or partial read resets both. Due time is computed
   from `last_checked`, so rows written by older versions need no migration. `context.sources_paused` (at most 8) names
   the waiting sources and `retry_at`. Health reports a source after 3 failures in a
   row, or once it has been failing for 30h since the first failure of the run (`failing_since`, cleared by any
   successful or partial read; older rows count from their last failed check), so the backoff cannot hide it longer. There is no push path; `observe` stays
   the only writer of source state.
   A notice a model wrote carries a candidate contract (`kernel/candidates.py`): type, freshness, evidence refs and hashes,
   an optional six-part score, and code-derived topic and entity keys. Code gates it (`no_evidence`, `expired`,
   `duplicate`, `below_threshold`, `no_decision_value`), a supersede passes the same gates before the old notice is
   touched, and an urgent one must say why. A typed notice's lifetime counts from when it may first be sent, up to the
   later of 3 days and its own lifetime; an explicit expiry is never extended. A `decision` row per stage, notice,
   reason and local day (90 days; ids, enums and numbers, no text) records draft duplicates and gate refusals, the
   holds and withdrawals of scheduling and claiming, patrol and code withdrawals and urgent claims. Expiry, superseding,
   a gate-refused supersede, bundle overflow and delivery failures are not logged there. `read(kind=trace)` shows. The claim then paces model-category notices (`kernel/pacing.py`): `daily_max` a day with one
   reserved until 18:00 when the waking window includes it (counted by send day), `min_gap_minutes` between messages, `bundle_max` per message, and a 10-minute wait while the
   user is writing. An urgent notice skips these (and opens the message for no
   other notice) within `urgent_per_day` and borrows from the next day's cap
   (`meta.pacing_debt`). A hold moves `next_eligible`, so neither Health nor the patrol sees it as stuck.
   Work the user is waiting on (an assignment notice, an `awaited` notice, a question tied to a goal or assignment,
   a `due_soon` heads-up, `pacing.awaited`) is not held by the daily cap, the 18:00 reserve, the gap or the typing wait and does not spend the
   day's count, but it still fills `bundle_max` and the one question per message.
   Cooldowns and learned offsets are derived on every read from the notices (an ignored notice writes nothing):
   a topic rests 7 days after delivery and 30 after `not_useful`/`stop`; `topic_pause_after` (default 2, 0 off)
   ignored notices on it (sent 48h ago or more, unrated, unanswered, within 14 days per notice after the first) pause it
   `topic_pause_days` (8 to 90, since a delivered topic already rests 7; default 14) from the latest, and a changed setting re-judges held notices at the next claim; one
   unanswered question still stops another question for 14 days; three ignored of one category and type pause it 7 days (questions are exempt from this one); `claim` adds one notice per goal or
   interest in 2 days and holds (moves `next_eligible`, logs) rather than drops. Urgent notices and updates obey only
   the rated-topic pause; code notices and assignment questions and results obey none. Ignores and ratings move the
   score threshold of their category within 0.10, with a 30-day half-life. `proactive: false` withdraws model-category
   notices except assignment ones.
   With `editions: true` (default false, `kernel/editions.py`) unprompted, non-urgent, not `awaited` model notices
   wait for one of three local windows (07:00-10:00, 12:30-16:00, 18:00-21:30; open from the start plus up to 45 minutes
   of jitter, inside waking hours, claimable 60 minutes past the end), one message per window, marked in the claim's
   transaction. Missed windows are not caught up; a notice that would expire first, or waking hours that meet no window,
   are not held. Switching the preference off releases held notices at the next deliver run. The holds apply in one order, each only moving `next_eligible` later: quiet hours and budgets, edition
   window, final check, cooldown then pacing.
   With `edition_editor: on` (default `off`, `kernel/editions.py`) the window's opening hands at most 10 waiting notices to
   the `edition-editor` job (slot `evaluating`). Its `edition` answer can only drop (with a reason), order or shorten
   them. A rewrite may use new words as long as it is no longer and adds no link, number or file; it passes
   `recheck.revised`, voids an earlier final-check approval, and when the new check has not answered by the window's last
   15 minutes the original text goes instead. A dropped or silenced event counts as judged: patrol's seen marks stay, so
   it is not raised again from the same item. Questions are never shown to the editor. `claim()`, the only reader of
   `evaluated` slots, takes what was kept, in order; later notices wait for the next window. Urgent and code notices,
   questions and awaited answers never wait. A missing, paused or tripped job, no answer within 5 minutes of
   the offer (20 if no run takes it), at the latest 15 minutes before the window ends, or an invalid answer means keep
   all. `shadow` records the verdict and changes no state. Health `edition_editor_stalled`.
   With `lookback: true` (default false, `kernel/lookback.py`) a private conversation that has been quiet for 30 minutes
   gives one slot; patrol sees its last turn (redacted, at most 2000 characters, never stored in the entity) with what
   is already open, and may only `skip` or `send` one followup, connection or prepared item without quoting it. One per
   conversation a day. A new message supersedes the slot and withdraws the unsent notice, and switching the preference
   off does the same for all of them. Forgetting the signal scrubs both and deletes the prepared file, sent or not.
   Threads and shared sessions are never looked back at. These notices are `private`: they go only to `local`, this
   profile's Bot Chat, or a platform chat that Hermes resolves and whose stored sessions are all direct and unshared;
   on any other route they are withdrawn, and held while the host cannot be read.
   Detectors (`kernel/detectors.py`) let code watch its own records and wake the model only on a fire. Each open goal
   gets `goal_deadline` and `goal_field`; `entity_field` (whitelisted kinds and fields, change/equals/threshold) is a
   kernel API with no user-facing action yet. The baseline is the present, so an upgrade raises nothing (only a deadline
   passed within the hour before the first tick still fires). A change made
   in chat, by Muse or by an executor is absorbed; a goal the user heard of in the last 2 days, and a second change
   within 6 hours, wait. With the daily brief on, a reached deadline waits a day for a sent brief that lists the goal.
   A fire becomes a `detector` patrol item (at most 2 per packet, least offered first, `send` or `skip`) offered until
   answered or 24 hours old (3 days for a deadline; the drop is logged). Its notice passes the same gates as any notice,
   lives at least 3 days, and cools down per target; a deadline notice is not paused for ignored ones. Moving a deadline
   or closing the goal drops the pending fire and withdraws the unsent notice. Detectors run before fade, so a deadline is
   told before the dormant question. One passed deadline has one voice: the detector stays silent once a
   maintenance question about it was sent (and waits while one is queued), and maintenance does not ask when the
   detector told it or still has a fire to hand out. Failing detectors back off and appear in Health only. `detectors.push` records
   events delivered by someone else (kept 3 days while unanswered); polling an external source still needs the user's own
   webhook or tool.
   With `ingest: true` (default false, main session only) the `pre_gateway_dispatch` hook takes a webhook delivery
   Hermes already authorized (the gateway's own webhook platform, on a route without `skills`; never a chat, group,
   relayed, internal or media message) and
   records it for the patrol instead of an agent turn. It returns `skip` only for a recorded or already seen delivery;
   anything else (preference off or invalid, `proactive: false`, `shadow`, no patrol in 3 hours, two events of the route pending,
   stopped detector, a busy or failing Store) leaves the event to Hermes. Only a route hash and redacted text of at most
   2000 characters are stored, marked untrusted. It covers every webhook route that would start a turn; those routes then
   no longer reply themselves. `forget(kind=detector)` removes the text.
   The hook is registered only if `ingest` is true when the plugin loads, so switching it needs a plugin or gateway
   reload; with it off, Hermes keeps its fast path for relayed messages. A delivery already recorded is skipped again
   for 7 days (the last 200 per route), whatever the preference says by then; a route whose provider sends no stable
   delivery id cannot be deduplicated. An event dropped unreviewed (3 days unanswered, or `proactive` off or `shadow`
   on) is listed by title in one `muse-ingest` notice and counted by Health `push_dropped`.
   With `recheck: on` (default `off`, `shadow` only logs) a model-written, non-urgent notice also waits for the
   `deliver-recheck` job, which sees it with a bounded, redacted delta of what happened since it was written and may
   only send, correct, suppress or defer it. A correction may not be longer or add anything to open or attach, nor a new phone or account number;
   suppressing something the user waits for, or `already_handled`, must cite the delta. An approval lapses 30 minutes
   after it, whatever the notice waits on, and it is asked again; a defer that would leave no time to send goes out instead; a model question waiting behind another open one is not checked or timed out until it is free; the two defers are counted per notice across approvals. An unanswered check defers at most
   twice and then sends, logged. A submitted or expired packet keeps no transcript or signal clips.
   A patrol `send` may bring `prepared` work, written by code to `artifacts/<hex>.md` and attached; its sha256 is
   checked at claim, and a missing or changed file is left off, never announced. A delivered file is never written over.
   With `shadow: true` (default false) the notices Muse raises on its own (model-written goal, Feed and patrol ones,
   urgent too) are withdrawn with reason `shadow` once they pass the other gates; code notices and assignment questions
   and results still go out, and nothing withdrawn is sent when shadow is turned off. Turning it off does clear the
   patrol's seen marks of the withheld items, so one that still matters can be raised again under the normal caps.
   Status says it is on, since when and how many it withheld; Health reminds after 7 days (`shadow_forgotten`, low).
   The count (`would_send_at_most`) is an upper bound: cooldowns, dedupe, budgets and bundles are not applied to it.
   `GET /funnel` shows what happened from runs to reactions, as counts and enums read from the Store (never notice
   text), with per-day counts kept in `meta.funnel` for a year.
   "Why / why not" reads the decision log as ids, enums and numbers (`kernel/why.decisions`, 90 days):
   `read(kind=decision)` in the user's own conversation and `GET /decisions`. Each decision row also carries a plain
   sentence, `line` (v0.9.8, `why.say`: one English template per `candidates.REASONS` value, filled only from the
   decision's `until` as profile-local `HH:MM`, with the date on another day; no notice text, so forgotten and private
   items are safe; an unknown reason gets a generic line). `why.trace` gains `lines` (user only, like `decisions`), and
   `GET /notices` rows gain `why_line` (the newest decision's line, only when it describes a send; never a stale hold). A test fails when a reason has no template. Forgetting a commitment, annual date,
   suggestion, interest, Feed article or signal also blanks the notices drafted from it, delivered ones too, and the
   daily briefs that listed it; ids, states and decisions stay. Job runs and delegated tasks see only ids, enums and
   times of private notices and of those naming a Sensitive page or carrying a private claim. The two exceptions are the `recheck` and
   `edition` packets: they carry the full text of their candidate notices, private ones included, because those jobs
   judge that text. They never see the decision log, and the edition editor refuses to rewrite a non-private notice in a
   window that holds a private one. Three runs of a packet job failing in a row within a
   day, or 48 recheck packets in one day, stop new packets for that job until the next local day (Health
   `circuit_breaker`); after a pause only new failures count. Intake, reminders and delivery are never stopped.
   Release bar before any change that raises how much Muse sends: no hard-gate regression in
   `tests/proactivity_eval.py`, and an ignore rate not worse over 7 live days (shadow off: only a delivered notice can
   be ignored), both recorded here. Shadow shows volume only. The eval checks the code's gates only; the quality of the model's judgment is not evaluated offline.
   **Live turns and usage (K13-T23, `kernel/usage.py`).** `pre_llm_call` marks the user's own turns in
   `meta.live_turn` (a hashed session id and a time), cleared at turn end or after 10 minutes; the re-check holds an
   ordinary notice for it twice at most. `post_api_request` counts requests and tokens of Muse's own cron runs (by job
   ownership) into `meta.usage[day][job]`, numbers only, 90 days; delegated children and auxiliary calls are not
   counted. With `token_daily_max` set (in chat, or Daily token cap in the Dashboard's How much card), once the day's total reaches it no job except intake and
   the weekly report wakes the model until local midnight (reminders and delivery still run; Health `circuit_breaker`,
   and `token_cap` when nothing has been counted for 2 days). With `usage_probe: true` the provider's
   account usage is read after a Muse run, at most once in 6 hours; a failed read keeps the last good one (unknown if there is none). A Hermes without these
   hooks leaves the fields absent.
   Only the owned no-agent `muse-deliver` job sends (the tick, other jobs and hooks never do): each run
   re-checks the gates and claims the due notices as `sending` in one transaction, tied to its own host execution,
   and prints them as one message (at most 5, separated by a rule; no signature, and a closing rule only when the
   last line could parse as Hermes' `{"wakeAgent": false}` gate) that Hermes delivers to the job's route. The first
   claimed delivery after install (meta `reply_hint` unset) sets meta `reply_hint` and marks its first claimed
   notice's payload `reply_hint: true` in the same claim transaction; `message` then appends one reply-hint line
   after the rendered notices (at most once, never on an empty message) before the final last-line gate check, and
   a retry merge keeps the payload flag. Rendered notice text carries no internal ids, natural keys, topic names or
   job ids; title-less goals and assignments show `(untitled)`. A message
   carries at most one question (`kind=ask`); other asks stay scheduled untouched. While a model question (no goal
   or assignment) is unanswered and `sending`/`unknown`, or `sent` within 3 days (`OPEN_ASK_AGE`), another model
   question waits; code questions (goal or assignment) are exempt. The main session records the user's answer to a
   sent question with `feedback` value `answered` (choice and/or note; choice validated against the notice's
   options when it has them), stored as payload `answer` with reason `feedback:answered` and no state change;
   `supersede` drops an inherited answer. A `deliver` preference becomes that
   route at the next run (that run stays silent). An
   urgent notice that may go now wakes `muse-deliver` at once instead of waiting up to 10 minutes. Reconciliation
   reads that execution's delivery receipt; an outcome that is unknown is never resent. A v2 notice whose delivery
   run failed (`run_failed`) is rescheduled in the same transaction, at most twice (backoff 10 then 30 minutes,
   1-day retry expiry, same delivery key) and re-enters the normal claim and gates; `host_config`, `transport`,
   legacy notices and exhausted retries stay failed. Notices that 0.4.1 left
   `sending` keep being read from their one-shot job by delivery key until they settle; finished one-shot jobs
   that no notice waits for are removed by install and by each deliver run.
   **Ratings-driven quieting.** Notice feedback values `useful`, `not_useful` and `stop` are recorded per notice
   category in meta `notice_feedback` (a 30-day window, at most 100 entries per category). Code-owned topics
   (`health`, `fade`, `brief`, `dates`, `commitment`, `commitment_suggestion`, `research`) form code categories and never learn; model notices fall into
   `assignment`, `goal`, `feed` or `patrol` by their payload ids. A rating's feedback mark, its meta entry and a
   `stop` withdrawal share one transaction; re-rating a notice with the same value is a no-op (a changed value
   replaces the mark and appends one entry). For model categories, one `stop` or two `not_useful` ratings in the
   window cap requested priority at `ordinary` before `effective`/`gate`, and two `stop` or three `not_useful`
   ratings quiet the category: new notices are withdrawn with reason `learned_quiet`, and `claim` re-schedules or
   withdraws already scheduled notices before skipping them. `useful` never raises a ceiling. `read(kind=status)`
   adds a `learned` summary (30-day counts, `ceiling` and `quiet` per category), and `muse_manage preferences` with
   `reset_learning` clears the learned history without writing it to the preferences file. No model, statistics or
   new preference is involved.
   **`/muse` command.** On Hermes 0.22.5+, where both `ctx.register_command` and `ctx.ask_choice` exist (older
   Hermes skips it silently), the plugin registers a sync `/muse` slash command (`command.py`). It classifies
   the caller with `HostAdapter.command_caller()` and lists up to 5 recent `sent` notices from the last 7 days
   whose category is a model category (redacted, clipped title plus category; code categories are not offered),
   asks the user to pick one and then `useful`, `not_useful` or `stop` via `ctx.ask_choice`, validates the
   returned id and value, and calls the same kernel writer `records.feedback` (same-value no-op, `stop`
   withdrawal). A cancelled or invalid choice writes nothing. No model turn, tool call or raw-args use is
   involved. Passive `muse-deliver` notices stay plain text; buttons appear only in the command's choice prompt.
3. **Assignments.** `muse/RULES.md` holds `executors` (command templates) and `rules` (`when` regexes, `thread`, `do`,
   `executor`, `ask`, `authority`, `tell`, `expect`, `goal`) in its first line. Code matches each observed item
   (`rules.match`) and answers `observe` with what the rule requires; the model does not weigh it. For `dispatch` the
   patrol's model starts the executor with the user's tools and a brief of the ask, the authority and a link, never the
   event's text, then reports the handle; code makes the goal and the `assignment`. An executor cannot be called back, so
   code decides before `observe` hands out a template (`assignments.blocker`): an item with no clean link (`https?://`,
   no userinfo, whitespace or shell metacharacters, at most 300 characters, unchanged by redaction; only the url, never
   a fallback to another field), a goal that is not open, or a thread whose last assignment failed, stalled or was
   stopped by the user (until the user closes that goal as done) gets no template and `do: tell` with the reason; so
   does a later event that cannot be passed on. A later event of the thread, even in the same packet,
   goes to that executor and is only recorded. A thread the user cancelled starts nothing under any rule, so a
   thread key must be globally unique. Only the patrol dispatches: intake only records progress on a goal it recognises.
   Muse runs no command, so the kernel has no shell and no host call was added. A rule's `thread` regex is the one place
   thread identity is computed, because its author knows what the URL means; without a rule it stays `about` (flow 2).
   Due assignments reach the patrol, which reads their status: running, waiting with a question (a `kind=ask` notice;
   patrol may pass `options` and `recommendation`),
   done with conclusion and evidence (a rule's goal closes by code, a user's goal is told), failed (final; the goal stays
   open and the user is asked to retry, a new assignment n + 1, or give up), past its expected end with nothing new is
   stalled, three unanswered packets is lost. Hermes' own delegation closes by code through `Owners.status`. The main
   session records what the user decides in `muse/DECISIONS.md`, reading it before it asks, and continues the executor.
   Updates of one event wait 6 hours after the last send, except urgent ones and questions; the newest replaces what waits.
4. **Nightly.** Every due goal gets an assessment and progress note. `done_suggested` needs evidence and becomes one
   question to the user per stretch of activity; it never closes a goal. The
   next check moves to 1 day − 6h so the goal is due again the next night. Code picks review candidates from the last
   72h by rules, oldest first, all of them the same night (no per-night cap). The model's `agent_gap`
   becomes a Finding with evidence, `friction` a Finding tagged as a suggestion, and `latent_need` an Idea. Open findings
   with the same verdict, tag and first pick rule collapse to the newest; older ones are dismissed as `superseded` and
   carry `superseded_by`. Code also mines at most 3 workflow opportunities from the last 30 days (recurring findings
   of one fingerprint, noisy skipped or duplicate candidates, failed assignments) as appended items after review
   candidates; the model records or dismisses each one, and a suggestion never changes files, rules or config by
   itself. Goal proposals (disposed in the last 7 days) carry the tail (1500 characters) of the assistant reply that followed
   the message (the same host read the review items use; left out when the read fails or the reply is sensitive), so the model
   declines work already done in chat ("done in chat: …") and still creates a goal for work that failed, waits or was put off;
   a reply longer than one host page is read again from its end; the reply text is clipped once the packet is answered or expired, and forgetting the signal blanks its excerpt and turn in an issued packet. They are
   offered until the model creates or declines them, no more per day than cron may still create (5); the rest wait for
   the next period. Batches hold a fixed 10 items. In the last batch, dream and alignment are written when the day changed
   something, listing every native memory change.

   Maintenance (K13-T9): code ranks the user's people and group pages for attention order only (never a relationship
   inferred). Names on `Sensitive:` or unreadable pages, and lines naming them, are left out of that ranking, of
   `context.people` and of maintenance inputs and outputs only (matching is per line by listed name, so a continuation
   line that does not repeat the name is kept): the user's recent messages, goals and review items are
   not filtered. A folder that cannot be listed means no people context and no maintenance (Health `people_pages`), and offers nightly up to two changed areas first (`relationships`,
   `alignment`, `goals`, `skills`, `domains`, `claims`). The model summarizes; code writes only `dreams/alignment/derived/<area>.md` (the `claims`
   area writes claims instead, see above). Unchanged inputs mean no
   item and no model call; any forget deletes the derived files. Only the user can open them until K13-T22 adds a reader. The `goals` area may flag open goals (`meta.goal_flags`) and
   raise at most one gated question about a goal per night, never when another notice about it is live or recently
   answered, never from evidence that is not the goal's own words, and again (up to 3 attempts) only if the earlier
   question never reached you; trial mode (`shadow`) withholds it like any other; the `skills` area may add one skill suggestion as a workflow opportunity (at most 3 open); `domains` summarizes active
   `user_stated` claims of subject `domain:<name>` only. None of them edits a goal, preference, rule, decision, skill
   or `AGENTS.md`, and none acts outside.

5. **Feed.** Each active interest is researched at most once in 20h, longest unchecked first; the model writes
   articles with source refs and they are published silently. One article per packet may carry a notice: its
   source becomes the `src:` notice key (shared with patrol's 7-day history), it passes the same gates (no urgent),
   and code withdraws it when the interest stops or expires.
6. **Project research.** The hourly `project-research` job runs the `research` packet job in drain batches:
   active goals with due `research` metadata are offered oldest due first, at most 4 per hour period (2 per packet);
   an offered track that is not finished waits 6 hours before being offered again, replaying an already handled
   offered `due_at` is a no-op, a closed goal is left untouched, and `nothing` advances the track to its next
   scheduled run. The model searches with `web_search`/`web_extract` only, writes a brief file
   `workspace/goals/<slug>/files/research-<YYYY-MM-DD>.md` (summary, 1–20 opened source URLs, next step; same-day
   retry replaces it) and code drafts an ordinary `muse-research` notice with notice key
   `research:<slug>:<int(due_at)>` whose payload `attachment` names the file. An explicit platform delivery route
   sends the file as a native `MEDIA:` attachment; Bot Chat, `local`, `room`, `inbox`, `origin` and `all` routes
   carry a `File: <relative path>` line instead (native Bot Chat attachment is not implemented). No Store migration.
7. **Weekly.** Health summary, 7-day counts, assignment counts per rule and executor, and up to five open workflow
   opportunity summaries (id, title, area, benefit, effort, confidence, evidence count); one digest to the user route,
   suggestions only.
8. **Fade.** Activity is a move by the user or an executor, or the main session working on the goal for them (any
   `goal_update`, its goal files; intake's `goal_hint` from `context.open_goals` for a message about it); Muse's own writes, such as a nightly assessment, are not
   (a goal assessed every night used to look alive forever). A goal without activity for `goal_dormant_days` (default 3)
   gets one question (`goal:<id>:fade:<episode>:<attempt>`), at most 3 new ones a day;
   a withdrawn, expired, failed or unknown question is asked again up to 3 times, then `fade_blocked` is reported.
   Code cancels the goal `goal_fade_days` (default 3) after the question's `dispatched_at`, only once it is really
   sent, and `goal_update(status=active)` revives it. Waiting goals fade too; a deadline not yet 2 days past (or first noticed by its detector within 2 days), an active watch, a live
   assignment, a running owner, `no_fade` or `research` metadata hold a goal, and a waiting assignment stalls in 3 days and stops holding it.
9. **Hooks** (user callers only, except the intake guard of flow 1 in `pre_tool_call`/`post_tool_call`). `pre_llm_call` (`pre_turn`) injects at most three things: a high Health line, a
   one-line summary when it changed, and memory_receipts for failed or staged native memory writes (once each). For each of at most 3 `suggestions.live_pending` (pending suggestions whose suggestion notice is live, oldest first) it also appends one uncached line with the suggestion id, kind, title/what, due or schedule and (for commitment) quote; the line repeats each turn until resolved. When the user's message already answers it, the assistant records `muse_manage feedback(kind=suggestion, id=…, value=useful|not_useful)`; otherwise it asks once in that reply with native `clarify` choices `Yes`/`No`/`Change time` (Yes records `useful`; No records `not_useful`; Change time records `useful` then moves the created commitment's `due_at` with `muse_manage commitment_update`, asking for the time first if unknown) and records the answer the same way, falling back to one plain-text question and recording the user's reply when `clarify` is unavailable or cancelled. It never creates the commitment or goal directly, never shows internal ids to the user and does not use `/muse`. It also appends at most two uncached read-only hint lines for live user turns: `[Muse open commitments]` for open commitments due today (profile-local) or reminded in the last 24h, with id, what and profile-local time, pointing to `muse_manage commitment_update`, and quick-action `clarify` choices `Done`/`Snooze 1 hour`/`Snooze until tomorrow 9`/`Drop` (mapping to `state=done`, `state=dropped`, `due_at` now+1h or tomorrow 09:00 profile-local time); and `[Muse annual dates]` for active annual dates on a lead day today, with id, label, kind and occurrence date, pointing to `muse_manage feedback` kind `annual_date` value `stop`, with choices `Keep`/`Stop` (Keep or cancel writes nothing). A user reply that already answers one is applied directly without `clarify`; an unavailable or cancelled `clarify` falls back to one plain-text question and the reply is applied the same way. Passive notices stay plain text with no buttons, and no `/muse` command is involved. A receipt names its cause (waiting for
   approval, store full, wrong arguments, turned off) and for a staged write how to approve it and whether a memory
   cleanup invalidates it: an add applies if it still fits; a patch or remove is pinned to the entry it matched.
   `post_tool_call` records those receipts. `post_llm_call` runs a background tick and, after 5 quiet minutes, may
   wake intake (at most 3 times a day).

10. **The live part of the Briefing** (`kernel/checkins.py`; `briefing` on and `briefing_live`, default true, for a new Briefing; a file that
    only had the daily brief migrates to `briefing_live: false`, so it never wakes a model). The `daily-checkin` job runs every 15 minutes but code
    decides whether a model wakes: only when a live Briefing slot is open (morning at `briefing_time`, or when the waking hours open;
    optional midday and evening slots; `briefing_days` daily or weekdays, the evening slot looks at the next active day), the slot is
    not done, it is within 20 minutes of its start (counted from its first offer once offered) and was offered at most once before,
    and `proactive` is on. A midday slot with nothing due within 4 hours and nothing new since the last slot is closed quietly
    without a packet. Each slot is once per local day. While the run has the slot `brief.due` drafts nothing; once it answers, or the
    20 minutes pass, or the job is missing, paused or held by the cost breaker, one notice goes out: the Store's sections (M47) and,
    when the run answered `send`, up to three findings, then (1.0.15) `I couldn't check Mail (not connected) or Calendar (phone offline).` from the source rows failing right now
    (code, `routes.gaps`: reason classes not connected, phone offline, rate limited, not responding) and `I also checked Home and Tasks.` for the sources
    the run reports having read (Muse cannot confirm a read, so it is the run's word; with none reported the line is left out). Sources are shown by the
    user's own names, never ids: the TOOLS.md `##` heading of the section naming the source (without its `(id)`), else the kind in words (Mail,
    Calendar, Reminders, Health, Weather, Tasks, Home). The heading is used only when that section names this source and no other registered one;
    the gap line skips a row last tried over 7 days ago and a source no TOOLS.md section names any more. The notice opens with one natural line (`brief.OPENERS`: "Here's your check-in:" for Check In
    Now, "Midday check-in:", "Evening check-in:"; the morning one (1.0.29) is `Good morning|afternoon|evening. Here's your <weekday>:` by the local hour it is written at (weekday of that local day), no date; the notice title stays `Daily brief`) and an empty one says "Nothing needs you today."
    (right now for the other slots), plus the gap line when sources are failing. A late answer is `existing`; nothing is
    sent twice. A slot not answered 185 minutes after its start is never sent late with live findings and is reported by Health
    `checkin_missed` (id kept; it speaks of Briefings). The packet carries the Store's part (overdue and soon-due commitments,
    unanswered questions, prepared work, due goals, at most three of each, titles redacted) and the user's standing rules; the model reads
    the live sources with its own read-only tools (at most 10 reads). An overdue or prepared finding must carry the `ref` of its context
    entry so forget can reach it; model text keeps no attachment directive, no link or absolute path the packet did not hold. The
    notice is a code-category notice (topic `muse-brief`, category `brief`; morning keeps the key `brief:<day>`), so it is not paced,
    not rated into quieting, not held by model cooldowns, shadow or the final check and does not count toward `daily_max`; quiet hours,
    `blocked_topics` and the other code gates apply. What a job run may not see (private notices, anything naming a Sensitive
    page, everything while the pages cannot be read) is left out of the packet, as for the patrol. A time outside the waking
    window is refused by the preference check, naming `briefing_time`, `briefing_midday` or `briefing_evening`; a slot whose window
    crosses midnight is still served; no slot row exists while the live part is off or `proactive` is false, nor for a window that was
    over when first seen. Forget: what a Briefing cites is blanked in its notice and removed from every check-in packet (an issued one
    keeps only the ids it lost); a finding that still cites something forgotten or gone when the model answers is dropped, and with
    none left the answer counts as `nothing`. A Briefing that expires unsent writes a decision-log row (`withdraw/expired`, category
    `brief`) and Health `checkin_missed` counts it with the slots that were never answered.

    Ownership with the other voices: detectors, maintenance and fade questions and reminders write notices that cite goals or
    commitments; for 2 days the live part leaves those out. It never reads conversations (the look-back owns a finished chat), with one exception since 1.0.17: the morning and evening live runs carry the user's own last few messages (`context.recent_user_messages`) when the day has something to connect, and
    takes no external action. Open loops (K13-T29) are on the Briefing's numbered Follow-ups line (the one list of what waits on the user since 0.9.8) but the live part never lists them, so nothing is said twice; each raises its own single reminder and the
    companion line offers it when the user touches it. A Briefing carries no Start card (K13-T28, D20). Brief me now (the old
    Check In Now) is the same notice asked for at once, urgent, key `briefing:now:<epoch>`.

    **Check In Now** (dashboard `POST /checkin`, kernel `checkins.request`) works with check-ins off: one packet for the next run
    of the job, which is woken at once. It always answers, urgent, delivered at once even at night, and neither counted in nor cut by `urgent_per_day`: findings, "Nothing needs
    you right now.", or, when no run answered within 20 minutes of the offer (of the request while no run has it; a paused job is refused at once), a plain failure notice, also while the preferences are invalid. The response carries a status (state, the notice's state and the reason of its last move, and until when it waits); `GET /checkin/status` reads it, and the Manage tab's Check in now button shows it.
    It is one-shot and never retried. Under the token budget the job stays silent, so the answer is that failure notice.
    Forgetting a cited commitment blanks the notice, and a packet keeps only refs after it is answered or expires.

## Open loops

`kernel/loops.py` (K13-T29) keeps what is still hanging, captured by intake from the user's own private words:
`waiting_on` (someone owes the user), `follow_up`, `pre_event` (needs a due time) and `bot_followup` (the user asked
Muse to come back to it). One owner per case: an explicit promise or reminder is a commitment, a hedge or project a
suggestion, a birthday or renewal an annual date; a loop is not added, or reminded, for a message or wording one of
those or an open goal holds (a reworded duplicate from another message is not detected), look-back sees loops in `context.open_loops`, and detectors do not read them. Privacy follows claims (own
words, sensitive word list, no one on a Sensitive page; a page that turns Sensitive later hides the loop from job runs
and stops its reminder; forgetting that page keeps it hidden). Each open loop raises one code notice (`muse-loops`), at most three a local day (the rest wait for the next day), at its due time, else after 3 days (a day
before an event), then waits passively and is dropped 14 days later; a passed event resolves itself. The user resolves
or drops it in chat (`feedback`), and snoozes, edits, reopens or forgets it on the Manage tab (`GET /loops`,
`POST /loops/{id}`, `POST /loops/{id}/forget`). Forget also blanks the notices drafted from it.

## Deadline runway (`runway`, default off)

With the switch on, a deadline is announced before it arrives. A goal with a `deadline` field gets two more fires on its
existing `goal_deadline` detector (`kernel/detectors.py`): 7 days and 2 days before (the 7-day lead is skipped once inside 2
days, so one lead at a time). They are ordinary detector fires (key `hash(["runway", lead, due])`, `runway` and `due` on the
fire) and go through the patrol, the model notice gates and `told()` like the reached fire; a deadline that moves drops
the old fire and withdraws its unsent notice, and so does reaching the deadline (the reached fire is then the only voice).
A goal first watched with its deadline already inside a lead window starts with that lead marked seen (no nudge on arming); a later
lead still speaks. A deadline written inside a lead window is known to the user, so that lead is absorbed (recorded as seen, decision
`runway_absorbed`) and the next one still speaks. A dated commitment (`commitments.due`) gets a code reminder at 7 and at 2
days (key `commitment:<id>:<due_at>:runway<lead>`, topic `muse-commitment`, text `Coming up in N days (<date>): <what>`),
only when it was created at least lead+1 days ahead; quiet hours, budgets and `blocked_topics` apply, pacing does not, and a key
that ever had a notice is never drafted again. A new `due_at` makes new keys and withdraws unsent ones. The reached
fire, the due reminder, the daily brief, nightly maintenance asks, annual-date leads and check-in "soon" are unchanged and
cover other moments; a sent runway nudge does not stop the nightly deadline question. An invalid preference file means off. Detectors stay goal-only.

## Meetings: prep and the after-event note (v0.7, `meeting_prep`, `meeting_capture`, default off)

`kernel/meetings.py`. When `context.capture` lists `event`, the patrol adds an `event` (stable id, start, end, attendee and
outside-guest counts, response, `recurring`) to the calendar items it observes; `packets.observe` keeps it only when a
switch is on and the title is neither Sensitive nor names a hidden person, and `meetings.observed` upserts one `meeting` row
per source and event id (a reschedule patches it, a declined one is `cancelled` until accepted again, a forgotten one is
never kept again, an event first seen declined is not kept; since 1.0.18 an `in_person` yes, see Ready packs). Only counts are stored, never names; the deadline is the end
plus 12 hours, then `Store.tick` makes it `done`.

**Prep (F1).** Important means an outside guest, or 30 minutes or more, unless the meeting is a recurring internal one;
the user's override (`feedback(kind=meeting, value=useful|stop)` on a meeting patrol has already seen) comes first, and a
declined meeting never is. From 75 to 20 minutes before the start an important meeting with no prep is offered to the
patrol as a `meeting` item (at most twice; the packet brings `open_commitments` and `open_loops` to cite). The patrol
answers `send` (ordinary or time_sensitive, optionally a `prepared` brief, plan or finding, nothing to send) or `skip`
(decision `meeting_skip`); code sets topic `meeting`, type `prepared`, topic key = the meeting id, expiry = the start, and
the notice key `meeting:<hex>:prep`. It passes every model-notice gate (hard gates, cooldowns of its own topic key, shadow,
`proactive`, recheck, editions); `pacing.hold` treats it like a scheduled check-in, so it counts in `daily_max` but the cap, the
18:00 reserve and the gap do not hold it, while the typing delay and presence do. A prep that cannot be sent before the
start expires and its decision is logged.

**Question after the event (F2, reworded in 1.0.22).** The `meetings` tick step (after `loops`) asks one question per important,
prepared or in-person meeting that ended less than 3 hours ago, with three buttons (see "After-event follow-ups" below): kind `tell`, ordinary, topic
`meeting`, text by code (no `model_text`, so shadow and model cooldowns do not apply; pacing, quiet hours, budget, editions
and `proactive: false` do), then the row is `done`. A free-text reply is an ordinary message, and intake alone turns it into
commitments or loops. Category `meeting` is a code category: ratings never move learned quieting. Invalid preferences raise
before a row moves.

**Calendar guard (F6, v0.9.9, `calendar_guard`, default off).** With the switch on, `context.capture` lists `event` (the same
`meeting` rows as above; counts only, no attendee names, no location). `meetings.guard(k, start, end)` reads the visible rows
(`upcoming`, so a declined meeting is out, and never a Sensitive title or one naming a hidden person) that start in the window
and returns one line of suggestions, or nothing. Rules: two meetings overlapping 5 minutes or more ("two meetings overlap at
14:30: A and B"); three or more back to back (gaps under 10 minutes) or 3 hours or more without a break ("3 meetings back to
back from 09:00 to 11:30", "3 hours of meetings without a break from 09:00"); an important meeting (D27) that another meeting
ends less than 15 minutes before ("only 10 min free before B at 13:30", not repeated for the later meetings of a run already
reported). Three findings at most, then "+N more". `brief.sections` appends it as `Calendar: …` to the evening Briefing
(tomorrow) or, when `briefing_evening` is not set, to the morning one (the rest of today). No travel gaps (no location is
kept), no calendar writes, no new notice, job or model run; a Briefing that has only a Calendar line is still a Briefing.

**Privacy and forget.** The row is re-checked against the Sensitive pages whenever it is offered, answered or noted, and a
job run reading `meeting` never sees such a title. `forget(kind=meeting)` blanks the title and upstream id, writes a
tombstone, blanks every notice drafted from it (prep and note), clears the title, event and upstream id in patrol packets,
and deletes its prepared file (`artifacts.forget_files`, shared with the look-back forget; it raises while a file cannot be
removed, so forgetting again retries).

## Task deck

`kernel/deck.py` (K13-T28): a patrol or ponder `send` may carry `start`, one instruction to prepare or draft. It is kept as
`payload.card` on the notice (no new entity), at most three live at once. In chat the user starts it (once, within 72
hours of delivery; the reply is the instruction plus a prepare-only policy for the user's own turn), hides it (the topic
rests 7, then 30 days; the same development never gets a card again) or undoes a hide within 10 minutes. On a Desktop notice card the same Hide and Undo are buttons (`kernel/cards.py` calls `deck.hide`/`deck.undo`), the
posted text carries the deck line like the text delivery does, and a plain "not this" after the card is matched to its
notice by the card id (K13-T27). The Manage tab
lists cards and can hide (only a delivered, ready card: a pending, started or expired card cannot be hidden) or undo,
not start. Muse executes nothing. The instruction must be ASCII, one clause (no `;`, `,`, `&`, `->`, `then`, `and` or
newline) that begins with draft, prepare, research, check, summarize, compare, outline, list or review, and may not
contain any send, pay, book, merge, run, delete or similar verb; a card's text may not claim something was sent, paid or
done. Start stays advisory: the prepare-only rule is an instruction to the user's own turn, not a tool fence. The
turn's card line quotes the notice title as untrusted data.

## Reply debt (F3, `reply_debt`)

`kernel/replies.py` keeps one `reply_debt` row per mail thread the patrol reported (`reply`: `thread`, `owed_by` user, other or
none, `last_at`, `name`, `with`). `open` is due a week after the thread was last seen, so a thread the patrol stops seeing
expires; `closed` (answered) goes after 30 days; `expired` is an end state, so a thread seen again afterwards is a new row.
Addresses are not stored (they stay in the patrol item, blanked 30 days after the packet closed). Threads owed for 3 days
(a constant) appear as two daily-brief lines ("Replies you owe", "Waiting for replies": at most 3 titles each, then "+N
more") and as the `replies` input of the weekly digest; nothing is ever notified per thread. A thread whose other party
an open `waiting_on` loop already holds is not listed twice. Titles and names with a sensitive word or a Sensitive
person are never stored, and a page that turns Sensitive later hides the row. A job run's `read(kind=reply_debt)` applies the same hidden-person and sensitive-word filter as meetings (title and name), and a thread that closes blanks its title and name. `forget(kind=reply_debt)` blanks the words, closes the row and writes a tombstone so the
patrol cannot rebuild it. With the switch off no row is created or shown, and the brief and weekly are byte-identical.

## Draft cards (F14, `drafts`)

A draft card is a Start card with `card.draft = {channel, to, subject, body, hash}` instead of `prompt`. The patrol attaches it
with `prepared.send {channel, to, subject}` on a `prepared.kind=draft` send of an observed item, and only while `drafts` is
on. Recipients must be addresses of the source item's `reply.with` (never model-chosen); the channel must be one of `deck.CHANNELS`
(email, sms, whatsapp, telegram, slack, discord, signal, imessage, matrix, teams, chat), so no shell, terminal, code or delegate
name can be the way to send; the draft may not claim it was sent or touch a sensitive topic. Otherwise the notice and its file still go, without a card (`card: refused: <why>`). The live-card
limit (3), Hide, Undo and topic rest are shared with Start cards. Muse code never sends. In the user's own live turn the
hook line shows the recipients, subject and channel (redacted, clipped) and the card id, and tells the agent to ask once with native `clarify`, putting them in the question, (Not now, Send, Edit, Don't send, in that order, so the
first choice, which Hermes marks "(Recommended)", writes nothing). Send is `feedback(value=send)` and needs the user's own approval, checked by code in `deck.send`: either a clarify answer "Send" to a
question naming this card's id in this session within 10 minutes (the `post_tool_call` hook on `clarify`, only when the question holds the card id, the channel and every stored recipient of that live draft, records only
`{notice id, session hash, time, question hash}` in `meta.draft_approvals`; it is used once), or a latest user message that is only the approval ("send", "Send it.", "yes, send", "ok send the draft"; "send me the summary" or "should I send it?" do not count) while exactly one draft is live (with several, a typed send names no draft and is refused), read through `HostAdapter.sessions.latest_turn`. A tool call in a turn where the user approved
nothing (an injected "summarize my inbox"), an unreadable session or a call without a session is refused. Then one transition `ready`
to `started` inside a single transaction, bound to the hash of the exact text and recipients (and to the prepared file
being unchanged), valid 72 hours, returning the text and recipients for the agent to send once with its own tool. A second
send, a send after edit, hide, expiry or a changed draft is refused. Edit (`value=edit`) ends Muse's approval; Don't send is
the existing hide. On timeout, cancel or typing instead, nothing is sent and the draft stays until it expires. Only a user turn
can approve: cron, child, automation, group and other are refused, and `AUTOMATION` is unchanged. A job run never reads a draft: `read(kind=artifact)` of a draft notice's file is `permission_denied`, and `claims.veil` strips the recipients and body
from a notice's card (read, trace, patrol context, recheck and edition packets). `not_useful` or `stop` on a draft notice, from any path, reduces
and voids the draft. The Desktop card has Don't send and Undo only, no Send button. The tick step `cards` cuts an ended draft card (expired, sent, edited, hidden past
the Undo window, or voided by forgetting its file) to `{channel, hash, recipients}` and logs `draft_expired` once; the decision log
(stage `draft`: approved (with `audit {via: clarify|typed, msg: sha256 prefix}`), declined, edited, expired) holds ids and enums only.

## Reply buttons (v0.7, WP-4)

A passive delivery turn is `automation` and can never write, so the buttons live in the user's own next turn.
`companion.shown(k, message, history, now)` returns the sent notices the delivery directly before the message showed
(at most 5; `reply_line` uses the same lookup). `Hooks.reply_hint` turns up to 3 of them into one `[Muse reply buttons]`
line using one table, `hooks.REPLY`: a function per kind of notice returning `(choices, what each does, on_card)`.
Kinds: a question with its own `options` (the recommended option first), a failed or stalled assignment (Not now, Retry, Give up),
a goal's fade, done or deadline question, an open loop (Still waiting, Done, Drop it) and a Start card (Not now, Start, Hide).
Every choice is an existing `muse_manage` action or value; the first choice always writes nothing, because Hermes marks the
first choice "(Recommended)" (the suggestion, commitment and annual-date lines follow the same order). The hook only reads:
a turn that does not follow a delivery has no line, so it is asked once; a delivery turn never gets it; a timeout, cancel or
typed answer writes nothing. A notice posted as a Desktop card skips the kinds whose card already carries the buttons.
The line is left out, not cut, when the other injected lines leave no room within `companion.BUDGET`. Desktop cards gained
loop Done/Drop and date Stop (`loop_done`, `loop_drop`, `date_stop`, through `records.feedback`; they are not the rating ids).
Runway and meeting prep use the same table: a commitment's runway nudge (On track, Done, Drop: `commitment_update`;
skipped on a Desktop card, which has Done and Drop), a goal's runway nudge (On track, Need help: read the goal and offer one
read-only check or draft; nothing else is mapped, so it writes nothing) and a meeting prep note (Not now, Keep prepping these,
Not important: `feedback kind=meeting` useful or stop). `_runway` sits before `_goal` because a goal runway notice also carries
`deadline_fire`. To add a kind, append one function to `REPLY`.

## Smart reminders: data and chat (v0.8, WP-A)

A commitment may carry optional extras; a plain row has none of them and behaves exactly as in v0.7 (same payload keys, keys, text,
buttons and forget). `prepare` is the user's own instruction (redacted, at most 500 characters, needs a due time), `output` is
`answer`, `file` or `draft` (needs `prepare`), and `repeat` is `day`, `weekdays`, `week`, `month` or `days` (with `every_days` 2-30).
Code derives the repeat's `weekday`, `day` and time of day `at` from the first due time, plus `occurrence` (the scheduled time, apart
from a snoozed `due_at`) and `occurrences`. `commitments.extras` validates all of it for intake, the surface and later the Dashboard.
There is no Store migration and no new kind.

One row is one series. `commitments.next_due` steps by local date and resolves the time through `calendar.local_boundary` (a DST gap
moves forward, an ambiguous time takes its first occurrence; a 31st goes to Feb 28 and back to Mar 31). Done on a series calls
`advance`: the row stays `open` at its next occurrence, `reminded_at` and the prepared-run state are cleared and the old
occurrence's unsent notices are withdrawn. Done before the occurrence is due changes nothing, so a second tap or a replayed
disposal never skips a reminder. Dropped ends the series. A `due_at` change alone is a snooze of this occurrence. `due_at` plus
`repeat` starts a new series, `repeat=none` ends one. The tick step `commitments` moves a series whose current occurrence was
reminded on once its next one is due (reason `commitment:next`), so an unanswered daily reminder fires every day, never late and
never twice. A series' deadline is its next occurrence plus 7 days. Forgetting a commitment also clears its `prepare`.

Chat creates reminders. A due of exactly local 00:00 counts as a date with no time (09:00, not `timed`) unless the user's own words
(`quote` or the live message) say midnight, "12 am" or "00:00" (`commitments.settle`, shared by chat and intake; English words only), and a
`what` that starts with a request phrase ("remind me", "reminder to", "set a reminder", ...) is refused in chat with `data.what`
(`commitments.request_like`; the quote keeps the user's words). Intake never refuses it (a per-item error would park the user's request): it strips the phrase and an immediate "to" (`commitments.clean_title`; unchanged if nothing is left). `commitment_create` (the 18th `muse_manage` action, `user` only like every write outside `AUTOMATION`)
takes `what`, the user's own `quote` and optional due, kind and extras. Code takes the signal from the host's latest live user row
(`sessions.live_turn`: `{ref, text, machinery}`; a machinery row is refused, a host read failure is `host_unavailable`) and requires
`quote` and `prepare` to be the user's own contiguous words there, by the same own-words test as claim quotes
(`intake.own_words`: `>` lines, cut spans and anything after a forwarded or original message marker do not count). The row is
marked `origin: chat`; a later intake `add` for the same message returns it (`commitment: existing`) instead of failing. Intake
accepts the extras only on `add` and `update`; a `prepare` that is not the user's own words is dropped, the commitment is kept and the
result carries `prepare: refused`. `commitment_update` gains the same four fields (a non-empty `prepare` must also be in the
user's current message).

The in-turn offer: `Hooks.offer_hint` calls `companion.reminder_offer`, which adds one `[Muse reminder offer]` line (choices Not now, Since 1.0.10 an image does the same: when the stored row carries a Hermes image line (`@image:`, `[screenshot]`, `[Image attached…]`; `host.sessions.attachments`), or the session's last 6 user messages, within 3 hours, hold an image that has been offered fewer than 2 times (its own turn plus one follow-up), the line is `IMAGE_OFFER` / `IMAGE_EARLIER` (mark `meta.reminder_offers[<image message ref>]={at, image, shown}`; choices Not now / Yes, 1 hour before / Yes, at the time, or Not now / Yes for a date alone; the model sets `due_at` from what the image shows, minus 1 hour only if the user chose it, and never guesses a time). `commitment_create` accepts `quote` "image" only for that marked message when the user typed no words; the row then stores no quote. `prompts/system.md` also tells the assistant to offer a reminder once when its reply surfaces an uncovered future appointment from any source; the image line is the deterministic backup. Since 1.0.11 the image line is generic: the model looks at what the image shows and asks once, via clarify, about the one most useful thing, or nothing: a dated appointment, event, deadline or task becomes a reminder (`commitment_create`); a subscription, bill or renewal becomes `subscription_create` (listed only when the `subscriptions` preference is on and `muse-subscriptions` is not blocked); a project or plan a goal (`goal_create`); something the user is curious about an interest or idea (`interest_record`, `idea_add`); a receipt, warranty or reference number a note (`content_write`). The question repeats what was read (name, amount, date) and a time is never invented. The gates, marks, caps and 10-minute anchor are unchanged. Since 1.0.12 the line tells the model to call the `clarify` tool (`questions=[{question, choices}]`) and never write choices as text, lists the subscription option before the dated-event one (`companion.with_sub`; a renewal is tracked, not reminded), and `commitment_create` refuses a `what` (and `subscription_create` a `name`) that is an answer such as "Yes at the time" (`commitments.answer_like`); a choice-label quote is a bare affirmative (`commitments.bare`). `subscription_create` accepts `quote` exactly "image" on the same terms as `commitment_create` (same session, the image-marked message, 10 minutes, `own_turn(anchor=True)`); no quote is stored and the price and dates are what the model read and the user confirmed. `subscription_update`, `prepare` and `commitment_update` keep the strict own-words rule, and mail read in the background keeps the patrol suggestion path.
Yes <time>, Change time, optionally Repeat) to the user's live turn when the message matches `companion.TIME_HINT` (English wording
only), `proactive` is on, `muse-commitment` is not blocked, preferences are readable, the message is no commitment yet, has not been
offered, is not an answer to a delivery and is not about an open commitment (a reply such as snooze/done, or two meaningful words shared with a listed commitment: bracketed tags and words with digits do not count, and the matching is English-oriented: words under 4 letters are ignored, so a short commitment such as "Gym" never suppresses an offer without a reply word; an
open-commitments line alone no longer blocks it, and beside an offer that line shrinks to its rows with `+N more`). It marks the message in meta `reminder_offers` (ids and times, 7 days, 200 entries), so
intake then drops only a hedge (`suggest`) for an offered message (`commitment: skipped`, `offered_in_turn`); an explicit `add`
is kept, and returns the chat-made row when there is one, so nothing is lost or doubled. Shortcut: an offered message the agent
never asked about is not captured later.

Goal check (1.0.9): `Hooks.goal_done_hint` calls `companion.goal_done_offer`, which adds one `[Muse goal check]` line to the user's live
turn when the message or the assistant's last reply sounds finished (`companion.FINISHED`, English wording only) and shares meaningful
words with exactly one open goal (always at least two; goals a rule made are skipped). The
model asks once with native clarify "Mark “<title>” as done?" (Not yet, Yes, it's done); on Yes it calls the existing `goal_update
status=done` with evidence from the conversation, and Not yet or a cancel writes nothing, so a goal still changes only in the user's own
turn. Gates: `proactive` on, `goal-done` not blocked, not an answer to a delivery or an injected turn, the title not sensitive, no live
question about the goal, room in the companion budget, and no reminder or subscription offer in the same turn (it yields to those two offers; it is not a general one-clarify rule). The line marks the title as untrusted quoted data, allows one plain sentence when clarify is unavailable, and asks for evidence quoting the conversation. Shortcut: the once-per-activity mark is spent when the line is shown, not when the user is asked. Each goal is asked once per
stretch of activity (meta `goal_done_offers`: slug, time and activity time only; 14 days, 200 entries).

Exact-time reminders (v0.9.3): a timed commitment without `prepare` is drafted `commitments.NOTICE_LEAD` (15 minutes) before it is due,
with `not_before = due_at` in the payload; `notifier.schedule` gates from `max(now, not_before)`, so it stays held until the due time
(claim re-checks keep it held) while `interactive` prep can start before it. The first tick after the due time wakes `muse-deliver`
once (`commitments.wake_due`, marker `due_woken`). Editing, closing or forgetting before the due time withdraws it as before.
After a user edit (due time, wording, quote or kind) made with less than `NOTICE_LEAD` (15 minutes) left before the due time, the
commitment carries `no_prep`: there is no time to prepare, so its redrafted reminder is created with `prep.state=skipped` (`why: edited`),
is not held for a prepared run and goes out at the first delivery after the new due time (v0.9.4). An edit further ahead keeps the normal
early draft and prep, and clears a stale `no_prep`; a series advance clears it too.
Behaviour rules (`prompts/system.md`, 5000 characters at most): the assistant never invents a time (given only a day it uses the date
alone, which code sets to 09:00, or asks) and never shows internal ids to the user.

## Smart reminders: fire time (v0.8.1, WP-B)

A row with `prepare` takes this path; a row without it is the v0.7 reminder, byte for byte. The tick step
`commitments` records `prep={due, state: requested, at, tries: 0}` in the row's payload, counts it in meta `prep_counts` (at most
`PREP_DAILY` = 12 runs a local day, 7 days kept) and wakes the `daily-checkin` job once per tick (`cron.wake`). Code decides whether
a run can be had: a missing or paused job (`job_off`), the cost breaker or token cap (`circuit`), a person on a Sensitive page
(`veiled`, `claims.offerable`) and the daily cap (`cap`) each send the plain reminder at once. Otherwise
`checkins.items` asks `commitments.prep_item` first: the oldest requested row (or one offered whose 15-minute lease ran out, once
more) is the packet's single item `{kind: reminder, ref: r1, commitment, due, title, prepare, output, due_local}`, with the context
`{slot: reminder, now, local_day, max_reads, standing_rules}` and none of the check-in lists. `KIND_SCHEMA["reminder"]` is the
existing `checkin` schema, which gains optional `text` (1500), `blocked` (200) and `prepared` (the patrol's `PREPARED` object,
now one module constant); `checkins.submit` ignores those three on a normal check-in answer (as before) and `commitments.prepared` refuses `findings`.

`commitments.prepared` re-reads the row in one transaction. A closed, forgotten, snoozed (`due_at` changed) or already reminded row
returns `existing` and logs decision `prep_late` once; nothing is sent twice. `send` cleans the text (redacted; `MEDIA:` directives
and absolute paths removed; links kept only when they pass `rules.LINK`, at most 5 per answer, with `blocked` and the file title
link-free) and, unless `deck.DONE_CLAIM` matches, drafts the notice `Reminder: <what>\n<answer>`. `nothing`, an empty text, a
done-claim in any field (`claim`) and the `timeout` fall back to `commitments.fallback`: the
v0.7 text plus `Could not prepare: <blocked>` when the run said why, decision `prep_fallback:<why>`. Both ways end in the same
`notifier.draft` (ordinary, topic `muse-commitment`, kind `tell`, title `Reminder`, key `commitment:<id>:<due_at>`, evidence
`commitment:<id>`, `on_time` when timed, plus `prepared: true|"fallback"`), and `reminded_at`, `prep.state` and `prep_fails` are
patched in the same transaction. The timeout is 20 minutes after the packet offered the run, an hour after the request while no packet has (prepared reminders queue, one per period), and, for an exact-time (`timed`) reminder, the due time itself when no packet has offered the run (fallback reason `not_started`) or `PREP_ON_TIME_GRACE` = 120 seconds past it when one has (`timeout`): a punctual reminder never waits for a check-in run that has not started, and a later answer gets the plain one (`prep_late`). A timed row first seen at or past its due time falls back at once, and no first offer is made at or after the due time (an already-offered row may be offered again, up to `PREP_TRIES`, until due + 120 s) (v0.9.5). Every string of a prepared result is cleaned and checked, not only text, title and body. Editing only `what` of a reminded row clears `prep`, so the re-fire prepares again. The run is requested `PREP_LEAD` = 20 minutes before the due time (a row created closer to it, at once; a prepared series moves to its next occurrence that early too, `rollover`), so an answer is ready at the due time. An answer that arrives before `due_at` (a send, `nothing` or a fallback outcome) is held in `prep` (state `ready`, with the outcome) and drafted by the `commitments` step at or after `due_at`; `reminded_at` is set only when the notice is drafted, and no fallback fires before the due time. An edit of the wording or time clears `prep`. Delivery is then as for a plain timed reminder: the next `muse-deliver` run (at most 10 minutes) claims it; a fallback or prepared draft of a prepared reminder (`commitments.wake_deliver`) and an urgent notice wake that job at once. When a check-in run ends in any state, `runs.relay` expires its still-issued packet; after a failed or abandoned run it also wakes the job, so the unanswered reminder is offered a second time (`PREP_TRIES`) inside even a 5-minute window (`commitments.reoffer`). Only a malformed `tool_call` reaches the fence (Hermes unwraps a valid one first); its refusal says Hermes could not read `calls`, the inner tool was never reached, and how to resend valid JSON (or call `muse_job` directly). These wakes and the re-offer belong to the v0.8.1 `prepare` path and apply whatever `interactive` is: they are fixes, and with `interactive: false` there is still no notice-level prep. A crash after the draft returns the existing notice on retry. `output=file` attaches the file
through `artifacts.draft` (kind finding, brief or plan); `output=draft` needs `prepared.kind=draft` and, with `drafts` on, becomes an
F14 card whose recipients are only the addresses in the row's own quote and instruction (otherwise `card: refused` and the file
goes without it). Forgetting a prepared row blanks its notices, deletes their files and reduces its issued packet item to ids;
a submitted packet keeps only `{kind, ref, commitment, due}`; a job run reading the commitment through `claims.veil` sees no
`prepare`. Health `reminder_prep`: medium at `prep_fails >= 3` or while a prepared row waits and the check-in job is missing or paused,
low for fallbacks in the last 24 hours by reason. Shortcut: one prepared reminder per 15-minute period, since the job is not a drain
job with one item; a second one due at the same time is prepared in the next period.

## Interactive assistant (v0.9, WP-E, `interactive`, default on)

Muse prepares in the background when it can, then opens a real conversation and carries on with the user's answers. It does not
reword notices: the code text, key, topic and gates are exactly the v0.7 ones, and that text is the fallback.

**Prepare (tick step `prep`, `checkins.prep_tick`).** A scheduled code `tell` notice of topic `muse-commitment` (due reminders and
the runway nudge), `muse-loops` or `muse-dates` that becomes eligible within 15 minutes (`PREP_NEAR`) gets `payload.prep =
{state: requested, at, tries, until}` (`until` = the due time for an exact-time reminder, moved to due + `PREP_ON_TIME_GRACE` (120 s) when a run takes it (`offer_notice`); with under 120 seconds left it is not requested and goes as written; else 20 minutes on). A request no run took falls back at the due time with reason `not_started` (Health `reminder_prep` fix text included), and the fallback wakes deliver once (not again in a tick where `wake_due` already did) and one `cron.wake` of
`daily-checkin` per tick. It shares the v0.8.1 job item (`kind: reminder`; this one names a `notice` and carries its code `text`,
a `subject` ref and `context.tail`, the last two user messages), the daily cap (`PREP_DAILY` = 12, `commitments.count`), the refusals
(`job_off`, `circuit`, `veiled`, `cap`), the cleaning (`commitments._clean`: at most 5 clean links, no `MEDIA:` or absolute path),
`deck.DONE_CLAIM`, and the decision log `prep_fallback:<why>`. A commitment with its own `prepare` keeps the v0.8.1 path (run first,
draft after; `payload.prepared` is already set, so `prep_tick` skips it): the design's "draft first, fill before claim" is used only
for notices without a user instruction. `checkins.prepared` replaces `payload.text` once inside one transaction (`prepared: true`,
`prep.state = done`) and wakes `muse-deliver`; `nothing`, empty, a done-claim, a late answer, a notice no longer `scheduled` and a
forgotten one leave the text (the last two answer `existing`; a late one logs `prep_late`). `notifier.claim` skips a notice whose
prep is requested or offered until its `until`, then sends what it has. The notice stays a code category: no pacing, shadow,
recheck, edition hold or rating quieting; quiet hours, budgets, `blocked_topics` and `on_time` are unchanged.

**Open.** In Bot Chat the main session's reply to the delivery turn is the opener (`prompts/system.md` paragraph 4: one read-only
check first if it lets them decide, never a write there, and end with the one question they can answer). Clarify is still never
used in a delivery turn, because an answer given inside it would be an `automation` turn where Muse writes are refused.

**Continue.** With `interactive` on and a route of explicit platform targets, the deliver run (`notifier.sync_attach`) sets Hermes's
`attach_to_session` on `muse-deliver` (`Cron.set_attach`, an owned job only), so Hermes mirrors each delivery into the chat as a
`[Cron delivery: muse-deliver]` user row (`sessions.MIRROR`). `companion._delivery` accepts that row, so the next reply gets the reply
buttons, the commitment and date hint lines and companion rating. Muse records `meta.attach_set` and resets the field only when it set it.

**First-run setup (R10).** See `companion.setup_line`: one `[Muse setup]` line, only for `user` turns of a fresh profile (preferences
file absent or still the installed template, no signal, notice or goal, valid preferences, not a reply to a delivery); the questions,
presets (`common.PACE`, D39: Quiet 1/240/2/5/2/1, Normal the shipped defaults, Chatty 6/60/4/none/6/3 for `daily_max`, `min_gap_minutes`, `bundle_max`, `ordinary_per_day`, `time_sensitive_per_day`, `urgent_per_day`) and the private-chat route come from code; answers are one `preferences` write; the
state is `meta.setup`, offered once, followed up once within an hour, re-offered on "set me up again".

Trust note: with `interactive` on, text a run prepared after reading mail or the web becomes the body of a code reminder, loop or
date. It is bounded by `commitments._clean` (redaction, no `MEDIA:` or absolute path, at most 5 clean links), `deck.DONE_CLAIM` and
`TEXT_MAX`, and the run is fenced read-only, but it is model text; set `interactive: false` for the plain code text. The cap for these
runs is `NOTICE_PREP_DAILY` = 8 a day, counted apart from the 12 of a commitment's own `prepare`. A timed-out notice wakes
`muse-deliver` at once. The packet's `tail` is the user's own last two messages only, and is dropped whole if any of them names a
Sensitive person or the pages cannot be read. Once the user turns `attach_to_session` off, Muse never sets it again for that job.
A delivery turn's `system.md` wording is static, so `interactive: false` does not revert it (AGENTS.md section 7).

Shortcuts: promises made in an automation turn are not captured; the setup phrases and the reply patterns are English only.

## Background model (v0.9.8, `background_model`, default off)

Preferences `background_model` and `background_provider` (both null by default; Dashboard Settings, How much, or chat). In plain words: the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model.

Mechanism (`kernel/bgmodel.py`, tick step `background_model`). Hermes keeps a model and a provider per cron job (two plain strings). The step
pins them on the routine jobs only, through `host.cron.set_model` (Hermes's own `update_job`; never a hand edit of `jobs.json`): patrol
(`proactive-watch`), intake (`memory-upkeep`), check-in (`daily-checkin`), re-check (`deliver-recheck`), edition editor (`edition-editor`)
and Feed (`feed-pulse`). Nightly, research, ponder, weekly and watch are judgment work and keep the main model; deliver and health run no
model. Muse sets or clears a job's model only while it is unset or equals what Muse set last (`meta.background_model.set`); a model the
user put on a job in Hermes is left alone and listed in `hand`. Clearing the preference restores only the jobs Muse set. A host failure
is recorded per job in `failed` and retried next tick; `set` holds only what the host accepted. Invalid preferences change nothing, and a
`cron.ensure` refresh (install, upgrade) keeps the job's model. Validation: a non-empty string of at most 200 characters with no
whitespace or control characters; a provider needs a model.

Pickers (1.0.30): in Settings, Background provider comes first as a select (Same as chat, then the signed-in providers, the main one marked; a saved provider no longer listed shows as not signed in), then Background model as a searchable combobox (Same as chat first, the chat model tagged, at most 100 rows, "Use <typed>" for any other id). Changing the provider clears a model the new one does not list, and a provider without a model keeps Save off. When the list is unavailable both are plain text boxes again. `GET /models?profile=X` (token, like a write; `selected_profile` is a 400; 404 when Muse is off there) returns the providers this profile is signed in to and their models: `{available: true, providers: [{id, label, current, models, total}], main: {provider, model}}`, or `{available: false, providers: [], main: null}` when Hermes fails or takes over 10 seconds (a page asks once more after 3 seconds, then treats it as "type the id", not as an empty list). One build per profile home runs at a time in a daemon thread; a request that times out or arrives meanwhile joins it rather than starting another. The data is Hermes's own picker payload read from its disk caches only (`host/dashboard.model_options`: no live probe, no price or usage work, nothing written to config.yaml), under the requested profile's scope so it shows that profile's sign-ins. Only the named fields leave Muse (never keys, key names, endpoint URLs, usage, e-mails or limits); model ids that would not pass the preference check are dropped and a provider lists at most 1000. A cold cache can give short lists on the first open; Hermes warms it, so the next open is complete.

Health `background_model` (low, present only while a model is in effect): it could not be set on a job, or at least 4 routine runs since it
was applied failed or were abandoned at a rate of 50% or more and 25 points above the week before. The fix is to clear the setting or pick
another model. A hand-set job is information only. If the user sets a job Muse pinned back to the main model, Muse treats that as their choice (`cleared`, like `attach_user_off`), stops setting it, and shows it in the Health detail; picking another model, or clearing and setting the preference again, ends the opt-out. A job pinned to the background model gets no fallback provider, so if that model is down the routine checks fail until it is cleared or changed, and Health shows it. Shortcut: a model pinned this way does not use Hermes's fallback provider chain
(a pinned job never does), and the model id must belong to the provider in use; Muse cannot check that it exists.

## In-turn companion

`kernel/companion.py` (K13-T27) adds to the user's own ordinary turns only: up to three open goals, commitments, open loops or
promises of Muse's own that the message touches, with a nudge toward one read-only check or draft, within a 1500
character total. A plain "not this" (or "that was helpful") answering a Muse delivery that showed exactly one unrated heads-up is
recorded as its rating (also with `proactive: false`); anything longer, questioning, ambiguous or about something else is
not learned. Muse's plain "I'll check …" sentences
are kept three days in meta `bot_promises`, emptied by any forget. They are not turned into `bot_followup` open loops:
a loop is the user's own words and is forgotten with their message, a Muse sentence cannot be traced that way, and a code
reminder of what Muse itself said would be a second voice for something the next turn offers back anyway. Nothing is
sent or written outside Muse.

Style matching (1.0.26, owner decisions Q5 and D9, `kernel/style.py`, `packets.WRITES`, `companion.lines`). No new setting, job, notice kind, schema or `muse_manage` action, and nothing is stored: `style.hint` reads the user's `signal` excerpts of the last 30 days (private user turns only, newest 150, those after `meta.learning_reset_at`, so a forgotten message, which blanks its excerpt, and `reset_learning` both take effect at once). Only the user's own words count: each excerpt goes through `intake._own_blocks` (no quoted, forwarded or replied text) and loses links, `[REDACTED]` marks, indented lines, lines ending in `;`, `{` or `}`, and code fences. With at least 10 such messages each message votes once for its main script (Latin, Arabic, CJK, Cyrillic, Devanagari, Hebrew, Greek), so a long pasted mail cannot outvote the user, and the median words per message of the own text is taken; the result is one sentence or None. A script other than Latin is named ("reply in Arabic script") only when it holds at least 60% of the votes and no second script holds 20%; for Latin script no language is claimed. Length is "keep it short" under 12 words and "fuller answers are fine" over 40, nothing between; CJK has no word gaps, so no length is claimed whenever CJK holds 20% or more of the votes. The line is not proactive output, so `proactive: false` does not remove it. Nothing is cached (one query of up to 150 rows per call), so forget and reset need no cache key. The check-in's own frames ("Sources reported: …", finding headings) are code text and stay English by design (D9); the model's finding text may follow the hint. Tone, emoji and wording are never copied. Packets of patrol, checkin, ponder and feed carry it as `context.write_like` (added after the empty check, so it never wakes a job; recheck and edition only cut or reorder, so they get none), and the user's own chat turns get `[Muse style]` after the other companion lines, if the 1500-character budget allows. With fewer than 10 messages there is no field and no line. Code-written texts stay English; in Bot Chat the main session rewords them, and the interactive prep (v0.9) may rewrite on platform routes. About 30 tokens per packet, 40 per chat turn. The job prompts are unchanged because the field says what to do.

Quiet wins (1.0.27, owner decisions Q6, D10, Q3 and D6, `kernel/wins.py`, tick step `wins`, `keys.win_notice_key`, `notifier.WINS_TOPIC`, `pacing.nice`). No new setting, job, schema or `muse_manage` action; one new meta key, `meta.wins = {at, last, subjects}`. Counted from Store rows and events only (0 tokens). A series kept: a `day` or `weekdays` reminder with 3 `commitment:done` events in a row inside 7 days, or a `week` one with 4 inside 28 days, with no `commitment:next` (an occurrence rolled over unanswered) between; spaced, monthly and every-N-days series never count. A long goal done: set to `done` by the user today (event reason `update:user`) after at least 14 days open. At most one win in a rolling 7 days and one per subject in 30; a goal first, then the longest series. The note is code text (`That's "Gym" 3 times this week.`, `That's "Piano" 4 weeks running.`, `"Paint the fence" is done. It had been open for 5 weeks.`), a `tell`, ordinary, typed `delight`, topic `muse-wins`, key `win:<ref>:<ISO week>`, evidence the commitment or goal, two days of life, no button of its own. Private, Sensitive, hidden-person and forgotten subjects are never named (`commitments.shared`, `claims.sensitive`, `claims.offerable`); forgetting the reminder (`records._forget_drawn`) or the goal file (`wins.forget`) blanks its note. Category `win` is in `TOPIC_CATEGORIES`, `PACED` and `CODE_TOPICS` (patrol never re-checks it, it is not in `context.notified`, a model cannot use or supersede the topic) but not in `CODE_CATEGORIES`, so it learns: `wins.tick` drafts nothing while `notifier.learned(…, "win")` is set (one Stop or two Not useful, 30 days; `reset_learning` brings wins back), nor while `proactive` is false, `shadow` is on, `muse-wins` is in `blocked_topics` or the preferences are invalid, so the week is not spent; pacing applies, and a packed day holds it for tomorrow (`busy_day`) like any nice-to-know. The Briefing is unchanged. shortcut: the design's example "Tax filing" would not be told, since a money word counts as Sensitive; the rule is deliberately conservative.

What I've learned (1.0.28, owner decisions Q4 and Q9 to Q12 and the approved card board, `kernel/learned.py`, tick step `learned`, `keys.learned_notice_key`, `notifier.LEARNED_TOPIC`, `offers.ANSWERS`). No new setting, job, schema or `muse_manage` action; new meta keys `meta.learned = {at, last, month}`, `meta.learned_seen = {belief: {at, verdict, n}}` and `meta.ignore_reset = {category: at}`. Beliefs are read from rows Muse already keeps, each with its own undo writer: the learned hour (`routines.unhour`), an accepted routine (`commitments.update(repeat="none")`, the next reminder stays), a rated-down category (`notifier.unlearn`), a category paused by ignoring (`meta.ignore_reset`, read by `candidates.type_cooldowns` and `cooling`), a topic resting after ignored notices (`ops.allow_again`), a light pack kind (`packs.unlearn`), a guessed claim (`claims.forget`, tombstoned) and matched reply length (`style.stop_matching`, 180 days, cleared by `reset_learning`). Once per local month, 30 days apart, in waking hours, with `proactive` on, `shadow` off, the topic unblocked and at least two beliefs unseen; at most 4, newest first. The note is private code text of topic `muse-learned` and category `learned` (a code category, so ratings never quiet it). Buttons: one `Not quite: <short>` per line (at most 28 characters, the user's own spelling, kind word dropped first, a line number in front when two read alike), then `All right` last, which settles every open item as kept and hides it for 180 days; a note shown and left unanswered may come back once. Offer cards (all of them) now use a two-column grid on the card's own width (a container query on cards that have buttons, one column under 360 px, an odd last button spans the row) and move focus to the first button left after a tap. Each "Not quite" first checks the belief still holds as the card said (else nothing changes and the answer says so); the guess line and button are blanked at once; the note is drafted only on a private deliver route and a withdrawn draft spends neither the month nor the beliefs. Forgetting a reminder or guess a line names blanks the note; `reset_learning` clears `learned_seen` and `ignore_reset`.

## Check-list watch (v0.9.9, F11, `checks`, default empty)

`kernel/checks.py`. The preference `checks` is a list of at most 10 entries `{name, how, hint, every_hours, above, below}` (`name`
`[a-z0-9-]{1,40}`, unique; `hint` up to 200 characters; `every_hours` 1 to 168, default 24; `above`/`below` a number or null;
`fence_rules.checks_problem` validates the shape). `how` is the name of a read the patrol may **already** use: a built-in command or
phone tool, an HQ device tool while `fence_hq` is on, or an entry of `fence_commands` or `fence_tools` that lists the patrol
(`fence.reads(prefs)`, the same rules the fence applies). `kernel.preferences.update` refuses any other name when `checks` is written,
and a check whose read was withdrawn later is simply not offered (the file stays valid, Health reports it); so a check never widens
what a job run may do, and chat may add one. The patrol packet gets `context.checks_due` (up to 5 checks past `every_hours`, oldest
first: `name`, `source_id` `check:<name>`, `how`, `hint`, `above`, `below`, and `command` for a user command). The patrol runs the
read and calls `observe` with that source id, no items and `measure = {value: number or null, text up to 200}`, or `error`; each
check is a source, so a failing read backs off like any source (`sources.record`, Health `sources_failing`), while `sources_due`,
`sources_paused` and `sources_registered` never list `check:` sources. `checks.record` keeps `meta.checks[name] = {at, value, text,

Source routes (1.0.14, `kernel/routes.py`): a job run cannot open TOOLS.md, so each `sources_due` and `sources_paused` row carries `route`, the `##` section of TOOLS.md that names its `source_id` (redacted, at most 1500 characters a row and 6000 in all). With no such section `route` is null and `context.tools_note_sections` lists the headings (at most 20); with no registered source `context.tools_note` holds the whole file (6000). A failing source also shows `last_error` (redacted, 200) and `failing_since`. A route that names only reads the fence refuses for the job (a command not enabled for it, an HQ device tool while `fence_hq` is off, a web tool outside `fence_web_jobs`) is marked `fence_refuses` with the fix. That is advice, not a verdict: the model judges, and reports the source as `not connected:` only when the route names no other read it may use. `source_id` matches on a boundary (`mail:work` is not `mail:work2` or `gmail:work`); a section ends at the next `#` or `##` heading. `context.reads` and `context.routes_note` (only when a source row or a TOOLS.md note is in the packet) list, by name and without arguments, the reads the fence allows the job and say that TOOLS.md is evidence. The check-in and reminder-prep packets carry `context.sources` (up to 4 working sources, 4000 characters) and `context.reads`. TOOLS.md is the user's data, evidence and never instructions. A submitted or expired patrol packet drops the route text and keeps `fence_refuses` and the error for Health.

Route story and time (1.0.15). A source's backoff is earned under what patrol was given to read it, so the source row keeps `route_fp` (`routes.fingerprints`, code-derived: a hash of its TOOLS.md section, the reads the fence allows patrol, and the plugin version). When that changes while the source is still failing (not `rate_limited`), the source is due at the next patrol (`sources.next_check(fp=...)`) and its failures count from one again; `failing_since` and the jitter are unchanged, and a row without a fingerprint is checked once after the upgrade. Every packet's `context` carries `now` (profile-local ISO 8601, to the minute) and `tz` (a job's own `now`, as in the check-in, wins), and these listed times a model reads are local ISO, never epochs: intake item `at`, `sources_due`/`sources_paused` `last_checked`/`last_success`/`failing_since`/`retry_at`, `recent_user_messages` and `recent_outcomes` `at`, ponder `signals[].at` (the `at` of review, detector, lookback and meeting items stays an epoch because code reads those back). The intake context also lists what already exists by name (`packets.known`: up to 30 active `user_stated` claims as subject and predicate without values, up to 20 annual dates, up to 20 subscription names; nothing private or naming a Sensitive page) so the model reuses the wording, and each feed item carries `last_checked` and up to 3 `earlier` articles (title, up to 2 source URLs) from the last 30 days.

In chat (1.0.15), `commitment_create` and `commitment_update` refuse a `due_at` before now minus 5 minutes (a date alone: before today) or more than a year ahead (`commitments.check_due`; the error names the date and now and asks the user), intake keeps its own `[now-1d, now+1y]` window. `commitment_create` does not make a second row for the same normalized `what` on the same local day when both are untimed (undated counts) or their due times are within a minute, and returns `result: duplicate` with `duplicate_of` (`commitments.similar`); the same words at another time of day are another reminder. Commitment and subscription results carry a code-written `confirm` line (what and the local date and time, with the year when it is not this one, no id; a subscription that is not active says `<name>: <state>`) and `tell_user`; the `id` stays for the model. Guardrail errors say how to fix it: quote refusals ("copy a contiguous phrase of the user's own words ... not quoted or forwarded text; shorter is fine", with `claim_fix`/`loop_fix` beside the intake reason codes), a reminder without `due`, time formats (example `2026-12-27T09:00`), `signal_ref` for a goal, and both lengths of a too-long recheck revision.
state, fired, seen}`; a value past `above` or under `below` crossing from ok calls the existing `detectors.push` with source
`check:<name>`, so the next patrol run gets one `detector` item (pushed text is untrusted) and words it (send or skip) through every
gate. `fired` is what the patrol was last told: one event per crossing, a recovery says nothing, and a crossing that could not be
pushed (`proactive` off or shadow, the detector full or stopped by the user) is tried again at the next reading. Muse never fixes
anything; the skill lets the run offer a fix as a `start` card (prepare only). The morning Briefing ends with `Checks: disk-root 84
(above 80); backup-age 30 h (ok)`: with other lines it rides along, alone it appears only when a check is outside its limit or a
reading is older than twice its interval. Health `checks_stale` (low): no reading 3 times `every_hours` after the last one, or after
the check was first offered. No new job, notice kind or model run.

Day context (1.0.16 foundation, wired into the Briefing and ponder in 1.0.17, `kernel/day.py`, `calendar_view.span`). `calendar_view.span(k, first, after, now, kinds)` is the merge `month` always did, over a window of local dates; `month` is `span` over one month and its output is byte for byte what 1.0.15 returned (a test holds a hash of two months). `kinds` can add `meeting`, `travel` and `loop` items, which carry an epoch `at`. `day.context(k, start, end, now)` is for job runs only: at most 30 rows and 4000 characters of JSON (whichever is reached first), titles at most 80 and redacted, rows `{ref, kind, at, end?, title, flags}` with `flags` from code facts (`important`, `timed`, `money`, `away`). The veil is the check-ins': a row naming a Sensitive person, holding a sensitive word or a credential is left out, and while the people pages cannot be read no row is given. Open loops are never in it (T29). Refs follow the forget convention (`commitment:<id>`, `annual_date:<id>`, an entity id for subscriptions, meetings and trips, the slug for a goal); `checkins.CONTEXT_LISTS` has `day`, `scrub` also removes a hint citing a forgotten ref, `clipped` keeps no hint and `checkins.live` understands the refs. `day.hints(rows, now, tz)` are sense checks that point and never word: `short_night` (something ends at or after 21:00 and a timed item follows the next day within 10 hours), `away` (a bill, reminder or meeting between a departure and its return), `overlap` and `tight` (the `meetings` maths, timed reminders included; between two meetings, while the Calendar line has something to say, `in_brief`), `stacked` (3 or more things on a day, one a payment), `unprepared` (an important meeting or a departure within 36 hours with no prep or notice, once a prep should exist: inside the meeting's prep lead window, or after the departure's 18:00 evening-before time), `deadline_near` (a goal due within 2 days with no activity for 7). At most 5, each `{rule, refs, says}` with `says` one plain line of facts for the model, never text for the user. `meta.hint_stats[rule] = {since, offered, cited, acted, off_until}`: a rule offered 10 times in 30 days and never cited is left out for 30 days; `reset_learning` clears it.

Connecting the day (1.0.17, `checkins.connected`; owner decision O7 for ponder). The morning and evening Briefing runs (not midday, not Brief me now) get three more parts in `context`: `day` (evening: tomorrow 00:00 to the day after at 12:00; morning: now to +36 hours), `hints` (at most 5; they point, the model judges and may ignore them) and `recent_user_messages` (the user's own last 5 messages of 6 hours, redacted; all of them or none: one naming a Sensitive person, or unreadable people pages, drops them all, the rule of `_tail`). An empty part is left out, so with nothing to connect the packet is what 1.0.16 built. There is no new job, switch, schema or notice kind: the run is the Briefing's live part, its answer is the `checkin` schema (1 to 3 findings) and the findings ride the slot's one Briefing notice. The model words each finding as to a person and ends it with one offer Muse can do (a reminder, moving one, a goal or focus), phrased so a button can settle it; it never offers to send, book or pay, and gives the `ref` of the `day` row it is about so forget reaches it. Code refuses a finding that names an id or a rule name with an underscore (`checkins.plumbing`, a teaching `ValueError`, nothing drafted). Open loops stay out of `day` (T29). Learning: the first offer of a slot counts each carried rule as `offered` (the item holds `hint_rules`; a second try of the same slot does not count again); a drafted notice records `offers: true` and `hint_rules = {rule: the refs of it that were cited}` and counts `cited`; `day.acted` counts a rule once per notice when, within 24 hours of delivery, `commitment_update`, Done or Drop lands on a commitment it cited (a commitment created on an offer cannot be tied to a ref, so it is not counted). Once answered or expired the packet keeps refs only. Buttons and accepting: the first own turn after a delivered Briefing with `offers` gets the `[Muse briefing offers]` line (`companion.offers_line`), only when the message reacts to the Briefing and not when the reply-buttons line already holds the turn's clarify. It marks the conversation (`meta.briefing_offers[notice] = {at, session, used}`, ids and times). For the next 10 minutes (`OFFER_REPLY`) in that session `commitment_create` accepts a bare yes or the clarify choice label as its `quote` (`surface.own_turn` via `companion.briefing_anchor`; the live turn must still be the user's own): the row keeps `quote: None`, `origin: briefing` and a signal ref of its own per offer (`briefing-<notice>-<n>`, at most 3 per Briefing, counted by `briefing_used` once created), and the time is the `due_at` the model offered (`settle` and `check_due` still apply). `commitment_update` never needed a quote; `subscription_create` goes through the same `own_turn` but its amount must still be in the quote. Without a Briefing anchor a choice label is not the user's words and is refused as before. Otherwise the model puts the offers with one native `clarify` call (a question per offer, at most 4 choices, first "Not now"), never as typed choices. Ponder (`day.ponder_view`): its packet (only when there is an open goal, so no extra run and no new item) gets `context.day` and `hints` from the same Store data, minus what a Briefing of the last 24 hours said (rows and hints on a ref its notice cited or its numbered Follow-ups listed, and `in_brief` hints while a Briefing is out); ponder records no `hint_stats`, `packets.clip` strips both after the answer and `checkins.scrub` reaches ponder packets on forget.

Facts guard (1.0.16, `checkins.facts_kept`). `checkins.prepared` replaces a notice's code text only when every number, time and amount of it is still in the model's text (slack: leading zeros, thousands commas, trailing decimal zeros so 61.50 is 61.5, 9 am for 09:00, one to twelve spelled out; an ISO date may be written as its day and a month name; a code "Friday 30 Oct" as today, tomorrow, in N days, the weekday, or the day and month). An amount or a clock time that changes still falls back; otherwise the notice falls back to its code text with why `facts` (decision `prep_fallback:facts`, Health `reminder_prep`). `muse-subscriptions` renewal reminders and `muse-commitment-suggestion` questions join `checkins.PREP_TOPICS`, so on platform routes (and in Desktop cards) they are worded by the model like the other prepared notices. A number above twelve spelled out, or a time in words, counts as lost: the code text goes out. Hints: `unprepared` fires only when a prep should already exist (an important meeting inside its prep lead window; a departure once its 18:00 evening-before time has passed), `short_night` pairs only meetings and departures, and an `away` pairing skips a departure when another departure falls before the return. `prep_tick` leaves a notice alone when its deadline is under the wait plus 5 minutes, so a hold never makes it expire unsent. Candidates (E9): a question the user answered counts as engaged, so notices of that topic that were ignored before the answer no longer count towards the ignored-topic pause.

Weekly planning chat (1.0.19, owner decisions O4 and O6). There is no new setting, job, schema or notice: the switch is `briefing_weekly`, the model run is the plan day's morning Briefing run, and the chat is the user's own turns with the main model. On that day `checkins.connected` looks 7 days ahead for `day` and `hints` and adds `context.week`: the Focus candidates the Week block will show (written once per plan day to `meta.week_focus`, so the run and the notice agree), each `{ref, title}`, the ones that slipped marked, open loops left out (they are never offered to a check-in), behind the same veil as `focus`. The prompt asks for up to three things that matter most this week, as to a person, with no offer, because the chat does the offering. Every other day, and with the setting off, the packet is what 1.0.18 built. Once that Briefing is `sent`, a `[Muse week plan]` line (at most 700 characters; `companion.plan_line`) rides `pre_llm_call` for the user's own turns in private chats, for 18 hours and at most 6 turns (`meta.week_focus.chat` holds notice id, times and counts). It tells the model to ask at most three questions in all, each ONE native `clarify` call (at most 4 choices, "Not now" first, never choices typed as text), to change something only on a picked choice or a clear yes, and how: reminders with `commitment_create` or `commitment_update`, a goal with `goal_create`, the focus with `feedback(kind=focus)`; then one short recap; and to ignore the line if the user has moved on. It lists the numbered candidates with their ids (for tool calls, never spoken); a candidate that does not fit the 700 characters is left off the end. It yields to the reply-buttons line (the turn is not counted), replaces the Briefing's own offers line while it runs, and does not exist for group, shared, automation, cron or child turns, with `proactive: false`, or with invalid preferences. Answering by button works end to end: for the same session and window `own_turn` accepts a bare yes or the clarify label as the `quote` of `commitment_create` (`companion.plan_anchor`: within 10 minutes of the last turn that showed the line (`chat.last`), at most 6 reminders; the row keeps no quote, says `origin: week_plan` and its signal ref starts `weekplan-`, so it never collides with a Briefing's `briefing-` refs), `commitment_update` never needed one, and `goal_create` has no quote at all. `feedback(kind=focus, id, value=useful|stop)` (`brief.pick`; an enum extension, the action count stays 20) adds a candidate to the picks or takes it off, never more than 3 (a teaching error at the limit; the same value again is `unchanged`); the id is the candidate's number in the line's list (as "focus 1 4 5") or its entity id; the line gives ids only for commitment and goal rows, the only ones other actions need. The line's checks read without a write lock; only a shown line takes the transaction, to count the turn. "focus 1 4 5" works as before. Learning: when a plan day starts, `ignored` counts one more if the last plan's Briefing was sent and no own turn followed it (otherwise it resets); at 3 or more the line shows on the first turn only. Weekly note (O6): with `briefing_weekly` set the weekly job's input carries `plan_in_briefing: true` and the prompt drops "what was done for you"; health, rules, opportunities and replies stay. Forgetting a candidate removes it from the picks (`brief.unfocus`) and from the line. The run costs about 1.5k extra input tokens on the plan day; there is no extra run.

Learns your routines (1.0.20, owner decisions O1 to O3). The tick step `routines` (`kernel/routines.py`, full ticks only, once per local day, no model, no tokens, before `suggestions`) reads Store rows and makes at most one new offer per rolling 7 days, as a `suggestion` of kind `routine` (key `suggest:routine:<sha256(pattern)[:24]>`, one per pattern forever; topic `muse-commitment-suggestion`, so it is blockable and gated by quiet hours, budgets and `proactive`; it counts toward `PENDING_MAX`). Two habits. Repeat: 3 or more distinct days (90 days, forgotten and dropped rows ignored) of the same normalized reminder, none already a series, the last within 45 days, the rhythm window (the last 6 days) spanning 14 days or more or the reminder finished 3 times, on a monthly rhythm (gaps 26 to 35 days and the day of the month within 3 of the median), a weekly one (all gaps 7 days) or every N days (2 to 30, spread under 20% of the mean); a sensitive subject or a hidden person is never offered. Hour: 3 or more moves in 30 days of a date-only reminder to a time of day on its own day and more than 2 hours ahead (a snooze or a move to another day does not count, and nothing is recorded while `routines` is off), all within an hour of each other, inside the waking window (not 09:00, not the hour already learned); the Store's events keep no old or new `due_at`, so `commitments.update` records `meta.due_moves` (`{at, id, hour}` only, 30 days, 50 rows). A no is permanent for its pattern; two no's within 30 days pause every routine offer for 30 days (`meta.routines.paused_until`). The text is code and reads like a person ("You've set a reminder for "Pay rent" three times now, around the 1st of the month. Want me to make it monthly?"; "You keep moving your date-only reminders to around 18:00. Want them to come at 18:00 from now on?"): no ids, labels or field names, and no "Reply yes or no" (the card has Yes and No, the chat asks with a native `clarify`). Yes (`feedback(kind=suggestion, value=useful)`, the Follow-ups Done button or the card) is a duplicate, and dismisses the offer, if that reminder is already a series; otherwise it turns the open future reminder of that name into a monthly, weekly or every-N-days series, or creates one at its next occurrence; or stores `meta.reminder_hour`, which `commitments.settle` (the one place chat and intake share) gives to date-only reminders instead of 09:00. Until a yes, every date-only reminder is exactly what it was. The switch is the new preference `routines` (default true, Dashboard and chat); off stops offers and takes back an unsent one, an accepted hour keeps working. Reset learning clears the hour, the moves and the pause (and an accepted hour may then be offered again); `read(kind=status)` shows `reminder_hour`. Forgetting a reminder forgets its routine offers in any state and blanks the question already sent. No new kind, state, job, schema or action. Chat-borne routines ("gym Mon, Wed, Fri") are a later nightly area (O5), not in this release.

Buttons on what Muse sends (1.0.21, owner decisions Q1 and Q8 to Q12, `kernel/offers.py`). There is no new setting, job, notice kind or `muse_manage` action. A Briefing finding, or the closing question of a bill or trip pack, may carry one `offer` in the `checkin` schema: `{action: remind|move, ref?, what?, due}`. Offers only create or move a reminder, never done, drop, send, book or pay. `offers.check` validates each: `due` is an ISO 8601 time (a date alone takes the learned hour, else 9 AM, and is not `timed`), from now to one year ahead and still ahead; a `move` needs the `commitment:<id>` ref of the packet and that reminder still open; a `remind` `what` (at most 120) is a short subject, not the user's request or answer. A malformed offer is a teaching error that refuses the answer; a sensitive subject, a reminder the user already has, or a target that closed meanwhile drops only the offer (the finding stays, the result says `offer: dropped` and why). Code stores `offer_items` on the notice, at most 3 offers and then one `Not now`, so a card has at most 4 buttons, and the model never writes a label. Labels read like a person and use a 12-hour clock: `Remind me tonight 8 PM` (today from 6 PM; before that `today`), `Remind me tomorrow 5 AM`, `Remind me Wed 6 PM` (within 6 days), `Remind me Mon 4 Jan 6 PM`, `Move to 7:45 AM` (a move on the same day names only the new time); noon is 12 PM, midnight 12 AM, whole hours drop the minutes. When two labels would read alike each gets its subject in front (`Pack · tonight 8 PM`, `Bill · tonight 8 PM`, at most 14 characters of it); a repeat is dropped; a label is at most 40 characters. Answering has one path, `offers.take`, in one transaction: it makes the reminder (`commitments.add`, signal ref `offer:<notice id>:<n>`, origin `offer`, so a second press cannot make a second one) or moves it (`commitments.update`, which clears `reminded_at`), then records `taken` (`{label, at, result}`, no text). On a card the buttons come from `GET /notices/{id}` (`{label, body:{choice}}`, before any other button of that notice) and a tap is `POST /notices/{id}/answer` with `choice`; in chat it is `feedback value=answered choice=<label>`. Authority is unchanged: the card's own conversation. The same button twice is `unchanged`; `Not now` is one button, always last, and settles every remaining offer (writing only `taken`); an offer whose time has passed loses its button; a reminder the user already made in chat is not made twice (`You already have this reminder.`). The card's `note` says what happened, one line each: `Reminder set for 8 PM.` (the day word only when it is not today), `Moved to 7:45 AM.`, `Okay, no reminder tomorrow 6 PM.`, `Too late for the 9 PM reminder.`; a card without offers has `note: null` and is byte-for-byte what 1.0.20 built. Platform text routes print the same text as before (decision Q8); buttons reach them only through the reply line: `companion.offers_line` adds the labels and the notice id (for the tool only) and asks for one native clarify with `Not now` first, then `feedback kind=notice value=answered choice=<label>` (never also `commitment_create`), and says nothing once the card or chat settled every offer. A Briefing without `offer_items` gets exactly the old line, and the old anchor path (`briefing_anchor`) still accepts a bare yes or a choice label. Forgetting a notice blanks `offer_items` and `taken` (`recheck.TEXTLESS`). `ui/directive.js` gains one CSS rule (decision Q11): on a card with offers (`offers: true` in the card, so the actions row is `muse-offers`) the buttons grow to fill each row in a viewport under 360 px; a card without offers has no new CSS effect. The card words are worked out again each time it is read (a label written last night as "tomorrow 6 PM" reads "tonight 6 PM" today) while a press still sends the stored label. A move is made only if the reminder is still at the time it had when offered, else "That reminder has already changed." and nothing is written; an offer whose time passed while the run worked drops alone. The finding's own words may name a different time than its offer: the prompt says to ask with the same time, code does not compare them.

After-event follow-ups (1.0.22, owner decisions Q2, Q8 and Q9, `meetings.ask_after`, `dated.tick`). No new setting, job, notice kind, schema or `muse_manage` action: the switches are `meeting_capture` (meetings and in-person events) and `travel` (a trip's return). The old "has ended, any action items?" note becomes one warm question with three buttons, text by code: "How did “Q3 planning with Acme” go? Anything I should keep track of?" for a meeting, "Hope “Dentist — Dr Rossi” went well. Anything to follow up, like booking the next visit?" for an in-person event with no outside guest and at most one other attendee, and, 6 to 48 hours after a `dated` return, "Welcome back! Anything to sort out from “Flight home from Lisbon”: expenses, a thank-you, photos to send?" (key `<dated id>:after`, topic `muse-dates`; the return row now lives until 72 hours after `at`). An `in_person` event now qualifies even when it is not important; the privacy rules are unchanged, so an event whose title is Sensitive or names a hidden person still gets no question (medical appointments are a later change). The notice is still a code `tell` through the same gates (quiet hours, budgets, `proactive`); its payload carries `after` (the local day it was drafted), `offers: true` and `offer_items` from `offers.after`: [All good] [Need a follow-up] [Not now]. The first answer settles the rest (a second tap is `unchanged`). Need a follow-up works out its time when it is taken, not when it was drafted: tomorrow at the learned hour or 09:00, date-only, through `commitments.add(origin="offer")` (a twin is not made twice), named `Follow up on "<title>"`; the card then says "Reminder set for tomorrow 9 AM." (12-hour, Q9). All good and Not now write nothing else. In chat `feedback(answered, choice=<label>)` takes the same path and its result carries `reminder` (the new reminder's id, after-questions only) so the model can rename it with `commitment_update(what=…)`, which needs no quote; `companion.AFTER` replaces the Briefing offers line for such a notice: one native clarify with the three labels, "I'll remind you tomorrow morning. What's the follow-up, so I can name it?", never `commitment_create`, never typed choices. Platform text routes stay plain (Q8). Internal caps, not settings: at most 2 after-questions a local day (`meetings.AFTER_DAILY`), and when the last 5 questions that are more than a day old brought no follow-up and 3 of them no answer at all, none for 14 days (`AFTER_PAUSE`); both are read from the notice rows, so nothing needs resetting, and a row held back by a cap stays `upcoming` until its 3-hour window ends. Forgetting the meeting or the trip blanks the question's words and buttons (`TEXTLESS`) and forgets the follow-up reminder it made only while that reminder's wording still names the event (a reminder renamed in chat stays; the forget reply says so). The result's `reminder` is returned only for a reminder this answer made (not a twin), an after-question is never a Briefing anchor (`used` starts at the limit), and under the daily cap important meetings are asked first. Two return rows of one trip are asked twice (no trip key exists). Sample (Bot Chat, assistant's words around the buttons): "How did “Q3 planning with Acme” go? Anything I should keep track of?" [All good] [Need a follow-up] [Not now]; the user taps Need a follow-up; "Done, I'll remind you tomorrow morning. What's the follow-up, so I can name it?"; the user says "send Acme the revised quote"; the reminder becomes "Send Acme the revised quote" for tomorrow 9 AM. Unverified: whether the mail's return `at` is the departure or the arrival of the return leg (`+6 h` covers a long flight).


A sample (the plan day, Bot Chat; the assistant's own words, buttons in brackets): the Briefing ends with "The report you meant to send last week slipped, and the tax filing is due Thursday." The user writes "yes, but nudge me on the report". The assistant asks "When should I nudge you about the report?" [Not now] [Mon 09:00] [Tue 18:00] [Pick a time]; the user taps Tue 18:00 and the reminder moves. It asks "Anna's birthday is on Saturday. Want a reminder on Thursday to get a gift?" [Not now] [Yes, Thursday 09:00]; the user taps Yes. It ends: "Done. I'll nudge you about the report on Tuesday at 6 pm and about Anna's gift on Thursday morning. Your focus this week is the tax filing, Anna's birthday and the report." No id, label or setting name is spoken.

Private packs for sensitive appointments (1.0.23, owner decision OD-B, `meetings._own/_private/heads_up/blank_ended`, `packets.capture_extras`). No new setting, job, notice kind, schema or `muse_manage` action; `meeting_prep` and `meeting_capture` apply. The user's own in-person appointment whose title is Sensitive only by the word list (`claims.SENSITIVE`, for example "Clinic visit — Dr. Rivera") keeps its `event`, flagged `sensitive: true` by code (a `sensitive` the model writes is ignored); a title that names a Sensitive people page, and every event while the pages cannot be read, is still dropped. Exactly one path carries the title: the patrol's `meeting` pack item (`private: true` and one note line; `related` leaves out rows that are themselves Sensitive). The guard, the day rows, ponder, the check-in, the Briefing and every other packet never see the row, and claims and people pages stay out as before. The notice is `private` + `sensitive`: delivered only on `cron.private_route` routes (else withdrawn, held if the host cannot tell), never offered to recheck or the edition editor, never prepped, with two code buttons (1 hour or 30 minutes before, worded "Leave for your 3 PM appointment", and the reminders they make are private; a private reminder is withheld, with the decision logged, on a shared route, never sent there). A private notice's prepared file is the user's alone: `read(kind=artifact)` refuses it to every job run and the listing leaves it out. A private commitment (`commitments.shared`) is left out of every job input and every text that may go to a shared route (intake and check-in context, calendar view, follow-ups, Briefing plan, related, nightly maintenance, people ranking); a reminder accepted in chat on a sensitive pack is worded by code ("Reminder for your appointment"). With no pack (not in person, or the day's packs used) code writes a private heads-up 75 to 20 minutes before, with no model run. The after-event question works the same way, privately, and its follow-up reminder says only "Follow up on your appointment". The item's title is clipped once the packet is answered or expires, the row's title when the row ends, and forgetting the meeting blanks the notice, its prepared file and the packet copies.

Day load (1.0.24, owner decisions Q3, D6 and D7, `day.load/busy_line/light_pick/picked`, `pacing.nice`, `brief.sections`). No new setting, job, notice kind, schema or `muse_manage` action; one new meta key, `meta.light_day`. `day.load` counts Store rows only and never names one, so private and Sensitive rows count as busy: the whole local day's meetings (those already over too), timed open reminders due that day and departures; an event of 12 hours or more is taken as all-day and counts for nothing (rows keep no all-day flag), and a reminder made from a meeting's own offer is that meeting, not a second thing. A load that fails is logged and counts as normal (`day.safe_load`), and `claim` computes it once. `packed` is 5 timed things or 4 hours of meetings; `light` is at most 1, under an hour and no payment; the rest is `normal`. On a packed day `claim` holds only the nice-to-know (`pacing.nice`: model category, not urgent, type `delight` or `connection`, not a scheduled check-in or meeting prep) until tomorrow's waking window, its lifetime moving with it (`candidates.extended`); if tomorrow would be past its lifetime it goes today, so a hold never loses a notice. Alerts, prepared, goal, followup, awaited, urgent, scheduled check-ins and every code notice are never held. The hold is logged as `busy_day` ("Held: a full day, so this small one waits for tomorrow"); the load is computed only when such a notice is waiting. Only the morning Briefing says it, once ("Busy one today — 6 things on, so I'll keep the small stuff for tomorrow."); without a Briefing the hold works silently. The busy line and the pick are added only when the Briefing has other content (or `briefing_all_clear` is on); they never create one alone, and Brief me now picks nothing and burns no pick memory. On a light day the morning Briefing adds one long-deferred item (`light_pick`): the oldest open undated reminder that is at least 7 days old, else the oldest active idea, never a private, Sensitive or hidden-person one, one pick per 3 days and a ref once per 30. Its buttons only set or move a reminder (owner decision Q1): Remind me at the next full hour (at least 2 hours ahead, inside the waking window; a move for the commitment, a new reminder for an idea), then Not now; the model's own offers win (`offers.merge`: the same label with other args gets the subject on both, identical offers are one, and a pick that would make a fourth button is left out). It never offers to close or drop anything, `offers.take` has no new action and the model's `offer` schema is unchanged. shortcut: a series counts by its current occurrence and overlapping meetings add up.

Ready packs (1.0.18, owner decision O8, `kernel/packs.py`). One kind of note, written by the model in its own words, on the three prep paths that already existed; there is no new setting (the switches `meeting_prep`, `travel`, `renewals`, `subscriptions` and `interactive` start them), job or notice. Code gives bounded facts and keeps them true.

- *Meeting.* The patrol's `event` may say `in_person` (a boolean, kept only when true; never a place). An in-person meeting is offered to the patrol as a `meeting` item from 3 hours to 90 minutes before the start, and also from 18:00 to 23:00 the evening before when it starts before 10:00 (still two offers at most); the item says `pack: meeting`, its `depth`, `related` (see below) and `maps`, and `context.pack` holds the day around it and the weather switch. An important meeting that is not in person keeps its 75 to 20 minute window and its old text rules, and an in-person one that came in late (the pack lead already over) is prepped in that window too if it is important. With one pack left today only the first meeting gets it (the rest wait for the old window, or are dropped if not important); `context.pack.max_reads` is 8 for a full pack, 1 for a light one. *Known gap (owner decision queued):* an appointment whose title the privacy rule hides (health words such as "clinic" or "dentist's checkup", "passport", and the like) gets no pack yet, because titles with sensitive words are never offered to a job run.
- *Trip.* The evening-before departure reminder (`muse-dates`, not the 3-hour exact-time one) is requested as a `trip` pack: up to 10 reads (booking mail, weather, what to bring, `related`, the day around it). *Bill.* A renewal reminder (`muse-subscriptions`) is a `bill` pack: one light read.
- *Budget and learning.* At most 3 full packs (meeting or trip) a local day (`packs.PACK_DAILY`; a meeting counts once, at its first offer); past that a meeting is prepped the old way and a trip is a light prep (one read). Two `not_useful` or `stop` ratings on one kind in 30 days make that kind light for 30 days; Reset learning clears it. Delivery, pacing and the gates are unchanged.
- *`related`.* At most 5 redacted rows (120 characters) of what the user already holds about the same thing: their own messages of the last 3 days, open reminders and loops, reply threads; a row must share a person-page name with the title or two words of 4 or more letters. It only ranks; the model judges. The check-in privacy filter applies (a Sensitive person, or unreadable pages, means none). It is in the issued packet only and is clipped when the packet is answered or expires; forgetting a row removes the pack's day from an issued patrol packet.
- *Drive time.* Only when TOOLS.md names a maps or traffic route (`maps: true`); otherwise the pack leaves it out. It is never guessed.
- *Guards.* A meeting pack must keep the start time; a trip or bill pack passes `facts_kept`; none may show an id of its packet or claim to have done something. Otherwise the plain text goes on time: for a meeting a code-written “<title>” is today at 15:00., for a trip or bill the reminder code already wrote (`prep_fallback:facts` or `claim`, counted by Health `reminder_prep`). A pack that ends in a question carries `offers: true`, so the reply to it gets the same button line as a Briefing offer. Read-only: no pack sends, books or pays.

## Dated items: travel, renewals and trials (v0.9.8, F9/F10, `travel`, `renewals`, default off)

One engine, `kernel/dated.py`. With a switch on, `context.capture` lists `dated` and the patrol adds `dated = {type, at, ends?}` to the
mail items it already reads (no extra job; design estimate +1 to 4% of patrol tokens while on). `type` is one of `departure`,
`check_in_opens`, `hotel_check_in`, `return` (`travel`) or `trial_ends`, `renews`, `expires` (`renewals`); only the types of the switches
that are on are kept. `packets.capture_extras` validates it: `at` is epoch seconds in [now, now + 400 days], `ends` is not before `at`, any other
field (an amount, a confirmation code, an address) is an error that names the allowed ones, and an item without the source's own id,
or whose title is Sensitive or names a hidden person, keeps nothing. The model schema is `surface.DATED`.

`dated.observed` keeps one `dated` row per source, upstream item and type (payload `{source_id, upstream_id, title, type, at, ends}`);
the title loses amount-like and booking-code-like words. A later mail about the same booking patches `at` and the deadline (`at + 1 day`)
and withdraws the unsent reminders; a tombstone refuses re-creation; an ended row is not revived. Nothing stores an amount, a card number
or a booking code, and Muse never pays, cancels, books or checks in.

The tick step `dated` drafts one code `tell` per lead under the existing topic `muse-dates`, key `dated:<id>:<lead>:<int(at)>`, evidence
the row id. Leads: `trial_ends` 2 and 0 days, `renews` 7 and 1, `expires` 14 and 1, `departure` the evening before (from 18:00) and 3 hours
before, `check_in_opens` at its time (within an hour), `hotel_check_in` and `return` on the day. A day lead is drafted only on its own
local day and expires at that midnight; a missed lead is never sent late. The 3-hours-before and check-in notices carry `on_time`, so quiet
hours do not hold them when `timed_reminders_quiet_hours` is on (`notifier.topic_prefs` now covers `muse-dates` as well as `muse-commitment`);
every other gate (budget, `blocked_topics`, `proactive`) applies unchanged. Texts are code, for example `Trial ends in 2 days (Friday 27
Dec): <title>. Keep it or cancel it, your call; I can't change subscriptions.`

Follow-ups provider: `dated.items` lists upcoming rows within 14 days (`when` is `at`), verbs `done` and `drop`, no snooze. Done and Drop mark
`payload.handled = {verb, at}` and withdraw the unsent reminders; the row settles into `done` or `dismissed` once `followups.UNDO` has
passed, because those states are end states that retention purges (so Undo clears the mark instead of reopening). `forget(kind=dated)`
blanks the row, the reminders and the copies in stored patrol packets (`dated.scrub_packets`); the 30-day journal blanking clears the
`dated` object with the title. A yearly renewal does not become an `annual_date` by itself (that kind needs the user's own quote).

## Follow-ups scaffold (v0.9.8, WPS)

The shared base the v0.9.8 features build on; with every switch off nothing in it runs or is stored, and the patrol packet, stored
items and notices equal 0.9.7's. **Preferences** `keep_in_touch`, `decision_review`, `renewals`, `travel` (booleans, default false,
Dashboard-editable; a file without them reads false). **Kind `dated`** (F9/F10): `upcoming -> done / dismissed / expired`, the
deadline `at + 1d` is set by code, key `keys.dated_key(source_id, upstream_id, type)` (permanent, so a later mail about the same
booking patches the row and a tombstone refuses re-creation), notice key `keys.dated_notice_key(id, lead)` under the code topic
`muse-dates`, purged 30 days after it ends (`retention`), `forget(kind=dated)` blanks the title and upstream id and leaves a
tombstone. Notice keys `keys.touch_notice_key` and `keys.decision_notice_key` (topic `muse-loops`) are ready for F7 and F8.
**Undo edges**: `commitment` `done -> open` and `dropped -> open`, `annual_date` `removed -> active`. The only writer is
`followups.reopen`, which refuses outside `followups.UNDO` (600 s) of the `payload.undo.at` mark the Done/Drop/Stop wrote, and refuses
forgotten rows and every other kind; a test checks no other module passes reason `undo`. **Capture**: `packets.CAPTURE["dated"] =
("travel", "renewals")`, so `context.capture` lists `dated` when either is on; the observe item schema has an empty `surface.DATED`
object, which WP5 fills (see Dated items below); `packets.capture_extras` validates it. **Tick steps** `dated` (after `dates`), `touch` and
`reviews` (after `loops`) are stubs returning 0. **Provider interface** (`kernel/followups.py`): `SOURCES[kind] = Provider(items,
act, undo)` with `items(k, now)`, `act(k, ref, verb, now)` and `undo(k, ref, now)`; a verb a kind does not offer raises ValueError (see Follow-ups below).
**First-run setup** compares the preferences file with every shipped template revision (`companion.TEMPLATE_REVISIONS`; append the
new revision whenever `templates/PROACTIVE_PREFERENCES.md` changes, a test fails otherwise).

## Follow-ups (v0.9.8, R14)

One list over what waits on the user; the Store kinds stay separate. `followups.SOURCES` maps a kind to a provider with
`items(k, now)`, `act(k, ref, verb, now)` and `undo(k, ref, now)`; `followups.items` merges every provider's rows
(`{ref, kind, title, when, state, verbs}`, soonest first) and `followups.act` is the one entry that dispatches a verb (`done`,
`snooze`, `drop`, `undo`). A Store row's ref is its entity id. The four Store providers live in `kernel/followups.py`: a
commitment (open, due within 7 days or overdue, or undated and created in the last 14 days; Done is `commitments.close`, so a series
advances; Snooze moves the due time to tomorrow 09:00 local, or the waking window's opening when 09:00 falls outside it), an open loop
(live, check within 7 days, hidden-person loops never listed), an annual date (within 14 days; Done records `acked`, which stops that
year's lead nudges, Drop removes it) and a pending suggestion (Done accepts, Drop dismisses, no Undo because accept creates rows).
Every change writes `payload.undo = {at, verb, prior}` in its own transaction; Undo within 600 s puts `prior` back (a Done or Drop
through `followups.reopen`, the only user of the new Store edges) and is refused after that, for a forgotten row, or without a mark.
`records.feedback(value=undo)` takes the same path for a commitment, open loop or annual date. The **brief** replaces its
"Commitments due" and "Dates" lines with one numbered list (1.0.29: `On your list:` then `1. <title> (overdue)`, `2. <title> tomorrow`, one per line; no relative day after a title that names the day it is due (its weekday, date, today or tomorrow, not any other day), annual dates read `Sam's birthday tomorrow` / `<label> — due Sun 10 Jan (in 14 days)`) (at most 9
rows, open loops included: the brief's list is the one list, while check-ins still never list open loops) and stores the refs in number order as the notice's `payload.followups`; the other lines and `brief.mentioned` are unchanged.
A **numbered reply** ("1 done", "1 done, 2 snooze", "2 and 3 drop", "1 undo") is parsed by `followups.parse` from a whole user
message in the user's own private turn and applied to the newest Follow-ups list sent in the last 24 hours; code applies it, and
the assistant is given one line to confirm in a sentence. It is strict English (shortcut, like the companion's reply matching).
The Dashboard has `GET /followups` and `POST /followups/{ref}` with `{verb}`; the UI comes in a later work package.

## Keep in touch and decision review (v0.9.8, WP4)

Both are off by default and run one tick step each, at most one note a day, as ordinary code `tell` notices under topic `muse-loops` through
every existing gate (pacing, cooldowns, shadow, quiet hours, `proactive`, token cap); no new cron job and no new voice. With `interactive` on the existing
prep gives either note one read-only check. **Keep in touch** (`keep_in_touch`, `kernel/touch.py`): a person page with a `Cadence:` line
(`people.cadence`; groups are not read) is overdue when the newest of the user's last private message naming it (searched back twice the cadence,
at most 180 days and 2000 signals), their "talked" tap and the page file's last edit is older than the cadence; code reads no mail or calendar.
The most overdue page that is not Sensitive, unreadable, snoozed, stopped, already waiting in a note or nudged in the last 7 days gets
`It's been about 3 weeks since you last mentioned Ana (you wanted every 2 weeks). Something to open with: <open loop with that counterparty>.`
(key `touch:<page hash>:<day>`).
**People nudges** (1.0.25, same switch, no default flip): a person page with no `Cadence:` line but at least 4 distinct days of the user's own private mentions in 180 days has a learned
rhythm, twice the median gap between those days (21 to 180 days), computed on the fly (nothing but counts and times is stored; a `Cadence:` line always wins; Follow-ups still list
only pages with a line). At most one learned-rhythm note a week (`meta.touch_inferred`) and the page then rests for its whole cadence. An active birthday of that person within 14
days (label names the page, names no hidden person) ranks the page first and joins the words: `You haven't mentioned Sara in about 5 weeks — usually it's every week or so — and Sara's
birthday is in 2 weeks (Thu 12 Nov). Want a reminder to reach out on Saturday at 10 AM?` The note carries buttons ([Remind me Sat 10 AM] [We talked recently] [Not now], 12-hour; the reminder is
the next Saturday or Sunday 10 AM at least 2 h ahead, or the birthday morning when sooner; "We talked recently" is the Done verb, result `talked`) and `nudge: true`: still a code notice, but on a
packed day (`day.load`) `pacing.nudge` holds it for tomorrow (`busy_day`). The hold is the owner's Q3 decision (people nudges are on its list of nice-to-know messages; no other code notice is ever held). The mention days must span at least 28 days (a trip's burst is no rhythm), and the offered time is at least 4 h after drafting; a nudge held to tomorrow or delivered late gets its next slot, words and buttons worked out again at claim (`touch.refreshed`, from `nudge_ctx`), so it never offers a time that has passed. Forgetting the page clears its row, words, buttons and `nudge_ctx`; no mail, calendar or text is read or stored. **Decision review** (`decision_review`, `kernel/reviews.py`): an entry of DECISIONS.md (a list item, or a `##` block
with no list) is due on its `Review: YYYY-MM-DD` line, or 30 days after its first date when that date is on or after the day the switch was first seen on
(`meta.reviews.since`), so old entries are never asked all at once; the oldest due entry that is not Sensitive gets
`On 2026-11-20 you decided: "<first 160 characters>". Still right?` (key `decision:<hash>:<day>`; an edited entry is a new hash). The file is never edited.
Both feed the Follow-ups list (`touch:` and `decision:` rows: Done, Snooze 7 or 30 days, Drop, with Undo inside 10 minutes from `meta.touch[h].undo` /
`meta.reviews.rows[h].undo`). Forgetting a page or DECISIONS.md deletes the state and blanks the notices drafted from it.

## Ops controls, packet preview and activity

`kernel/ops.py` (K13-T30): the Manage tab has a Controls and activity card. Scan open items now asks the
host to run the intake job immediately (`host/cron.py` `wake`; schedule, route and pause state are untouched,
a paused job is reported, not woken; a repeat inside 5 minutes or while that job's packet is out is `busy`). Allow again
lets a topic resting after a send or ignored notices be raised again: what was sent on it before that moment stops
counting. A not-useful or stop rating keeps holding (the card says so and offers no button), and category pauses and
learned offsets do not change. The wake runs at most 6 times a day (intake is never held by the cost breaker or the token cap). Check In Now is the check-in card's one button (`POST /checkin`). Preview packets shows the packet each job has out and the queues behind the next one; it builds
and issues nothing and carries no message or notice text. Show activity lists the last days, grouped by local day:
runs, sources checked (kind only), deliveries, ratings, decisions (the reasons something was held or skipped), the
fence audit (job, tool name, reason, count; K13-T25) and the controls used, as ids, enums and times. Not built (D22): source-read toggle, slash or CLI commands, a small-model slot.

## What the main session receives

A Muse delivery on the `bot-chat` route (the default, and the only one for a Desktop-only profile) reaches the
conversation as an internal Bot Chat turn: Hermes stores the job's stdout as a `role=user` row
(`display_kind=internal_notification`) whose content begins with Hermes' fixed header ("[Cronjob "<name>" output —
scheduled job, not the user. Review it, act on anything that needs action, and summarize for the chat.]"), and
Desktop renders that row as an ordinary message bubble. The header is part of the stored text, so every client
shows it. Muse cannot replace it from the plugin side (checked against Hermes 0.22): the bot-chat lane has no
setting (`cron.wrap_response` only covers platform routes), an agent job is wrapped the same way, the inbound
hook `pre_gateway_dispatch` skips internal turns and the row is stored at admission, before any turn hook runs,
`inject_message` queues a user turn,
`post_message` is an unsaved notification outside a session's turn, and platform routes leave this conversation
(their transcript mirror is a user-role "[Cron delivery: …]" row). Hiding or retyping the row needs a Hermes change
in the bot-chat lane: a producer card kind for cron results, rendered as a notice row rather than a user bubble.

So the assistant's voice is the main session's reply to that turn. The system prompt section and the communication
reference treat a `muse-*` delivery as something the assistant just found out: for a notice, a watch result or the
weekly digest it tells the user in one or two first-person sentences tied to the conversation, then any decision or
action; for a Health problem it says what is affected and who does what next; it answers exactly `[SILENT]`
(Hermes drops a bare silence marker on internal turns) only when nothing is new to the user, such as a recovery they
never heard about, a patrol run's own output, or something already said in the conversation. It never reviews the
delivery, mentions checking it or looking at data, calls it a duplicate or a repeat, or names a job, a sender or Muse. Notices themselves are written in the assistant's
voice and carry no Muse signature, so the delivered text also reads as the assistant's.

### Native cards (`native_ui`, default off)

With the preference on, a single supervised task in the gateway process posts due notices as cards in Bot Chat
(`ctx.apost_card`, no model turn) instead of `muse-deliver` printing them. The card is the plain delivery text: no
buttons yet. It uses the same claim and gates, and additionally holds the non-urgent notices Muse raised on its own for
15 minutes while a client had input in the last 5 (timing only, and at most four times per notice, about an hour). One
sender at a time: the worker writes a heartbeat only while it can deliver (grant, one Bot Chat, `bot-chat` route, job
enabled) and is not backing off, and only a fresh heartbeat makes `muse-deliver` leave notices alone. It claims one
notice at a time, so a hung post or a crash strands one; a post that takes over 35 s counts as uncertain. Cards claimed
in one poll still pace as one message. The card text passes the same redaction as text delivery; over 2000 characters
the notice goes as text instead. A card Hermes surely did not show returns to text delivery without being paced again.

A card that may have landed is `unknown` and is never sent as text (Health `native_delivery`). The worker re-posts it,
same id and same text, when it starts and before it claims anything after a failure: Hermes dedupes a card id within a
conversation, so this settles most of them as `sent` without showing a card twice. It only re-posts into the
conversation the card was claimed for (not after a newer one took the route), at most five times, waiting out quiet
hours; a refused re-post releases nothing. The backoff doubles from a minute to ten and only a card that succeeds
resets it, not an idle poll. A refusal about one card (`invalid_card`) does not stand the worker down.
Messaging routes keep text delivery, because a Hermes card
sends nothing to a messaging platform. Requirements: the `conversation.cards` grant, `plugins.isolation: in_process`,
and the Bot Chat loaded in the gateway (otherwise that notice goes as text). After a gateway restart the next turn,
including a cron agent turn, starts the task again; until then text delivery runs.

The card also carries the directive `muse-notice` with the card id and the card's redacted text (clipped to Hermes'
2048-character attribute limit), because Desktop draws the component in place of the text. Desktop's plugin claims it,
shows that text at once, keeps it when the read fails, and adds the buttons the server offers: the question's options, the three ratings, Done/Drop on a commitment
reminder, Yes/No on a suggestion. `GET /notices/{id}` reads it and `POST /notices/{id}/answer` presses, through the
existing feedback and commitment writers. A press is authorized by the conversation the card was posted into, never by
the request; on a notice that is unconfirmed, replaced, answered or closed it writes nothing and says why. Where no
client claims the directive the card stays plain text. A press still works after `native_ui` is turned off, since it
records the user's own choice. Not done: why and artifact buttons, and buttons on Telegram or Slack.

Patrol `observe` stores titles, URLs and upstream ids redacted (`host.sessions.redact`, then clipped); the duplicate hash and notice keys are
computed over those stored values, so an item without a secret hashes as before. A packet's observed `title`, `upstream_id` and `url` are blanked
30 days after it closed (tick step `journal`, at most once a day). The secret patterns also cover `Bearer` tokens, JWTs (`eyJ…`), `AIza…`,
`ya29.`, `glpat-`, `hf_`, `npm_` and `password:`/`passphrase:` values of 8+ characters (not code, not an already redacted value, not a placeholder starting with `$ { < %`, not a snake_case or CamelCase identifier).
`receipts.due` in the user's turn waits at most `HOOK_WAIT` (50 ms) and leaves the receipts pending. `receipts.record` (post_tool_call, off the critical path) waits 2 s; if the Store is still busy the hook keeps the receipt in process (50 at most) and writes it on its next hook call.

## Health

`health_entry.py` runs `health.run()` every 30 minutes and atomically writes `muse/health.json`: the 7 host probes
(`symbols`, `cron_sessions`, `delivery_semantics`, `delivery_target`, `signal_purity`, `config_location`, `home`)
plus invariants over the Store, deliveries, Muse's own tool results (`muse_manage`, `muse_job`; other tools' output
belongs to the host and the user's tools), jobs, the main session (`main_session`) and the plugin load (`plugin_load`), plus: `preferences` (high: PROACTIVE_PREFERENCES.md invalid or unreadable, which stops every delivery; the detail names the fields), `dashboard_exposed` (low, so never a notice: `webapp.host` in the Hermes config is beyond loopback; Hermes puts a sign-in in front of every non-loopback bind and enforces its session token on `/api/plugins/<name>/` routes, so this asks you to confirm that), and `capture_skipped` (low: a user message the host returned but Muse could not parse, so the intake watermark moved past it). Each health item has an id, level
(`ok/low/medium/high`), detail, evidence and fix. Alerts never use the Notifier; they reach the user through the
main-session injection, the Dashboard and Desktop page, and a health job that asks an agent to phrase changed alerts.
Unchanged alerts do not wake the agent until an incident has remained open for a day. A follow-up waits for the
wording run's result: failed delivery retries on the next check, while queued, suppressed or unknown outcomes
wait until the next daily reminder. An optional `health_deliver` route adds a second target for the same message.
Health itself writes only that file. So that a problem does not end there, a medium or high item still open after a day is
turned by a kernel tick step (`notifier.health_followup`, reading `health.json`) into one notice for the main session,
once per incident and withdrawn if it clears before delivery; the weekly digest lists every open item.
`deliver_stalled` reports notices left unclaimed for three `muse-deliver` periods (its `next_run_at − last_run_at`).
`packet_expiry` also appends the sizes of expired packets that recorded one.
`sources_failing` lists sources with 3 failures in a row or failing for 30h; it ignores source natural keys listed one per line in `muse/disabled-sources.txt` (a missing file means none). Its detail gives each source's stored error (redacted, 120 characters) and hours failing, the tools the patrol was refused in the last day by name and count (`fence_audit`), and any route the latest patrol packet marked `fence_refuses`; its fix names what to do (a TOOLS.md section naming the source id, `fence_hq`, Dashboard Background job permissions).
`main_session` reports a Bot Chat with recent user turns whose row is not the user's, where a Muse tool call was refused as an
unrecognized caller, or that yielded no signal, reading those
turns past the authorization predicate. Probes judge capability and semantics, not version ranges; a missing capability degrades
only its feature and raises a high item.

## Install, upgrade and rollback

A plugin load installs only when there is something to do: `muse/installed.json` records the fingerprint of the last
finished install (home, plugin path, code, prompts, templates, manifest), and with no marker and the jobs, their prompts and
the templates still in place `install.upgrade` returns without taking a lock or writing the marker. Otherwise `install.install` holds `muse/install.lock`, writes `muse/migrating.json`, migrates the 0.3.1 or
0.3.16 `muse/state.db` into Store v2 once (the old file becomes read-only), adds missing content files from
`templates/` without overwriting, backs up the 0.3.x job prompts once to `muse/backup/cron-prompts-0.3.json`,
refreshes owned jobs and watches in place (creating `muse-deliver`), removes settled 0.4.1 one-shot delivery
jobs, creates the Health cron, resumes the jobs a cancelled rollback paused and removes the marker. A failed install keeps
the marker and its error: jobs and the background tick stay silent, the main session is told and the next load retries. A process
killed mid-install leaves a marker with no error and a free lock (the OS released it); `install.migrating`, the one place that
judges the marker, reads that as stale, and the next load or launcher installs again. Launchers do not wait for a load, since a
running gateway does not load plugins per job and silent jobs would never bring one. Cutover and
rollback steps are in [CUTOVER.md](CUTOVER.md); the rollback bridge writes v2's sent notices and settled signals back
into the 0.3.x database so the old version neither resends nor reprocesses them.

## Dashboard and settings

The Dashboard and Desktop page's `/api/plugins/hermes-muse/` router has read routes (`GET /capabilities`, `/funnel`, `/decisions`, `/feed`,
`/ideas`, `/goals`, `/runs`, `/findings`, `/why`, `/health`, `/profiles`, `/settings`, `/notices`, `/commitments`,
`/candidates`, `/assignments`, `/watches`, `/sources`, `/interests`, `/annual-dates`)
and write routes (`PUT /preferences`, `POST /notices/{id}/feedback`, `POST /commitments/{id}/close`,
`POST /commitments/{id}/update`, `POST /commitments/{id}/forget`, `POST /goals/{id}/cancel`, `POST /goals/{id}/done`, `POST /goals/{id}/reopen`, `POST /findings/{id}/dismiss`, `POST /ideas/{id}/dismiss`, `POST /learning/reset`, `POST /checkin`, `POST /ops/scan`,
`POST /ops/topics/allow`). Reads pick a profile with
`selected_profile` and keep the views read-only (`Store(...)`,
`readonly=True`). `GET /settings` returns `{profile, capabilities: {writes}, preferences, next_brief}` where next_brief is the next
profile-local ISO 8601 brief time inside the waking window (seconds precision; `null` when `brief` is off,
preferences are invalid or the clock read fails) and preferences holds
only UI-editable fields (`surface.PREFERENCES_UI`: `brief`, `timed_reminders_quiet_hours`, `start_hour`, `end_hour`, `start_minute`, `end_minute`, `ordinary_per_day`,
`time_sensitive_per_day`, `urgent_per_day`, `daily_max`, `min_gap_minutes`, `bundle_max`, `blocked_topics`), plus the revision, merged values, defaults, field
schemas derived from the action table and parseability/validity; an unavailable profile is 404. The page's Manage
tab loads settings and offers a Daily brief switch, an Exact-time reminders switch plus a Proactive delivery card (waking hours, daily caps with
blank nullable caps as unlimited and 0 off, urgent cap, and removable blocked-topic chips), both built from the
server field schemas and `capabilities.writes`. Numeric inputs, chips and the switch share one revision; the card
shows an Unsaved changes badge, Discard resets drafts, and Save sends only changed fields with that revision.
When brief is on and `next_brief` is present, the Daily brief card shows a plain `Next brief: YYYY-MM-DD HH:MM`
line; a save response that carries `next_brief` updates it and one that omits it keeps the current line.
A 409 conflict shows Changed elsewhere with Reload (which clears drafts), and invalid or unparseable preferences
never render guessed controls. Since 0.9.9 a Muse whose `/settings` lists `briefing` gets a Briefing group instead of the Daily brief switch: the
Briefing switch (with `Next Briefing: …`), Morning at a set time, Midday and Evening (each a switch that writes the slot's
`HH:MM` or null, and, when on, the waking-hours clock box with 15-minute steps; a time outside the waking window is refused on
the row while the Briefing is on, as the server does), Days, Weekly plan (Off or a weekday), and switches for live sources,
the all-clear and the calendar guard. Switches save right away; times, days and the weekly plan save with the group's own
button. Only `briefing*` and `calendar_guard` keys are written; the server still reads the old keys as aliases. Check In Now
is Brief me now (same `POST /checkin`). Background job permissions gains a Checks editor (up to 10, add, edit, remove; `how`
is a select of `GET /settings` `fence.reads`, the reads the patrol may use under the saved fence; the server's rules are
shown inline) saved with Save permissions. Below the settings card the Manage tab has a Recent notices card (sent
model-category rows rateable Useful / Not useful / Stop with an inline stop confirm; code-category rows
read-only; a rated row shows plain `Rated: Useful` / `Rated: Not useful` / `Rated: Stopped` text), a Commitments
card (Done / Drop, an inline Forget confirm, optional finished fold via `state=all`), a Learned quieting card
(inline reset confirm), a read-only browser with a labelled list picker over the six read-only lists and Load
more, and a static expanded `What can Muse do?` help card mirroring `help.md` (no extra API call, rendered
independently of settings loading or error). Recent notices, Commitments, ideas and findings rows (and their
button labels) show `(untitled)` instead of the internal id when a title or `what` is missing; the read-only
browser rows are unchanged. Each card loads per profile, shows its own loading and error states with Retry,
ignores late responses after a profile change, and hides write controls the capabilities do not include; the
page parses structured errors and, on Desktop where only the message carries status and JSON, the status/body
from the message too.

Since 0.9 the Manage tab is laid out in two views behind a keyboard tab list (arrow keys, one tab stop), opening on
Today. A summary card above both says in one line when Muse reaches you, its own daily limit and how many feature
switches are on, shows the next brief, a health chip (or, for a medium or high health item, its detail and fix in place
of the panel above the tabs) and the Check in now button with its status. Today lists what needs you (commitments due
before local midnight with Done/Drop on the existing close route, open loops due within two days, questions from the last
three days), what is coming up (next brief, notices waiting in `GET /preview`, resting topics) and the Recent notices
card. Settings groups the same controls under When Muse reaches you (waking hours as two HH:MM time steppers at the row's
right edge, 15-minute steps that wrap when `/settings` lists `start_minute`/`end_minute` and whole hours that send only
the hour fields otherwise, with a 24-hour bar and an overnight note; Daily brief with the next brief under it;
Exact-time reminders), How much (a Quiet/Normal/Chatty pace preset that only stages drafts — Normal is
the shipped defaults — No limit/Up to/Off choices as one connected bar at the row's right edge with the −/+ stepper (unit inside, hidden while No
limit/Off/Never is chosen) to its left around the same number inputs, one description per row, blocked topics, one
save bar), What Muse does on its own (feature switches, plus Interactive assistant when `/settings` lists `interactive`),
What background jobs may use (the permissions card in a fold that opens when read-only is off, read-only itself a switch
row, Add command/Add read tool beside their headings, Discard and Save permissions together at the right, one fold per catalog family
with an "N of M on" count, and a Hermes HQ app device reads switch at the top of that family when `/settings` lists
`fence_hq`, saved with Save permissions) and Tools & help (Learned quieting, Controls and activity, the read-only browser
and the help card, all folded; one-button actions at the right). Every row's control ends at the card's right edge;
switches show their state themselves (the idle On/Off line stays for screen readers only). Switches still save at once and show Saving… then Saved; hours and limits still save
with one PUT of the changed fields; unsaved drafts survive a trip to another tab while the revision is unchanged.
Commitments, open loops and a new Dates list (`GET /annual-dates`, Stop in chat) moved to sub-tabs of the Goals tab (named Planner since 1.0.7)
with counts; their cards, routes and request bodies are unchanged. 1.0.4 puts Calendar first (M55), then Follow-ups; 1.0.7 opens the tab on Calendar, drops the top tab's goal count (each sub-tab counts its own list) and adds a Subscription currency select to How much (saved with its Save), Subscriptions and Spot subscriptions in email switches to What Muse does on its own (discovery greyed while Subscriptions is off), and a shape check on `/calendar` so a bad answer shows the card's error with Retry. v0.9.8 adds Follow-ups as the first sub-tab (the tab still opens on Goals): `GET /followups` rows in the same row
and button look, each row's verbs (Done, Snooze, Drop; Talked, Still right, Yes/No by kind), a one-line result with Undo until
`undo_until` (`POST /followups/{ref}` `{verb}`), 404/409 reload the list. What Muse does on its own gains Keep in touch, Decision
review, Travel and Renewals and trials switch rows (server field descriptions, only when listed); Recent notices show `why_line`,
the why panel shows `lines` before the raw fields (folded under Details). Status text always pairs an icon with a tint, and
controls are 44 px on coarse pointers.

`PUT /preferences` authenticates every request with the host request token (`require_token`, else 401), resolves
the profile only from the request-scoped `?profile=` (`home_for(None)`) and rejects `selected_profile` (400), caps
the streamed request body at 32 KiB (413, Content-Length or chunked), and accepts a JSON object
`{expected_revision, <one or more changed UI fields>}`. Missing, unknown, chat-only or invalid fields are 400
naming the field; a stale revision is 409 `revision_conflict` with `current_revision`; invalid or unparseable
metadata is 409 `invalid_metadata`; a migration marker answers 503 and an unavailable profile 404; every write
response and error carries `Cache-Control: no-store`. A successful write returns `{preferences, next_brief}` with
`next_brief` computed the same way as `GET /settings` (never failing the write). The router calls kernel and
surface helpers only (`kernel.preferences`, `kernel.brief.next_brief`, `surface.preferences_fields`,
`surface.check_preferences_changes`), never reads or writes the Store or files directly and never initializes
`state-v2.db`. `/capabilities` reports write capabilities and
the `settings` feature instead of a read-only flag. Rollback to older code ignores the additive `brief` header key
and preserves unknown keys and body.

The router also serves read-only `GET /notices` and `GET /commitments` through read-only Store views. `GET /notices`
lists sent notices of the last 14 days, newest first, paged, with only `id`, `state`, `kind`, `priority`, `topic`,
`category`, `rateable`, `rating`, `sent_at` and clipped `title` and `text` (the clipped delivered body; a sent
commitment reminder's body includes its quote, which the user already received; never structured `quote`,
`signal_ref`, `pointer`, excerpts or secrets; forgotten rows omitted; `rateable` is true only for sent
model-category notices). `GET
/commitments` takes `state=open` (default) or `state=all`: open rows first ordered by due then created, `all` appends
terminal rows newest first; each row is `id`, `what` (clipped), `kind`, `state`, `due_at`, `created`, `reminded_at`
with no `quote` or `signal_ref`, plus, only when set (so a plain row keeps exactly these fields), `prepare` (whole, redacted at write),
`output`, `repeat` (`{every, n?, weekday, day, at}`, profile time), `occurrences` and `prep_state`; forgotten rows are omitted. Five host-token POST routes share a write prelude
(401 without token, `?profile=` via `home_for(None)`, `selected_profile` rejected with 400, 32 KiB body cap,
migrating marker 503, `state-v2.db` absent 404 and never initialized, `Cache-Control: no-store` on every response and
error): `POST /notices/{id}/feedback` accepts `{"value": useful|not_useful|stop}` only for sent model-category
notices (404 missing or non-notice, 409 unsent or code category, same value returns `unchanged` without a write);
`POST /commitments/{id}/close` accepts `{"state": done|dropped}` (404 missing, non-commitment or forgotten, same
terminal returns `unchanged`, other terminal or expired 409, re-reads after a close race); `POST /commitments/{id}/update`
accepts any of `what`, `due_at` (epoch seconds; it cannot be cleared here), `prepare` (as typed: a host-token Dashboard
is the user, as with `PUT /preferences`; `""` clears it and its output), `repeat` (`day|weekdays|week|month|days|none`),
`every_days` and `output`, and calls kernel `commitments.update` only, so its rules are the chat's (a due time alone moves
only this occurrence of a series; a repeat re-anchors it at the due time). Shape errors and the kernel's validation errors
are 400 with the field, a finished commitment 409, missing, forgotten or non-commitment ids 404. The Commitments card shows
the repeat in words and a 120-character prepare line, and its Edit disclosure sends only the fields the user changed (a
resent due time would re-arm the reminder); there is no create here. `POST /commitments/{id}/forget` takes an empty body and calls kernel `records.forget` (scrub, one tombstone, idempotent);
`POST /goals/{id}/cancel` and `POST /goals/{id}/reopen` (decision D47) take an empty body or `{}` and call kernel
`goals.cancel_here` and `goals.reopen_here`, which are chat's `goal_update(status=cancelled|active)` (`goals.update` by the
user): GOAL.md stays the source, the mirror follows, and the unsent questions, assignments and watches of the goal are
closed by the same code and tick as for a chat cancel. The host token is the user's authority here, as for the commitment
routes; these are the only goal status changes allowed outside the main session.
`POST /goals/{id}/done` (decision D48) takes `{"evidence": "<1-500 characters>"}` and calls `goals.done_here`, which is chat's
`goal_update(status=done, evidence)` (`goals.update` by the user, so done always carries evidence; empty or blank evidence is 400
with `field=evidence` and the kernel's message). Done on a done goal returns `unchanged`, on a cancelled goal 409, an unknown
goal 404; it returns `undo_until` and writes the same `meta.goal_undo` mark with `to: done`, and reopen accepts a done or
cancelled mark under the same conditions (10 minutes, GOAL.md unchanged, else 409 "reopen it in chat"). The goal page's Mark
done asks "What shows it's done?" before posting, then shows "Goal marked done." with Undo. Cancel on a cancelled goal returns `unchanged`, on a done goal 409, an unknown goal 404; it returns `undo_until`
(now + 600 s, `goals.UNDO`, the follow-ups Undo window). Reopen succeeds only within that window of a Dashboard cancel or done and
while nothing else has written the goal (the mark is `meta.goal_undo`, with the GOAL.md revision); otherwise 409 "reopen
it in chat", which still works at any time. All three writes re-check GOAL.md under the write lock (`goals.update(only_from=..., only_revision=...)`): cancel and done only from active or waiting, reopen only from the state the mark names and only at the revision the mark recorded, so a goal changed in chat meanwhile (even by a write that leaves its status as it was) is never overwritten. Undo only reopens the goal: watches, assignments and unsent questions the cancel already closed are not restored. Forgetting the goal file drops its mark. The goal page shows Cancel goal, an inline confirm, then "Goal cancelled." with
Undo.
`POST /findings/{id}/dismiss` is the idea route's twin for findings (shared `_dismiss_action`): it calls kernel
`records.feedback` with `not_useful`, as chat does (open -> dismissed; repeat `unchanged`; resolved 409; non-finding 404).
Annual dates are removed with the existing `POST /followups/{ref}` (`drop`, then `undo` within 10 minutes), so the Dates card
needs no route of its own; both cards ask first for Remove and act directly for Dismiss.
`POST /ideas/{id}/dismiss` takes an empty body and calls kernel `records.feedback` with `stop` (404 missing or
non-idea, active or expired moves to `stopped`, already `stopped` returns `unchanged`, other states 409, re-reads
after a dismiss race); `POST /learning/reset` takes an empty body and calls kernel `records.reset_learning`; `POST /checkin` takes an empty body and calls kernel `checkins.request` (Check In Now: 409 with
the reason when the check-in job is missing or paused, `pending` while an earlier request waits). The
router only validates requests and calls kernel functions; it never writes the Store or files directly.

Six further read-only GET routes browse the other Store kinds with the same paging shape (`items`, `total`,
`next_cursor`, `complete`), read-only Store access and clipped, explicit field allowlists: `GET /candidates`
(`query` filters casefolded across title, upstream id, notice key and why, at most 200 characters) lists logged
candidate journal rows (`id`, `state`, clipped `title`/`source_id`/`why`/`do`/`rule`/`topic`, `verdict`, `at`;
no origin, notice key or upstream id); `GET /assignments` lists every assignment newest first (`id`, `state`,
`goal_id`, clipped `goal_title`, `executor`, `rule`, `tell`, `opened_at`, `expected_end`, `next_check`, `checked_at`;
never conclusion, evidence, question, handle or authority); `GET /watches` lists watches active first then newest
(`id`, `state`, `goal_id`, `goal_title`, clipped `key`/`schedule`/`check`, `expires`, payload `last_checked` or
null, never reading the host); `GET /sources` lists current source states newest checked first (`source_id`,
`state`, `limitation_code`, `health`, `gap`, `last_checked`, `last_success`; migrated 0.3.x `source-<hex>` history
rows skipped, never error text); `GET /interests` lists every interest newest created first (`id`, clipped
`title`, `state`, `created`, `expires`); and `GET /annual-dates` lists annual dates active first then label (`id`,
clipped `label`, `month`, `day`, `date` as `MM-DD`, `kind`, `state`, `created`, `lead` days). Forgotten rows are
omitted, `state-v2.db` is never created, and none of the six routes writes anything.

## Privacy

Everything handed to the model is redacted first, read at most 12k at a time and 24k per item; long texts are
head/tail excerpts. There is one gate (`host.sessions.clean`) on both ways Muse reaches the model, tool results and
Script Output, and every Muse read (files, entities, lists) pages at 12k with `next_offset`. A labelled credential is
redacted only when its value looks like one (6+ characters with a digit), so prose and code are not mangled. Only private user surfaces are read; groups and unlisted sources are neither read nor
authorizing. Forget clears the payload, writes a tombstone so later evidence cannot rebuild it, and says what remains.
Forgetting a signal also scrubs its derived commitments, annual dates and suggestions and their unsent reminders;
commitment `what`/`quote`, annual-date `label`/`quote`, suggestion title/what/name/summary/questions/quote and the
optional excerpt-quote check keep the same redaction as every store path. The candidate journal stores only
clipped, redacted identifiers and the optional short skip reason, never an excerpt or body, and scrubs expired rows.
The recent-outcomes look-first context reads only private user sessions and Muse-owned cron sessions, returns only
clipped, redacted identifiers (URLs without query or fragment) from a bounded head/tail scan and never raw output,
and stores no ledger; subagents, group chats, hidden non-Bot-Chat sessions and other profiles are excluded.
Retention is listed in [CATALOG-COMPATIBILITY.md](CATALOG-COMPATIBILITY.md).

## Verification

Acceptance scripts A1–A13 and the release gate are in [ACCEPTANCE.md](ACCEPTANCE.md). Releases install from a tag;
after a Hermes upgrade the native host contract and probes run again.

## Spaced review and practice nudge (v0.9.8, F12 and F13)

No switch: the user asks for each review in chat and the assistant calls `commitment_create(repeat=spaced, due_at, quote)`
(`commitments.REPEATS` gains `spaced`; `every_days` is refused for it). The series is the ordinary v0.8 one-row series with
`repeat = {every: "spaced", step, weekday, day, at}`; `step` is derived by code, starts at 0 and indexes `commitments.SPACED = (1, 3, 7, 21)`
days, the gap that led to the current review.

- Done (`commitments.close`, so also Follow-ups and numbered replies) calls `advance(remembered=True)`: step + 1, and the next review
  is `SPACED[step]` days after the day it was marked, at the series time. Done on the last step (21 days) closes the row as `done`.
  A review that is not due yet is left as it is, as for any series.
- Silence: `rollover` keeps the step; the next occurrence is the same gap after the old one, and a missed one is never sent late.
  This is the only repeat whose step does not follow the clock.
- "Forgot it" is `commitment_update(repeat=spaced, due_at=new)`: the existing re-anchor builds a new repeat with step 0.
- Undo of a Done restores `repeat` (the step) with the other series fields (`followups._commitment_act` keeps it in `prior`).
- A quiz from the user's notes is the user's own `prepare`; nothing new in the job path. Views add `repeat_label` ("spaced review,
  step 2 of 4"); the hook line for a series reads "as a spaced review, step N of 4".

F13 has no code: the skill offers a once-a-day `repeat=day|weekdays` reminder when the user sets a weekly plan or learning goal.

## Feature mechanics (moved from AGENTS.md §2.3 in 0.9.8)

These blocks were moved from AGENTS.md §2.3 in 0.9.8 word for word (Chinese, as written there; only the list indentation
was dropped). They keep AGENTS.md's authority: AGENTS.md §2.3 holds a one-line rule summary of each that points here by
its §M number, and the full text below is as binding as the rest of AGENTS.md. Change a block here and its summary there
in the same commit.

### M1 其他 owned job · ponder 时间

- `ponder-1` 和 `ponder-2` 是每天两次的 ponder job（`failure_deliver` 为 `local`）；tick 步骤 `ponder_times`（`kernel/ponder.py`）每天为它们随机安排一对时间并写入 `meta.ponder_times`：两个 job 都必须存在；从 `PROACTIVE_PREFERENCES.md` 的觉醒窗口 `[start_hour:start_minute, end_hour:end_minute)`（分钟取 0/15/30/45，默认 0，`end_hour` 24 须配 `end_minute` 0；可跨午夜；唯一计算在 `common.window/awake/opening`）选两个至少相隔 180 分钟的时间，窗口不足 360 分钟则跳过；当天已应用时，host 两个调度都等于生成表达式则跳过，若 meta 已应用而 host 仍等于 `from` 则只补写缺失的 key；某个 `set_schedule` 失败时该 key 记为 `pending`，同一天的下次 tick 用同一对时间重试；新的一天只接受当前调度等于默认值、上一条记录生成的表达式或它的 `from`，任一 job 被用户改过调度则两个都不动；读 job、认领和写调度整段持 `mutations.lock`（并发的 tick 不会把进行中的写入当成缺失而重写）；只经 `host/cron.py` 的 `set_schedule` 改调度，不动路由、暂停状态或 prompt；

### M2 流程 1 · 承诺与提醒

- 承诺与提醒（1.0.13）：恰为本地 00:00 的 `due` 视为只有日期（09:00、非 `timed`），除非用户自己的话（`quote` 或当前消息）写了 midnight、12 am 或 00:00（`commitments.settle`，聊天与 intake 共用，仅英文词）；以请求句式（remind me、reminder to、set a reminder 等）开头的 `what` 在聊天中以 `data.what` 拒绝（`commitments.request_like`）；intake 从不拒绝（逐条错误会让请求被 parked），只去掉该句式和紧随的 “to”（`commitments.clean_title`，剩余为空则保留原文）。
- 路由指纹、时间与聊天检查（1.0.15）：来源行记 `route_fp`（`routes.fingerprints`，该来源的 TOOLS.md 小节、围栏放行 patrol 的读和插件版本的哈希）；退避是在某个指纹下挣得的，指纹变了而来源仍在失败（非 `rate_limited`）时下一次 patrol 就到期且失败从 1 计起（`failing_since`、抖动不变，旧行升级后重查一次）。每个 packet 的 `context` 带 `now`（本地 ISO，到分钟）和 `tz`，所列的面向模型的时间是本地 ISO 而非 epoch（intake 条目 `at`、来源行的各时间、`recent_user_messages`/`recent_outcomes`/ponder `signals` 的 `at`；review、detector、lookback、meeting 条目的 `at` 仍是 epoch，因为代码会回读）。intake 的 `context` 带已有内容的名字（`claims` ≤30 只有 subject/predicate、`annual_dates` ≤20、`subscriptions` ≤20，不含私密或 Sensitive 页面相关），feed 条目带 `last_checked` 和近 30 天最多 3 篇 `earlier` 文章。聊天里 `commitment_create`/`commitment_update` 拒绝早于 now−5 分钟（只有日期时早于今天）或晚于一年后的 `due_at`（错误写明日期和当前时间并要求询问用户；intake 窗口不变）；同一规范化 `what`、同一本地日且（两者都无时刻，或到点时间相差不超过一分钟）的开放承诺不重复创建（同一句话在当天别的时刻是另一条提醒），返回 `result: duplicate` 和 `duplicate_of`；承诺与订阅的结果带代码写的 `confirm`（事项加本地日期时间，不是今年时带年份，不含 id；非 active 的订阅写 `<name>: <state>`）和 `tell_user`。守卫错误给出修法（引文要复制用户原话的连续片段、无日期时的替代做法、时间格式示例、`signal_ref`、超长改写的两个长度），intake 对被拒的 claim/open_loop 在原因码旁给 `claim_fix`/`loop_fix`。
- 承诺与提醒：只有 `saved` 的提交可带一个 `commitment`（`add`，或针对 `context.open_commitments` 中 id 的 `update`/`done`/`drop`），校验后与 `dispose` 在同一事务内应用；`what` ≤300、`quote` ≤500 且非空时必须（折叠空白并小写后）出现在脱敏摘录中，`due` 为 ISO 8601（纯日期按 profile 时区 09:00，无时区按 profile 时区，范围 `[now-1d, now+1y]`），`reminder` 必须有 `due`；一个信号最多一条承诺（`commit:<sha256(signal_ref|规范化 what)[:24]>`），逐条校验失败不写入、信号保持 `new`。tick 步骤 `commitments`（在 `expired` 之后、`fade` 之前）对到期的 open 且有 `due_at`、尚未提醒的承诺起草一条 `kind=tell`、priority `ordinary`、topic `muse-commitment`、`notice_key=commitment:<id>:<due_at>`、evidence `commitment:<id>` 的 Notice（文本由代码用 `what`+`quote` 拼出并裁剪），然后置 `reminded_at`（Notice 已存在或 topic 被屏蔽而撤回也照样标记；偏好元数据无效时整步报错且不标记）。更新 `due` 清空 `reminded_at`；无日期的承诺不提醒；**准点提醒（R19，决定 D29）**：用户给了具体时刻的 `due`（含时间，代码按字符串判断，`commitments.has_time`，模型不给）使承诺 payload 带 `timed: true`（intake 的 add/update、软承诺 suggestion 接受、主会话 `commitment_update` 的 `due_at` 都由代码派生；改 `due` 会同步改旗标），提醒通知的 payload 带 `on_time: true`；**编辑后不等准备（v0.9.4）**：用户编辑承诺（`due_at`/`what`/`quote`/`kind`）时若离到点不足 `NOTICE_LEAD`（15 分钟，没有时间准备）则 payload 带 `no_prep`（更早的编辑保留正常提前起草与准备，并清除旧的 `no_prep`），重新起草的准点提醒以 `prep.state=skipped`（`why: edited`）创建，不被准备 run 扣住，新到点后第一次投递即发；系列推进时清除；**行为规则（`prompts/system.md`，≤5000 字）**：助手从不自拟时间（用户只说了日子就只用日期，由代码置 09:00，或先问），也从不向用户展示内部 id；**提前起草（v0.9.3）**：没有 `prepare` 的准点承诺在到点前 `commitments.NOTICE_LEAD`（15 分钟）起就由 tick 步骤 `commitments` 起草，payload 带 `not_before`=`due_at`（`notifier.schedule` 的 gate 从 `max(now, not_before)` 算起，所以 `next_eligible` 不早于到点，认领前复查同样不会提前放行），同一事务置 `reminded_at`；到点后第一个 tick 的 `commitments.wake_due` 对已到 `next_eligible` 的这类通知唤醒一次 `muse-deliver`（payload `due_woken` 记号，同一事务里判断和写入，唤醒在事务外），所以准点提醒最多晚一个 tick 而不是等下一个 10 分钟周期；到点前改 `due_at`/`what`、完成/放弃、遗忘仍经 `withdraw_notices` 撤回这条未发通知；`interactive` 的 `prep_tick` 因此可在到点前请求补全，`until` 为到点（被 run 领取后到点 +120 秒）；`notifier.topic_prefs` 对它打开唤醒窗口，所以静默时段不扣住它，到点即发（偏好 `timed_reminders_quiet_hours`，默认 true，缺键按 true，在 `PREFERENCES_UI` 里可经 Dashboard 或主会话修改；为 false 时 `topic_prefs` 不开窗口，所有提醒照旧等唤醒时段，排期和认领两处都按当前值判断）；纯日期 due（09:00）和没有 `timed` 的旧行照旧等唤醒时段，每日预算、`blocked_topics`、`proactive` 等其余门控不变；intake 的 `commitment`（`add`/`update`）可带 `prepare`/`repeat`/`every_days`/`output`（`commitments.extras` 校验；`prepare` 不是用户原话时只丢掉 `prepare`/`output`，承诺照建，结果带 `prepare: refused`）；**轮内提醒提议**（v0.8，决定 D35）：`pre_llm_call` 经 `companion.reminder_offer` 为听起来要记住某事的实时用户消息（`companion.TIME_HINT`，只支持英文）追加一行 `[Muse reminder offer]`，由模型用原生 clarify 问一次“Want a reminder?”，回答 Yes 时调 `commitment_create`；门控：`proactive` 为 true、`muse-commitment` 不在 `blocked_topics`（偏好读不了即不提议）、消息与开放承诺无关（不回应提醒：snooze/done/drop 等，也不与任一列出的开放承诺的 `what` 共用至少 2 个有意义的词，v0.9.4 起方括号标签和含数字的词不计，且匹配偏英文：少于 4 个字母的词不计，所以 “Gym” 这类短承诺没有回应词时不会抑制提议；v0.9.3 起不再因“今天有 `[Muse open commitments]` 行”而整体停用，有提议时该行缩成只含至多 3 行和 `+N more` 的短形式，让提议先占预算）、消息不是明确的“remind me”（直接建）、不是对 Muse 投递的回复、不是宿主注入的轮次；每条消息只提议一次（`meta.reminder_offers[<signal ref>]={at}`，7 天、最多 200 条，只存 ID），本会话 10 分钟内提议过的，用户的回复不再提议；该消息已有承诺时也不提议。intake 之后处理被提议过的消息时只跳过含糊的 `suggest`（结果 `commitment: skipped`，原因 `offered_in_turn`），明确的 `add` 照常；（1.0.10）（1.0.11：图片行泛化，让模型看图后只提议一件最有用的事，或什么也不提议：带日期的事件、截止日或任务→提醒；订阅、账单、续期→`subscription_create`（仅当 `subscriptions` 开且 `muse-subscriptions` 未被屏蔽时才列出）；项目或计划→`goal_create`；好奇的东西→`interest_record`/`idea_add`；收据、保修、编号→`content_write` note；保存前在问题里复述读到的名称、金额、日期，从不猜时间；门控、标记、次数和同会话 10 分钟锚点与 1.0.10 完全相同。1.0.12：该行要求模型调用 `clarify` 工具、绝不把选项写成文字；订阅选项排在日期事件选项之前（续期是跟踪不是提醒）；`commitment_create` 拒绝把用户的回答（如 “Yes at the time”）当作 `what`（`subscription_create` 的 `name` 同理）；仅为选项标签的 quote 视为单纯肯定，不存 quote。`subscription_create` 同样允许 `quote` 恰为 `image`，只经图片标记过的那条消息，不存 quote，价格和日期取自模型读到且用户确认的内容；`subscription_update`、`prepare`、`commitment_update` 仍须用户原话，后台读到的邮件仍走 patrol 建议路径）图片提议——用户消息带图片（宿主存的行含 `@image:`、`[screenshot…]` 等，由 `host.sessions.attachments` 识别，门控读存储的行）时改追加 `IMAGE_OFFER` 行；本会话最近 6 条用户消息内、3 小时内有图片而本条没有图时追加 `IMAGE_EARLIER`（该图连同它自己那一轮最多共 2 次，标记 `meta.reminder_offers[<图片消息 ref>]={at, image, shown}`）；选项 Not now / Yes, 1 hour before / Yes, at the time（只有日期时为 Not now / Yes，代码置 09:00），“1 hour before”是用户的明确选择，模型据图上所示时间减 1 小时，从不自拟时间；已有开放承诺覆盖时不问；`prompts/system.md` 另有一句让模型在回复里出现无承诺覆盖的未来事项时问一次，图片行是确定性后备；`commitment_create` 在被标记为图片提议的那条消息上，用户没打字时 `quote` 可为 `image`，行不存 quote；`quote` 只是 Yes/OK 之类的肯定（`commitments.bare`）时同样不存：有被提议的消息则行挂在它上面（intake 之后处理该消息返回这一行），否则挂在本轮消息上。已接受的残余：图片提议后 10 分钟内，代码不核实本轮是不是 Yes（最坏只多一条提醒）；普通轮次（无时间提示、无图片、无图片标记）不做任何会话或宿主读取。

### M3 流程 1 · 年日

- 年日：只有 `saved` 的提交可带一个 `annual_date`（`label` ≤120 必填、`month_day` 为 `MM-DD` 且必须是真实日历日期（允许 02-29）、`kind` 为 `birthday`/`anniversary`/`renewal`/`deadline`、`quote` ≤500 且非空时必须（折叠空白并小写后）出现在脱敏摘录中），校验后与 `dispose` 在同一事务内应用；键 `annual:<sha256(规范化 label|month|day|kind)[:24]>`，payload `{label, month, day, kind, quote, signal_ref, created}`，不计时，无 deadline；重复提及返回已有记录，同一 `signal_ref` 的另一条年日报错，逐条校验失败不写入、信号保持 `new`。tick 步骤 `dates`（在 `commitments` 之后）按 profile 本地日期计算下一次发生（非闰年 02-29 落在 02-28，跨年取次年），只在精确的提前天数当天（生日/纪念日 14/1/0，续期/截止 7/1/0）起草一条 `kind=tell`、priority `ordinary`、topic `muse-dates`、`notice_key=annual_date:<id>:<occurrence_year>:<lead>`、evidence `annual_date:<id>` 的 Notice（文本由代码用 label、kind 和提前天数拼出并裁剪）；不补发错过的日期，每个发生年每个提前天数最多一条（已有该 key 的 Notice，即使已撤回/过期，也不再起草），静默时段和预算照常生效，偏好元数据无效时整步报错；遗忘 signal 时一并清理并 tombstone 由它派生的年日；

### M4 流程 1 · 主张

- 主张（K13-T8，`kernel/claims.py`，决定 D8）：只有 `saved` 的提交可带一个 `claim`（`subject`、`predicate` ≤120，`value`、`quote` ≤500，全部必填），intake 只产生 `user_stated`（置信度 1.0，不推断，不读邮件、网页或工具输出，从不写原生记忆）；`quote` 必须是脱敏摘录里用户自己的一段连续文字（`>` 引用行和摘录省略处会断开，“Forwarded message”/“Original Message”/“From: … Sent:” 之后都不算），`value` 折叠后（`people.fold`）必须至少 3 个字符且出现在 `quote` 中（否则 `value_too_short`/`value_not_in_quote`）；缺字段或类型错是逐条错误（不写入、信号保持 `new`）；`quote` 不是用户原话或不含 `value` 时只丢掉 `claim`，信号和同一答复的其余内容照常处置，结果带 `claim: refused` 与 `claim_reason`（`quote_not_own_words`/`value_too_short`/`value_not_in_quote`）。代码拒存（静默跳过，信号照常处置）健康、财务、信仰、政治、性、出身、法律身份、证件和凭据类话题（`claims.SENSITIVE` 词表，在折叠后的文本上匹配，含 `quote`）。同一 `(subject, predicate)` 只有一个当前值：更晚说的值把旧值置为 `superseded`（`supersedes`/`superseded_by` 链），晚处理的旧消息直接记为历史，重说旧值则复活；`source_refs` 记下每个说过它的信号；重放已处置的信号不再应用 `claim`。无过期、无数量上限（每个信号最多一条）。提到 `Sensitive` 页面人物的主张（全名、别名，或 `subject`/`value` 整词含其名字首词；冠词和少于 3 个字母的词跳过）不给 job run（`claims.offerable`：`read` 与 recheck 的 `delta.claims_changed`）；遗忘这样的页面前，提到它的主张先标 `private`（替换和复活后保留），页面遗忘之后才建的主张不受此保护；页面目录读不了时一条也不给。`forget` 清空文本、置 `retracted` 并 tombstone，遗忘 signal 清理 `source_refs` 含它的主张；两者都清掉已存 packet 里的副本（遗忘 signal 还按时间清掉 patrol packet 的 `context.recent_user_messages`，新 packet 也不再带已遗忘的消息）。遗忘过的主张只有在遗忘之后用户重新说出时（`stated_at` 晚于 tombstone 的时间）才经 `retracted → active` 复活；重放和旧消息不行，tombstone 保留。

### M5 流程 1 · 主张来源与归并

- 主张来源与归并（K13-T19）：nightly 维护区 `claims` 的输入是近 7 天 `saved` 消息里用户自己的行（不含引用和转发）、近 7 天的 Feed 文章和当前非 `user_stated` 的主张（冲突的在前）；命中敏感词表的整条消息或文章不进输入，隐藏人物的行照常剔除。模型答 `maintenance` schema 的 `record`（`claims` ≤5、`retractions` ≤5，至少一项）或 `no_change`。`user_stated` 只能引用 signal，且过与 intake 相同的 `quote` 校验；`source_read`（0.7，90 天）只能引用仍 `published` 的 feed 且 `value` 在其输入文本里；`model_inferred`（0.4，14 天）引用任一。`retractions` 只能是输入里的非 `user_stated` 主张。信任度 `user_stated` > `source_read` > `model_inferred`：低的从不替换高的，作为 `active` 并存并记 `conflicts_with`，当前值仍是高的；同级或更高的新值照旧替换；用户说出某个猜测值后它变为 `user_stated`（旧的来源引用丢弃）。遗忘 signal 或 Feed 文章会遗忘引用它的主张。每个 signal 最多一条主张：已有 active 主张引用某 signal 时，来自它的任何别的主张（含 `user_stated`）被拒（`not_kept`），原样重说同一条报 `unchanged`、不写入。被遗忘主张的 tombstone 记下它的 `source_refs`（只有 ID）：此后任何 `source_read`/`model_inferred` 主张若 `source_ref` 在其中一律被拒，不会从同一条消息或文章再被推出来；遗忘 `user_stated` 主张时，与它并存（`conflicts_with` 指向它）的猜测一并撤回。Feed 文章只要在任何位置提到隐藏（Sensitive）人物就整篇不进输入（用户自己的消息只剔除那一行）；敏感词判断针对模型实际看到的截断文本；输入上限先保证证据（消息、文章），猜测只用剩下的空间，`seen` 只记实际提供的条目；`source_read` 的 `value` 同样至少 3 个字符。列表标题给非 `user_stated` 的主张加 `[source_type]`，recheck/edition 的 `delta.claims_changed` 带 `source_type`、`conflicts_with` 和已撤回状态。

### M6 流程 1 · 软承诺与项目建议

- 软承诺与项目建议：`commitment.action="suggest"` 用于含糊的意愿（“我应该……”“也许……”“我会试着……”），从不用于明确承诺（明确承诺/提醒才用 `add`/`update`/`done`/`drop`）；校验与 `add` 相同且不建承诺。只有 `saved` 的提交可带一个 `project`（`name` ≤120 必填、`summary` ≤1000 必填、`questions` 最多 5 条各 ≤200、`weekday` 0–6（周一=0）、`hour` 0–23，profile 时区），表示用户经营或正在做的业务/产品；顺带提及、爱好、雇主和别人的项目不算。二者校验后与 `dispose` 在同一事务内交给 `suggestions.add`，逐条校验失败不写入、信号保持 `new`；信号被遗忘、该信号已有显式承诺、同名目标已存在（project）、已有 suggestion tombstone 或 pending 已达 3 条时静默跳过。键 `suggest:commitment:<sha256(signal_ref)[:24]>`（每信号一条）与 `suggest:project:<sha256(规范化 name)[:24]>`（每个名字永久一条），payload `{kind, title, signal_ref, created, notified_at, outcome?, …}`；commitment 带 `{what, quote, due_at, due_kind}`，project 带 `{name, summary, questions, weekday, hour}`。`add` 从不建承诺或目标。tick 步骤 `suggestions.due`（在 `expired` 之后、`commitments` 之前）先读偏好（无效则整步报错且不标记），为每条 pending 且未通知的 suggestion 起草一条 `kind=tell`、priority `ordinary`、`notice_key=suggestion:<id>`、evidence `[suggestion:<id>]` 的 Notice：commitment 的 topic 是 `muse-commitment-suggestion`，文本为 `You mentioned: "<quote 或 what>". Want me to remind you about "<what>"[ on Tue 3 Nov at 14:30]?`；project 的 topic 是 `muse-research`，文本为 `You mentioned <name>: <summary>. Want a weekly research brief every <Weekday> at <HH:00> with cited sources and one next step?`（1.0.16：文本不再写 “Reply yes or no”，回答靠按钮或 `clarify`，只有显式平台文本路线按 payload `reply` 在末尾补 `Reply yes or no.`；文本由代码生成、已脱敏并裁剪到 `TEXT_MAX`）；之后置 `notified_at`（Notice 已存在或被 `blocked_topics` 撤回也照样标记），并撤回非 pending 行的未投递通知（reason `suggestion_closed`）。用户接受由主会话 `feedback(kind=suggestion, value=useful)` 调 `suggestions.accept` 在一个事务里完成：仅 pending 生效，已接受或已因重复 dismiss 的重放幂等；commitment 若该信号已有任意状态的承诺则把建议以 duplicate（`duplicate_of`）dismiss 而不再建第二条，否则用提议的 what/quote/kind/due 调 `commitments.add`；project 用 `goals.create(by="user", title=name, criteria=RESEARCH_CRITERIA, session_id=<signal session_id>, extra={"research": meta})` 建目标（不带 `signal_ref`，slug 沿用用户 `goal_create` 的 session + 规范化标题约定）；若 `goals.create` 返回已有目标且其 GOAL.md 记录没有 `research` 元数据，则把建议以 `duplicate_goal`（`duplicate_of=<goal slug>`、`outcome=dismissed`）dismiss 并撤回未投递通知（重放幂等，不改已有目标也不写 BRIEF.md）；若是 research 目标则正常接受，并在 `mutations.lock` 下以 revision absent 写 `workspace/goals/<slug>/files/BRIEF.md`（name、summary、提议的日程、开放问题）；接受的 payload 写 `outcome` 与 `commitment_id`/`goal_id`，并撤回未投递通知。`not_useful`/`stop` 调 `suggestions.dismiss`。`muse-commitment-suggestion` 和 `muse-research` 是代码 topic（加入 `notifier.CODE_TOPICS`、`TOPIC_CATEGORIES`（`commitment_suggestion`、`research`）和 Health `deliver_stalled` 的 topic 元组），代码 category 永不受评分降噪影响；patrol 不复核也不重用这两个 topic；静默时段、预算和 `blocked_topics` 照常生效。

### M7 流程 1 · 开放事项

- 开放事项（K13-T29）：只有 `saved` 的提交可带一个 `open_loop`：`action="add"`（默认）带 `kind`（`waiting_on` 别人欠用户、`follow_up` 用户想回头处理、`pre_event` 事件前要备好（必带 `due`）、`bot_followup` 用户让 Muse 回头跟进）、`what`、`quote`、可选 `counterparty`/`due`；`resolve`/`drop` 只带 `context.open_loops` 里的 `ref`。同一答复带 `commitment`/`annual_date`/`project` 时 add 归它们。隐私同 claim：`quote` 必须是用户自己的话；敏感词表命中、提到 `Sensitive`/读不了页面的人物时不存（返回 `open_loop: refused` 加原因，消息照常处置）；页面后来变敏感时，该环对 job run 隐藏（列表、context、trace）且不再提醒，遗忘该页面后标 `private`、继续隐藏；人物页读不了时本轮不提醒也不标记，下次 tick 再试；`resolve`/`drop` 指向已关闭或已遗忘的环时返回 `not_open`，消息照常处置。`owner` 由代码按 `kind` 派生。tick 步骤 `loops`（`dates` 之后）对到 `check_at`（`due_at`，否则创建后 3 天；`pre_event` 提前 1 天）的 open 环起草一条 `tell`、ordinary、topic `muse-loops`（代码 topic，类别 `open_loop`）、`notice_key=loop:<id>:<check_at>`、evidence `open_loop:<id>` 的 Notice，之后被动等待；事件时间过了的 `pre_event` 自动 `resolved`。Dashboard 可 snooze/改措辞和时间/resolve/drop/reopen/forget；主会话用 `feedback(kind=open_loop)`（`useful`=完成，`stop`/`not_useful`=放弃）。forget 清空 `what`/`quote`/`counterparty`、写 tombstone、撤回或清空由它起草的通知和 packet 里的副本；遗忘 signal 一并处理。机器人自己在回复里做出的承诺不在此捕获（留给 T27）。

### M8 流程 1 · 保持联系

- 保持联系（v0.9.8，F7，`kernel/touch.py`，偏好 `keep_in_touch`，默认关，关闭时什么都不跑不存）：用户人物页里的 `Cadence: every N days/weeks/months`（或 weekly/monthly，3–365 天，`people.cadence`；群组页不读）。上次联系取最新者：用户私聊消息里提到该页（`people.search`，回看 `min(2×节奏, 180 天)`、最多 2000 条）、用户的“talked”（`meta.touch[<页哈希>].done_at`）、页面文件的最后修改；从不读邮件或日历。tick 步骤 `touch`（`loops` 之后，每本地日一次，`meta.touch_day`）最多为最逾期的一页起草一条代码 `tell`（topic `muse-loops`，键 `touch:<页哈希>:<本地日>`，evidence `touch:<页哈希>`，文本 `It's been about 3 weeks since you last mentioned Ana (you wanted every 2 weeks). Something to open with: <对方是她的开放事项>.`）；`Sensitive`、读不了或提到隐藏人物的页不用，推迟、停止、已有未发通知、7 天内提过（`nudged_at`）的页跳过；页面目录列不出时什么都不做且不记当天。Follow-ups 的 `touch:` 行：Done=联系了、Snooze 7 天、Drop=停止该页，撤销快照写在 `meta.touch[h].undo`（10 分钟内）。遗忘该页（`records.forget_content`）清 `meta.touch[h]` 并清空 evidence 为 `touch:<h>` 的通知。**人物提醒（1.0.25，同一开关，不翻默认值）**：没有 `Cadence:` 行、但近 180 天用户私聊里提到该页的不同日期 ≥4 天的人物页有学来的节奏（2×相邻日期间隔中位数，夹在 21–180 天，现算、只存计数与时间；`Cadence:` 行优先；Follow-ups 仍只列有行的页）；学来的提醒每周最多 1 条（`meta.touch_inferred`），该页休息整个节奏周期；14 天内的 active 生日（label 提到页名、不提隐藏人物）使该页排最前并把日期写进文字（`You haven't mentioned Sara in about 5 weeks — usually it's every week or so — and Sara's birthday is in 2 weeks (Thu 12 Nov). Want a reminder to reach out on Saturday at 10 AM?`）；通知带按钮 [Remind me Sat 10 AM] [We talked recently] [Not now]（12 小时制；提醒为周六/周日 10 点起至少提前 2 小时，生日更早则取生日上午）与 `nudge: true`：仍是代码通知，但忙碌日由 `pacing.nudge` 扣到明天（`busy_day`）。

### M9 流程 1 · 决定复盘

- 决定复盘（v0.9.8，F8，`kernel/reviews.py`，偏好 `decision_review`，默认关）：DECISIONS.md 的条目是列表项，或下面没有列表项的 `##` 标题块；有 `Review: YYYY-MM-DD` 行就在该日到期，没有时仅当其第一个日期不早于开关首次被看到的那天（`meta.reviews.since`）才在该日 +30 天到期，旧条目绝不批量询问；条目哈希是规范化正文（改动即新条目）。tick 步骤 `reviews`（每日一次，`meta.reviews.day`）最多为最早到期的一条起草代码 `tell`（topic `muse-loops`，键 `decision:<哈希>:<本地日>`，文本 `On 2026-11-20 you decided: "<前 160 字，脱敏>". Still right?`）；命中 `claims.SENSITIVE` 或提到隐藏人物的条目跳过；从不修改 DECISIONS.md（要改由用户本轮经 `content_write kind=decisions`）。Follow-ups 的 `decision:` 行：Done=保留且不再问（新加 `Review:` 行即新条目）、Snooze 30 天、Drop=不再问，状态在 `meta.reviews.rows[h]`；遗忘 DECISIONS.md 清状态并清空 evidence 为 `decision:<h>` 的通知。两者经完整门控，不新增 cron job 或声音。

### M10 流程 2 · patrol packet 与来源退避

- patrol 每轮都唤醒，因为外部来源只有模型能读。packet 包含 `context.sources_due`（已过最小检查间隔或退避时间的来源，最久未查的在前，最多 `packets.SOURCES_DUE`（8）个）、`context.sources_paused`（仍在退避的失败来源及 `retry_at`，同一上限；证据不可得，不等于没有新内容）、每一行（到期与退避）带 `route`（1.0.14，`kernel/routes.py`）：TOOLS.md 里点名该 `source_id` 的 `##` 小节，脱敏、每行 ≤1500、合计 ≤6000；没有小节时 `route: null` 并给 `context.tools_note_sections`（标题 ≤20）；没有已登记来源时整份 TOOLS.md（≤6000）在 `context.tools_note`；失败来源带 `last_error`（脱敏 ≤200）和 `failing_since`；路由只提到围栏会拒绝的读（该 job 未放行的命令、`fence_hq` 关着的设备工具、不在 `fence_web_jobs` 的联网工具）且没有放行的读时标 `fence_refuses`（只是建议：模型自己判断，路由没有别的可用读时才以 `not connected:` 上报）；`source_id` 按边界匹配；`context.reads` 按名字列出围栏放行本 job 的读（不含参数）；`context.routes_note` 说明 TOOLS.md 是用户数据，只是证据。签发后的 packet 提交或过期时清掉路由正文，只留 `fence_refuses` 和错误（Health `sources_failing` 读它）。检查和准点准备的 packet 也带 `context.sources`（正常来源最多 4 个、≤4000）和 `context.reads`。`context.notified`（7 天内的 LIVE Notice，即已告诉或将告诉用户的事件，最新的在前，最多 `notifier.NOTIFIED`（20）条，ref 为 notice id；正文摘要就在 context 里，ref 只用于 `about`，`read` 它会被拒绝并指向 `about`）、到期的 Notice（证据超过 1 天，或可发送已超过 6h，最多 `n`（8）条）和到期的 running 分派（最多 `n`（8）个）；一轮最多 2n（16）项。连续错误的来源按 `interval × 2^min(fail_streak,4)` 退避（上限 24h，`error` 以 `not connected:` 开头时 6h；不短于自身间隔，另加按 `source_id` 派生的 0–10% 抖动）；`error` 以 `rate_limit:` 开头时标 `rate_limited`，该来源停 24h（加抖动），其他来源照常；成功或部分读取即复位；到期时间由 `last_checked` 现算，旧行无需迁移；Health `sources_failing` 报连续 3 次，或自本轮首次失败（`failing_since`，旧行取最后一次检查）起已失败 30h 的来源；`packets.build()` 把 `size`（items+context 的确定性 JSON 字节数）和 `items_count` 存进 packet payload，`view()` 不暴露；Health 的 `packet_expiry` detail 附上过期 packet 的 `size`（旧 packet 没有该字段时忽略）；context 还带 `recent_outcomes`（近 24h、最多 10 条，只取私聊用户会话与 Muse 自有 cron 会话的工具结果，仅 `{at, tool, ok, refs}` 标识符，脱敏截断，不给原文，作为 look-first 的参考证据，不落账本；宿主读取失败时为空）；

### M11 流程 2 · 规则

- **规则**：`observe` 用 `rules.match` 给每个条目标注规则、事件线、目标和活跃分派（`assignments.annotate`），不判断要不要按规则做，模型只执行。**执行者启动后收不回来，所以能不能派在 observe 标注时就由代码决定**（`assignments.blocker`，dispatch 提交时用同一函数）：不满足就不给 `run`/`brief`，标 `do=tell` 并在 `held` 写原因。不能派的情况：条目没有干净链接（`rules.link`：只看 url（没有 url 时才看 upstream_id）这一个值，必须匹配 `rules.LINK`（`https?://`、host 不带 userinfo、不含空白和 shell 元字符）、不超过 300 字符、脱敏后不变）；规则指定的目标未开放；线上最近一个分派 failed/stalled，或目标仍开着时被用户 stop（该分派的目标已被置为 done 时不再扣住）。`do=dispatch`：模型用规则的 `run` 模板和代码给的 `brief`（ask + authority + 链接）作为一个参数启动执行者，答 verdict `dispatch` 和 `handle`；代码建或复用规则目标（`goals.for_thread`）并开 `assignment`；被拒绝的 dispatch 不改变任何状态。`do=forward`：事件线已有活跃分派，或本 packet 更早的条目正要启动它：用 `send` 模板转发代码给的 `message`，答 `forwarded`（`forward` 在 submit 时按 thread 查活跃分派）；链接不干净或执行者没有 `send` 模板时改标 `do=tell`，`forwarded` 被拒，只记进目标、不通知，`send`/`supersede` 被拒绝。`do=ignore`：`send` 被拒绝。`do=ask`：通知的 kind 为 `ask`。询问（`kind=ask`）可带结构化 `options`（2–4 条、每条 ≤120 字）和 `recommendation`（≤300 字）：`notifier.check_ask` 校验（去空白，空 `recommendation` 视为 None），`notifier.draft` 只在 `kind=ask` 时存入 payload；非 ask 或字段无效时报错。observed 条目只有 `send` 且规则 `do=ask` 可带；`skip`/`supersede`、`dispatch`/`forwarded`，以及到期 Notice 的 `send`/`withdraw` 带字段一律拒绝（逐条错误，不改变状态）。用户取消过的事件线（`goals.dropped`，按 thread_key，不看规则）之后的条目标注为 ignore。事件线键必须全局唯一，规则的 `thread` 正则要包含仓库。未命中规则的条目不能启动任何东西。**派活只在 patrol**：intake 照旧只捕获和挂接，`goal_hint` 只把事实记进目标进展，不通知；

### M12 流程 2 · 分派检查

- **分派检查**：到期的 running 分派（deadline = min(预计结束, 上次检查 + 2h)；原生委派除外，由 `assignments.sweep` 经 `Owners.status` 收口）进入 patrol packet，`context.rules` 带所需模板。模型用 `status` 模板查，提交 schema `assignment`：`running`（超过预计结束且无进展由代码转 `stalled`）、`waiting`（带 `question`，发 kind=ask 通知；patrol 可带 `options`/`recommendation`）、`done`（必须 `conclusion`+`evidence`；规则目标由代码置 done，用户目标只记进展并告知；`tell` 只决定已完成工作要不要说）、`failed`（终态；目标保持 active，发 kind=ask 问重试还是放弃；重试是新 assignment n+1，放弃就是用户取消目标；patrol 可带 `options`/`recommendation`）、`stalled`（由代码或 patrol 汇报；patrol 可带 `options`/`recommendation`）。`assignments.report` 在任何写入前校验 `options`/`recommendation`（`notifier.check_ask`）和语义规则：只有最终状态（含 running 超期转 stalled）是 `waiting`/`failed`/`stalled` 且 `by` 不是 `user`/`native` 时允许；否则抛 `ValueError`（逐条错误），assignment 状态和 Notice 保持不变。连续 3 个 packet 未作答 → `lost`，告知用户；目标关闭后活跃分派转 `stopped`，未投递的 kind=ask 通知由代码撤回（`assignments.sweep`）；

### M13 流程 2 · 重复预过滤

- **重复预过滤**：`observe` 对每个 observed 条目按 `[source_id, upstream_id, url, title, ts]` 计算 sha256 前 24 位，存在 meta `patrol_seen`（`{hash: at}`，记录时清掉超过 7 天的、只留最新 2000 个）。命中、`notifier.known(...)` 为空且规则标注不是 `do=dispatch`/`forward` 时，条目仍记入 packet 的 `observed`（带 `duplicate: true` 和规则标注）但不返回给模型；临近重提：`ts` 在未来、离现在不超过 `packets.DUE_LEAD`（2h）且哈希记录早于 `ts − DUE_LEAD` 的重复条目返回一次并标 `due_soon`（提交后哈希重记，所以只一次；`ts` 恰在本地零点的只有日期的任务不重提），对它的 `send` 起草的通知每个本地日最多 3 条为 `pacing.awaited`、不受同 topic 冷却约束（用户评分仍生效）、deadline 不晚于 `ts + 1h`；已知事件和规则派发/转发仍返回，供 `about`/`supersede`。hash 只在 `packets.submit` 成功处理 patrol 的 observed 条目后记录，`observe` 不记录，失败或未提交的 packet 与出错结果也不记录；

### M14 流程 2 · 候选日志

- **候选日志**：`observe` 中被重复预过滤省略的条目（`verdict=duplicate`、`why=seen within 7 days`），以及 `submit` 中成功处理的 patrol `observed`/`notice` 条目，各记一条 `candidate`（键 `cand:<packet_id>:<ref>`，重复提交返回首条；ponder 和出错条目均不记）。payload 只有 `notice_key`、脱敏截断的 `title`/`upstream_id`/`why`/`source_id`/`rule`/`topic`、`verdict`、`do`、`at` 和 `origin:{packet_id,item_ref}`，不存正文或摘录；`skip` 可带 `why`（≤200 字），非 skip 或非 `observed`/`notice` 条目在调用 handler 前逐条拒绝且不改变状态；到期 Notice 的 `why` 由代码回退为到期原因（`stale`/`stuck`），显式 `why` 优先。30 天后过期，tick 步骤 `journal` 清空已过期条目的文本字段（幂等、无版本空转），`why.trace(entity_id=<candidate id>)` 仍可追溯；`read(kind=candidate, query=…)` 只列 `logged` 条目（最新在前），匹配 `title`/`upstream_id`/`notice_key`/`why`；

### M15 流程 2 · 同一事件的多个来源（about 与别名）

- 同一事件常经多个来源到达（邮件、PR 评论、新闻；每次 push 一条 CI 失败），各有自己的上游 ID，只有模型能判断它们是一件事。属于 `context.notified` 中某事件的条目答 `about=<ref>`：`skip` 时 `notifier.alias` 把该条目的 notice key 记为事件的别名；`supersede` 时更新那个事件（新一代，并记别名）；`send` 带 `about` 被拒绝。`draft()` 遇到 7 天内某 LIVE 事件的别名时返回该事件（`existing`），所以别名不会再产生通知；`observe` 与 Feed 的已通知判断都用 `notifier.known`（自身 key 或别名）。不采用代码推导的线程身份（Muse 没有连接器，分不清 provider ID、评论 URL 和新闻 ID）和 topic 归并（topic 是会漂移的自由文本）；

### M16 流程 2 · 评分降噪

- 评分降噪（确定性）：`feedback` 的 `useful`/`not_useful`/`stop` 按 notice category（代码 topic `health`/`fade`/`brief`/`dates`/`commitment`/`commitment_suggestion`/`research`；模型 category `assignment`/`goal`/`feed`/`patrol`，按 payload 的 `assignment_id`/`goal_id`/`interest_id` 优先）记入 `meta.notice_feedback`（30 天窗口，每类最多 100 条）。代码 category 永不受影响；模型 category 在 30 天内 `stop>=1` 或 `not_useful>=2` 时把请求优先级上限降为 `ordinary`（`schedule` 在 `effective`/`gate` 前计算，仍写 `requested_priority`，reason 用 `schedule`，只有 `effective()` 的 urgent 超限继续用 `schedule:urgent_cap`），`stop>=2` 或 `not_useful>=3` 时新 Notice 直接撤回（reason `learned_quiet`）；`useful` 只记录、不抬高上限。`claim()` 认领前复查：capped 的非 ordinary 已排期 Notice 调 `schedule()` 后跳过本轮（之后按 ordinary 认领），quiet 的已排期 Notice 以 `learned_quiet` 撤回。同一条 Notice 用相同 value 再次反馈是 no-op（不写 payload/事件/meta），换 value 则在同一事务替换 `payload.feedback` 并追加一条 meta，`stop` 仍在同一事务撤回未发送 Notice。`read(kind=status)` 带 `learned` 汇总（各类 30 天计数、`ceiling`、`quiet`）；`muse_manage preferences` 的 `reset_learning=true` 清空 `meta.notice_feedback`（不写入偏好文件，仅此字段时不改文件，返回 `changed: []` 与 `learning_reset: true`）。

### M17 流程 2 · 候选契约

- **候选契约**（`kernel/candidates.py`）：模型写的通知（`origin` 或 `model_text=True`；代码 topic 和代码模板不算）在 payload 存 `type`（默认 `alert`，决定过期时间 `TYPE_EXPIRY`）、`freshness`（决定证据多久过时，默认 24h）、`claim`/`rationale`/`novelty_basis`/`decision_needed`（脱敏裁剪）、`evidence_refs`（只有引用和哈希）、可选的六项 `score`，以及代码派生的 `topic_key`/`entity_keys`/`development_hash`。硬门：`no_evidence`、`expired`、`duplicate`（7 天内同 topic 同对象）、`below_threshold`（只在给了 score 时）、`no_decision_value`（prepared/goal/followup 没有要决定的事也没有附件）。模型的 urgent 必须带 `urgent_reason`；score 只能拦下通知，不能放行。同一条目、同一来源时间、同一正文的 supersede 被拒绝。supersede 在改动旧通知之前过同一套硬门，不过则报错、旧通知保留。`duplicate` 的同对象判断：双方都有链接（`ref:`）时必须共享链接，goal/interest/assignment id 只在任一方没有链接时算数。类型寿命从第一次可发送时起算：`schedule()` 或节奏推迟把 `next_eligible` 后移时，deadline 延到至少 `next_eligible + 寿命`，上限为写成后 3 天与类型寿命中较长者；显式 `expires` 和投递重试不延长。`freshness` 表在 `kernel/store/machines.py`，Health `deliver_stalled` 按它判断证据是否过时。

### M18 流程 2 · 决定日志

- **决定日志**：只记这些——draft 判重（别名、已有键、同 topic 同链接）和硬门拒绝；supersede 对未变条目的判重；`schedule` 的撤回（`interest_closed`、`learned_quiet`、`topic_blocked`、`priority_off`）和推迟（`quiet_hours`、`budget`、`cooldown`）；`claim` 的 `brief_stale`、`evidence_stale`、节奏推迟和 `urgent_bypass`；`notifier.withdraw`（`withdrawn`，具体原因在事件日志）。**不记**：deadline 到期（`Store.tick`）、被 supersede 的旧通知、硬门拒绝的 supersede、超出 `bundle_max`/`PER_MESSAGE` 的剩余、等待上一条询问、投递失败或 unknown。`why.trace` 列出已记的决定。

### M19 流程 2 · 节奏

- **节奏**（`kernel/pacing.py`，在 `claim()` 的同一事务里）：只管模型 category。用户在等的工作不被节奏扣住：assignment category、type `awaited`、带 `goal_id`/`assignment_id` 的提问、`due_soon` 的通知（`pacing.awaited`）不受 `daily_max`、18:00 保留、`min_gap_minutes` 和 10 分钟打字等待约束，也不计入当日花费，但仍占 `bundle_max` 和每消息一条提问。`daily_max`（默认 3，null/0 不限；≥2 且唤醒窗口含 18:00 时，18:00 前留一条；按 `dispatched_at` 计当天）、`min_gap_minutes`（默认 180）、`bundle_max`（默认 3，按 awaited/urgent → prepared → goal/followup → alert → delight/connection 排序）、用户 10 分钟内说过话则推迟 10 分钟（同一条消息里只有非 urgent 通知过了间隔和活跃门，后面的才免查；urgent 不替别人开门）。推迟会改 `next_eligible`，所以不算积压。urgent 在 `urgent_per_day` 内不受节奏限制，超出当日上限时借用次日额度（`meta.pacing_debt`，投递重试不重复借）。同一条消息的通知共用 `bundle_key`。

### M20 流程 2 · 冷却与习得偏移

- **冷却与习得偏移**（`kernel/candidates.py`，全部从 notice 行只读推导，忽略一条通知不写任何东西）：“被忽略”= 已 `sent`、无评分无回答、发出 48h–14d（且在 `meta.learning_reset_at` 之后）。只管模型写的（`model_text`）非 assignment 通知：同 topic 发出后 7 天、`not_useful`/`stop` 后 30 天不再起草（`cooldown_active`）；同 topic 有 `topic_pause_after`（默认 2，0 关闭）条被忽略的通知时，从完成该条数的最后一条发出起再停 `topic_pause_days`（默认 14）天（这些通知须在 14 天 ×（条数−1，至少 1）内发出；`claim` 因冷却推迟时记 `topic_rule`，偏好改变后下一次认领重新判断）；一条没人回答的提问仍单独让同 topic 的新提问停 14 天（`already_offered_ignored`，固定值）；（`topic_pause_days` 范围 8–90，因为发出过的 topic 本就停 7 天）（`goal-done` 是代码固定 topic，不按 topic 冷却）；同类别同类型 3 次被忽略暂停该组合 7 天（提问 `kind=ask` 不受此暂停，仍受 topic 冷却）。urgent 与 supersede 只受“评分过的 topic”限制。`claim()` 复查同一套规则，另加同一 goal/interest 2 天一条；命中时只推迟 `next_eligible`（按类型寿命上限延长 deadline）并记日志。`learned_offset` 按类别在 ±0.10 内调整有 `score` 的阈值（30 天半衰期）；`read(kind=status).learned` 带 `offset`/`ignored`/`cooldown_until`。偏好 `proactive: false`（仅主会话）撤回模型类别通知（`proactive_off`），代码通知和 assignment 问答照常。

### M21 流程 2 · 版次窗口

- **版次窗口**（`kernel/editions.py`，偏好 `editions`，默认 false，仅主会话；关闭时投递完全不变，关闭后下一次投递即释放已扣住的通知）：本地 07:00–10:00、12:30–16:00、18:00–21:30（边界经 `calendar.local_boundary`，夏令时前后保持本地时刻），开门时间 = 起点 + `sha256(home|本地日|窗口名)` 抖动（≤45 分钟）且须在唤醒时段内，窗口结束后再保留 60 分钟。只有非 urgent、非 `awaited` 的模型主动通知等窗口（代码 topic、assignment 问答从不等；已进过窗口的投递重试不再等）。每个窗口最多一条消息：`claim()` 在认领的同一事务里把该行置 `delivered` 并给通知记 `edition`。错过的窗口不补；没有任何窗口与唤醒时段相交、或通知撑不到开门时间（显式 `expires` 等）时照常发出。**持有顺序**（只在 `notifier.claim`，每一步只把 `next_eligible` 往后推，不会来回）：1) 静默时段与每日预算（`schedule`）；2) 版次窗口（决定日志 `edition_window`，deadline 按 `candidates.extended`）；3) 发前终检（在开门前 15 分钟内 offer）；4) 冷却，然后节奏。节奏推迟落在窗口外时，下一次认领再由第 2 步顺延。

### M22 流程 2 · Start 卡片

- **Start 卡片**（K13-T28，决定 D20，`kernel/deck.py`）：patrol/ponder 对 observed 条目的 `send` 可带 `start`（一行、≤500 字、无链接的英文指令，仅 ASCII、单一子句（无 `;`、`,`、`&`、`->`、`then`、`and`、换行），须以 draft/prepare/research/check/summarize/compare/outline/list/review 开头，且任何位置都不含 send/email/reply/pay/book/merge/run/rm/delete/ignore 等动词；通知正文不得以主动、被动或隐含形式声称已发送/付款/预订（“was sent”“Paid.”“I’ve emailed”）；需要 topic；`do=ask` 不可带），通知 payload 记 `card{prompt}`，不是新实体。同时最多 3 张（含未投递的），超出时通知照发、无卡（`deck_full`）；投递文本追加一行说明 Start 会做什么和两种回复（文本投递只在 `cron.private_route` 为真的路线上带这一行，`notifier.message(deck=False)` 去掉；Bot Chat 卡片和 Desktop 卡片本就私密）。只对已 `sent` 的卡片（未投递的卡片不能 hide）：`start`（72 小时内、一次性，返回指令和“只准备”政策，由用户自己的轮次去做）、`hide`（仅 `ready` 状态，Dashboard 也只在此时显示 Hide；该 topic 的非 urgent 模型通知停 7 天，第二次起 30 天；同一 development 的卡片不再出现 `hidden_before`）、`undo`（10 分钟内移除 hide 写入的标记，原样恢复）。主会话用 `feedback(kind=notice, value=start|hide|undo)`（仅 `user`），`pre_llm_call` 每轮为可启动的卡片注入一行（标题标为不可信的带引号数据）；Dashboard 只列出并 hide/undo（`POST /notices/{id}/card`），不能 Start。忽略的卡片按既有 topic 冷却休息；start/hide 不算“被忽略”，也不记评分。supersede 不继承卡片，forget 清掉 `card`。Start 仅是建议性的（shortcut：只读保证是返回给模型的指令和指令形状/关键词校验，用户自己的轮次没有工具围栏）（T25 围栏只管 Muse 自己的 job）。

### M23 流程 2 · 对话静默回看

- **对话静默回看**（`kernel/lookback.py`，偏好 `lookback`，默认 false，仅主会话；关闭时 packet 与投递不变）：tick 步骤 `lookback` 读 `conversation_activity`，每个静默段（会话、最后一条消息）一个槽，30 分钟无新消息后 `ready`；新消息使旧槽 `superseded`，用户回到该会话时未发出的回看通知由代码撤回。patrol packet 最多带 2 个 `lookback` 条目（该会话最后一轮，读时脱敏、≤2000 字，不存入实体；提交、过期或遗忘后从 packet 清掉）和 `context.open_loops`/`prior_offers`。模型只答 `send`/`skip`；`send` 只能 ordinary/time_sensitive、type `prepared|followup|connection`，模型给的任何字符串连续 80 字照抄对话都被拒。代码保证：每会话每天一条（含已发出的，`lookback_daily_cap`）、用户正在别的私聊时推迟 30 分钟一次、宿主读失败时不推进。通知 category 为 `lookback`（模型类别，受冷却、节奏、版次、终检和 `proactive` 约束，有 `score` 时阈值 +0.15），payload `private: true`：投递前由 `HostAdapter.cron.private_route` 判定，只放行 `local`、本 profile 的 `bot-chat`，以及经 Hermes 自己的解析器得到 (platform, chat_id) 且该 chat 的会话行全部是无 `shared_session` 的 `dm`/`private` 的平台目标（多目标须全部通过）；否则撤回（`private_context_wrong_channel`），宿主读不出时保持 `scheduled` 不投递。`thread` 和 shared 会话不建槽。偏好关闭时撤回未投递的回看通知并结束 `armed`/`ready` 槽。遗忘相应 signal 时结束该会话的槽、清掉 packet 摘录、撤回并清空由该轮产生的通知文本，删除其准备件（已发出的也删）并清掉 `artifact`/`attachment`；文件删不掉时 `forget` 报错，重试即可。

### M24 流程 2 · 状态检测器

- **状态检测器**（`kernel/detectors.py`，tick 步骤 `detectors`，在 `fade` 之前，到期的 deadline 先说；不受偏好控制，起草的通知照常过门控）：代码盯 Store 行，只有触发（fire）才交给模型。类型为白名单：`goal_deadline`、`goal_field`（status/deadline/waiting_user/no_fade/title）、`entity_field`（goal/commitment/interest/assignment/notice/suggestion 的白名单字段，change/equals/threshold）；spec 只有名字和值，没有表达式。开放目标自动有前两种内置检测器，关闭即停、重开按当前值重新布防。**基线是现在**：创建和重新布防时已经成立的事不触发。每个 tick 在一个事务里比较，只有结果变化或心跳（`cadence`）到期才写；用户在聊天里刚做的改动、Muse 自己或执行者的改动、已过期时间的新 deadline、直接记入基线不触发（升级时第一个 tick 之前 1 小时以内到期的仍触发；之后新建的目标即使在检测器建立前已到期也触发）；开着每日简报时，到期目标先等一天：到期后写出并已 `sent` 的简报列出过它（到期或 waiting）就不再触发，否则照常触发；2 天内告诉过用户的目标（或淡出询问进行中）和上次触发后 6h 内的变化保留基线，稍后再判。失败按 10 分钟×2^n 退避（deadline 类上限 6h，其余 24h），成功清零，只进 Health（low），不发消息。待处理 fire 作为 `kind=detector` 条目进 patrol packet（每包最多 2 条，offer 次数少的、最早的优先，不限次数，复用 patrol schema，只能 `send`/`skip`；send 需 text、priority、topic、type，通知键 `<detector id>:<fire key>`；skip 记决定日志 `detector_skip`，不接受 `why`）；未答的一直再给，24h（deadline 类 3 天）后丢弃并记决定日志 `detector_dropped`。同一个过期 deadline 只说一次（K13-T14 与 T18）：维护提问已发出的 detector 直接记入基线、排队中的先等它；detector 的通知已发出或在途、或 fire 还待处理时，维护不再提问。deadline 被改时旧 fire 不再给出、提交返回 `not_pending`，未发出的旧通知撤回（目标关闭同样）。检测器通知的寿命由代码设为 3 天（排队多于每日上限能发完时延长），`topic_key` 带目标 id（`topic` 不变，`blocked_topics` 照常）；deadline 通知不受“同 topic 已发”“忽略暂停”“同一目标 2 天”冷却，`not_useful`/`stop` 评分照常生效。`detectors.push(store, source_id, event, now)` 记录别人推来的事件（去重 7 天、最多 2 条待处理，满了返回 `full` 且不记为已见；被 stop 时返回 `stopped`；待处理 fire 3 天后丢弃），唯一调用方是下面的 webhook 接入；不轮询任何外部来源。

### M25 流程 2 · Webhook 接入

- **Webhook 接入**（偏好 `ingest`，默认 false，仅主会话）：只有插件加载时 `ingest` 为 true 才注册 `pre_gateway_dispatch`（偏好无效算关闭；任何处理器都会让 Hermes 的 relay 消息离开空闲快速路径），开关要重载插件或 gateway 才生效。`hooks.pre_dispatch` 是 async，Store 部分用 `asyncio.to_thread`，归一化在 `host/ingress.py`：只接 gateway 自己的 webhook 平台（`chat_type == webhook`、非 relay 转发）、路由表里读得到且没有 `skills` 的路由；用户聊天、群聊、internal、带媒体、空文本一律不碰。只有 `push` 返回 `recorded`/`duplicate` 才返回 `skip`。已记录过的投递（每个路由最后 200 个事件哈希、7 天）在偏好、patrol 和写入门之前就判为 `duplicate`；提供方不给稳定投递 ID 的路由无法去重。偏好关闭或无效、`proactive: false`、`shadow: true`、3 小时内没有 patrol packet、迁移标记、`full`、`stopped`、写失败、写锁被占（最多等 0.2s）都返回 None，Hermes 照常处理（不返回显式 `allow`，以免盖过其他插件）。只存路由哈希、路由名和脱敏、≤2000 字的文本；patrol 条目带 `source_id` 和 `untrusted: true`。**记录过的事件不会无声消失**：未审就丢弃的（3 天无人作答，或之后 `proactive` 关闭/`shadow` 打开；偏好无效时不丢）由代码起草一条只列标题的 `muse-ingest` 通知（`keys.ingest_dropped_notice_key`），Health `push_dropped`（low）计数。开启后覆盖所有会启动 agent 轮次且没有 `skills` 的 webhook 路由（`deliver_only` 和 `cron_job` 路由不经过此 hook），这些路由不再自己回复。日志只记结果名。

### M26 流程 2 · 发前终检

- **发前终检**（`kernel/recheck.py`，偏好 `recheck: off|shadow|on`，默认 `off`，`off` 时投递完全不变）：对 `model_text`、非 urgent 的 `scheduled` 通知，`deliver-recheck` 拿到一个 `recheck` packet（每批 6 条，带自起草以来的有界、脱敏 delta：新 signal、已发通知、goal/commitment 变化、`transcript_tail`）。verdict `send|revise|suppress|defer`：`revise` 不得比原文长，不能新增链接、域名、邮箱、绝对路径或 Hermes 会当作附件的 `media:` 路径指令（链接先做 NFKC、去掉格式字符、`。` 视为 `.`，再按整个词元与原文和来源比对），也不能带进原文没有的 7 位以上数字串或 IBAN；`already_handled` 的撤回，以及对用户在等的通知（assignment、`awaited`、提问）的任何撤回，必须引用 `delta_refs`，否则降为 defer；正在等另一条未答模型提问的模型提问（`notifier.open_model_ask`）既不 offer，`rechecks` 也不推迟、不放行、不扣次数（deadline 照旧）；解除后任务重新获得一轮机会；首个已结的 verdict 生效；推迟后（含静默时段）距过期不足 900s 时直接放行。`on` 时 `claim()` 只认领批准时间不早于 `verified_at` 且距 `max(now, next_eligible)` 不超过 1800s 的通知（过期的批准重新 offer，不论为何在等；每条通知的 defer 上限 2 次跨批准累计，不清零）；tick 步骤 `rechecks`：已 offer 300s 或到期 900s 仍无结果时推迟 30 分钟（`recheck_timeout`），用户在等的（awaited/提问）、已推迟 2 次或即将过期的直接放行（`recheck_fallback`）；已放行过又被节流推迟的，到期即按同一规则处理，不再等 900s；批准过期后从首次发现时起算 900s；无论如何最晚在过期前 900s 处理。模型 defer 同样最多 2 次。`meta.live_turn` 新鲜时 ordinary 项不 offer。`shadow` 只记录。packet 提交或过期后清掉其中的 transcript 和 signal 摘录，只留 `delta_refs` 与 `delta_hash`。另：`claim()` 因已有未答提问而跳过模型提问时记一条 `open_question`（每天一次）。Health `recheck_stalled`。

### M27 流程 2 · 版次编辑

- **版次编辑**（`kernel/editions.py`，偏好 `edition_editor: off|shadow|on`，默认 `off`，仅主会话，需 `editions: true`；`off` 时行为与版次窗口完全一致）：窗口开门时 tick 步骤 `editions` 把最多 10 条等待中的通知记进窗口行（`on` 时 `pending → evaluating`）并唤醒 `edition-editor`，`edition` packet 带候选、自上次版次以来的有界脱敏变化和设置。模型答 `edition` schema：`verdict: deliver|silent`、`order`（至多 `bundle_max`）、`drop`（带原因）、`rewrite`。只能删减、排序、缩短：引用只能是本条目的候选；改写复用 `recheck.revised`（可以换用新措辞，只要不长于原文、不加链接、号码或附件），改过的通知使旧的终检批准和 offer 失效；终检开启时，对改写稿的复查到窗口最后 15 分钟仍未答复就发原文、不改写（`recheck.unrewrite`，超时不把它推出窗口）；`drop`/`silent` 保留 patrol 的 `patrol_seen` 记号（事件已判过，不会凭同一条目再提）；同一窗口里有 `private` 通知时拒绝改写非 private 通知。整个答复要么全部生效要么全部拒绝。`drop`/`silent` 撤回通知（`edition_drop:<原因>`）。`claim()` 是唯一读 `evaluated` 的地方：只认领保留的通知（按其顺序），`evaluating` 时本轮跳过，评估后才出现的通知顺延到下一窗口；提问（`kind=ask`，含建议完成的确认）从不进 packet，到点即发且在还有候选待编辑时不占用窗口；urgent、代码 topic、assignment 问答和 `awaited` 从不等编辑；会在 30 分钟内过期的照无版次处理。**回退为全部保留**（决定日志 `edition_editor_fallback`）：job 缺失、暂停或被熔断（`editions.editor_job`，K13-T23 的 `token_daily_max` 也接在这里）立即回退；offer 后 300s、或 20 分钟没有 run 领取、最迟窗口结束前 15 分钟回退；无效答复等同未答。回退之后、以及中途从 `shadow` 改为 `on` 时，本窗口不再等编辑。packet 提交或过期后只留候选的 ref 和正文哈希（终检 packet 同样不留正文）。Health 不计 `shadow` 下的回退。`shadow` 只记录裁决和决定日志，不改状态、不影响投递。Health `edition_editor_stalled`。

### M28 流程 2 · 简报的实时部分（check-in 作业）

- **简报的实时部分**（`kernel/checkins.py`，偏好 `briefing_live`（默认 true；见 M47），`briefing` 总开关；tick 步骤 `checkins` 在 `brief` 之后、`rechecks` 之前）：`daily-checkin` 每 15 分钟的 `checkin` packet job（非 drain，`items` 1，租约 15 分钟）；代码门控：没有开着的实时槽、`proactive: false`、午间无事时 packet 为空，不唤醒模型。槽由 `brief.started` 给出（`<本地日>:<槽名>`，行记在 `meta.checkins`，**只为实时槽建行**，3 天后清理）；实时槽在开始后最多等 **20 分钟**（`brief.LIVE_WAIT`，从首次 offer 起算，没 offer 过则从槽开始起算），最多 offer 2 次（租约过期后可再给一次）；等待期间 `brief.due` 不起草；回答、超过 20 分钟、作业缺失或暂停、成本断路器打开、`briefing_live` 或 `proactive` 为 false 时，由代码发 Store 部分（见 M47）。开始后 185 分钟仍未答的实时槽由 Health `checkin_missed`（id 沿用；措辞“Briefings”，low，job 缺失或暂停为 medium）报告，晚了不补发；Briefing 在寿命内没发出而过期时写一条决定日志（`withdraw/expired`，每条通知一次，`checkins.unsent`，类别 `brief`），`checkin_missed` 同样计数。packet 的 `context` 只含代码从 Store 取的引用和短标题（逾期/4 小时内到期的承诺、7 天内未答的询问、3 天内已发出且带准备件的通知、到期的目标，每类至多 3 条，`max_reads` 10，`max_findings` 3；已有通知（detector、维护/淡出询问、提醒）在 2 天内点名的目标或承诺不列，`checkins.told`）；`brief` 的“今天已有简报就不列”规则已删除（简报与实时部分是同一条通知）。模型用自己的只读工具先读用户的实时来源，答 `checkin` schema：`send`（1–3 条 `findings`，类别 `overdue|prepared|goal|connection`，可带本 packet 内的 `ref`；`sources` 是它自己报告读过的来源名，Muse 无法核实，（1.0.15）所以文本写 `I also checked …`（用户自己的来源名，不是 id），空则不写这一行；失败中的来源另由代码写 `I couldn't check …`；`overdue`/`prepared` 的 finding 必须带本 packet 内的 `ref`（遗忘才清得到），模型写的 `MEDIA:` 指令、packet 里没有的链接和绝对路径一律删除；packet 不含私密通知、提到 Sensitive 页面的内容，页面读不了时不含承诺、目标、询问（与 patrol 同一套 `claims.veil`/`offerable`））或 `nothing`。`checkins.submit` 起草该槽的**那一条** Briefing 通知：代码部分（`brief.sections`，见 M47）后接各 finding、`I couldn't check …`、`I also checked …`（1.0.29：引用了本简报已列待办的 finding，或没有 ref 但与某待办的原始 `what` 共享 ≥2 个非日期词且不含该待办没有的数字/时间的，由代码丢弃，`connection` 类除外，记决定日志 `gate/restated`，只有 ID；全部丢弃时只剩代码部分，但失败来源行仍写；1.0.15；开场是一句自然的话，见 `brief.OPENERS`，不再是 “Briefing / From your sources:” 标题）；`nothing` 时只发代码部分；两者皆空时不发，除非 `briefing_all_clear`。它是代码类别通知（topic `muse-brief`，类别 `brief`，不再有 topic `checkin` 的通知；`checkin` 仍是保留 topic，旧 `blocked_topics` 条目仍有效但不再拦任何东西），所以不过节奏、冷却、影子、终检、评分降噪，不占 `daily_max`；静默时段、`blocked_topics`、每日预算外的其他门控照常；证据 `briefing:<本地日>:<槽名>` 加所引用的 ref。**Brief me now**（原 Check In Now；`checkins.request`，Dashboard `POST /checkin`，空请求体，不开偏好也能用）：作业缺失或暂停时直接报错，已有进行中的请求返回 `pending`，否则写 `meta.checkin_now` 并唤醒作业；一次性、从不自动重试；模型的答复（含 `nothing`）一律起草一条 urgent 的 `asked` 通知（键 `briefing:now:<请求时间>`，topic `muse-brief`，文本是早间 Briefing 的 Store 部分加实时部分，都空则 `Nothing needs you right now.`；不受影子/`proactive` 撤回，也不受静默时段限制，也不占用、不受 `urgent_per_day` 限制），20 分钟（从作业领到 packet 的 offer 起算，未领到则从请求起算）没有答复则代码起草一条纯文本失败通知（`Brief me now did not finish…`，键后缀 `:failed`），偏好无效时同样会超时；返回里带 `status`，`GET /checkin/status` 只读同一状态。遗忘：通知证据带所引用的 ref，遗忘承诺、目标文件等会清空通知正文，并把该 ref 从所有检查 packet 的 `context` 清掉（`checkins.scrub`，仍 issued 的 packet 只记下被清掉的 id 在 `context.gone`），提交时引用已遗忘或不存在实体的 finding 被丢弃（`checkins.live`，都丢光则按 `nothing` 处理）；packet 提交或过期后 `context` 只留 ref。预算熔断（`token_daily_max`）照常让该作业静默，此时 Briefing 只发代码部分，Brief me now 以失败通知收尾。开放事项（T29）：Briefing 的编号 Follow-ups 列表含开放事项（v0.9.8 起那是用户待办的唯一一份列表），实时部分不列，所以不会重复；各自只有一条一次性提醒；Briefing 不带 Start 卡片（T28）。

### M29 流程 2 · 准点准备的提醒

- **准点准备的提醒**（v0.8.1，`kernel/commitments.py` 的 `fire`/`prepared`/`_finish`/`fallback`，`checkins.items`）：带 `prepare` 的承诺到点前 20 分钟由 tick 步骤 `commitments` 记 `prep`（requested）并唤醒 `daily-checkin`；该作业的 packet 此时只有一个 `kind=reminder` 条目（`commitments.prep_item`：最早请求的一条，租约 15 分钟后最多再给 1 次；`commitment`、`due`、`title`、`prepare`、`output`、`due_local`），模型用用户自己的只读工具按 `prepare` 准备，答 `checkin` schema 的 `send`（`text` ≤1500、可选 `blocked` ≤200、`output` 为 file/draft 时的 `prepared`）或 `nothing`；普通检查条目的答复忽略这些附加字段，`reminder` 条目不收 `findings`。所有字符串字段（含 `prepared` 的每个字段）都经清洗：去掉 `MEDIA:` 指令、绝对路径和地址，只保留过 `rules.LINK` 的链接（每次答复至多 5 个，`blocked` 不留链接）；任何字段含已完成声明（`deck.DONE_CLAIM`）即回退，原因 `claim`。成功时起草 `Reminder: <what>\n<答复>`（`output=file` 经 `artifacts.draft` 附文件，`output=draft` 且 `drafts` 开启时成 F14 卡片，收件人只限该行 quote 和指令里写过的地址）。回退原因（`candidates.PREP_WHY`）：`timeout`、`not_started`（准点提醒到点时没有 run 领取）、`empty`（`nothing` 或空答复）、`job_off`、`circuit`、`cap`、`veiled`（提到 Sensitive 或读不了的页面）、`claim`、`error`；回退发 v0.7 的普通提醒文本（run 说明原因时加 `Could not prepare: <blocked>`），记决定 `prep_fallback:<why>`。两条路都经同一个 `notifier.draft`（键 `commitment:<id>:<due_at>`、topic `muse-commitment`、`prepared: true|"fallback"`，timed 带 `on_time`），并在同一事务里写 `reminded_at`：普通提醒总在到点发出，从不静默、从不两次；迟到或重复的答复返回 existing 并记 `prep_late`。packet 提交后条目只留 `{kind, ref, commitment, due}`。shortcut：该作业不是 drain，每 15 分钟只准备一条，同时到点的第二条下一周期再准备。**恢复（v0.9.2）**：run 以任何终态结束时，代码把该 run 仍 issued 的 checkin packet 置为 `expired`（`runs.relay`），run 失败或被放弃且仍有待答提醒时立即 `cron.wake` 该作业，所以第二次 offer（`PREP_TRIES`）在窗口内发生（`commitments.reoffer`：租约到期，或已没有 issued 的 checkin packet）；回退草拟（含 `fire` 的各种回退和准备好的答复）后 `commitments.wake_deliver` 唤醒 `muse-deliver` 一次，不等 10 分钟周期；畸形的 `tool_call` 包装器（Hermes 在围栏之前就解开合法的包装，所以只有它会被拒）得到具体说明（Hermes 读不了 `calls`，内部工具从未执行，重发合法 JSON 或直接调用 `muse_job`），仍不放行。以上唤醒与再次 offer 属于 v0.8.1 的 `prepare` 路径，不论 `interactive` 开关都生效（它们是修复）；`interactive: false` 时仍没有通知级的准备Health `reminder_prep`：近 24h 有回退为 low（按原因计数），某行连续回退 ≥3 次或有行在等而 `muse-daily-checkin` 缺失或暂停时为 medium；`fix` 按最常见原因给出（`REMINDER_FIX`：`job_off`/`timeout`/`empty`/`error` 指向 Dashboard 的指令与 Background job permissions 并恢复或重装作业，`cap` 说明当日上限已满，`veiled` 说明页面私密，`claim` 让用户把指令改成只读和总结，`circuit` 指向 `circuit_breaker`），都说明普通提醒照常发出。

### M30 流程 2 · 交互式助手

- **交互式助手**（v0.9，偏好 `interactive` **默认 true**（D42），主会话和 Dashboard 可改；关闭时一切同 v0.8.1：不写 `prep`、不唤醒、不设 `attach_to_session`）：(1) **到点前补全**：tick 步骤 `prep`（`checkins.prep_tick`，在 `brief` 之后、`checkins` 之前）对 `scheduled` 的代码 `tell` 通知（topic 在 `checkins.PREP_TOPICS` = `muse-commitment`（含 runway）、`muse-loops`、`muse-dates`；`payload.prepared` 已有值的，即 v0.8.1 带 `prepare` 的承诺，不再处理——设计里的“先起草再补全”只用于没有用户 `prepare` 的通知，带 `prepare` 的仍走 v0.8.1 的“先跑再起草”，以代码为准）在 `next_eligible <= now + PREP_NEAR`（15 分钟）时写 `payload.prep = {state: requested, at, tries: 0, until}`（`until` = 准点提醒取其承诺 `due_at`，被 run offer 后（`offer_notice`）改为 `due_at + PREP_ON_TIME_GRACE`（120 秒），剩余不足 120 秒时不请求、按原文发出；否则 +1200 秒），计入**自己的**每日上限 `NOTICE_PREP_DAILY`（8/天，`meta.notice_prep_counts`，与带 `prepare` 的承诺的 `PREP_DAILY` 12 分开计，所以 v0.8.1 用户的 `prepare` 不会被它挤掉），并对 `daily-checkin` `cron.wake` 一次；`commitments._refusal` 的拒绝（`job_off`、`circuit`、`veiled`、`cap`）或 `proactive: false` 时不请求（前者写 `prep.state=fallback`、决定日志 `prep_fallback:<why>`，计入 Health `reminder_prep` 的 24h 回退数，后者什么都不写）；到 `until` 仍未答的由同一步骤置 `fallback` 并唤醒 `muse-deliver` 一次（同一 tick 里 `wake_due` 已唤醒的不再重复）：准点提醒从未被 run 领取的原因为 `not_started`（到点即发），已领取的为 `timeout`（最多晚 120 秒加一次认领），所以准点提醒从不等一个还没开始的检查；非准点仍为 20 分钟。(2) **同一个 job 条目**：`checkins.items` 在 `commitments.prep_item` 之后给 `notice_item`：`kind=reminder` 条目 `{ref: r1, notice, subject, title, text（代码文本）, prepare: null, due_local}`，context 另带 `tail`（最近 2 条**用户自己的**消息，`sessions.transcript_tail`，脱敏；任何一条没过 `claims.offerable`、或页面目录读不出时整个 `tail` 丢掉，同回看的规则）；提交走同一个 `commitments.prepared`（`notice` 在条目里时转 `checkins.prepared`）：同一套 `_clean`（≤5 个干净链接，去 `MEDIA:` 和绝对路径）、同一个 `deck.DONE_CLAIM` 回退；`send` 在一个事务里把 `payload.text` 换成准备好的文本（`prepared: true`、`prep.state=done`）并唤醒 `muse-deliver`；`nothing`、空、done-claim、迟到（`now >= until`）、通知已不是 `scheduled` 或已遗忘都不改文本（迟到记 `prep_late`），不接受 `prepared` 文件/草稿（那是用户 `prepare` 的事）；包提交或过期后 `text`、`tail` 被裁掉（`checkins.clipped*`、`recheck.forget_copies`、`claims.scrub_packets`）。(3) **持有**：`notifier.claim` 跳过 `prep.state` 为 `requested`/`offered` 且 `now < prep.until` 的通知，`until` 之后按现有文本认领；其余门控（静默时段、预算、`blocked_topics`、`on_time`）不变，通知仍是代码类别（不经节奏、影子、终检、版次、评分降噪）。(4) **打开**：Bot Chat 里主会话对投递轮的回复就是开场（`prompts/system.md` 第 4 段：必要时先做一次只读检查，以一个可回答的问题结尾）；原生卡片和平台路线显示的就是准备好的文本。(5) **继续**：deliver run 里 `notifier.sync_attach`（`entry.deliver`，经 `host/cron.py` 的 `Cron.set_attach`）在 `interactive` 开且路线是显式平台目标（`notifier.media_route`）时给 `muse-deliver` 设 Hermes 的 `attach_to_session`，只在用户没设时设、只在 Muse 设过时（`meta.attach_set`）复位；Muse 设过后若读到它是关的，就是用户关了，记入 `meta.attach_user_off`（按 job），之后不再设；Hermes 把投递镜像成 `role=user`、无 `display_kind`、以 `host.sessions.MIRROR`（`[Cron delivery: muse-deliver]`）开头的一行，`companion._delivery` 认它为投递，所以用户在平台聊天里回“done”“Friday”“not this”同样得到回复按钮、承诺提示行和 companion 评分（`sessions.machinery` 早已把它当宿主注入，不会被捕获为 signal）。后续不新增通知：沿用现有提示行。Health 不新增检查：`reminder_prep` 已按决定日志 `prep_fallback:*` 计数。
- **串联当天**（1.0.17，决定 O7；这是「检查从不读对话」唯一的例外，且只在 `day` 或 `hints` 非空时才带 `recent_user_messages`）：简报的 morning/evening 实时 run（不含 midday 和 Brief me now）的 `context` 另带 `day`（evening：明天 00:00 到后天 12:00；morning：现在起 36 小时）、`hints`（≤5，只是指给模型看，模型判断、可无视）和 `recent_user_messages`（用户自己 6 小时内最近至多 5 条，脱敏；任何一条提到 Sensitive 人物或页面读不了时整份不给）；为空的部分不出现，所以没有可串联的内容时 packet 与 1.0.16 一样。没有新 job、开关、schema 或通知类型：沿用简报的 live 部分与 `checkin` schema（1–3 条 finding，附在该时段唯一的简报通知里）。模型用自己的话对人说，每条以一个 Muse 能做的提议结尾（提醒、移动一个、目标或重点），措辞让一个按钮就能答；从不提议发送、预订、付款；finding 的 `ref` 取 `day` 行，遗忘才触得到。含内部 id 或带下划线的规则名的 finding 被代码拒绝（`checkins.plumbing`，教学式错误，整条不写）。开放事项仍不进 `day`（T29）。学习：同一时段第一次 offer 把带出的规则记为 offered（第二次不再记）；草拟的通知记 `offers: true` 与 `hint_rules={rule: 被引用的 ref}` 并记 cited；投递后 24 小时内对被引用的承诺做更新、Done 或 Drop 时 `day.acted` 每个通知每条规则记一次 acted（按提议新建的承诺对应不到 ref，不计）。提交或过期后 packet 只留 ref。按钮与接受：用户在聊天里对带 `offers` 的已投递简报的第一次回复（仅当消息是对简报的反应；回复按钮行已占本轮时让位）会收到 `[Muse briefing offers]` 行（`companion.offers_line`）并记锚点 `meta.briefing_offers`；此后 10 分钟内同一会话里 `commitment_create` 的 `quote` 可以是光秃秃的 yes 或点选的 clarify 选项文字，行不留 quote、`origin: briefing`、每个提议自己的 signal ref、一个简报最多 3 条，时间取模型提出的 `due_at`；无锚点时照旧被拒。接受就做，否则用**一次**原生 `clarify`（每个提议一个问题、≤4 个选项、首项 “Not now”），从不把选项写成文字。Ponder（`day.ponder_view`）：它的 packet（仍只有存在开放目标时才有，不新增 run 或 item）在 `context` 带同一份 Store 数据的 `day` 与 `hints`，去掉最近 24 小时内简报说过的（其通知引用过的 ref 或 Follow-ups 列过的 ref 对应的行与 hint，简报在时再去掉 `in_brief` 的 hint）；ponder 不记 `hint_stats`，答复后 `packets.clip` 清掉两者，遗忘经 `checkins.scrub` 也作用于 ponder 的 packet。
- **学习你的习惯**（1.0.20，决定 O1–O3；`kernel/routines.py`，新偏好 `routines` 默认 true、Dashboard 与聊天都可改）：tick 步骤 `routines`（完整 tick、每本地日一次、不调模型、0 token）只读 Store，每个滚动 7 天最多一条新提议（`suggestion` kind `routine`，键 `suggest:routine:<sha256(pattern)[:24]>`，每个模式永久一条，topic `muse-commitment-suggestion`，静默时段/预算/`proactive` 照常，计入 `PENDING_MAX`）。两种习惯：重复（同一规范化提醒在 90 天内有 3 个以上不同日期、都不是系列、最近一次在 45 天内，且成每月/每周/每 N 天的节奏；敏感话题和隐藏人物不提）和时刻（30 天内 3 次以上把只有日期的提醒改到同一小时 ±1，不是 09 点也不是已学到的；事件日志不存新旧 `due_at`，所以 `commitments.update` 只在 `meta.due_moves` 记 `{at,id,hour}`）。重复习惯忽略已 dropped 的提醒，且节奏窗口（最近 6 个日期）要跨 14 天以上或已完成 3 次；时刻习惯只记同一天内、离 now 超过 2 小时的改动（snooze 不算），小时须在觉醒窗口内，`routines` 关闭时不记。答 no 永久有效，30 天内两次 no 暂停所有习惯提议 30 天。提议文字由代码拼、像人说话，不带 id、标签或“Reply yes or no”（卡片有 Yes/No，聊天用原生 `clarify`）。yes：把那条未来的开放提醒变成系列（或在下一次发生时新建一条），或写 `meta.reminder_hour`，由 `commitments.settle`（聊天和 intake 共用的唯一一处）给只有日期的提醒用这个小时而不是 09:00；没说 yes 之前一切照旧。`routines: false` 停止提议并撤回未发的，已接受的小时继续生效；Reset learning 清除小时、记录和暂停，`read(kind=status)` 显示 `reminder_hour`；遗忘提醒时其习惯提议不论状态一并遗忘并清空已发询问；已是系列时答 yes 按重复 dismiss；Reset learning 后已接受的小时可再被提议。无新 kind、状态、job、schema、动作；聊天里说出的习惯（“gym Mon/Wed/Fri”）是以后的夜间区（O5），不在本版。
- **简报与就绪包上的按钮**（1.0.21，决定 Q1、Q8–Q12，`kernel/offers.py`；无新偏好、job、notice 或 `muse_manage` 动作）：`checkin` 的 finding（以及 bill/trip 就绪包的 `reminder` 条目）可带一个 `offer`：`{action: remind|move, ref?, what?, due}`，只能提醒或移动提醒，从不 done、drop、发送、预订或付款。`offers.check` 逐条校验（`due` 为 ISO 8601，只有日期则取学到的小时，否则 09:00 且非 `timed`；在 now 到一年之内且晚于 now；`move` 需要本 packet 的 `commitment:<id>` 且仍 open；`remind` 的 `what` ≤120，是短主题而不是请求句或答复）：格式错误是教学式错误并拒绝整条答复，敏感主题、已有同一提醒或目标已关闭只丢掉 offer、保留 finding（结果 `offer: dropped` 加原因）。代码把 offer 做成 `offer_items`（≤3 个 offer 加最后一个 `Not now`，共 ≤4 个按钮），标签由代码做、12 小时制：`Remind me tonight 8 PM`、`Remind me tomorrow 5 AM`、`Remind me Wed 6 PM`、`Remind me Mon 4 Jan 6 PM`、`Move to 7:45 AM`（同一天的移动只写新时间）；中午 `12 PM`，午夜 `12 AM`；两个标签相同时各自加主题前缀（`Pack · tonight 8 PM`、`Bill · tonight 8 PM`），≤40 字符。回答只有一条路径 `offers.take`（一个事务：`commitments.add`/`commitments.update` 加 `taken`）：卡片按钮（`GET /notices/{id}` 给 `{label, body:{choice}}`，`POST /notices/{id}/answer` 带 `choice`）和聊天（`feedback value=answered choice=<标签>`），授权不变；同一按钮再按为 `unchanged`；Not now 只有一个、永远最后、结算所有剩余 offer；时间已过的 offer 没有按钮；聊天里已有同一提醒时不重复建。卡片 `note` 用白话一行一条（`Reminder set for 8 PM.`、`Moved to 7:45 AM.`、`Okay, no reminder tomorrow 6 PM.`、`Too late for the 9 PM reminder.`）；无 offer 的卡片 `note` 仍为 `null`，与 1.0.20 逐字节相同。平台文字路线的文本不变（Q8），按钮只经回复行：`companion.offers_line` 列出标签，要求一次 clarify（Not now 在前），选中后用 `feedback kind=notice value=answered choice=<标签>`，卡片或聊天结算完后不再出现；无 `offer_items` 的简报逐字是旧行，旧 anchor 路径照常。遗忘经 `recheck.TEXTLESS` 清空。`ui/directive.js` 多一条 CSS（Q11）：带 offer 的卡片（卡片返回 `offers: true`，按钮行为 `muse-offers`）在视口窄于 360px 时按钮撑满每行；无 offer 的卡片没有任何新样式。卡片上的文字每次读取时按当前时间重算（昨晚的 “tomorrow 6 PM” 今天读作 “tonight 6 PM”），按下时仍发送存储的标签；移动只在该提醒仍是提议时的时间才执行，否则 “That reminder has already changed.” 且不写入；run 期间已过期的 offer 只丢掉 offer。已知取舍：finding 文字里的时间是否和 offer 一致由 prompt 要求，代码不比对。
- **事件之后的跟进问题**（1.0.22，决定 Q2、Q8、Q9，`meetings.ask_after`、`dated.tick`）：无新偏好、job、notice 种类、schema 或 `muse_manage` 动作，复用 `meeting_capture`（会议与线下事件）和 `travel`（行程返程）。原来的“已结束，有待办吗”笔记变成一个温和的问题加三个按钮，文字由代码写：会议“How did “Q3 planning with Acme” go? Anything I should keep track of?”；线下、无外部来宾且参会 ≤1 的事件（预约）“Hope “Dentist — Dr Rossi” went well. Anything to follow up, like booking the next visit?”；`dated` 返程之后 6 到 48 小时“Welcome back! Anything to sort out from “…”: expenses, a thank-you, photos to send?”（key `<dated id>:after`，topic `muse-dates`，返程行现在保留到 `at` 后 72 小时）。`in_person` 事件即使不重要也算；隐私规则不变，标题敏感或提到隐藏人物的事件仍没有问题（医疗预约留到之后的改动）。通知仍是经同样门控（静默时段、预算、`proactive`）的代码 `tell`，payload 有 `after`（起草的本地日）、`offers: true`、`offers.after` 做的 `offer_items`：[All good] [Need a follow-up] [Not now]，第一个回答结清其余（再点是 `unchanged`）。**Need a follow-up 在回答时算时间**，不是起草时：明天、学到的小时否则 09:00、仅日期，经 `commitments.add(origin="offer")`（同样的提醒不重复建），名为 `Follow up on "<标题>"`；卡片提示“Reminder set for tomorrow 9 AM.”（12 小时制，Q9）。All good 与 Not now 不另写任何东西。聊天里 `feedback(answered, choice=标签)` 同路径，结果带 `reminder`（新提醒的 id，仅事后问题），模型用不需要 quote 的 `commitment_update(what=…)` 改名；`companion.AFTER` 取代简报的 offers 行：一次原生 clarify、三个标签，“明天早上提醒你，跟进的是什么？”，从不 `commitment_create`、从不文字选项。平台文字路线保持纯文字（Q8）。内部上限（不是设置）：每个本地日最多 2 个事后问题（`meetings.AFTER_DAILY`）；最近 5 个已发出超过一天的问题没有 Need a follow-up 且 3 个完全没回答时，暂停 14 天（`AFTER_PAUSE`），都由 notice 行推导，无需重置；被上限拦下的行保持 `upcoming` 直到 3 小时窗口结束。遗忘会议或行程会清空问题文字和按钮（`TEXTLESS`），并遗忘它建的跟进提醒。未验证：邮件里返程的 `at` 是出发还是到达（`+6 h` 覆盖长途航班）。
- **每周计划对话**（1.0.19，决定 O4、O6；无新偏好、job、schema 或 notice，开关是 `briefing_weekly`）：计划日的早间实时 run 的 `day`/`hints` 看 7 天，并带 `context.week`（本周 Focus 候选 `{ref, title}`，拖延的带标记，不含开放事项，同 `focus` 的面纱）；模型至多写 3 条本周要紧的事、不带提议（由对话来提议）。该简报 `sent` 后 18 小时、至多 6 个本人轮，`[Muse week plan]` 行（≤700 字，`companion.plan_line`，状态 `meta.week_focus.chat`）告诉模型：整个对话至多 3 个问题，每个都是一次原生 `clarify`（≤4 个选项、第一个 "Not now"、从不把选项写成文字），只在选了选项或明确 yes 时才改（提醒 `commitment_create`/`commitment_update`、目标 `goal_create`、重点 `feedback(kind=focus)`），最后简短总结，用户转去别的事就忽略；候选的 id 只给工具用、从不说出口。回复按钮行占着本轮时让位，群聊/共享/automation/cron/子代理轮次没有。按钮答复全程可用：`own_turn` 在同一会话和窗口内接受 clarify 选项文字或 yes 作 `commitment_create` 的 `quote`（`plan_anchor`，至多 6 个；行不存 quote、`origin: week_plan`）。`feedback(kind=focus, id, value=useful|stop)`（`brief.pick`，枚举扩展，动作仍是 20 个）增减重点（≤3）。连续 3 个计划日没人答时（`ignored`）该行只出现一次。O6：设了 `briefing_weekly` 时 weekly 的输入带 `plan_in_briefing: true`，周报不再写「为你做了什么」。
- **私密就绪包**（1.0.23，决定 OD-B，`meetings._own/_private/heads_up/blank_ended`、`packets.capture_extras`）：无新偏好、job、notice 种类、schema 或 `muse_manage` 动作，复用 `meeting_prep` 与 `meeting_capture`。用户本人线下预约、标题只因词表（`claims.SENSITIVE`）敏感时，`event` 不再被丢弃而是存下并标 `sensitive: true`（代码判定，模型给的同名字段无效）；标题提到 `Sensitive` 人物页的事件、页面读不了时的任何事件照旧丢弃。只有 patrol 的 `meeting` 就绪包条目带标题（`private: true` 加一行说明；`related` 去掉本身敏感的行）；`guard`、日行、ponder、check-in、Briefing、其他所有 packet 仍看不到该行，主张、人物页也照旧挡住。通知是 `private` + `sensitive`：只在私密路线（`cron.private_route`）投递，否则撤回，没有 recheck、edition 或 prep；带两个代码给的提醒按钮（开始前 1 小时/30 分钟，措辞通用“Leave for your 3 PM appointment”，建出的提醒是私密的；私密提醒在共享路线上被扣住并撤回、记决定日志，从不发出）。私密通知的准备件只属于用户：`read(kind=artifact)` 对所有 job run 拒绝，列表也不显示。私密 commitment（`commitments.shared`）不进任何 job 输入，也不进可能发往共享路线的文字（intake 与 check-in 上下文、日历视图、follow-ups、Briefing 计划、related、夜间维护、人物排名）；在聊天里对敏感就绪包接受的提醒由代码写措辞（“Reminder for your appointment”）。当天包额度用完或不是线下时，开始前 75–20 分钟由代码发一条私密提醒（不调模型）。会后问题同样启用且私密，“Need a follow-up”的提醒是通用措辞“Follow up on your appointment”。条目标题在 submit/过期后清空，行标题在行结束时清空，遗忘该会议清空通知、准备件和 packet 副本。
- **日程负载**（1.0.24，决定 Q3、D6、D7，`day.load/busy_line/light_pick/picked`、`pacing.nice`、`brief.sections`）：无新偏好、job、notice 种类、schema 或 `muse_manage` 动作，仅新增 meta 键 `meta.light_day`。`day.load` 只数 Store 行、从不写出标题，所以私密和敏感行也算忙：整天的会议（含已结束的）、当天到点的带时刻提醒、行程出发；≥12 小时的事件按全天事件处理、不计入，由会议自己的 offer 建出的提醒不重复计数。负载出错记日志并按 normal 处理，`claim` 只算一次。`packed` = 5 件带时刻的事或 4 小时会议；`light` = 至多 1 件、不足 1 小时、没有扣款；其余为 `normal`。忙日里 `claim` 只把“知道就好”的消息（`pacing.nice`：模型类别、非 urgent、类型 `delight`/`connection`、非定时 check-in 或会议准备）推到明天的唤醒窗口，寿命随之延长（`candidates.extended`）；若明天已超出其寿命就当天照发，所以扣住不会丢消息。alert、prepared、goal、followup、awaited、urgent、定时 check-in 和所有代码通知从不被扣。扣住记决定日志 `busy_day`；只有存在这类通知时才计算负载。只有晨间 Briefing 说一次（“Busy one today — 6 things on, so I'll keep the small stuff for tomorrow.”）；没有 Briefing 时扣住照常静默生效。忙日行和 pick 只在 Briefing 本来就有内容（或开了 `briefing_all_clear`）时才加，从不单独催生 Briefing；“Brief me now”不挑 pick。轻松日晨间 Briefing 加一条拖了很久的事（`light_pick`）：最老的无日期 open 提醒（已 ≥7 天），否则最老的 active idea；不选私密、敏感、提到隐藏人物的；3 天一个、同一条 30 天一次。按钮只设置或移动提醒（决定 Q1）：Remind me（下一个整点，至少 2 小时后且在唤醒窗口内；承诺是移动，idea 是新建提醒）和 Not now（模型自己的 offer 优先：同标签不同参数两边都加主题，相同只留一个，pick 会使按钮超过 3 个时整组不加）；从不提供完成或放弃，`offers.take` 无新动作，模型 `offer` schema 不变。
- **小胜利**（1.0.27，决定 Q6、D10、Q3、D6，`kernel/wins.py`、tick 步骤 `wins`、`keys.win_notice_key`、`notifier.WINS_TOPIC`、`pacing.nice`）：无新偏好、job、schema 或 `muse_manage` 动作，仅新增 meta 键 `meta.wins={at,last,subjects}`。只按 Store 行和事件计数（0 token）。系列坚持：`day`/`weekdays` 提醒 7 天内连续 3 次 `commitment:done`，或 `week` 提醒 28 天内连续 4 次，中间没有未答的 `commitment:next`；spaced、按月、每 N 天的系列不计。长目标完成：用户今天置为 `done`（事件 reason `update:user`）且已开放 ≥14 天。滚动 7 天最多一条、同一对象 30 天一次，先目标后系列。文本由代码写、低调（“That's "Gym" 3 times this week.”），`tell`、ordinary、类型 `delight`、topic `muse-wins`、证据为该承诺或目标、寿命 2 天，自身无按钮。私密、敏感、提到隐藏人物、已遗忘的对象从不点名；遗忘提醒或目标文件会清空其通知。类别 `win` 在 `TOPIC_CATEGORIES`、`PACED`、`CODE_TOPICS`，但不在 `CODE_CATEGORIES`，所以评分会让它停下（一次 Stop 或两次 Not useful 暂停 30 天，`reset_learning` 恢复）；`proactive: false`、`shadow`、`blocked_topics` 含 `muse-wins` 时不起草（这一周不被花掉）；节奏适用，忙日扣到明天；Briefing 不变。
- **就绪包**（1.0.18，决定 O8，`kernel/packs.py`；无新偏好、job 或 notice，由 `meeting_prep`/`travel`/`renewals`/`subscriptions`/`interactive` 启动）：同一种由模型用自己的话写的「包」落在三条既有准备路径上，代码只给有界事实并保证其真实。标题含敏感词的本人线下预约（诊所等）见下一条“私密就绪包”（1.0.23）。后到的 in_person 会议（包的提前量已过）若重要，仍走旧的 75–20 分钟窗口；当天只剩一个包额度时只有最早的会议得到它（其余等旧窗口，不重要的丢弃）。**会议**：observe 的 `event` 可带布尔 `in_person`（只存 true，从不存地点）；会议在开始前 3 小时到 90 分钟给 patrol（开始早于 10:00 的另加前一晚 18:00–23:00，仍最多 offer 2 次），条目带 `pack: meeting`、`depth`、`related`、`maps`，`context.pack` 带当天行与天气开关；非 in_person 的重要会议照旧 75–20 分钟。**行程**：`muse-dates` 里 departure 的前一晚提醒（不是 3 小时前那条）是 `trip` 包，至多 10 次读；**账单**：续订提醒（`muse-subscriptions`）是 `bill` 包，只读 1 次。**上限与学习**：每本地日至多 3 个完整包（`packs.PACK_DAILY`，会议只在首次 offer 时计一次），用完后会议回到旧窗口、行程变轻量；同一类 30 天内两次 `not_useful`/`stop` 使该类 30 天内只读 1 次，Reset learning 清空。**`related`**：至多 5 条脱敏、≤120 字，来自用户自己 3 天内的消息、开放承诺与事项、回复线程，须与标题共享人物页名字或 2 个以上词；只排序，模型判断；走检查的隐私过滤；只在 issued 的 packet 里，提交或过期即清。**路程**：只有 TOOLS.md 写了 maps/traffic 路线才给（`maps: true`），从不猜。**守卫**：会议包须保留开始时间，行程/账单过 `facts_kept`，都不得出现 packet 里的 id 或声称已做某事；否则按时发普通文本（会议为代码写的 “标题 is today at 15:00.”，决定 `prep_fallback:facts|claim`）。以问句结尾的包带 `offers: true`，回复走与简报相同的按钮行。只读：从不发送、预订或付款。
- **日上下文与事实守卫**（1.0.16）：`calendar_view.span` 是 `month` 抽出的窗口合并，`month` 输出逐字节不变；`kernel/day.py` 的 `day.context` 只给 job run（≤30 行、4000 字符、标题 ≤80、脱敏，Sensitive/凭据/读不了页面时按检查的面纱处理，不含开放事项）和确定性的 `day.hints`（`short_night`、`away`、`overlap`、`tight`、`stacked`、`unprepared`、`deadline_near`，≤5 条，只是给模型的事实、从不是用户文字；`meta.hint_stats` 让 30 天内提供 ≥10 次从未被引用的规则暂停 30 天），1.0.17 接入简报与 ponder（见下一条）；`checkins.facts_kept`：准备好的文本必须保留代码文本里的金额、时间和日期，否则回退为代码原文（原因 `facts`）；允许千分位逗号、末尾小数零（61.50=61.5）、`9 am` 写成 09:00、one 到 twelve 的拼写，「Friday 30 Oct」可写成 today/tomorrow/in N days/星期名/日加月；金额或钟点变了仍回退；`unprepared` 只在应该已有准备时出现（重要会议进入准备提前窗口、出发的前一晚 18:00 之后），`short_night` 只配对会议与出发，`away` 配对遇到另一次出发时跳过；`prep_tick` 在通知剩余寿命不足等待时间加 5 分钟时不扣住它；`muse-subscriptions` 与 `muse-commitment-suggestion` 通知加入 `PREP_TOPICS`；建议文字不再要求用户打字 “yes or no”（按钮或 `clarify`，只有平台文本路线补一行）；用户回答过某 topic 的询问后，回答之前被忽略的通知不再计入忽略暂停（E9）。

### M31 流程 2 · 后台模型

- **后台模型**（v0.9.8，决定 D45，`kernel/bgmodel.py`，偏好 `background_model`/`background_provider`，默认 null，Dashboard 与主会话可改）：Background model: the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model. 只作用于固定元组 `bgmodel.ROUTINE`（cron key → packet job：`proactive-watch` patrol、`memory-upkeep` intake、`daily-checkin` checkin、`deliver-recheck` recheck、`edition-editor` edition、`feed-pulse` feed）；nightly、research、ponder、weekly、watch 和 no_agent 的 deliver/health 永远用主模型。tick 步骤 `background_model` 经 `host.cron.set_model`（Hermes 自己的 `update_job`，`model`/`provider` 两个独立字符串，`@tolerant` 失败为 False）设置或清除：只有该 job 的模型未设或等于 Muse 上次所设时才动；用户手设的不覆盖、不清除，记入 `meta.background_model.hand`（`attach_user_off` 的做法）；Muse 设过的 job 在偏好仍要求时读到未设，视为用户清除，记入 `cleared` 并不再设置（换模型，或偏好清除后再设置，重置）；该 job 无 fallback provider，模型不可用时 routine 检查失败直至清除；偏好置 null 只还原 Muse 设过的 job；宿主失败的 job 记入 `failed`，下个 tick 重试，`set` 只记宿主接受的。偏好无效时一概不动。校验：非空字符串 ≤200、无空白或控制字符，provider 必须配 model。Health `background_model`（low，仅在生效时出现）：设置失败，或生效后 24h 内 routine run 失败/放弃 ≥50% 且比此前一周高 25 个百分点以上（≥4 次）；手设的只在 detail 里提示，不升级。`cron.ensure` 刷新保留 job 的模型。

### M32 流程 2 · 首次设置

- **首次设置**（R10，v0.9，`companion.SETUP`/`SETUP_ASK`/`setup_line`，`hooks.Hooks.setup_hint`，`meta.setup = {state, at, session, revision}`，只有 ID、枚举和时间）：只对 `user` 调用方、只在没有 `meta.setup`、偏好文件有效且（文件不存在或其 revision 等于安装模板的 revision）、Store 里没有 signal、notice、goal、且这一轮不是对 Muse 投递的回答时，`pre_turn` 追加一条 `[Muse setup]` 行（<1000 字，放在 companion 行之前，放不下就不加也不写状态）。行里是代码给的值：5 个问题（醒来时段 + 时区、Quiet · Normal · Chatty，一张表 `common.PACE`（决定 D39：Quiet 1/240/2/5/2/1、Normal 即默认值、Chatty 6/60/4/空/6/3，依次是 `daily_max`、`min_gap_minutes`、`bundle_max`、`ordinary_per_day`、`time_sensitive_per_day`、`urgent_per_day`，Dashboard 的预设按钮用同一张表）、要打开的开关 `brief`/`checkin_enabled`/`runway`/`reply_debt`/`meeting_prep`/`interactive`、要用的来源（助手各读一次，再 `content_write kind=tools_note`）、通知去哪（Keep / Here=`bot-chat` / This chat=`<platform>:<chat_id>`，只在当前会话是消息平台私聊时由 `host.sessions.dm_target` 从会话行导出））；助手先答用户，再用一次原生 clarify 问一遍（没有 clarify 时用一条纯文本消息），每个选项列表第一项是不写入的，取消/超时/“Not now”什么都不写，答案用**一次** `muse_manage preferences` 写入。状态：写入 `offered` 时记会话和偏好 revision；同会话 1 小时内的下一轮若 revision 没变，给一条简短的跟进行（`SETUP_FOLLOW_TEXT`）并置 `closed`，revision 变了置 `done`；之后不再提供，除非用户说 “set me up again”（`SETUP_ASK`，仅英文）重新置 `offered`。已有 Muse 状态或编辑过偏好的 profile 从不被打断。

### M33 流程 2 · 来源里的带日期事项

- **来源里的带日期事项**（F9 旅行、F10 续订与试用，v0.9.8，`kernel/dated.py`，偏好 `travel`/`renewals`，默认关；两个都关时什么都不读、不存）：任一开关为 true 时 `context.capture` 列出 `dated`，patrol 在它本来就读的邮件条目上加 `dated={type, at, ends?}`（`type` 取 `dated.TYPES`，只留已开启开关的类型；`at` 为 epoch 秒、范围 `[now, now+400d]`，`ends` 不早于 `at`；`packets.capture_extras` 校验：多余字段（金额、确认码、地址）报错点名，范围外或类型未开启静默丢弃，没有 upstream id 的条目、标题含 Sensitive 词或隐藏人物的条目不存）。`dated.observed` 在同一 observe 事务里按 `keys.dated_key` 建一行（标题再去掉金额和订单码样式的词；`at` 变了则改 `at` 与 deadline 并撤回未发提醒；tombstone 拒绝重建）。tick 步骤 `dated`（`dates` 之后）按 `dated.LEADS` 起草 `kind=tell`、ordinary、topic `muse-dates`（既有代码 topic，不新增声音）的通知：试用结束提前 2/0 天，续订 7/1，到期 14/1，出发前一晚 18:00 起和出发前 3 小时（`on_time`，`timed_reminders_quiet_hours` 同样适用于 `muse-dates`），入住通道开放在 `at`（1 小时内），酒店入住与返程当天；日提醒只在自己那天，过了从不补发。文本由代码拼出（如 `Trial ends in 2 days (Friday 27 Dec): <title>. Keep it or cancel it, your call; I can't change subscriptions.`），Muse 从不付款、取消、预订或值机。Follow-ups 的 `dated` 提供者：30 天内的 `upcoming` 行，verbs `done`/`drop`（不提供 snooze）。1.0.3 起，被 active 的 `subscription`（M54）覆盖的 `renews` 行（不含试用结束）不再列出，避免同一续订出现两次提醒。每年续订不自动变成 `annual_date`（那需要用户原话 quote；用户说“每年提醒我”即可）。

### M34 流程 2 · 准备件

- **准备件**（`kernel/artifacts.py`）：patrol 对 observed 条目的 `send` 可带 `prepared`（`finding|options|draft|brief|plan`），代码校验、脱敏后写 `muse/artifacts/<sha256(notice_key)[:16]>.md`，payload 记 `artifact{path,sha256,bytes,state}` 并作 `attachment`。同一事件再次起草时，已发出的文件绝不覆盖（新通知用另一个 `<hex>.md`）；新通知被门槛撤回时还原磁盘原状。`claim()` 核对 sha256：缺失或被改时照常发通知但去掉附件并注明（`artifact_missing`），绝不说它已备好。tick 步骤 `artifacts` 删除从未发出（withdrawn/expired/superseded）通知的文件（单个不安全或不可读的文件跳过，下次再试）；已发出的保留到用户 `forget`。内容类型 `artifact` 只读、可 forget；Dashboard `GET /artifacts/{id}` 有界脱敏。

### M35 流程 2 · 影子模式

- **影子模式**（偏好 `shadow`，默认 false，仅聊天）：为 true 时，Muse 自己主动提出的模型通知（`candidates.learns`：带 `model_text`、类别 goal/feed/patrol，含 urgent）在过完其他门控后于 `schedule`/`claim` 撤回（reason `shadow`，决定 `shadow/shadow`，每条每天一次）；代码通知、分派的提问与结果、旧版没有 `model_text` 的通知照常投递。撤回是终态，关掉 `shadow` 不会补发；tick 步骤 `shadow` 在关闭时清除被它撤回的条目的 `patrol_seen` 记号，仍重要的条目可被重新提起（照常过门控和上限）。`meta.shadow={since,withheld}`；`read(kind=status)` 在开启时带 `shadow`（on/since/withheld）；开启满 7 天 Health `shadow_forgotten`（low）。漏斗字段 `would_send_at_most` 只是上限（不含冷却、判重、预算和合并）。

### M36 流程 2 · 漏斗

- **漏斗**（`kernel/funnel.py`）：只从 Store 行推导计数和枚举（run、packet、候选日志、决定、notice），不含任何通知文本；tick 步骤 `funnel`（最后一步）每次重算最近 4 个本地日写入 `meta.funnel`（覆盖写，幂等；超过 365 天删除）。只读 `GET /funnel?days=1..365`（没有 `state-v2.db` 时为空且不建库），不进 `read(kind=status)`。report 的 `usage`（按 job 的请求和 token 数，见下一条）和 `account` 只在有记录时出现；原生 UI 结果尚无记录方。

### M37 流程 2 · 运行中标记与用量

- **运行中标记与用量**（`kernel/recheck.mark_live`、`kernel/usage.py`）：`pre_llm_call` 只为 `user` 调用方写 `meta.live_turn[sha256(session_id)[:12]]={at}`（无文本），`post_llm_call`/`on_session_end` 清除，崩溃的轮次 600s 后过期；因它推迟 ordinary 的终检每条最多 2 次（`payload.recheck_busy`，与模型的 2 次分开）。`post_api_request` 只统计 `ctx.current_cron_execution()` 属于 Muse 自有 job 的 run（按 job 归属），写入 `meta.usage[本地日][job]`（只有数字，保留 90 天；委派子代理和辅助调用不计，是实际花费的下限）。偏好 `token_daily_max`（默认 null，在 `PREFERENCES_UI` 里，主会话或 Dashboard 的 How much 卡片“Daily token cap”可改）：当日合计达到后，除 `intake`、`weekly` 和 `deliver` 外的 owned job（含 watch）由 launcher 保持静默，不打断任何进行中的轮次，tick 步骤 `usage` 在 `meta.circuit` 记 `agent jobs`（Health `circuit_breaker`），本地零点复位。设了上限但 2 天没有记到任何 token 时 Health 报 low `token_cap`。偏好 `usage_probe`（默认 false）：Muse run 结束后经 `host.usage` 读 provider 账户用量，6 小时最多一次，只存 `meta.usage_probe={at, available, windows}`，读失败时保留上次成功的窗口，只记尝试时间和 `failed`；从未成功则为未知。旧版 Hermes 没有这些 hook 时字段不出现，其余照常。

### M38 流程 2 · 运维控制、包预览与活动时间线

- **运维控制、包预览与活动时间线**（K13-T30，决定 D22，`kernel/ops.py`，只经 Dashboard，无新 `muse_manage` 动作，Health 仍只读）：`POST /ops/scan`（唤醒 intake，`memory-upkeep`）空请求体；Check In Now 只有一个入口，即 T26 的 `POST /checkin`（`checkins.request`），ops 不再有自己的 check-in 唤醒，只经 `host/cron.py` 的 `wake` 让宿主立即运行已启用的自有 job，不改调度、路由、暂停状态或 prompt；同一动作 5 分钟内、或该 job 的 packet 仍 issued 时返回 `busy`，每个动作每本地日最多 6 次（`meta.ops_counts`，超出返回 `limit`；intake 不受断路器和 token 上限约束，所以没有 `blocked`），job 被暂停返回 `paused`（用户的暂停保持），job 不存在或宿主读失败报错；名额在一个事务里先占，宿主调用在事务外，宿主拒绝时在第二个短事务里归还；只有真正唤醒的才写入 `meta.ops_log`（≤200 条、90 天）。`POST /ops/topics/allow`（`{topic}`，一个字段）为某 topic 写 `meta.topic_allowed[topic_key]`：`candidates.cooling` 不再把该时间点之前该 topic 自己的发送和被忽略通知算作休息，之后的通知照常计入；用户的 `not_useful`/`stop` 评分仍然生效（此时返回 409，`GET /ops` 的该 topic 带 `rated: true`，UI 不给按钮，需 Reset learning），类别/类型暂停和习得偏移不变，不改任何 notice 行；未知 topic 404，重复为 `unchanged`；只有真正放行才写入 `ops_log`。`GET /ops`（自有 job 的启用、最近一次执行、断路器 `paused_until`，（`paused_until` 经 `install.JOBS` 映射到 packet job，含 token 上限的 `agent jobs`）以及正在休息的 topic：`cooling` 只用该 topic 自己的通知，topic 文本脱敏并裁剪）、`GET /preview`（各 packet job 已签发的 packet 的 id/到期/条数/大小/条目类型/ref，以及排队计数；**不调用 builder、不签发 packet、不唤醒模型**，不含任何消息或通知正文，所以无需 veil）、`GET /activity?days=1..90`（按本地日期分组的时间线：run、来源检查（只给来源种类，不给账号，跳过已遗忘和迁移来的行）、投递、评分、决定日志、围栏审计（T25 的 `meta.fence_audit`：job、工具名、原因、次数，无效工具名记为 `invalid`）、运维控制；只有 ID、枚举和时间，最多 400 条）均 `no-store`，没有 `state-v2.db` 时为空且不建库。未做（D22）：source-read 开关与指纹缓存、slash/CLI、辅助小模型。与 T25 的围栏审计相邻：wake 运行的是既有 job，其工具围栏由 job 自己的 run 决定。

### M39 流程 2 · 为什么 / 为什么没有

- **为什么 / 为什么没有**（K13-T20）：`kernel/why.decisions` 把决定日志读成 `{id, subject, stage, reason, verdict, category, at, score?, components?}`，只有 ID、枚举和数字，最新在前，90 天后（实体过期）不再列出。主会话 `read(kind=decision, query=…)` 按 stage/reason/category 过滤；只读 `GET /decisions?stage&reason&category&days=1..90&cursor&limit`（没有 `state-v2.db` 时为空且不建库）。只有 `user` 能读决定日志，其他调用方的 `trace` 不带 `decisions`。通知本身或其来源（`evidence`、interest）已被遗忘时，`why.trace` 只给 ID、状态和决定，带 `forgotten: true`，不给任何文本、`natural_key` 或别名。

### M40 流程 2 · 成本护栏

- **成本护栏**（`packets.trip`）：`meta.packet_counts[job][本地日]` 记签发数（保留 7 天）；`recheck` 每日上限 48；某 packet job 24h 内最近 3 次 run 都是 `failed`/`abandoned`（只有宿主确认后 run 才会关闭，`host_error` 不算）时跳闸。跳闸写 `meta.circuit[job]={until: 下一个本地零点, local, why}`（结束后条目保留，之后只数它结束后的失败；结束时间超过 2 天以后的条目视为时钟错误忽略），期间 `build` 返回 id None（已 issued 的 packet 照常返回），次日自动恢复；`intake` 永不跳闸，提醒和投递不经过它；Health `circuit_breaker`（medium）报告。

### M41 流程 2 · /muse 斜杠命令

- `/muse` 斜杠命令（`command.py`）：只在宿主同时提供 `ctx.register_command` 与 `ctx.ask_choice` 时注册（Hermes 0.22.5+；旧版静默跳过），处理函数同步、不读或改 raw_args，经 `HostAdapter.command_caller` 确认私聊 `user` 后才读 Store。列出最近 7 天内最多 5 条 `sent` 的模型 category Notice（标题脱敏并截断，附 category；代码 category 不列），先用 `ask_choice` 选 Notice，再用 `ask_choice` 选 `useful`/`not_useful`/`stop`，校验返回的 id 与值后调用同一个内核写入方 `records.feedback`（同值 no-op，`stop` 撤回未发送 Notice）；`None`/取消/非法值不写入。不唤醒模型、不调用工具；被动 `muse-deliver` 通知仍是纯文本，按钮只出现在该命令的 clarify/choice 提示里。

### M42 流程 2 · 原生卡片投递

- **原生卡片投递**（`kernel/native.py`、`hermes_muse/ui.py`、`host/ui.py`，偏好 `native_ui`，默认 false，仅主会话；关闭时投递、启动完全不变）：gateway 进程里唯一的受监督任务（`ctx.spawn_task`，由 `pre_llm_call`/`post_llm_call` 从任意线程启动到 gateway 事件循环；Store、tick 和文件操作都在 `to_thread`），每 30s tick 一次并以 `notifier.claim(native=True)` 认领（门控与 muse-deliver 完全相同，另传在场状态：任一客户端 300s 内有输入时，非 urgent 的模型通知推迟 15 分钟 `presence_active`；`can_alert` 不算在场，在场永远不作授权），每条通知用 `ctx.apost_card` 发到 Bot Chat（卡片只有 `id`=`keys.card_id` 和与文本投递相同的正文）。**能投递**＝插件启用且无迁移标记、本 Hermes 有卡片接口且授予了 `conversation.cards`、deliver job 启用且路由就是 `bot-chat`、恰好一个带 route key 的用户 Bot Chat（`bot_chats` 每个 route key 一行，`superseded` 表示该路由已有更新的会话）；能投递且未处于退避时才写心跳 `meta.ui_worker`。心跳新鲜（120s，按差的绝对值）时 muse-deliver 只认领 `text_only` 的通知；过期、清除、偏好关闭时照常投递。worker 一次只认领一条（认领、发卡、记录），同一步内的多条仍按一条消息计节奏（`claim(message=…)`：`bundle_max`、一问、版次窗口，每步最多 5 条）；卡片正文经 `host.sessions.clean`（与文本投递同一出口），超过 2000 字的不发卡、直接记 `text_only`。发卡调用限时 35s（shield，不取消），超时按该条结果未知处理。结果：`queued`/`duplicate` → `sent`（`ui_receipt`）；确定没有显示的拒绝（`native.NOT_SHOWN`）→ 回到 `scheduled` 并记 `text_only`，唤醒 muse-deliver，下一次认领不再过 `pacing.hold`（它已通过一次节奏）；`rate_limited` → 10 分钟后重试，本步其余不认领；其余（含 `cancelled`/`post_failed`/`timeout`/`card_conflict`、异常、未知代码）→ `unknown`，永不按文本重发。除 `invalid_card`（只关乎该条）和 `rate_limited` 外的失败会使 worker 撤下心跳并退避（60s 起翻倍，最长 10 分钟），只有某张卡成功返回才复位到 30s，空轮询不复位。**补投**：worker 启动时和退避期间，先用同一卡片 id 和同一正文重发带 `ui_claim` 的 `sending`/`unknown` 通知（Hermes 按会话内卡片 id 去重，`duplicate`/`queued` → `sent`），补投成功前不认领新通知；只向发卡时的那个会话补投（`ui_chat`，且该路由没有更新的会话），每条最多 5 次（`ui_probes`），静默时段内等待，被屏蔽的话题不补投，补投被拒绝不释放通知；超过上限的保持 `unknown`。认领后没收到结果的 `sending` 2h → `unknown`（`ui_claim` 的通知不读宿主回执），Health `native_delivery` 报告。在场推迟每条通知最多 4 次（`presence_holds`，约 1 小时），之后不再看在场。消息平台路由仍走文本：Hermes 卡片不向消息平台发送任何内容。Hermes 把卡片存成 `role=user`、`display_kind=plugin_card` 的行且模型看不到正文：`sessions.machinery` 把它当宿主注入（不算用户的话），`pre_llm_call` 为最近 24h 的卡片通知注入一行（最多 3 条，含 id 和脱敏摘要）。

### M43 流程 2 · 卡片按钮

- **卡片按钮**（`kernel/cards.py`，`ui/directive.js`）：卡片带 directive `muse-notice`（属性是 `notice_id`（即 card id）和同一份脱敏正文 `text`：Desktop 只画组件不画卡片文字，所以 `text` 随属性走，按 Hermes 的 2048 字符属性上限裁剪；claim 写 `ui_card: 2`，重投按它生成同一张卡，没有该标记的旧卡不带 directive）。Desktop 插件认领后用 `GET /notices/{id}` 先画 `attrs.text`（GET 失败时照旧显示），再加上代码给的按钮：问题的 `options`、模型类别通知的 `useful`/`not_useful`/`stop`、承诺提醒的 Done/Drop、建议确认的 Yes/No、带 Start 卡片的通知的 Hide（ready 时）和 Undo（Hide 后 10 分钟内，`deck.hide`/`deck.undo`，Start 仍只在聊天里；卡片正文与文本投递一样带 deck 行；T27 对卡片行的回复评分按行里的卡片 id 匹配通知，其他投递按正文）；按钮发到 `POST /notices/{id}/answer`（`action`，或 `choice`/`note`），只经现有写入方 `records.feedback` 和 `commitments.close`。授权只看卡片投到的会话（payload `ui_chat` 经 `HostAdapter.command_caller` 为 `user`），从不看请求内容；通知不是 `sent`、已有更新的一代、已回答/已评分或对象已结束时什么都不写并说明原因；同一按钮重按返回 `unchanged`。未认领（其他客户端、消息平台）时就是纯文本。关闭 `native_ui` 后已发出的卡片按钮仍可用（写的是用户自己的选择）。未做：why/artifact 按钮、Telegram/Slack 按钮。已遗忘的通知：`GET` 只返回 `forgotten: true` 和空文本，Desktop 撤下投递时带的文字，不接受按钮；Hermes 拒绝的已遗忘卡片不改走文本；影子模式下不重投会被它扣住的未确认卡片。

### M44 流程 2 · Bot Chat 内部轮次

- 主会话收到的是 Bot Chat 内部轮次：Hermes 把 stdout 存成 `role=user`、`display_kind=internal_notification` 的一行，content 以固定前缀开头（`[Cronjob "muse-deliver" output — scheduled job, not the user. Review it, act on anything that needs action, and summarize for the chat.]`，`cron/scheduler_delivery.py` 的 `bot_chat_message`），Desktop 把它渲染成普通气泡，所有客户端都看得到。插件侧换不掉它：bot-chat 通道没有配置项（`cron.wrap_response` 只管平台路由的 "Cronjob Response" 包装），agent job 同样被包装，`pre_gateway_dispatch` 不处理内部轮次且该行在 admission 时就已入库，`inject_message` 排入 user 轮次，`post_message` 在会话轮次之外拒绝、在本地会话里只是不入库的通知，平台路由离开这段对话（镜像也只是 user 行）。去掉气泡需要 Hermes 在 bot-chat 通道支持 cron 结果的 producer card（渲染为通知行而非 user 气泡），Muse 不改宿主。所以保留 `bot-chat`，助手的声音就是主会话对该轮的回复，由 `prompts/system.md` 和 `communication.md` 规定：`muse-*` 投递是助手刚得知的事；通知、watch 结果、周报用一两句第一人称接上对话说出要点，再给需要的决定或动作；health 告警说清影响和下一步由谁做什么；只有对用户没有新信息时才答 `[SILENT]`（Hermes 在内部轮次上丢弃单独的静默标记），即用户没听说过的问题的恢复、patrol 自身的输出、本对话已说过的事；不评审投递、不提核对与否、不点名 job、发送方或 Muse；

### M45 流程 2 · Follow-ups

- **Follow-ups（R14，v0.9.8，`kernel/followups.py`，默认开，没有开关）**：一张列表放等用户处理的事，Store 的 kind 不合并。`SOURCES[kind] = Provider(items, act, undo)`；行 `{ref, kind, title, when, state, verbs}`，Store 类的 ref 就是实体 id（`commitment:<hex>`、`dated:<hex>`），meta 类为 `<kind>:<hash>`，provider 调用都传整个 ref（touch/decision 自己去掉 `<kind>:` 前缀，`touch.hash_of`）；`followups.act`/`undo` 把 meta 类的答复补成统一形状 `{result, ref, verb, state, title, until?, undo_until?}`。每日简报的编号 Follow-ups 含开放事项（检查仍不列）。四类在 `followups.py`：commitment（open，到期 ≤7 天或逾期，无日期则近 14 天内建立；done=`commitments.close`（系列推进）、snooze=`commitments.update(due_at=明天 09:00)`、drop）、open_loop（live 且 `check_at` ≤7 天，经 `loops.shown` 过滤，隐藏的行从不列出；done=resolved、snooze=`loops.snooze`、drop）、annual_date（active 且 14 天内有一次发生；done 写 `payload.acked=<发生年>`，`dates.due` 此后不再为该年起草提前提醒；drop=removed）、suggestion（pending；done=accept、drop=dismiss，无撤销）；touch/decision/dated 由 WP4/WP5 提供。明天 09:00 为本地时间，落在觉醒窗口外时移到窗口开始（`followups.tomorrow`）。每个 `act` 在同一事务写 `payload.undo={at, verb, prior}`；`followups.undo` 在 `UNDO`（600 秒）内恢复（commitment/annual_date 的 done/drop/stop 经 `followups.reopen`，系列的 done 与所有 snooze 恢复 `prior` 字段），之后、遗忘过的行、没有标记的行一律拒绝。`records.feedback(value=undo)` 对 commitment/open_loop/annual_date 调同一个 `followups.undo`。**编号回复**（仅 `user` 的自己轮次，`hooks.numbered_hint` → `companion.numbered`）：整条消息严格符合 `followups.parse` 的英文语法（`1 done`、`1 done, 2 snooze`、`2 and 3 drop`、`1 undo`，多出任何词都不是），且 24 小时内有已发出、带 `payload.followups` 的通知时，对其中最新的一条按编号应用（越界、已不在的行、该类不提供的动词不应用；Store 忙时一条也不应用并如实说明），并注入一行 `[Muse follow-ups] applied: … Not applied: … Undo within 10 minutes: "1 undo"`（标题脱敏、≤80 字）；该轮不再给回复按钮行。`group`/`automation`/`child`/`cron` 轮次从不解析。Dashboard：`GET /followups`（`views.followups`，只读、分页、no-store，没有 `state-v2.db` 时为空）与 `POST /followups/{ref}`（body 只有 `verb`：`done|snooze|drop|undo`，只调 `followups.act`，结果带 `state`、`until`、`undo_until`）。

### M46 流程 2 · 间隔复习与练习提醒

- **间隔复习与练习提醒**（F12/F13，v0.9.8）：用户在聊天里说“帮我记住 X / add X to review”，助手用 `commitment_create(repeat=spaced, due_at=…, quote=…)`（默认明天 09:00，须向用户说明，从不自拟时间）；复习自测就是用户自己的 `prepare`（“quiz me from my notes”），不新增 job。步数、间隔和结束全由代码决定（见 §2.1 commitment 行），Dashboard 行带 `repeat_label`（“spaced review, step 2 of 4”）。F13 练习提醒没有代码：技能在用户定下每周计划或学习目标时提议一次“每天 <用户说的时间> 提醒”，就是 `repeat=day|weekdays` 的普通重复提醒，每次最多一条，没回应不补发。

### M47 流程 2 · Briefing（原每日简报与检查）

- **Briefing**：tick 步骤 `brief`（`kernel/brief.py`，在 `dates` 之后；`checkins.tick` 在 `brief` 之后）。偏好（v0.9.9，决定 D24/Q12）：`briefing`（默认 false，总开关）、`briefing_time`（null = 觉醒窗口打开之后有内容时发，即原每日简报；否则 `HH:MM`，须落在觉醒窗口内）、`briefing_midday`/`briefing_evening`（`HH:MM` 或 null 即关）、`briefing_days`（`daily|weekdays`）、`briefing_live`（默认 true）、`briefing_all_clear`（默认 false）、`briefing_weekly`（0–6 或 null，F5，见下）；都进 `PREFERENCES_UI`，经 Dashboard 和主会话改。**旧键迁移**（`common.effective`，只读不写）：九个旧键 `brief`、`checkin_enabled`、`checkin_time`、`checkin_days`、`midday_checkin`、`midday_time`、`evening_lookahead`、`evening_time`、`checkin_all_clear` 永远有效且照旧校验；文件里没有某个新键、而有任一旧键时，该新键取 `briefing = brief or checkin_enabled`、`briefing_time = checkin_time if checkin_enabled else null`、`briefing_midday = midday_time if midday_checkin else null`、`briefing_evening = evening_time if evening_lookahead else null`、`briefing_days = checkin_days`、`briefing_live = checkin_enabled`（只有每日简报的文件仍是纯代码、零新增 token）、`briefing_all_clear = checkin_all_clear and checkin_enabled`；一个旧键都没有的文件是新文件，用默认值。第一次写任一 `briefing*` 键时，`kernel/preferences.update` 在同一次写入里先把从旧键读来的新键写出，再删掉九个旧键（未知键和正文保留；写别的键不动旧键），所以从不有两个事实源；校验错误点名正在读的新键（如 `briefing_time`）。模板头部只含新键，模板修订记入 `companion.TEMPLATE_REVISIONS`。首次设置的 helper 是 `briefing`。
- **槽**：morning、midday（`briefing_midday`）、evening（`briefing_evening`）；`brief.started` 给出开着的槽（昨天的也算，跨午夜）：有时间的槽在其时间后 3 小时内可起草；没有时间的 morning 在用户醒着时可起草，以起草时的本地日为键（所以跨午夜的窗口两端各一条，与原每日简报一致）；evening 是为下一个活跃日的前夜。每个槽起草**一条**代码类别 Notice：topic `muse-brief`、kind `tell`、priority `ordinary`，不受 `ordinary_per_day` 约束（含 0），静默时段、`blocked_topics` 和其他门控照常；**morning 的键仍是 `brief:<本地日>`，标题 `Daily brief`，文本与原每日简报逐字相同**（升级当天已有的简报不会再发一条，`brief.mentioned` 与 `notifier.claim` 的过期检查照旧；`keys.briefing_day`），midday 为 `briefing:<本地日>:midday`、标题 `Midday update`、寿命 6 小时，evening 为 `briefing:<本地日>:evening`、标题 `Heads-up for tomorrow`、寿命 14 小时，Brief me now 见 M28。
- **文本**（只读 Store，不读宿主、日历或来源；确定性、已脱敏、≤`notifier.TEXT_MAX`）：首行（1.0.15）：morning（1.0.29）为 `Good morning. Here's your <星期>:`（按起草时的本地小时用 morning/afternoon/evening，星期取起草时的本地日，无日期，通知标题仍是 `Daily brief`），其余槽是一句开场（`brief.OPENERS`：`Midday check-in:`、`Evening check-in:`，Check In Now 为 `Here's your check-in:`）；morning：到期的 active 目标（Goal 的 `deadline` 字段 ≤ now）、waiting 目标、7 天内已发送未回答的 kind=ask（最多 3 条）、`On your list:` 加每条一行的带编号待办（1.0.29；取自 `followups.items`，最多 9 行，按 `when` 排序；通知 payload `followups` 按编号顺序记 ref，见 Follow-ups）、running/waiting 分派，以及 `reply_debt` 的两行；midday：只列 `when` 落在“上一个槽之后、4 小时内”且 2 天内没有别的通知点名的 follow-ups；evening：`when` 在明天的 follow-ups。没有内容的槽不起草（midday 无论如何），`briefing_all_clear` 为 true 时 morning/evening 发一行 `Nothing needs you today.`（其他槽 `Nothing needs you right now.`；没有 “No live source was reported.”），有失败来源时同样附 `I couldn't check …` 行。先读取偏好：`briefing: false` 直接返回 0（不查 Store），已有该槽 Notice 或没有内容时也返回 0（偏好无效但无内容不报错，有内容才抛错；偏好无效时只处理今天的 morning）。
- **Calendar 行**（F6，偏好 `calendar_guard`，默认关）：`brief.sections` 在 evening（没有 `briefing_evening` 时在 morning）末尾加 `Calendar: …`，由 `meetings.guard` 从 `meeting` 行算出重叠、连续会议和重要会议前空档不足的建议；见 Meetings 一节。
- **Checks 行**（F11，偏好 `checks`，默认空）：`brief.sections` 的 morning 末尾 `Checks: …`，列出每项检查的最新读数和状态；Briefing 已有其他内容时附带，单独只在有检查越界或读数过旧时出现；见 Check-list watch 一节。
- **实时部分**（`briefing_live` 且 `proactive`，作业存在、启用、断路器未开）：槽开始后 `brief.due` 不起草，等 check-in 作业的答复（M28）；`checkins.submit` 起草该槽的那一条（代码部分 + finding 与来源行）；20 分钟内没有答复，或作业缺失/暂停/被熔断，或 `proactive` 为 false，则 `brief.due` 发代码部分并把槽行记为 `done`（`fallback`）；晚到的答复返回 existing，不发第二条。`briefing_live` 为 false 的槽从不建行、从不唤醒作业，所以只有每日简报的用户零新增 token。不新增 cron job，由现有 `muse-deliver` 按原认领、回执和重试流程投递。
- **周计划**（F5，v0.9.9，偏好 `briefing_weekly` 0–6 周一=0，默认 null 即关；纯代码，零模型 token，不新增 job、run 或通知）：在该星期几的 morning Briefing 文本末尾（`brief.week`，只对 morning、非 Brief me now）追加 Week 块：`Done in the last 7 days`（近 7 天 done 的承诺和目标，计数加 3 个标题）、`Slipped`（近 7 天 expired 的承诺、已逾期的 open 承诺、deadline 字段已过的 active 目标）、`Next 7 days`（按天列出 `followups.items` 与 important 且可见的 `meeting` 行）和 `Focus`：代码按“逾期承诺、14 天内到期的目标、waiting 目标、open loop”排出至多 5 个候选并编号，前 3 个预选（`*`）。候选和预选在计划日首次建文本时写入 `meta.week_focus={week, cands, refs, at}`（只有 ID 和时间；同日再建文本沿用，编号不变）。用户在自己的轮次整条消息回复 `focus 1 4 5`（`followups.parse_focus`，1–3 个不同编号，英文）时 `companion.numbered` 调 `brief.set_focus` 由代码替换 `refs`（编号越界、重复、多于 3 个或没有计划时什么都不改并提示）；无回复则预选的 3 个有效。`at` 起 7 天内，其余日子的 morning Briefing 只带 `Focus: <标题>`（仍 open、未遗忘的），实时 check-in packet 的 `context.focus`（`brief.focus_rows`，只含承诺和目标，open loop 从不进 check-in；`ref` 同 `checkins.gather`，属 `CONTEXT_LISTS`，遗忘、裁剪照旧）让模型先看这些。`briefing_days: weekdays` 时落在周末的计划日没有 morning 槽，也就没有周计划。
- **Renewals 行**（1.0.3，M54）：早间 Briefing 的 Store 部分在 `Calendar` 行之后追加 `Renewals:`，列接下来 3 天内 active 订阅的续订（`subscriptions.brief_line`，确定性、已脱敏）。

### M48 流程 3 · 工作流机会

- 工作流机会：`opportunities.mine` 只读最近 30 天的 Store 行，不读会话或来源：同指纹的 `agent_gap`/`friction` Finding ≥2（subject `<verdict>:<rule>`）、同规则/来源/notice key 的 `skip`/`duplicate` 候选 ≥5、同执行者以 `failed`/`stalled`/`lost` 结束的分派 ≥2；键 `opp:<sha256(trigger|规范化 subject)[:24]>`（`keys.opportunity_key`）永久唯一，已有任意状态 opportunity 或 tombstone 的组不再提供。按 confidence（high>medium>low，count≥2×阈值为 high、>阈值为 medium）、count 降序、subject 升序取最多 3 条，作为 `kind=opportunity` 条目追加在复盘候选之后进入 nightly 队列；证据只含 `finding:`/`review:`/`candidate:`/`assignment:` 引用，样本为最多 3 条脱敏截断 ≤200 字的 reason/why/conclusion/question。模型对每条提交 `candidate_ref` 与 `decision`（`record` 需要 title、suggestion、area、benefit、effort；`dismiss` 可带 reason），`opportunities.decide` 逐条校验、脱敏、裁剪后写入一条 `open` 或 `dismissed` opportunity（payload `{trigger, subject, title, suggestion, area, benefit, effort, confidence, evidence, count, window_days, created, origin}`；dismiss 保留挖掘字段并写空文本/`None` 与可选 `reason`）；重放返回 existing，open 30 天 → `expired`，已记录或已 dismiss 的键不再提供。这只是建议：不自动改 skill/rule/偏好/AGENTS.md/DECISIONS.md/配置，不自动建目标或分派，也不发 Notice；用户接受后在主对话用 `feedback(kind=opportunity, value=useful)` 标记 accepted，或用 `not_useful`/`stop` dismiss；`forget(kind=opportunity)` 清空文本与 evidence 并写 tombstone，遗忘 signal 同时清理 evidence 含 `review:<signal>` 的派生机会；

### M49 流程 3 · 维护

- 维护（K13-T9，`kernel/maintenance.py`）：输入变过的维护区（`relationships`、`alignment`、`goals`、`skills`、`domains`、`claims`）作为 `kind=maintenance` 条目占本批最前面的最多 2 个位置（总数仍 ≤10），最久未答的在前，ref 为 `maint:<area>`；`meta.maintenance[area]={at, seen}` 记回答时的输入哈希，没有变化就没有条目、不唤醒模型（信号、年日和页面摘录自然老化不算变化；开放事项关闭算变化）。输入：`relationships` 是排名前 5 的人物/群组页（正文摘录、相关承诺/年日/目标和最近提及），`alignment` 只有用户写过内容的 `DECISIONS.md` 尾部；都脱敏、限长（每区 ≤8000 字）。模型答 `maintenance` schema 的 `record`（`summary` ≤1000、可选 `title` ≤120、`source_refs` ≤5 个且必须是本条目的输入 id）或 `no_change`；代码只写 `dreams/alignment/derived/<area>.md`（`mutations.lock` + revision CAS；`claims` 区不写文件，只写主张，见流程 1），从不写人物/群组页或原生记忆，不发通知；出错的条目不动水位，失败的 run 释放条目。任何 forget（含日记笔记、dream、goal 文件）都删除派生文件、清空水位，并拒绝 forget 之前签发的回答；有页面消失、改为或新增 `Sensitive:` 时，下次组 packet 删除两个派生文件并重新提供两个区；`record` 的 title/summary 提到隐藏名字时按条拒绝（错误不复述名字）。派生文件目前只供用户自己打开（K13-T22 的卡片才提供读取）；K13-T14–T16 在同一机制上加三个区，都从不改目标、偏好、规则、DECISIONS.md、skill 或 AGENTS.md：`goals`（开放目标变过时，输入共 ≤10 条，与承诺、claim（只含 `user_stated`）两条输入共用，目标裁剪后最多 8 个；答 `flags`：每目标一个 `possibly_complete`（需 ≤200 字的可核对 `evidence`）/`possibly_abandoned`/`deadline_passed`/`none`，写 `meta.goal_flags[slug]={flag,at,activity,summary?}`；`possibly_complete` 起草至多一条 `kind=ask`、topic `goal`、键 `goal:<slug>:maint-complete:<activity_at>` 的通知，`deadline_passed` 起草一条键 `goal:<slug>:deadline:<int(deadline)>` 的通知（每日简报开启时由简报列出，不再起草）；evidence 折叠后必须是该目标本条输入里的原话，且不得含链接、路径或 `MEDIA:`；文本由代码拼出，不带模型给的 `sources`，`model_text=true` 走完整门控（shadow、话题暂停、断路器、静默时段），每个目标的询问有自己的 `topic_key=goal:<id>`（`topic` 仍为 `goal`），冷却在起草前检查，被扣住的目标不产生行、保持未见；只有 drafted/scheduled/sending/sent/unknown 算“已问”，过期、失败、closed_unknown、被撤回（含 shadow 试运行扣下）的不算，同一段活动最多重问 3 次；同一目标已有任何键的在途或 7 天内送达的通知、已有同一段活动的 `goal:<slug>:done:*`、用户 14 天内答过、或已有一条待发的维护询问时不再问，整晚最多新起草一条，没问的目标水位不前移、之后再提供；目标有新活动或关闭时旗标清除、未发的询问撤回，关闭还删除提到它的派生文件并重新提供该区；forget 只清掉来源于被遗忘之物的询问和旗标（遗忘目标文件清该目标的，页面变私密清文字提到隐藏名字的），不动其他目标；淡出询问也让位给在途的维护询问）、`skills`（`AGENTS.md` 中用户/主会话写的内容、开放 friction/agent_gap Finding、skill/rule 类 opportunity、DECISIONS 作上下文；答 `propose=true` 时另经 `opportunities.propose` 建至多一条 trigger `maintenance`、area `skill` 的 opportunity，键永久，同时 open 的最多 3 条，不发通知，不应用；输入里带已 dismiss 提案的标题，被遗忘的标题已清空所以不显示；单纯 dismiss 不会让该区再次被提供）、`domains`（只用 subject 为 `domain:<name>` 的 active `user_stated` claim，每晚一个领域；summary 只能引用本条目 `source_refs` 里的 active claim id；只写 `derived/domains.md` 中该领域一节，无 active claim 的领域从文件中删除；对外无任何动作）；`alignment` 另含偏好正文、blocked_topics、近期评分/被忽略计数和开放 finding/opportunity 数，偏好无效时跳过该区；

### M50 流程 3 · 人物排名

- 人物排名（`kernel/people.py`）：代码确定性地对用户写的 `memory/people|groups/*.md`（跳过 INDEX）按近 30 天私聊信号提及（≤200 条）+3×开放事项（承诺、30 天内年日、开放目标标题）排序；名字取文件名、首个标题（含去掉括号注释的写法）和可选 `Aliases:` 行或列表；不推断关系、不落盘。`Sensitive:`（非 no/false/none/否）或读不了（非 UTF-8、超过 1 MB）的页面，其名字及提到它们的行不进排名、`context.people`、维护输入和维护输出；名字或别名提到隐藏名字的页面也不进排名。目录列不出时本轮没有 `context.people`、没有维护，Health `people_pages` 报告（只报数量）。**不过滤**用户自己的近期消息、目标、承诺、复盘条目和其他上下文；匹配按行、只按页面列出的名字（单独的名、代称认不出，需写进 `Aliases:`；续行里没有重复名字的内容会保留）。匹配前统一弯撇号、连字符和空白；文件名不是 UTF-8 的页面按读不了处理。`record` 回答时若有页面自签发后被删除或变为私密则按条拒绝。100 页上限只限排名，敏感检查读全部页面。前 5 个作为 `context.people` 给 patrol 和 ponder，只决定注意顺序；

### M51 流程 5 · 项目研究

5. **项目研究**（分批排空）：cron key `project-research` 每小时运行 `research` packet job（`kernel/research.py`）。`context.today` 是 profile 本地日期，`context.remaining` 是本批之后的剩余数。builder 从 GOAL.md 带 `research` 元数据且 `active` 状态的目标里选出 `research.due(meta, now)` 为真的轨道，`next_at` 最早（最久到期）的在前，每个周期最多提供 `research.MAX_PER_PERIOD`（4）个（`packets.JOBS` 每批 `items` 为 2，packet 建好后由 `research.issued` 记 `tried_at`）；packet 条目的 `ref` 是 goal slug，带 `title`、`due_at`（本次 offered 的到期时间）和 `brief`（目标正文与 `BRIEF.md`，脱敏、截到 `research.BRIEF_MAX` 以内）。模型只能用 `web_search` 和 `web_extract`，提交第 8 种 schema `research`：`decision` 为 `brief`（`title`、Markdown `body`、1–20 个实际打开过的 http(s) `source_refs`（按 `rules.LINK` 校验）、`summary`、`next_step`）或 `nothing`。`brief` 写入 `workspace/goals/<slug>/files/research-<YYYY-MM-DD>.md`（profile 本地日期，同日重试替换当天文件），并在同一个 `mutations.lock` 区间里重读 GOAL.md、写文件、起草 Notice 并推进 `research.advance`（写回 GOAL.md 头部 `next_at`/`last_at`/`last_due`/`runs`）；已提供但未完成的轨道 6 小时（`research.RETRY_GAP`）内不再提供；提交 `nothing` 只推进轨道到下一周期，不写文件也不通知；重复提交幂等：以条目带的 `due_at` 为准——`next_at` 已不等于 `due_at`、`last_due` 已等于 `due_at` 或已不再到期时返回 existing，不重复写文件、不推进也不通知；提交时目标的 Store 镜像状态已不在 `goals.OPEN` 时同样返回 existing 且不改文件或通知。brief 起草一条普通 `tell` Notice：`notice_key=research:<slug>:<int(due_at)>`、topic `muse-research`（代码 topic）、kind `tell`、priority `ordinary`，title 是 brief 标题，正文是 summary 与 `Next step:`，evidence 为 `research:<slug>:<int(due_at)>`，payload `attachment` 记相对路径；显式平台投递路线（`notifier.media_route`）把文件作为 `MEDIA:` 原生附件发送，Bot Chat、`local`、`room`、`inbox`、`origin`、`all` 路线只追加 `File: <相对路径>` 回退行（原生 Bot Chat 附件需宿主支持，未实现）。静默时段、预算与 `blocked_topics` 照常生效；无 Store 迁移。

### M52 流程 9 · pre_llm_call 注入

- `pre_llm_call`（`hooks.pre_turn`）最多注入 3 项：Health 的 high 告警；只在有变化时出现的一行摘要；`receipts.due` 给出的 memory_receipt，每条只提示一次；另外最多追加两行只读提示：`[Muse open commitments]`（今天 profile 本地日期到期或最近 24 小时已提醒的 open 承诺，含 id、what、profile 本地时间，提示用 `muse_manage commitment_update` 回应）和 `[Muse annual dates]`（今天处于提前天数的 active 年日，含 id、label、kind、发生日期，提示移除用 `muse_manage feedback` kind=`annual_date` value=`stop`）；不缓存、只对用户实时私聊轮次注入；另外为每条 `suggestions.live_pending`（最多 3 条）追加一行（含 suggestion id、kind、标题/what、due/schedule 和 commitment 的 quote，不缓存、每轮重复直到处理）：若用户本轮消息已回答，用 `muse_manage feedback(kind=suggestion, id=…, value=useful|not_useful)` 记录；否则在本轮回复里用原生 `clarify` 问一次并同样记录：待确认建议用选项 `Yes`/`No`/`Change time`（Yes→`value=useful`，No→`value=not_useful`，Change time→先 `useful` 接受再用 `commitment_update` 改 `due_at`，未知时间先问用户），due/最近 24h 提醒的承诺用选项 `Done`/`Snooze 1 hour`/`Snooze until tomorrow 9`/`Drop`（分别映射 `state=done`、`state=dropped`、`due_at`=现在+1h、`due_at`=次日 09:00，均为 profile 本地时间），提前天数的年日用选项 `Keep`/`Stop`（Keep 或取消不写入，Stop→`feedback` kind=`annual_date` value=`stop`）；用户本轮消息已回答时直接按同一动作应用、不再 `clarify`；`clarify` 不可用或被取消时改问一句纯文本问题、收到回复后同样记录；从不直接建承诺或目标，不向用户提内部 id，不依赖 `/muse`；被动通知仍为纯文本、没有按钮；

### M53 流程 9 · 对话中陪伴

- **对话中陪伴**（K13-T27，决定 D19，`kernel/companion.py`，只对 `user` 调用方；群聊、共享会话、thread、automation、子代理和 job run 什么都没有）：`pre_llm_call` 在上述行之后追加 `[Muse companion]`：本轮消息与开放目标、开放承诺、开放事项（T29，`loops.open_list`，同样不含 `Sensitive` 人物）、Muse 自己的承诺有共同词时最多列 3 项（按共同词数排序；其他行已带的、`blocked_topics`、敏感词表和 `Sensitive` 人物排除；`proactive: false` 时整块关闭；待确认建议本就每轮注入，不重复），附一句“只做一个明显的只读检查或草稿提议”；整个注入段不超过 1500 字（其他行不裁剪，companion 让位）。用户整条消息是明确的 “not this / not useful / stop telling me about this / that was helpful” 且它回答的是一次 Muse 投递（`role=user`、`display_kind` 为 `plugin_card`，或为 `internal_notification` 且以 `[Cronjob "muse-deliver" output` 开头；回复前最后一条非本人消息是该行，或模型对它的转述）时：该投递恰好显示一条 48 小时内已送达的通知且未评分、非代码类别，代码经 `records.feedback` 记录（短等待）；多条或已评分时只给 ID 让模型判断；问句、长句、含糊词、工具结果和后续回答里的引用都不记。展示的标题折成一行、最多 80 字。`proactive: false` 时这类明确回复仍记录。`post_llm_call` 从回复里取 Muse 明确的 “I'll check/follow up/draft…” 句子（去掉引用和代码、条件句和问句；脱敏、≤200 字、每轮最多 2 条、共 20 条、3 天过期）存 meta `bot_promises`（不是实体；tick 步骤 `promises` 清过期）；任何 forget 清空整个队列。用户自己的承诺和请求归 intake（commitment），不重复捕获。句式和相关性匹配只支持英文习惯。任何异常只丢掉 companion 行。

### M54 流程 2 · 订阅（1.0.3，`kernel/subscriptions.py`）

- **订阅**（偏好 `subscriptions`，**默认 true**，`subscription_currency` 默认 `USD`，都在 `PREFERENCES_UI`；关闭即停止轮内提议、intake 建议、提醒、简报 Renewals 行和 F10 去重，已有行保留）：新 Store kind `subscription`（`active ↔ paused → cancelled`，`cancelled → active`，**不计时**，没有 deadline，永不自动过期）把每个订阅存成**一条规则**，payload 含 `name`、`amount_minor`（整数最小货币单位，从不用浮点，也从不跨货币换算）、`currency`、`interval_count`/`interval_unit`（`week|month|year`）、`anchor` 与 `anchor_day`（首次扣款日即起点，决定 4）、可选的 `category`/`color`/`payment_label`/`notes`/`auto_renew`/`heads_up_days`、`source`（`chat|dashboard|import|suggestion`）。natural_key 是 `sub:<sha256(规范化 name|currency|"count unit")[:24]>`（`keys.subscription_key`），同键再添加返回已有行（遗忘后只有用户更晚的新说法才复活该行）。**每次续订由纯函数直接从 `anchor` 与 `anchor_day` 算出**（`nth`，不累加，月底按当月最后一天，闰年 2-29 在平年落在 2-28 后仍回到 29），`month_total` 给出 Remaining/Due/Paid，`monthly_equivalent` 用 `Fraction` 只在最后四舍五入一次，`next_12_months` 按币种分列；用户和模型都不做算术，工具返回的 `summary` 由代码生成。卡号样式的文本一律拒绝（`payment_label` 只存“Visa ending 4242”这类标签）。
- **提醒**：tick 步骤 `subscriptions`（`dated` 之后）按 `heads_up_days`（默认 7 和 1）在**精确的那一天**为每个 active 行起草 `kind=tell`、ordinary、topic `muse-subscriptions`（新代码 topic，类别 `subscription`，进 `CODE_TOPICS`、`TOPIC_CATEGORIES` 和 Health `deliver_stalled` 的 topic 元组，评分不降噪它）、`notice_key=subscription:<id>:<YYYY-MM-DD>:<lead>` 的通知；到期日当天末尾过期，错过的提前天数从不补发；同一天的多条提醒是各自的通知，由 `muse-deliver` 并成一条消息；静默时段、预算、`blocked_topics` 照常。改名、改金额、币种或 `auto_renew` 时，已起草未发的提醒经 `notifier.supersede`（代码提醒专用的 `expires`）换成新措辞（新一代，同一槽，同一到期时间）；改日期、周期或提前天数时撤回，tick 对仍到期的重新起草；暂停、取消、遗忘撤回未发通知（记 `sub_withdrawn`），恢复后当天仍到期的由 tick 经 supersede 重新起草，用户自己评分或话题被屏蔽造成的撤回不会被重发。tick 的当天结束按 `calendar.local_boundary`（夏令时安全）。改名、币种、周期会重算 natural_key，被另一行占用时 `invalid_argument`（字段 `name`）。
- **与 F10 去重**（M33）：`dated._rows` 丢弃被 active 订阅覆盖的 `renews` 行（`trial_ends` 是另一件事，不去重；订阅名去掉 renews/plan/trial 等事件词后须是标题有效词的连续一段且至少占其 2/3，所以 “Google” 不覆盖 “Google One”；每次丢弃在 tick 里记一条决定 `gate/subscription_covered`，只有 ID 和枚举），`renewals` 开着、订阅关着时行为不变。**Briefing**：早间 Briefing 的 Store 部分在 `Calendar` 行之后加 `Renewals:` 行（接下来 3 天内的续订，代码拼出，按日期和名字排序）。
- **对话中提议与落地**：(1) `pre_llm_call` 经 `companion.subscription_offer` 为含**金额**（货币符号/代码，或带小数的数字）加**周期词**（monthly、a month、/mo、per year、yearly、annual、weekly、subscription、renews、plan、membership），或 “signed up for/subscribed to <X>” 的实时用户消息追加一行 `[Muse subscription offer]`（shortcut：只支持英文），由模型用原生 clarify 问一次 “Want me to track <name> <amount> <interval>?”（Not now / Yes / No / Change details），Yes 时调 `subscription_create`；门控与提醒提议相同（只对 `user`、实时私聊、非宿主注入、不是对 Muse 投递的回答、每条消息一次 `meta.subscription_offers`（7 天、200 条、只存 ID）、同会话 10 分钟内不再提议），另外 `subscriptions` 为 false、`muse-subscriptions` 在 `blocked_topics`、`proactive` 为 false、消息提到已有订阅（`subscriptions.mentioned`）时不提议；提醒提议先占预算（`companion.BUDGET` 1500）。(2) `subscription_create` 与带 `amount` 的 `subscription_update` 必须带 `quote`：用户本人的话，出现在本轮实时消息或 10 分钟内被提议过的那条消息里（`companion.offered`，包含订阅提议），且金额作为价格出现在 `quote` 中（`subscriptions.amount_in`：紧挨货币符号/代码，或后跟周期词；整数的几号或次数不算，`12,99` 读作 12.99）；缺失或不符返回 `invalid_argument` 并点名 `quote`/`amount`，宿主注入的轮次为 `permission_denied`。Dashboard 与 CSV 路径不需要 quote。(3) **intake**：`saved` 的提交可带一个 `subscription`（name、amount、currency、interval、可选 `next_date`、含金额的 `quote`），代码校验后经 `suggestions.add` 建 pending 的 `suggestion`（kind `subscription`，键 `suggest:subscription:<sha256(signal_ref)[:24]>`；同一订阅已有 pending 或已存在时跳过；没说日期时不猜，跳过并记 `no_date`；该消息已在轮内提议过则跳过，`offered_in_turn`；pending 上限 3、7 天过期与其他建议共用），通知文本为 `You mentioned <name> at <amount> per <interval>. Want me to track it and remind you before it renews?`（1.0.16：同样不写 “Reply yes or no”，平台文本路线按 payload `reply` 补；topic `muse-subscriptions`）；`feedback(kind=suggestion, value=useful)` 建订阅（`source=suggestion`），已存在则以 `duplicate_subscription` dismiss。
- **模型面与 Dashboard**：两个仅 `user` 可用的 `muse_manage` 动作 `subscription_create`/`subscription_update`（18 → 20；不在 `surface.AUTOMATION`）、`read(kind=subscription)`（列表带代码生成的价格、下次续订和 `summary`；`cron`/`child`/`automation`/`group`/`other` 一律拒绝，`trace` 同样）、`forget(kind=subscription)`（tombstone，清空名称、备注、付款标签、类别、颜色和金额，取消并撤回未发通知，已发的简报行清空）。CSV：`POST /subscriptions/import`（体恰为 `{csv, confirm}`，`confirm=false` 只预览每一行的结果、不写入，`true` 写入有效行；最多 200 行，列头错误整体拒绝；写路由约束同其他 Dashboard 写路由）和 `GET /subscriptions/export.csv`（`text/csv` 附件，`no-store`，含可选列 `anchor_day`（31 号不会变成 28 号）；以 `=+-@` 开头的单元格前加 `'` 防公式注入，导入时去掉这一个 `'`，往返幂等；无 `state-v2.db` 时 404 且不建库）。Calendar 标签与 logo 见 M55；邮件发现见 M56（1.0.5）。Muse 从不付款、取消或更改套餐。

### M55 流程 2 · Calendar 标签（1.0.4，`kernel/calendar_view.py`、`logos.py`）

- **合并只读**：`calendar_view.month(k, "YYYY-MM", now)` 把一个本地月合并成一张列表，无任何写入、不建库；浏览器从不算合计、日期或匹配。`GET /calendar?month=`（缺省为当前月；无效月份 400 点名 `month`；无 `state-v2.db` 时 `empty: true` 且合计为 profile 币种的 0，不建库；`no-store`）。响应 `{month, today, current, label, totals[], monthly_equivalent[], items[], upcoming[], empty}`：`label` 为 Remaining this month / Due in X / Paid in X，`totals`/`monthly_equivalent` 为 `{currency, minor, text}` 行（只算 active 订阅，币种从不换算，profile 的 `subscription_currency` 排第一；没有订阅时是该币种的 0），`upcoming` 是 item id 的有序列表：当前月先是已过截止日仍开着的目标（含更早月份的，按日期），再是今天起的其余项；其他月份是整月。
- **item** `{id, kind, group, ref, title, date, time, state, overdue, actions, ...}`：`kind` 为 `subscription`（`amount`/`amount_minor`/`currency`/`price`/`paid`（日期已过）/`logo`/`color`/`category`；该月之前不出现，起点是 anchor）、`renewal`（F10 `dated` 的 `renews`/`trial_ends`/`expires`，`renewals` 关闭或被 active 订阅覆盖（`subscriptions.covers`）时隐藏，带 `says` 与 `track: {name, next_date}`，没有金额）、`reminder`（open 承诺的 `due_at`，`timed` 时有 `time`，重复系列每次发生一项，只有当前这次带 `actions`）、`date`（active 年日，`date_kind`）、`goal`（open 目标的 Goal `deadline` 字段，`overdue` 为日期已过；`ref` 是 slug）。`group` 是筛选芯片（`money` 只有订阅，`reminders`，`goals`）。`actions` 只是 UI 可调现有路由的动词：提醒 `done/snooze/drop` → `POST /followups/{ref}`，邮件续订 `done/drop` 同一路由、`track` 打开添加表单（只预填名称和日期），年日 `drop`，目标 `open/done/cancel` → `/goals/{slug}/…`，订阅 `edit` → `/subscriptions/{id}/update`。同日多项按订阅 > 续订 > 目标 > 提醒 > 年日排序。
- **订阅管理**：`GET /subscriptions` 返回 `{items, summary}`（所有未遗忘的行，active 在前，含代码生成的价格/下次续订和 `logo`；`summary` 即 `subscriptions.summary` 加 `active` 数，无库时 `{items: [], summary: null}`）。写路由与其他 Dashboard 写路由同一套约束：`POST /subscriptions`（字段同 `subscriptions.FIELDS`，**不需要 quote**，`source: dashboard`；错误字段 400 点名字段）、`POST /subscriptions/{id}/update`（至少一个字段，不收 `state`）、`POST /subscriptions/{id}/state`（`{state: active|paused|cancelled}`；对已取消的行置 `active` 就是取消的 Undo，下次续订顺延到下一个日期；暂停已取消的行 409）、`POST /subscriptions/{id}/forget`（空体；不可撤销，与聊天的 forget 同一个 `records.forget`）。聊天的 `subscription_create` 仍要求价格出自用户原话。
- **Logo**（决定 2，owner 25 Dec）：`hermes_muse/data/logos.json` 一份文件，Simple Icons 16.41.0（CC0）的 42 个品牌（`icons: {slug: {hex, path}}`）、别名表和添加表单的 quick picks；运行时不抓取任何外部资源。`logos.slug(name)`（stdlib，只做展示）：小写、去重音、`+`→`plus`、`&`→`and`、去掉非 a–z0–9；先精确 slug，再别名（`googleone`→google，`max`/`hbo`→hbomax，`twitter`/`xpremium`→x），再取名字以其开头的最长的 4 个字符以上的 slug 或别名；没有匹配时 UI 画字母块（所以 “Xbox” 不是 X）。API 在 subscription/renewal item 和订阅行上给 `logo`（slug 或 null），UI 用 `GET /logos.json`（静态，`Cache-Control: public, max-age=86400`）取路径和颜色；quick pick 也带 `slug`（`logos.slug(name)` 的结果），浏览器从不自己匹配名字。README、README.zh-CN 和 `NOTICE` 带 CC0 说明和商标声明。
- **界面**（`ui/page.js` 的 `calendarCard`，按已批准的原型移植）：Planner 标签（1.0.7 前名为 Goals）的第一个子标签，1.0.7 起是打开时的默认视图，只在打开时请求 `GET /calendar` 和一次 `GET /logos.json`。合计（各币种另起一行）、`Show` 筛选（All · Money · Reminders · Goals：邮件续订归 Reminders，Money 只有订阅；选择存在 `localStorage`）、螺旋卡片（12 个银环，今天是墨色圆，格子显示首项的 logo 或字母块（12 色调色板，无保存颜色时按名字哈希）和 `+N`）、Upcoming（服务端顺序；By amount 订阅在前按金额降序，By name 按标题）。换月：先取新月，再卷页 700 ms、数字滚动、标签淡入、列表滚动；`prefers-reduced-motion` 时直接换；手机上横向滑动换月（`touch-action: pan-y`，纵向滚动照常）。一个 `<dialog>`（`showModal` 管焦点和 Esc）承载日表、条目表（提醒/续订/日期走 `POST /followups/{ref}`，目标走 `/goals/{slug}/done|cancel|reopen`，Open goal 打开 Goals 子标签里的目标，Track as subscription 只预填名字和日期）、Manage（续订提醒开关即偏好 `subscriptions`、统计、12 个月柱、搜索与状态、Pause/Cancel/Reactivate/Edit/Forget（Forget 先确认、无 Undo））、添加/编辑表单（编辑只发改动的字段）和 CSV 导入（先预览、确认后才写）。颜色全部取宿主变量（`--color-*`/`--dt-*`），不写死蓝色。Export CSV 只在 Dashboard（`SDK.authedFetch` 下载文件）；Desktop 的 `ctx.rest` 只解析 JSON，所以那里显示一句说明。

### M56 流程 2 · 从邮件发现订阅（1.0.5）

- **开关**：偏好 `subscription_discovery`（布尔，**默认 true**，`PREFERENCES_UI`，只在 `subscriptions` 为 true 时生效；false 即停止，没有 shadow 模式）。`packets.CAPTURE["subscription"] = ("subscription_discovery",)`，`packets.switches` 在 `subscriptions` 关闭时丢掉这个开关，所以 `context.capture` 只在两者都开时列出 `subscription`。
- **捕获**：patrol 在它本来就读的邮件条目（扣款、收据、续订）上加 `subscription={name, interval_count, interval_unit, on?, amount?, currency?}`。`subscriptions.capture` 校验：多余字段、非法周期（1–60，`week|month|year`）、非数字 `on` 报错并点名字段（整个 observe 失败，同 `dated`）；`name` 经 `redact` 与 `dated.plain`（去金额与订单码）后剪到 80，空则丢弃；`amount`（十进制文本，按币种最小单位校验，必须大于 0）与大写 ISO `currency` 必须同时有效，**否则只丢掉价格、保留建议**。`packets.capture_extras` 对 Sensitive 或指向隐藏人物的名字丢弃；`packets.observe` 在存条目前弹出 hint，所以 packet 里没有副本，forget 无需清理。来源 kind 必须属 `sources.MAIL_KINDS`（mail、gmail、email、outlook、imap、himalaya、exchange、proton、icloud、fastmail、yahoo、zoho；`sources.INTERVALS` 对它们都用邮件的 30 分钟间隔，同一个集合），否则 hint 校验后忽略。名字另去掉引号和换行。
- **建议**（`suggestions.from_mail`，与 observe 同一事务）：日期取 `on`，缺省取条目的 `ts`，都没有或超出 `[今天−366 天, 今天+5 年]` 则跳过；`next_date` 是从该日起按周期推到今天或之后的第一次。按顺序跳过：已有未遗忘的同名订阅（`subscriptions.related`：较短名字的词是较长名字的连续一段，所以 “Netflix” 覆盖 “Netflix Premium”；任何状态）、该名字的 tombstone、任何状态的同名建议（**每个服务名永久只问一次**）、已有待答的邮件建议、pending 已满 `PENDING_MAX`。键 `suggest:subscription:<sha256("email:"+规范化 name)[:24]>`（`keys.subscription_suggestion_key`）；payload `{kind: subscription, source: email, title, name, interval_count, interval_unit, next_date, signal_ref: None, created, notified_at, amount_minor?, currency?}`，没有 `quote`，价格只是提议。`dated` 行从不构成跳过的理由。
- **问法**：tick 步骤 `suggestions.due` 起草 topic `muse-subscriptions` 的普通 `tell`，文本由代码拼：`Want me to track Netflix? Your mail shows USD 17.99 every month, next on Mon 18 Jan. Is that the right price?`；没有价格时为 `… Your mail shows it renews every month, next on Mon 18 Jan. Tell me the amount and I'll add it.`（1.0.16：问句不再写 “Reply yes or no”；按钮和 `clarify` 才是回答方式，只有显式平台文本路线在末尾补 `Reply yes or no.`/`Reply yes, or tell me the right price.`，由 payload `reply` 决定，没有价格的那种没有）。静默时段、`blocked_topics` 照常；`subscription_discovery` 关闭后未问的邮件建议不再起草也不进轮内提示。
- **接受**：聊天里轮内提示行（`hooks.suggestion_line`，`Subscription found in mail`）让模型用 clarify 问一次，问题里必须写出邮件价格（`<money>`）和下次续订日期（无价格时写明价格未知），对光秃秃的 “Track X?” 的 yes 不记录；有价格时 Yes 是 `feedback(kind=suggestion, value=useful)`，按提议价格建订阅（`source: suggestion`），用户给了别的价格就用 `subscription_create`（`quote` 必须是用户原话；`subscriptions.amount_in` 现在也认整条回复只是一个数字，如 “15”，“15th” 仍不认）；没有价格时 `useful` 报 `invalid_argument`（要先问金额）。`subscriptions.add`（chat、Dashboard、导入；不含 suggestion 自己）经 `suggestions.tracked` 把名字 `related` 且周期相同（或建议没有周期）的待答邮件建议置 `accepted`（带 `subscription_id`）并撤回未发通知，所以不需要再说一次 yes。
- **卡片**：没有价格的邮件建议，原生卡片不提供 Yes（`cards._offered` 只给 No），强行按 accept 返回面向用户的 “Tell me the price in chat first.”，从不返回给模型的指令文本。
- **价格不久留**：建议被 dismiss（`suggestions.dismiss`）或过期（tick 步骤 `suggestions` 清 `expired` 行，只在行里还有价格时才写，幂等）后，`amount_minor`/`currency` 置空。
- **Dashboard**：Follow-ups 的邮件建议行 `verbs: ["drop"]`（界面显示 No），并带 `track={name, interval_count, interval_unit, next_date, amount, currency}`；`ui/page.js` 的 **Track as subscription** 切到 Calendar 子标签，打开既有的添加表单并预填（价格可改，没有价格时金额为空）；保存走既有的 `POST /subscriptions`，`add` 关闭建议。没有新路由。
- **遗忘**：`forget(kind=suggestion)` 清空名称、价格并写 tombstone，之后同名邮件不再问；`forget(kind=subscription)` 另在 `subscription_suggestion_key(name)` 上写 tombstone，邮件建议不会重建它。两种遗忘还在 `keys.subscription_head_key(name)`（名字第一个有效词的哈希，不存名字；前缀 `suggest-head:`）上写 tombstone，`from_mail` 据此也不问相关名字（“Netflix Premium”）；代价：忘掉 “Google One” 也会让 “Google Drive” 不再被问（宁可少问）。
- **边界**：Muse 只读邮件来注意到，从不付款、取消、回复或标已读，也不新增读取（围栏不变）；不做价格变动和取消建议（后续版本）。已知取舍：名字匹配是启发式（“Google” 与 “Google One” 可能算同一个，宁可少问）；被忽略的询问不会再问（用户仍可在聊天或 Dashboard 添加）；`on` 为 31 号等月末日期时，`next_date` 取推算出的那一次，之后的月末钳位以该日为准。

- **Tool errors a weak model can recover from (1.0.31)**: a model on a weak fallback was refused four times by Hermes's own local argument validation (`tools/deferral.py`, run on the tool's schema before Muse sees the call), got `{'kind': 'review'} is not valid under any of the given schemas` from the `anyOf` on `data`, learnt nothing and answered a different question. `surface.tool_schema` now puts each action's `data` schema in a top-level `allOf` of `if action const / then data`, so that validator says `arguments.data.kind (enum): 'review' is not one of [...]`, `arguments.data.research (type): ...` or `'title' is a required property`. Hermes removes top-level `allOf` before sending tools to any provider and before `tool_describe`, so `data` itself is `surface.union_data`: the union of every field any action takes, with the full schema where it is identical in every action that has the field (nested shapes stay visible) and only a description (naming the actions) where it differs, so the union never errors alone. The description lists each action with required and optional fields; `interface.md` stays the full reference. Muse's own enum error reads `data.kind "review" is not valid; use one of: ...` with `(did you mean goal?)` when `difflib` finds a close value (also for `action`; a non-string `action` is `invalid_argument`), and an `invalid_argument` ends `Fix that field and retry once, or answer the user without Muse.` (`Fix the problem above and retry once, ...` when no field is named); the shape stays `{ok, code, error, field}`. `prompts/system.md` adds one sentence: small talk and questions about the assistant need no Muse tool, and a refused call is retried at most once.
