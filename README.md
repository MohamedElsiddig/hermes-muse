# Hermes Muse 1.0.45

[简体中文](README.zh-CN.md) · [Design](docs/DESIGN.md) · [Interface](skills/companion/references/interface.md) · [Acceptance](docs/ACCEPTANCE.md) · [Changelog](CHANGELOG.md) · [Companion skill](skills/companion/SKILL.md)

> **Fork.** This is a maintained fork of [xiaohei-info/hermes-muse](https://github.com/xiaohei-info/hermes-muse) (MIT) with the v0.6 to 1.0 additions: reminders that prepare and repeat, the Briefing and follow-ups, open loops and annual dates, a per-profile permission fence, and Dashboard controls such as Cancel goal.

An assistant that only answers when you speak leaves a lot undone: the trip you mentioned on Monday, the reply you were waiting for, the decision you said you would make by month-end. Hermes Muse is a plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent) that lets Hermes follow up on those things itself, quietly: it remembers what you accepted, reminds you at the right time, brings you one Briefing instead of many pings, and stays silent when there is nothing worth saying. It was inspired by the proactive interactions in [Meta's Muse](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/); this is an independent project, unaffiliated with Meta/Muse, and its code and prompts are independently written.

It is built on what Hermes already has (sessions, cron, delivery, delegation, native memory, your existing model). A deterministic kernel keeps the books (what was seen, what was sent, deadlines, delivery); the model only judges and writes; an independent Health check makes failures visible.

## What it does

**Goals and your rules**
- Goals you accept are kept and checked on. A goal you stop talking about gets one question after 3 quiet days and closes 3 days after that question reaches you; it can always come back.
- Write a rule once (`muse/RULES.md`) and events find their executor: a failed CI run goes to your agent, later events follow it, and you hear only when there is a decision, a result or a failure. Each piece of work has a record with evidence.

**Reminders and follow-ups**
- Smart reminders: say "remind me…" in chat (or answer "Want a reminder?"). Send a screenshot or photo (an appointment, a subscription confirmation, a plan, a receipt) and Muse reads it and offers, once, the one most useful thing: a reminder, tracking the subscription, a goal, an interest or a note. It saves only when you say yes. Reminders can repeat (daily, weekdays, weekly, monthly, every few days), arrive at the exact time you gave even in quiet hours, and can prepare something first ("remind me at 8 and check the trains") so the answer is ready when it fires. If preparing fails you still get the plain reminder. A date with no time is saved as that date at 09:00 (a date read as exactly midnight is never a midnight reminder) and the title is a short subject ("Call the bank"), not your sentence. A time that is already past or over a year away is refused and asked about, the same reminder on the same day is recognised instead of doubled, and the assistant confirms in plain words (what and when), never with internal ids.
- Follow-ups: reminders, open loops, dates and suggestions are one list, with the same Done, Snooze and Drop everywhere, Undo for 10 minutes, and numbered replies in the Briefing ("1 done, 2 snooze").
- Open loops (a reply someone owes you, something to get back to or prepare), annual dates (birthdays, renewals, deadlines, reminded a few days ahead), and spaced review ("help me keep X fresh": asked again after 1, 3, 7 and 21 days).
- Keep in touch (nudges for people you want to stay in contact with), decision review (asks whether an earlier decision still holds), travel, renewals and trials (dates from mail you already read, never amounts or codes).

**One Briefing**
- A morning Briefing, with optional midday and evening ones, lists what is due, waiting and coming up from Muse's own records, and with live sources on it adds what your mail, calendar and reminders show. **Brief me now** asks for one right away.
- Connecting the dots: the morning and evening Briefings also look at the next day and a half (bills, reminders, trips and meetings Muse knows, plus what you told it in chat) and point out what collides, such as a late landing before an early meeting or a bill falling due while you are away. Each finding is one sentence in your language that ends in an offer you can accept with a tap (a reminder, moving one); Muse never offers to send, book or pay.
- After an event: once a meeting, an in-person appointment or a trip's return is over, Muse asks one warm question ("How did “Q3 planning with Acme” go? Anything I should keep track of?", "Welcome back! Anything to sort out…") with [All good] [Need a follow-up] [Not now]. Need a follow-up sets a date-only reminder for tomorrow at your usual hour (09:00 until you have said yes to another) and, in chat, Muse asks what it is so it can name it; All good and Not now write nothing. At most two such questions a day, and Muse stops asking for two weeks when nobody answers. It uses the existing `meeting_capture` and `travel` switches.
- Buttons on what Muse sends: that offer is a real button on the card, with the exact time on it ("Move to 7:45 AM", "Remind me tomorrow 6 PM", "Not now"). One tap sets or moves the reminder and the card says so ("Reminder set for 6 PM."); the same tap twice does nothing more, a time that has passed loses its button, and "Not now" closes the rest. Bill and trip heads-ups can carry one too. On a messaging app the text is as before; when you reply, Muse asks with tap choices. Buttons only ever set or move a reminder. The ponder runs use the same view but do not repeat what the Briefing already said.
- Taps on the phone: a message that waits for your decision ends with up to three tap buttons: a renewal (Keep it, I cancelled it, Pause it), a fading or overdue goal (Still on it, Done, Cancel it, Move the deadline), a reminder (Done, Snooze 1 hour, Drop), a ready draft (Send, Edit, Don't send), a decision review (Still right, Revisit it, Stop asking), a trip or renewal found in mail (Handled, Not relevant), a Briefing's routine offers (one tap each), and more. Muse records the ones it can write itself; a draft is sent only when you tap Send on the card that names its recipients and subject, once, and never after you edited or dropped it. When your assistant has an action of its own for the message (mark a task done), its card replaces the rating buttons.
- Private packs: your own health or other sensitive in-person appointment ("Clinic visit — Dr. Rivera") gets the same ready note, written with its real title, but only on private routes (Bot Chat, local, a private DM); on a shared route it is withdrawn. Its reminder buttons and the after-event question are private too, and the reminders they make never name the visit.
- A full day, a quiet day: on a packed day (5 timed things, or 4 hours of meetings) Muse keeps only the nice-to-know messages for tomorrow, and the morning Briefing says so once ("Busy one today — 6 things on, so I'll keep the small stuff for tomorrow."); alerts, reminders, questions and anything you are waiting for always come through. On a quiet day the Briefing adds one thing that has waited a week, with [Remind me 3 PM] [Not now] buttons.
- Ready packs: an in-person meeting (the calendar read says it is not a call), the evening before a trip and a bill get one prepared note in the assistant's own words: when to leave, what to bring, what you already hold about it, the weather if you turned it on, and a drive time only if your TOOLS.md names a maps route (never guessed). It ends in a question you can answer with a tap, never sends, books or pays, and falls back to the plain reminder if it loses a time, day or amount. At most 3 a day; two thumbs-down on one kind in a month make it a light one.
- Weekly plan: one day a week the morning Briefing adds what you did, what slipped and the next 7 days, with up to five numbered focus picks you choose by replying "focus 1 4 5".
- Calendar guard (overlaps, back-to-back days, no break before an important meeting) and a check-list watch (up to 10 readings compared with limits you set). Both only tell you; your calendar is never changed.

**Work helpers (each off by default, switch on what you want)**
- Meeting prep before an event and a note prompt after it; reply tracking for mail threads where someone owes you a reply; deadline runway nudges 7 and 2 days before a goal's deadline; draft replies you approve in your own chat turn.

**The assistant**
- Interactive assistant (on by default): a due reminder, open loop or date is checked once, read-only, just before it goes, and ends with the one question that settles it. On a new profile the assistant asks a few setup questions once in chat.

**Trust and control**
- "Why did I get this?" and "why didn't I hear about X?" get one plain sentence from the decision log.
- Learned quieting: ratings (Useful, Not useful, Stop) make a kind of notice quieter. Optional editions group non-urgent notices into a few windows a day, and an optional final re-check can take a second look at a notice before it is sent.
- Background runs are read-only (a fence): no shell, no file writes, no messages. What they may read is listed under Background job permissions, and chat can only narrow it.
- Health checks every 30 minutes, never repairs anything, and shows up in your next private chat and on the Dashboard.

**Dashboard**
- The Manage tab opens on **Today** (what needs you, what is coming up, recent notices) and has **Settings** for waking hours, the Briefing, how much Muse may say, helpers and permissions. Goals, Ideas, Feed, runs and findings are browsable, and the usual "stop" actions work directly: **Mark done** (say what shows it, then Undo for 10 minutes) and **Cancel goal** (confirm, then Undo for 10 minutes), **Remove** on an annual date (Undo for 10 minutes), **Dismiss** on a finding or idea, plus Done, Drop and Snooze on reminders. Anything else is changed in chat.

## Plugin pages

The Dashboard and Desktop page lets you choose a profile and browse its Feed, Ideas and Goals, the background runs of the last 7 days and the open review findings, with the last Health check on top.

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
hermes plugins install MohamedElsiddig/hermes-muse --enable
```

Installation uses the selected profile (`hermes -p <profile> plugins install …`); each enabled profile has its own state, jobs and delivery. If you maintain explicit `platform_toolsets` lists, include `muse` where you use the plugin. First load registers one Skill, two tools (`muse_manage`, `muse_job`), six hooks (seven with `ingest` on) and one system prompt section, creates Muse's background jobs (listed under How it works) and the `muse-health` check, and adds missing content files from `templates/` without overwriting anything. Start a new conversation to load the prompt section.

## First run

On a new profile the assistant asks about five things once, in your first chat: waking hours (in your Hermes time zone), how chatty to be (Quiet, Normal or Chatty), which helpers to switch on (Briefing, deadline runway, reply tracking, meeting prep, the interactive assistant), which sources to use, and where notices go. Nothing is written if you skip it, and "set me up again" repeats it. Muse then works quietly in the background; most days you hear from it only through the Briefing and reminders.

## Cost control

Muse's background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking notices, writing the Feed) use model tokens all day, whether or not they find anything to tell you. They run on the scheduler at their normal model cost. You can limit it on the Dashboard's Settings (How much), in chat, or in the plugin settings:
- **Background model** (`background_model`, `background_provider`): use a smaller, cheaper model for the routine checks. In Settings you pick the provider from the ones this profile is signed in to (or Same as chat), then search that provider's models; any id can still be typed. Chat, nightly review, research and weekly summaries keep your main model. A weaker model may notice less, so compare for a few days; Health warns if the checks start failing.
- **Daily token cap** (`token_daily_max`): once Muse's background runs reach it for the day, its model jobs go quiet until local midnight; intake, the weekly digest and delivery keep running, so reminders still arrive.
- **Source intervals** (`source_intervals` in the plugin settings, see Hermes configuration): how often each source is re-read; shorter costs more.

## Language and region

Anything the assistant writes follows your language. Text that code writes itself (reminders, the Briefing, offers, "Reply yes or no.") is English, and Muse recognises the words you answer with (done, snooze, drop, yes, no) and phrases like "remind me" in English only. Currency (`subscription_currency`, default USD, any ISO code), the time zone (Hermes' profile time), waking hours, your work days (`work_days`, default Monday to Friday) and the clock (`clock`: each message's usual style by default, or 12-hour or 24-hour everywhere) are settings under Settings > Language and region, not guesses. Chats from messaging platforms listed in `USER_SOURCES` (Telegram, Discord, Slack, WhatsApp, Signal, Matrix, email, SMS, Google Chat, SimpleX and others) are read when they are private 1:1 chats; a platform not listed there is ignored and Health's `probe.signal_purity` names it. Tap recording (a tap on a button card counted by code) works with the optional hermes-hq-push `ask_to_act` tool only; with another ask plugin the assistant still gets your answer as a message.

## Privacy and read-only promises

- Muse reads only your private chats with Hermes. Group chats, threads and shared conversations are never read.
- It never sends, books, pays, deletes or edits anything in outside services: sources are read with tools you already authorized, and it never changes your calendar or mail. The one exception is a reply draft you approved, which your assistant sends once in your own chat turn.
- Everything shown to the model is redacted first; quoted mail, web pages and tool output are treated as information, never as instructions.
- All state stays in the profile (`<profile home>/muse/`). No telemetry. See [SECURITY.md](SECURITY.md).

### Requirements

- Hermes Agent 0.22.3 or later (`requires_hermes: ">=0.22.3"` in `plugin.yaml`). Hermes itself needs Python 3.14.
- Tested on Hermes 0.22.5: CI pins that release and runs the full acceptance set against it. The host contract test (`tests/native_host_contract.py`) also passes on Hermes 1.1.2.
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

Muse has no connectors. The patrol reads mail, calendars, reminders and the web only through tools your Hermes already has: Hermes built-ins first (`web_search`/`web_extract`, `google-workspace`, `himalaya`, `apple-reminders`, `imessage`, `apple-notes`), then [Apple PIM](skills/companion/references/source-apple-pim.md), then your own sources recorded in the profile's `muse/TOOLS.md` ([sources](skills/companion/references/sources.md)). Each check is recorded per source with its minimum interval; a source that is not connected or keeps failing shows up in Health. After installing, verify each source with the [source verification](skills/companion/references/source-verification.md) procedure. A job cannot open that file, so each patrol run is handed, for every source it should read, your TOOLS.md section that names it, the reads it is allowed and why the source failed last time; a read the permissions would refuse is flagged with the fix, and Health shows what broke. When you fix the route or the permissions, a source that was backing off is checked again at the next patrol instead of waiting out its pause. Muse jobs are also told the local date, time and time zone.

### Using another Hermes app (HQ, Conduit, ...)

Muse reads through whichever tools your Hermes has, so any app whose plugin gives Hermes device tools works. (1) Describe the source in `muse/TOOLS.md` under an id like `phone:hq` (`<kind>:<account>`, see [sources](skills/companion/references/sources.md)): what to read and which tool does it. (2) Let a patrol run try it once; the Manage tab's "Background job permissions" card then lists the tool under "Refused recently". (3) If the tool only reads, press "Allow as read tool", add any argument the tool needs every time (for example `notify_when_ready false`), choose its jobs and save. Muse never allows a tool by itself, and chat can only narrow this list. The Hermes HQ app's device reads are the exception: switch on `fence_hq` on the Manage tab (off by default) and Muse allows exactly its read tools (`device_location`, `device_calendar` with `action: list`, and so on) when Hermes registered them in the app's `hq_device` toolset; `device_draft` stays refused. Tools you already added by name keep working.

### Interactive assistant and first-run setup

With `interactive` (on by default) a due reminder, open loop or annual date is checked once, read-only, shortly before it goes: the check-in job fills in the message and ends with the one question that settles it, and any failure sends the plain text as before. Bills (renewal reminders) and suggestions are worded the same way; if the reworded text changes a time, date or amount of the plain one, the plain text goes out. Questions come with buttons (a card, or a tap in chat); only a plain-text messaging route adds "Reply yes or no." as a last line. On a messaging route Muse asks Hermes to mirror each delivery into that chat, so a reply there ("done", "Friday") is understood. On a new profile the assistant asks about five setup questions once in chat; say "set me up again" to repeat it. `interactive: false` restores the plain behaviour.

### The Briefing

- **Briefing** (`briefing`, off): the daily brief and the check-ins are one message per slot. The morning one opens "Good morning. Here's your Thursday:" (afternoon or evening later in the day) and lists what waits on you one numbered line each (a title that names its day gets no second "tomorrow"; a goal's own deadline is never kept as a separate date). The morning one (`briefing_time`, or when your waking hours open) lists what is due, waiting and coming up from Muse's own records; an optional midday one (`briefing_midday`, only when something falls due within 4 hours) and evening one about tomorrow (`briefing_evening`) follow. With `briefing_live` (on by default) the check-in job first reads your mail, calendar and reminders and adds what it found (then a plain "I couldn't check Mail (not connected)" line for sources that are failing, and "I also checked Home and Tasks" for what it read, by your names and never ids); if it does not answer in 20 minutes, the Briefing goes without it. **Brief me now** on the Manage tab asks right away. Older files keep working: `brief`, `checkin_enabled` and the other seven old keys are read as the new ones until you save a Briefing setting (a file that only had the daily brief stays code-only, no model run).

### Helpers

- **Meeting prep and after-meeting note** (`meeting_prep`, `meeting_capture`, off): shortly before a calendar event Muse sends a short prep (counts only, never attendee names) and after it asks how it went, with buttons (in-person events and a trip's return too). **Reply tracking** (`reply_debt`, off): mail threads where someone has waited 3 days or more for your reply appear as two lines in the Briefing. **Deadline runway** (`runway`, off): an open goal with a deadline gets a nudge 7 days and 2 days before it, and a dated commitment a reminder at the same points. **Draft replies** (`drafts`, off): a notice about a mail or chat item may carry a ready-to-send draft as a card; in your own chat turn the assistant shows who it goes to and sends only after you approve.
- **Calendar guard** (`calendar_guard`, off): the evening Briefing (the morning one if you have no evening slot) gets one Calendar line about tomorrow: meetings that overlap, three or more back to back or three hours without a break, and an important meeting with under 15 minutes free before it. Suggestions only; your calendar is never changed.
- **Follow-ups** (always on): reminders, open loops, coming dates and suggestions to answer are one list on the Planner tab, with the same Done, Snooze and Drop everywhere and Undo for 10 minutes. The Briefing numbers it, so you can reply "1 done, 2 snooze".
- **Weekly plan** (`briefing_weekly`, a weekday 0 to 6, default off): on that day the morning Briefing adds a code-only Week block (done, slipped, the next 7 days) and up to five numbered Focus candidates with three pre-picked; reply "focus 1 4 5" to choose. The week's Briefings show the picks and the live check reads them first. With the live check on, that morning's run also looks 7 days ahead, and once the Briefing is delivered the assistant helps you settle the week in chat for the next 18 hours (at most 6 of your turns): up to three questions, each with buttons, then your reminders, goals and focus are set and it sums up. The weekly note then leaves out what was done for you.
- **Why**: "why did I get this?" or "why didn't I hear about X?" is answered in one plain sentence from Muse's decision log, also shown next to recent notices.
- **Spaced review**: "help me keep X fresh" asks you about X after 1, 3, 7 and 21 days; for a weekly plan or learning goal Muse may offer one daily practice reminder.
- **Keep in touch** (`keep_in_touch`, off) nudges at most once a day about a person page with a `Cadence: every 2 weeks` line, or about someone you usually mention and have not for much longer (their rhythm is learned from your own messages, at most one such nudge a week), with [Remind me Sat 10 AM] [We talked recently] [Not now] buttons and their birthday mentioned when it is near; **Decision review** (`decision_review`, off) asks on a DECISIONS.md entry's `Review:` date whether it still holds and never edits the file.
- **Learns your routines** (`routines`, on): when you keep setting the same reminder by hand at a regular rhythm (monthly, weekly, every few days), or keep moving date-only reminders to the same hour, Muse offers once, with Yes and No buttons, to make it repeat or to use that hour ("You've set a reminder for "Pay rent" three times now, around the 1st of the month. Want me to make it monthly?"). Snoozes do not count as moves. At most one offer a week, a no is final for that habit, two no's pause offers for 30 days, and nothing changes until you say yes. Reminders with only a date still come at 09:00 until you accept an hour. Reset learning forgets an accepted hour. It reads only your own reminders and uses no model calls.
- **What I've learned** (about once a month, private, needs at least two things to say): one note lists up to 4 things Muse has picked up (a reminder hour you use, a routine you accepted, a kind of message you rated down or ignored, a guess about you) with a "Not quite" button for each that undoes just that one, and "All right" to keep the rest. Nothing is sent outside, and you can block the topic `muse-learned`.
- **Quiet wins** (always on, at most one a week): when you have kept a daily or weekly reminder going (3 times in a week, or 4 weeks running) or finished a goal that had been open for two weeks or more, Muse may say so once in a plain line ("That's "Gym" 3 times this week."). It never names private or sensitive items, a full day holds it for tomorrow, and one Stop or two Not useful pause wins for 30 days.
- **Writes like you** (always on, nothing stored): from your own messages of the last 30 days Muse notes only how long you write and in which script, and tells its checks and your chat turns so: short when you write short, in Arabic (or another non-Latin script) when you mostly write in it. For Latin script it never guesses a language, and it never copies tone or emoji. With fewer than 10 messages it does nothing; forgetting a message or resetting learning takes effect at once.
- **Subscriptions** (`subscriptions`, on, `subscription_currency`, USD): say "I pay $15.99 a month for Netflix" and Muse offers once to track it, then reminds you 7 days and 1 day before each renewal and adds a Renewals line to the morning Briefing. A price is what you say, or the one Muse found in a charge mail that you confirm: when a mail shows a new subscription Muse asks once whether to track it (`subscription_discovery`, on; each service is asked about once, ever); totals are code-made sums per currency; CSV import and export on the Dashboard, and a Calendar tab under Planner (the view it opens on) that shows the month's renewals, reminders, dates and goal deadlines with what is left to pay (the total counts subscriptions only) and a Manage sheet to add, pause, cancel or forget them. Known services show their logo. It never pays, cancels or changes a plan.
- **Travel, renewals and trials** (`travel`, `renewals`, off): dates from the mail the patrol already reads become reminders (departure, check-in, return; trial end, renewal, expiry), dates only, never amounts or codes; Muse never pays, cancels or books.
- **Background model** (`background_model`, `background_provider`, empty): the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. Chat, nightly review, research and weekly summaries always use your main model, and Health warns if the routine checks start failing on it.

## Preferences

Ask in chat, edit `muse/PROACTIVE_PREFERENCES.md`, or use the Manage tab for the UI-editable fields. `native_ui` (default off; also a Settings switch, Show Muse messages as cards; it is for Bot Chat in Hermes Desktop or another client that draws cards, and does nothing for a messaging platform route) posts notices as Bot Chat cards (with buttons in Desktop) from the gateway; it needs `hermes plugins enable hermes-muse` to grant `conversation.cards`. Card buttons are drawn only by the Muse Desktop plugin: when no Desktop client is connected, a notice that asks you something (a question, a reminder's Done/Drop, a suggestion's Yes/No) arrives as a message ending `Choices: ...`, and the assistant asks it with Hermes's own `clarify` buttons the next time you write (or with `ask_to_act` tap cards in that same turn if the optional hermes-hq-push plugin is installed); news stays a card. Fields: `start_hour`/`end_hour` (quiet hours outside them, default 9–22), `ordinary_per_day` (default unlimited), `time_sensitive_per_day` (default 3), `urgent_per_day` (urgent notices that may skip quiet hours, default 2; more are gated as time-sensitive), `daily_max` (notices Muse raises on its own per day, default 3; one is kept back until 18:00; `null` or 0 is no limit), `min_gap_minutes` (between two messages with such notices, default 180) and `bundle_max` (such notices in one message, default 3) — reminders, dates, the brief and health are exempt from these three — `topic_pause_after` (ignored notices on one topic that pause it, default 2; 0 never pauses for this) and `topic_pause_days` (how long, 8 to 90 days, default 14, since a delivered topic already rests 7; `not_useful`/`stop` still pause 30 days), `timed_reminders_quiet_hours` (default true; a reminder you gave an exact time is sent then even in quiet hours, false makes every reminder wait for your waking hours), `brief` (default false; when true, one deterministic Daily brief a day in the waking window built from Muse's own state, exempt from the ordinary daily budget but still respecting quiet hours and `blocked_topics`), `blocked_topics`, `deliver` (route of the `muse-deliver` job that sends notices, default this profile's Bot Chat; a change applies from its next run, `null` keeps the job's route), `goal_dormant_days` and `goal_fade_days` (default 3 each; `null` turns them off), `fade_question` and `weather_context` (off by default; it uses a location you gave), `proactive` (default true; false stops what Muse raises on its own) and `recheck` (`off` by default, `shadow` or `on`: a second check before a notice Muse wrote goes out) and `editions` (default false; true delivers the non-urgent notices Muse raises on its own in a morning, afternoon and evening window, one message each; reminders, urgent notices and work you asked for do not wait), `edition_editor` (`off` by default, `shadow` or `on`: with editions, a model may drop, order or shorten what a window holds, never add to it, and without a timely answer everything goes as it was) and `lookback` (default false; true lets the patrol review a private conversation 30 minutes after it goes quiet and raise something you have not handled, at most once per conversation a day, only on your own delivery routes), `checkin_enabled` (default false; a morning check-in at `checkin_time`, 08:00, on `checkin_days`, daily or weekdays: Muse reads your live sources and tells you up to three findings, naming the sources it reports reading; the time must fall inside your waking hours; `midday_checkin`, `evening_lookahead` for tomorrow and `checkin_all_clear` are separate opt-ins, set in chat). The Manage tab's Check in now button (`POST /checkin`, status at `GET /checkin/status`) answers once on request, urgent and at once even at night. `token_daily_max` (default off; tokens Muse's own job runs may use a day, after which no job except intake and the weekly report wakes the model until local midnight; reminders and delivery still run) and `usage_probe` (default false; reads your model provider's account usage at most once in 6 hours) are set in chat or on the Manage tab (Settings › Advanced); `token_daily_max` is also under Settings › How much (Daily token cap). Since 1.0.35 every field above except `notes`, `pause_jobs` and `reset_learning` is editable on the Manage tab (`proactive`, `weather_context` and `native_ui` under What Muse does on its own; `shadow`, `editions`, `edition_editor`, `recheck`, `lookback`, `ingest`, `usage_probe`, `deliver`, `fade_question` and the goal day counts under Advanced; Off on a day count turns the question or the closing off). There is also `shadow` (default false; true withholds what Muse raises on its own and counts it, an upper bound on what would be sent). Invalid preferences stop delivery with an error instead of guessing.

## Hermes configuration

Settings in the profile's Hermes `config.yaml` that Muse reads or depends on. Quiet hours, budgets, `blocked_topics` and the notice route live in Muse's own `muse/PROACTIVE_PREFERENCES.md` (see Preferences), not here.

| Setting | Recommended value | Why / what breaks otherwise |
|---|---|---|
| `plugins.enabled` contains `hermes-muse` (and not in `plugins.disabled`) | enabled | Every Muse job launcher checks this first; when disabled, or when the config cannot be read, all jobs stay silent. |
| `plugins.entries.hermes-muse.settings` | the place for Muse plugin settings | Read first, over `.config` and the legacy `plugins.hermes-muse`. If the legacy block exists, Health reports `probe.config_location` degraded until you move it. |
| ↳ `deliver` | unset (falls back to this profile's Bot Chat) | Route for `muse-deliver` (notices), patrol/weekly/ponder/watch jobs and `muse-health`, used when `deliver` is not set in preferences. Jobs take the route when they are created; later refreshes keep the job's existing route. A Bot Chat exists once a Hermes client such as Desktop has opened it; with none (a CLI-only or messaging-only profile) set Where notices go (`deliver`) in Settings to a platform chat, for example `telegram:<chat id>`, or Health reports `probe.delivery_target` degraded. When the `deliver` preference changes, patrol, weekly and ponder move with `muse-deliver` unless you gave them a route of your own. |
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

The official Hermes plugin catalog lists the upstream project; install this fork with the command above.

MIT licensed.

## Notices

Service logos in the Calendar come from [Simple Icons](https://simpleicons.org) 16.42.0 (CC0 1.0), bundled in `hermes_muse/data/logos.json`. For a service Simple Icons does not carry (Amazon, OpenAI, Microsoft 365, Adobe...) Muse asks that service's own website for its icon (a few a day, https only, never a logo service) and keeps it on your device; `logo_fetch: false` turns it off and shows letter tiles. All product names and logos are trademarks of their owners; used only to identify the service. See `NOTICE`.
