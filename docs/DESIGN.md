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

- `user` (the private main session) may use all 18 `muse_manage` actions; only it changes goal status or settings. A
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
are refused: Muse content comes from `muse_manage read` and skills from `skill_view`. A cron task whose run cannot be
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
`about`/`supersede`. Only handled patrol observations in `submit` record hashes (pruned past 7 days, newest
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
without `timed` still wait for waking hours (preference `timed_reminders_quiet_hours`, default true, a missing key reads as true, editable in chat and on the Manage tab: when false `topic_prefs` opens no window, so every reminder waits, decided at schedule and at claim), and the budget, `blocked_topics` and `proactive` still apply. The main session reads them (`read(kind="commitment")`, `status` open counts) and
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
`TEXT_MAX` (commitment: `You mentioned: "<quote or what>". Want me to remind you about "<what>"[ on <local day
time>]? Reply yes or no.`; project: `You mentioned <name>: <summary>. Want a weekly research brief every <Weekday>
at <HH:00> with cited sources and one next step? Reply yes or no.`). It then sets `notified_at` even when the notice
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

Opt-in daily brief. `preferences.brief` defaults to false (the template sets `false`; existing profile files
without the key stay off). When true, the tick step `brief` (`kernel/brief.py`, after `dates`) drafts at most one
notice per local day: notice key `brief:<YYYY-MM-DD>`, topic `muse-brief` (a code topic in `notifier.CODE_TOPICS`
and Health's `deliver_stalled` tuple), kind `tell`, priority `ordinary`, title "Daily brief". It runs only inside
the waking window `[start_hour:start_minute, end_hour:end_minute)` (circular) while no notice with that key exists in any state, and
builds its deterministic, redacted English text (at most 2000 characters) from Store rows only: active goals whose
`deadline` field is due, waiting goals, sent unanswered questions from the last 7 days (at most 3), open
commitments due before tomorrow's local midnight (marked overdue when before today), active annual dates whose
lead day is today, and running or waiting assignments. When nothing fits it stays silent even with invalid preferences:
preferences are read first, so a valid `brief: false` returns 0 without Store scans and invalid metadata raises only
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
   `pacing.awaited`) is not held by the daily cap, the 18:00 reserve, the gap or the typing wait and does not spend the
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
   counted. With `token_daily_max` set, once the day's total reaches it no job except intake and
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
   itself. Goal proposals (disposed in the last 7 days) are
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

10. **Check-ins** (`kernel/checkins.py`; off until `checkin_enabled`). The `daily-checkin` job runs every 15 minutes but code
    decides whether a model wakes: only when a slot is due (morning at `checkin_time`; optional midday and night-before
    slots; `checkin_days` daily or weekdays, the night-before slot looks at the next active day), the slot is not done,
    it is within 3 hours of its start and was offered at most once before (a retry comes 30 minutes after the first
    offer), and `proactive` is on. A midday slot with nothing due within 4 hours and nothing new since the last slot is
    closed quietly without a packet. Each slot is once per local day; a slot not answered 185 minutes after its start is
    never sent late and is reported by Health `checkin_missed`. The packet carries the Store's part (overdue and
    soon-due commitments, unanswered questions, prepared work, due goals, at most three of each, titles redacted) and
    the user's standing rules; the model reads the user's live sources with its own read-only tools (at most 10 reads)
    and answers `send` with up to three findings (overdue first, then prepared work, goals, then connection or delight)
    and the sources it reports having read, or `nothing`; Muse cannot confirm a read, so the text says "Sources reported" (or that none was reported). An overdue or prepared finding must carry the `ref` of its context entry, and the model's text loses any `MEDIA:` directive and any link or absolute path the packet did not hold. Code writes the text and drafts
    one model-text `awaited` notice with its own code category `checkin` (ratings never cap or quiet it, and it does not borrow the patrol's), so the other gates apply: quiet hours, budgets, pacing and its daily cap, shadow,
    `proactive`, the final check, the ignored-type pause. What a job run may not see (private notices, anything naming a Sensitive
    page, everything while the pages cannot be read) is left out of the packet, as for the patrol. A time outside the waking
    window is refused by the preference check, naming both fields; a slot whose window crosses midnight still retries; no row
    exists while check-ins are off or `proactive` is false, nor for a window that was over when first seen. Its topic key is per slot, so a daily check-in
    is not held by a topic's seven-day rest. A quiet morning sends nothing unless `checkin_all_clear`.
    Forget: what a check-in cites is blanked in its notice and removed from every check-in packet (an issued one keeps only the
    ids it lost); a finding that still cites something forgotten or gone when the model answers is dropped, and with none
    left the answer counts as `nothing`.
    A scheduled check-in counts toward `daily_max` but is not held by it, by `min_gap_minutes` or by the 18:00 reserve (the
    user chose its time); the 10-minute typing delay still applies. One that expires unsent writes a decision-log row
    (`withdraw/expired`) and Health `checkin_missed` counts it with the slots that were never answered.

    Ownership with the other voices: the daily brief, detectors, maintenance and fade questions and reminders write
    notices that cite goals or commitments; for 2 days a check-in leaves those out, and on a day with a brief it omits
    all the categories the brief is made of. It never reads conversations (the look-back owns a finished chat) and takes no external action. Open loops
    (K13-T29) are not listed in a check-in or the daily brief: each raises its own single reminder and the companion
    line offers it when the user touches it, so listing it again would be a second voice for the same item. A check-in
    carries no Start card (K13-T28, D20): its topic key is per slot and day, so Hide would rest nothing, "the same
    development never again" cannot be judged for a list of up to three findings, and one instruction on three findings
    is ambiguous; a prepared finding already points at its prepared file, and patrol and ponder `send` are where a card
    is offered.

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
never kept again, an event first seen declined is not kept). Only counts are stored, never names; the deadline is the end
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

