# Hermes Muse 1.0.0

[简体中文](README.zh-CN.md) · [Design](docs/DESIGN.md) · [Interface](skills/companion/references/interface.md) · [Acceptance](docs/ACCEPTANCE.md) · [Changelog](CHANGELOG.md)

> **Recommended: try [APA (awesome-personal-agent)](https://github.com/xiaohei-info/awesome-personal-agent), which does more.** APA is an open-source, self-hosted personal-assistant layer on top of your agent (it currently ships a Hermes plugin) that keeps track of what you have on your plate and keeps it moving. Beyond Hermes Muse, it adds a web workbench with one ledger for projects, items, materials and decisions, where you can discuss an item and delegate it to an executor, with permission cards for what each agent may do; it takes more setup. Hermes Muse still works, and the session-read failure on current Hermes ([#24](https://github.com/xiaohei-info/hermes-muse/issues/24)) is fixed.

An assistant that only answers when you speak leaves a lot undone: the trip you mentioned on Monday, the reply you were waiting for, the decision you said you would make by month-end. Hermes Muse is a plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent) that lets Hermes follow up on those things itself. It was inspired by the proactive interactions in [Meta's Muse](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/).

In practice it looks like this:

- You say you want to pick a bicycle by month-end. Muse keeps it as a goal, checks on it, and closes it only when you say you have decided.
- A reply you were waiting for arrives, or a meeting moves. The next patrol reads the original mail or event with your tools and tells you what happened and why it matters, once.
- "Done", "later" and "stop bringing this up" each do something different. When there is nothing worth saying, it stays quiet, keeps your quiet hours and never repeats the same notice.
- A goal you stopped talking about gets one question after 3 quiet days, and closes 3 days after that question reaches you, instead of being chased forever. It can always come back.
- Write a rule once and events find their executor: a failed CI run on a PR goes to your agent, later events of that PR follow it, and you hear only when there is a decision, a result worth knowing or a failure. Each piece of work has a record: who took it, when it should end, what came back, with what evidence.

It is built on what Hermes already has: sessions, cron, delivery, delegation and native memory, with your existing model and memory provider. This is an independent project, unaffiliated with Meta/Muse; its code and prompts are independently written.

**Version 0.4.0 is Muse v2**: a deterministic kernel keeps the books (watermarks, dedupe, state machines, delivery), the model only judges and writes, and an independent Health check makes failures visible. Upgrading from 0.3.x is automatic; read [the upgrade notes](CHANGELOG.md) first.

## Plugin pages

Muse's Dashboard and Desktop page lets you choose a profile and browse its Feed, Ideas and Goals, the background runs of the last 7 days and the open review findings inside Hermes, with the last Health check on top. A Manage tab reads the profile's settings and offers a Daily brief switch plus Proactive delivery fields (waking hours, daily caps, urgent cap and blocked-topic chips) saved to `muse/PROACTIVE_PREFERENCES.md`, plus cards for recent notices (rateable as Useful / Not useful / Stop), commitments (Done / Drop / Forget) and resetting learned quieting, plus read-only paged lists of candidate journal entries, assignments, watches, sources, interests and annual dates (all clipped, no secrets; the lists are read-only); the rest of the page is content views, except that Ideas cards offer a direct Dismiss, and it all follows the host theme. Cancel goal on a goal page cancels it (after a confirm) and offers Undo for 10 minutes; reopening later, or marking a goal done, stays in chat. A button such as "Discuss or change this goal" prepares the message for you to send to Muse: on the Desktop it goes into the message box of the chat you last used in that profile when that chat accepts it; otherwise the page shows it to copy. Other changes not offered there are made in chat.

![Muse overview with Feed article list](docs/images/muse-dashboard-overview.png)
*Choose a profile, browse or search its Feed articles, and switch to Ideas or Goals. All screenshots use demo data.*

![Muse Feed article body](docs/images/muse-feed-article.png)
*Open a Feed article to read its Markdown-rendered text, with its sources listed below.*

![Muse Ideas](docs/images/muse-ideas.png)
*Ideas groups suggestions by the goal they relate to.*

![Muse Goals](docs/images/muse-goals.png)
*Goals lists open goals first, with status, next check and latest progress; done and cancelled goals are folded below.*

## Install

```sh
hermes plugins install xiaohei-info/hermes-muse --enable
```

Installation uses the selected profile (`hermes -p <profile> plugins install …`); each enabled profile has its own state, jobs and delivery. If you maintain explicit `platform_toolsets` lists, include `muse` where you use the plugin.

Requires Hermes 0.22.3 or later with the plugin APIs for tools, Skills, prompt sections and hooks; tested on Hermes 0.22.5 ([baseline](docs/ACCEPTANCE.md)). First load registers one Skill, two tools (`muse_manage`, `muse_job`), four hooks and one system prompt section, creates five recurring jobs and the `muse-health` check, and adds missing content files from `templates/` without overwriting anything. Start a new conversation to load the prompt section; background work needs a running scheduler and an available model, at their normal cost.

### Requirements

- Hermes Agent 0.22.3 or later (`requires_hermes: ">=0.22.3"` in `plugin.yaml`). Hermes itself needs Python 3.14.
- Tested on Hermes 0.22.5 only: CI pins that release and runs the full acceptance set against it.
- Linux and macOS. Windows on a local NTFS profile is experimental: CI runs the acceptance set there, but rollback to 0.3.x is POSIX-only ([details](docs/CATALOG-COMPATIBILITY.md)).
- On another version Muse does not check the version number. Three core capabilities (prompt sections, plugin skills, unload hooks) are hard requirements: without them Muse refuses to load with a clear error. Other capabilities are checked by host probes; a missing one only degrades that feature and shows a high item in Health. After upgrading Hermes, run `tests/native_host_contract.py` ([details](docs/ACCEPTANCE.md)).

**Upgrading from 0.3.x** (0.3.1 from the catalog or any later 0.3 release): the first load migrates `muse/state.db` into `muse/state-v2.db` and refreshes the jobs in place, keeping their ids, schedules, routes and pauses. Rewrite personal cron prompts or scripts that call removed actions first ([caller migration](docs/CALLER-MIGRATION.md)), and follow [cutover and rollback](docs/CUTOVER.md) to go step by step or back to 0.3.x.

## How it works

Workers write what they find into Muse's ledger (`state-v2.db`); a few readers hand it back to you as a note, a message or a Dashboard page. The diagram shows the defaults.

![How Hermes Muse works: workers write to the ledger, readers hand it to you](docs/images/muse-overview.svg)

| Job (cron key) | Default schedule | What the model does | Delivery |
|---|---|---|---|
| intake (`memory-upkeep`) | hourly, in batches until done | decides what each new private message means and which goal it touches | local |
| patrol (`proactive-watch`) | every 30 min | reads your sources with your tools, follows your rules (starts an executor, passes on later events, checks running work), judges what is worth a notice and writes it | your route |
| nightly (`nightly-review`) | 03:20 | assesses every due goal, judges every review candidate, records or dismisses mined workflow opportunities, summarizes changed people and decisions into derived files, writes dream and alignment | local |
| feed (`feed-pulse`) | 08:00 | researches each active interest once a day, writes Feed articles, may raise one notice for real news | silent; a notice goes through the notice gates |
| research (`project-research`) | hourly, in batches until done | reads due project research tracks and writes cited research briefs | local |
| weekly (`weekly-governance-review`) | Sunday 21:15 | one digest from the Health summary, 7-day counts and up to five open workflow opportunities | your route |
| deliver (`deliver`) | every 10 min | nothing: no model. Sends the notices that are due as one message (urgent ones wake it at once) | your route |
| recheck (`deliver-recheck`) | every 5 min, asleep unless the `recheck` preference is on or shadow | takes a second look at notices Muse wrote before they are sent | local |

Each job's launcher first runs the kernel and builds a bounded packet; intake, nightly and feed leave the model asleep when their packet is empty, nightly and feed work through their queue in batches and Muse wakes them again until it is done, while patrol wakes every period because only the model can read your sources. Code captures messages, derives every id and key, dedupes notices against 7 days of history, applies quiet hours and budgets, delivers, reads delivery receipts, moves next checks, and asks about and closes dormant goals. The model returns only references, enum values and text. Behavior lives in `prompts/jobs/<job>.md`; fields in the generated [interface](skills/companion/references/interface.md). See the [design](docs/DESIGN.md) and [feature coverage](docs/FEATURE-COVERAGE.md).

The kernel also watches open goals itself: a reached deadline, or a change made outside chat, goes to the next patrol, which decides whether to tell you. What was already overdue when this arrived raises nothing.

Only private conversations on user surfaces (CLI, TUI, desktop, phone and messaging DMs listed in `USER_SOURCES`) are read and can change Muse state. Cron runs, delegated children, group chats (which includes threads, and direct messages shared by several people) and unclassified sources cannot; a turn Hermes injects into the conversation (job output, a finished background process, a delegation result) may read and record the follow-up of a goal and its executor, but not cancel the goal or make any other change.

## Data sources

Muse has no connectors. The patrol reads mail, calendars, reminders and the web only through tools your Hermes already has: Hermes built-ins first (`web_search`/`web_extract`, `google-workspace`, `himalaya`, `apple-reminders`, `imessage`, `apple-notes`), then [Apple PIM](skills/companion/references/source-apple-pim.md), then your own sources recorded in the profile's `muse/TOOLS.md` ([sources](skills/companion/references/sources.md)). Each check is recorded per source with its minimum interval; a source that is not connected or keeps failing shows up in Health. After installing, verify each source with the [source verification](skills/companion/references/source-verification.md) procedure.

### Using another Hermes app (HQ, Conduit, ...)

Muse reads through whichever tools your Hermes has, so any app whose plugin gives Hermes device tools works. (1) Describe the source in `muse/TOOLS.md` under an id like `phone:hq` (`<kind>:<account>`, see [sources](skills/companion/references/sources.md)): what to read and which tool does it. (2) Let a patrol run try it once; the Manage tab's "Background job permissions" card then lists the tool under "Refused recently". (3) If the tool only reads, press "Allow as read tool", add any argument the tool needs every time (for example `notify_when_ready false`), choose its jobs and save. Muse never allows a tool by itself, and chat can only narrow this list. The Hermes HQ app's device reads are the exception: switch on `fence_hq` on the Manage tab (off by default) and Muse allows exactly its read tools (`device_location`, `device_calendar` with `action: list`, and so on) when Hermes registered them in the app's `hq_device` toolset; `device_draft` stays refused. Tools you already added by name keep working.

### Interactive assistant and first-run setup

With `interactive` (on by default) a due reminder, open loop or annual date is checked once, read-only, shortly before it goes: the check-in job fills in the message and ends with the one question that settles it, and any failure sends the plain text as before. On a messaging route Muse asks Hermes to mirror each delivery into that chat, so a reply there ("done", "Friday") is understood. On a new profile the assistant asks about five setup questions once in chat; say "set me up again" to repeat it. `interactive: false` restores the plain behaviour.

### The Briefing (0.9.9)

- **Briefing** (`briefing`, off): the daily brief and the check-ins are one message per slot. The morning one (`briefing_time`, or when your waking hours open) lists what is due, waiting and coming up from Muse's own records; an optional midday one (`briefing_midday`, only when something falls due within 4 hours) and evening one about tomorrow (`briefing_evening`) follow. With `briefing_live` (on by default) the check-in job first reads your mail, calendar and reminders and adds what it found under "From your sources"; if it does not answer in 20 minutes, the Briefing goes without it. **Brief me now** on the Manage tab asks right away. Older files keep working: `brief`, `checkin_enabled` and the other seven old keys are read as the new ones until you save a Briefing setting (a file that only had the daily brief stays code-only, no model run).

### Follow-ups, reviews and the other 0.9.8 helpers

- **Calendar guard** (`calendar_guard`, off): the evening Briefing (the morning one if you have no evening slot) gets one Calendar line about tomorrow: meetings that overlap, three or more back to back or three hours without a break, and an important meeting with under 15 minutes free before it. Suggestions only; your calendar is never changed.
- **Follow-ups** (always on): reminders, open loops, coming dates and suggestions to answer are one list on the Goals tab, with the same Done, Snooze and Drop everywhere and Undo for 10 minutes. The Briefing numbers it, so you can reply "1 done, 2 snooze".
- **Weekly plan** (`briefing_weekly`, a weekday 0 to 6, default off): on that day the morning Briefing adds a code-only Week block (done, slipped, the next 7 days) and up to five numbered Focus candidates with three pre-picked; reply "focus 1 4 5" to choose. The week's Briefings show the picks and the live check reads them first.
- **Why**: "why did I get this?" or "why didn't I hear about X?" is answered in one plain sentence from Muse's decision log, also shown next to recent notices.
- **Spaced review**: "help me keep X fresh" asks you about X after 1, 3, 7 and 21 days; for a weekly plan or learning goal Muse may offer one daily practice reminder.
- **Keep in touch** (`keep_in_touch`, off) nudges at most once a day about a person page with a `Cadence: every 2 weeks` line; **Decision review** (`decision_review`, off) asks on a DECISIONS.md entry's `Review:` date whether it still holds and never edits the file.
- **Travel, renewals and trials** (`travel`, `renewals`, off): dates from the mail the patrol already reads become reminders (departure, check-in, return; trial end, renewal, expiry), dates only, never amounts or codes; Muse never pays, cancels or books.
- **Background model** (`background_model`, `background_provider`, empty): the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. Chat, nightly review, research and weekly summaries always use your main model, and Health warns if the routine checks start failing on it.

## Preferences

Ask in chat, edit `muse/PROACTIVE_PREFERENCES.md`, or use the Manage tab for the UI-editable fields. `native_ui` (chat only, default off) posts notices as Bot Chat cards (with buttons in Desktop) from the gateway; it needs `hermes plugins enable hermes-muse` to grant `conversation.cards`. Fields: `start_hour`/`end_hour` (quiet hours outside them, default 9–22), `ordinary_per_day` (default unlimited), `time_sensitive_per_day` (default 3), `urgent_per_day` (urgent notices that may skip quiet hours, default 2; more are gated as time-sensitive), `daily_max` (notices Muse raises on its own per day, default 3; one is kept back until 18:00; `null` or 0 is no limit), `min_gap_minutes` (between two messages with such notices, default 180) and `bundle_max` (such notices in one message, default 3) — reminders, dates, the brief and health are exempt from these three — `topic_pause_after` (ignored notices on one topic that pause it, default 2; 0 never pauses for this) and `topic_pause_days` (how long, 8 to 90 days, default 14, since a delivered topic already rests 7; `not_useful`/`stop` still pause 30 days), `timed_reminders_quiet_hours` (default true; a reminder you gave an exact time is sent then even in quiet hours, false makes every reminder wait for your waking hours), `brief` (default false; when true, one deterministic Daily brief a day in the waking window built from Muse's own state, exempt from the ordinary daily budget but still respecting quiet hours and `blocked_topics`), `blocked_topics`, `deliver` (route of the `muse-deliver` job that sends notices, default this profile's Bot Chat; a change applies from its next run, `null` keeps the job's route), `goal_dormant_days` and `goal_fade_days` (default 3 each; `null` turns them off), `fade_question` and `weather_context` (off by default; it uses a location you gave), `proactive` (default true; false stops what Muse raises on its own) and `recheck` (`off` by default, `shadow` or `on`: a second check before a notice Muse wrote goes out) and `editions` (default false; true delivers the non-urgent notices Muse raises on its own in a morning, afternoon and evening window, one message each; reminders, urgent notices and work you asked for do not wait), `edition_editor` (`off` by default, `shadow` or `on`: with editions, a model may drop, order or shorten what a window holds, never add to it, and without a timely answer everything goes as it was) and `lookback` (default false; true lets the patrol review a private conversation 30 minutes after it goes quiet and raise something you have not handled, at most once per conversation a day, only on your own delivery routes), `checkin_enabled` (default false; a morning check-in at `checkin_time`, 08:00, on `checkin_days`, daily or weekdays: Muse reads your live sources and tells you up to three findings, naming the sources it reports reading; the time must fall inside your waking hours; `midday_checkin`, `evening_lookahead` for tomorrow and `checkin_all_clear` are separate opt-ins, set in chat). The Manage tab's Check in now button (`POST /checkin`, status at `GET /checkin/status`) answers once on request, urgent and at once even at night. `token_daily_max` (default off; tokens Muse's own job runs may use a day, after which no job except intake and the weekly report wakes the model until local midnight; reminders and delivery still run) and `usage_probe` (default false; reads your model provider's account usage at most once in 6 hours) are set in chat; `token_daily_max` is also on the Manage tab under Settings › How much (Daily token cap). There is also `shadow` (default false; true withholds what Muse raises on its own and counts it, an upper bound on what would be sent). Invalid preferences stop delivery with an error instead of guessing.

## Hermes configuration

Settings in the profile's Hermes `config.yaml` that Muse reads or depends on. Quiet hours, budgets, `blocked_topics` and the notice route live in Muse's own `muse/PROACTIVE_PREFERENCES.md` (see Preferences), not here.

| Setting | Recommended value | Why / what breaks otherwise |
|---|---|---|
| `plugins.enabled` contains `hermes-muse` (and not in `plugins.disabled`) | enabled | Every Muse job launcher checks this first; when disabled, or when the config cannot be read, all jobs stay silent. |
| `plugins.entries.hermes-muse.settings` | the place for Muse plugin settings | Read first, over `.config` and the legacy `plugins.hermes-muse`. If the legacy block exists, Health reports `probe.config_location` degraded until you move it. |
| ↳ `deliver` | unset (falls back to this profile's Bot Chat) | Route for `muse-deliver` (notices), patrol/weekly/watch jobs and `muse-health`, used when `deliver` is not set in preferences. Jobs take the route when they are created; later refreshes keep the job's existing route. |
| ↳ `health_deliver` | optional second route | Added to the `muse-health` job's route at install, so the agent-worded message is also sent here when alerts change or a problem has been open for a day. Without it they appear only in the main session and on the Muse page. Removing the setting later does not remove the route; edit the job's delivery then. |
| ↳ `source_intervals` | unset (built-in: mail 30 min, calendar 2 h, reminders 1 h, web/rss 6 h) | `{source id or kind: minutes}`; how often the patrol re-checks a source. Shorter intervals cost more model time. A failing source backs off (up to 24h plus 10%, 6h while not connected); a throttled one stops for 24h. Health reports one failing for 30h. |
| `platform_toolsets` (only if you maintain explicit lists) | include `muse` | The `muse_manage`/`muse_job` tools are registered in toolset `muse`. A list that omits it hides them, so jobs cannot submit and chat cannot manage goals. |
| `timezone` (or `HERMES_TIMEZONE`) | your IANA zone | Quiet hours, daily budgets, the daily goal-creation cap and the default job schedules use Hermes' profile time. Without it Muse uses server-local time. |
| `memory.write_approval` | `false` (default) | With `true`, every memory write in a cron session, adds included, is staged for approval because nobody can answer. The intake job could then never save a fact. Muse guards the intake job's writes itself (below). |
| `memory.memory_enabled` / `memory.user_profile_enabled` | `true` (default) | Intake saves facts with the native `memory` tool; a disabled store refuses those writes. |
| `memory.memory_char_limit` / `memory.user_char_limit` | default or larger | At ≥90 % full, intake may merge duplicate entries or shorten verbose ones in the same native batch that saves a new fact; it never deletes an entry outright (Muse refuses that call), and every change is written to the day's Muse note and listed in the nightly dream so you can restore it. At ≥98 %, Health reports `memory_capacity`. Raise the limit if you'd rather not have entries compacted. |
| Bot Chat session `cwd` | an existing directory on this host | Hermes refuses Bot Chat delivery when that session's cwd does not exist (`invalid_params field=cwd`); Health shows `probe.delivery_target` missing. Do not change `terminal.cwd` to fix it. |
| Gateway / cron scheduler | running | All Muse jobs and `muse-health` are Hermes cron jobs. Without a ticking scheduler nothing runs, and Health shows `jobs_late`. |

Muse's own cron runs are read-only: shell, code, file writes, memory (except intake), messages, scheduling and connector tools are refused. The switch (`fence`, on by default) can be turned off only on the Manage tab ("Keep background jobs read-only"); chat can only turn it back on, and Health warns while it is off. Your own chats and other cron jobs are not affected. The one exception: patrol, watch and check-in runs may run a fixed list of read commands for Google Workspace, Himalaya mail and Apple Reminders (the list is in [docs/DESIGN.md](docs/DESIGN.md); the Manage tab's "Background job permissions" card switches entries off, changes their jobs and adds your own read commands and the jobs that may use the web). The same three jobs may also read your paired phone through Hermes Mobile's read-only tools (each with `notify_when_ready: false`, so no follow-up run escapes the fence), never its write tools; the card ticks each phone tool on or off and sets its jobs, and adds read-only tools you name exactly (`fence_tools`; names with a write word or of a refused family are refused). A tool may also be given required argument values (`args`); a call without them is refused. A name with a domain word (message, todo, connector) is allowed only when it also has a read word (list, get, search...) and no action word. Other command-line or connector sources cannot be checked by a job run; an MCP server with tools it marks read-only can.

## Health

`muse-health` checks every 30 minutes and writes `muse/health.json`: host probes plus invariants over signals, packets, notices, deliveries, runs, goals and sources, each with a level and a fix. A high item appears in your next private conversation and on the Muse page; an agent phrases the update when alerts change or a problem has been open for a day, while unchanged alerts do not wake it. The plugin setting `health_deliver` (under `plugins.entries.hermes-muse.settings`) is added as a second route of that job. Health never goes through the notice pipeline and never repairs anything; a medium or high item still open after a day is passed to the main session as one notice, and its follow-up waits for the wording run's delivery result: a failed delivery retries on the next check, while queued, suppressed or unknown outcomes wait for the next daily reminder. The weekly digest lists what stays open. Ask "what is Muse's health?" or `muse_manage read(kind=status)`.

## Use

Talk normally in a private conversation, for example:

```text
Create a bicycle-purchase goal: budget $1,000, decide by month-end.
Check for a reply to this message until Friday.
I follow space exploration; important developments are welcome, no daily digest.
This reminder is done. / Stop reminders about this topic.
Show my calendar for the next 30 days.
List my goals, interests and pending notices.
Forget what I told you about the move.
```

Goals need a clear plan or commitment from you; passing interests expire after 14 days unless you bring them up again. Ask what was checked, what failed or what is still open; the assistant reads Muse state instead of guessing.

Muse also keeps open loops you mention in a private chat (someone owes you a reply, something to get back to or prepare), reminds you once and lets you resolve, snooze, edit or forget them on the Manage tab.

## Rules and executors

`muse/RULES.md` is yours and empty at first; nothing starts on its own until you add a rule. Its first line holds `executors` (the command templates of whatever does the work) and `rules` (which events go where); the file explains every field. Muse matches events and keeps the record, and never runs a command: the patrol starts and checks executors with the tools you authorized, and real permissions stay in the executor's own configuration. An executor gets the rule's one-sentence ask and a link, never the event's text. An event no rule matches can at most become a notice. Marking a goal done needs evidence (a link, commit, file or one checkable observation): tell the assistant what you saw and one reply still closes it. `muse/DECISIONS.md` holds what you decided, so you are not asked twice.

Events reach Muse when the patrol polls, every 30 minutes. For faster ones, point a Hermes webhook route at the patrol job (`cron_job: muse-proactive-watch`); the event arrives in its Run Context as evidence.

Or set the `ingest` preference (off by default): webhook deliveries then wait for the next patrol instead of starting an agent turn each, for every turn-starting route without `skills`. It applies after a plugin or gateway reload, and needs Hermes 0.22.3 or later like the rest of Muse.

## Files

Under `<profile home>/muse/`: `state-v2.db` (Store v2, written only by the kernel), `health.json`, `workspace/goals/<slug>/GOAL.md` (goal source of truth), `memory/`, `dreams/`, `memory/people|groups/`, `workspace/your_files/feed/*.md`, `AGENTS.md`, `TOOLS.md`, `PROACTIVE_PREFERENCES.md`, `RULES.md`, `DECISIONS.md`, and after an upgrade the read-only `state.db` and `backup/cron-prompts-0.3.json`. Launchers are `<profile home>/scripts/hermes-muse/hermes-muse-*.py`. Muse never edits SOUL, `memories/`, `cron/jobs.json` or Hermes's databases. Retention: [compatibility and retention](docs/CATALOG-COMPATIBILITY.md#retention), [SECURITY.md](SECURITY.md).

## Remove

Ask in a private conversation to remove Muse. The assistant runs `installation_prepare`, confirms with you and pauses every Muse job (`preferences pause_jobs=true`); then run:

```sh
hermes plugins remove hermes-muse
```

Launchers of a disabled or removed plugin stay silent. Data stays in `<profile home>/muse/`; reinstalling picks it up again.

## Development and verification

```sh
export TMPDIR=$(mktemp -d) HERMES_HOME=$(mktemp -d)
python scripts/check_boundaries.py
python scripts/check_callers.py prompts templates skills after-install.md
PYTHONPATH=<hermes-agent> <hermes python> tests/kernel_acceptance.py   # and the other tests/*_acceptance.py
```

The full list, with what runs without Hermes, is in [ACCEPTANCE.md](docs/ACCEPTANCE.md); contributor rules are in [AGENTS.md](AGENTS.md). Tests use temporary profiles and synthetic data, with no model calls or real deliveries.

Muse is listed in the official Hermes plugin catalog: `hermes plugins install hermes-muse` installs the reviewed version pinned there, which can lag behind this repository.

MIT licensed.