**Note (F2).** The `meetings` tick step (after `loops`) writes one note per important or prepared meeting that ended
less than 3 hours ago: the quoted title, "has ended. Any action items or follow-ups from it?", kind `tell`, ordinary, topic
`meeting`, text by code (no `model_text`, so shadow and model cooldowns do not apply; pacing, quiet hours, budget, editions
and `proactive: false` do), then the row is `done`. The user's reply is an ordinary message, and intake alone turns it into
commitments or loops. Category `meeting` is a code category: ratings never move learned quieting. Invalid preferences raise
before a row moves.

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

Chat creates reminders. `commitment_create` (the 18th `muse_manage` action, `user` only like every write outside `AUTOMATION`)
takes `what`, the user's own `quote` and optional due, kind and extras. Code takes the signal from the host's latest live user row
(`sessions.live_turn`: `{ref, text, machinery}`; a machinery row is refused, a host read failure is `host_unavailable`) and requires
`quote` and `prepare` to be the user's own contiguous words there, by the same own-words test as claim quotes
(`intake.own_words`: `>` lines, cut spans and anything after a forwarded or original message marker do not count). The row is
marked `origin: chat`; a later intake `add` for the same message returns it (`commitment: existing`) instead of failing. Intake
accepts the extras only on `add` and `update`; a `prepare` that is not the user's own words is dropped, the commitment is kept and the
result carries `prepare: refused`. `commitment_update` gains the same four fields (a non-empty `prepare` must also be in the
user's current message).

The in-turn offer: `Hooks.offer_hint` calls `companion.reminder_offer`, which adds one `[Muse reminder offer]` line (choices Not now,
Yes <time>, Change time, optionally Repeat) to the user's live turn when the message matches `companion.TIME_HINT` (English wording
only), `proactive` is on, `muse-commitment` is not blocked, preferences are readable, the message is no commitment yet, has not been
offered, is not an answer to a delivery and is not about an open commitment (a reply such as snooze/done, or two meaningful words shared with a listed commitment: bracketed tags and words with digits do not count, and the matching is English-oriented: words under 4 letters are ignored, so a short commitment such as "Gym" never suppresses an offer without a reply word; an
open-commitments line alone no longer blocks it, and beside an offer that line shrinks to its rows with `+N more`). It marks the message in meta `reminder_offers` (ids and times, 7 days, 200 entries), so
intake then drops only a hedge (`suggest`) for an offered message (`commitment: skipped`, `offered_in_turn`); an explicit `add`
is kept, and returns the chat-made row when there is one, so nothing is lost or doubled. Shortcut: an offered message the agent
never asked about is not captured later.

Exact-time reminders (v0.9.3): a timed commitment without `prepare` is drafted `commitments.NOTICE_LEAD` (15 minutes) before it is due,
with `not_before = due_at` in the payload; `notifier.schedule` gates from `max(now, not_before)`, so it stays held until the due time
(claim re-checks keep it held) while `interactive` prep can start before it. The first tick after the due time wakes `muse-deliver`
once (`commitments.wake_due`, marker `due_woken`). Editing, closing or forgetting before the due time withdraws it as before.
After a user edit (due time, wording, quote or kind) made with less than `NOTICE_LEAD` (15 minutes) left before the due time, the
commitment carries `no_prep`: there is no time to prepare, so its redrafted reminder is created with `prep.state=skipped` (`why: edited`),
is not held for a prepared run and goes out at the first delivery after the new due time (v0.9.4). An edit further ahead keeps the normal
early draft and prep, and clears a stale `no_prep`; a series advance clears it too.
Behaviour rules (`prompts/system.md`, 4000 characters at most): the assistant never invents a time (given only a day it uses the date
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
Dec): <title>. Cancel or keep it yourself; I never change subscriptions.`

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
"Commitments due" and "Dates" lines with one numbered `Follow-ups: 1 <title> (overdue); 2 <title> tomorrow; ...` line (at most 9
rows) and stores the refs in number order as the notice's `payload.followups`; the other lines and `brief.mentioned` are unchanged.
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
(key `touch:<page hash>:<day>`). **Decision review** (`decision_review`, `kernel/reviews.py`): an entry of DECISIONS.md (a list item, or a `##` block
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
`sources_failing` lists sources with 3 failures in a row or failing for 30h; it ignores source natural keys listed one per line in `muse/disabled-sources.txt` (a missing file means none).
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
`POST /commitments/{id}/update`, `POST /commitments/{id}/forget`, `POST /ideas/{id}/dismiss`, `POST /learning/reset`, `POST /checkin`, `POST /ops/scan`,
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
never render guessed controls. Below the settings card the Manage tab has a Recent notices card (sent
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
Commitments, open loops and a new Dates list (`GET /annual-dates`, Stop in chat) moved to sub-tabs of the Goals tab
with counts; their cards, routes and request bodies are unchanged. v0.9.8 adds Follow-ups as the first sub-tab (the tab still opens on Goals): `GET /followups` rows in the same row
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
