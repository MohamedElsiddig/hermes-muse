"""Model surface (design 2.6): one action table from which the tool schemas, argument validation, dispatch
and the skill's interface reference are all generated; there is no second, hand-written field list.

muse_manage: the main session's 20 user-semantic actions (17 writes, 3 reads). A cron run may use only
read, calendar_view and content_write of notes/dreams/alignment; a delegated child only reads.
muse_job: a Muse job run's read / observe / submit against the packet in its Script Output; the submit
result shapes are kernel.packets.SCHEMAS. Code fills every ID, key, next_check and managed revision;
only content files take an expected_revision.
Every result passes one gate on its way to the model (`host.sessions.clean`: all text redacted), and every read
pages at READ_MAX characters (offset/next_offset), so no Muse read hands the model unbounded or raw text.
"""
import difflib
import json
import sys
from datetime import datetime
from pathlib import Path

from . import fence_rules, health, install
from .content_io import DomainError, Files, revision
from .host import HOST_ERROR
from .host.sessions import READ_MAX, UNRECOGNIZED, clean
from .kernel import assignments, brief, claims, commitments, companion, dated, fence, goals, intake, journal, notifier, packets, preferences as preferences_kernel, promises, records, research, reviews, subscriptions, suggestions, why
from .kernel.common import clock_style, one, preferences as read_preferences, work_days
from .kernel.packets import enum, obj
from .kernel.store import keys
from .locks import file_lock
from . import rules

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "skills/companion/references/interface.md"


def text(limit, description=None):
    return {"type": "string", "maxLength": limit, **({"description": description} if description else {})}


def nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


ID = {"type": "string", "maxLength": 200, "description": "an id returned by Muse"}
TELL = "tell the user this line (`confirm`) in your own words; never show ids"
TIME = {"type": "string", "maxLength": 40, "description": "ISO 8601, e.g. 2026-11-02T18:00:00+00:00 (no offset: profile time)"}
BOOL = {"type": "boolean"}


def count(low, high):
    return {"type": "integer", "minimum": low, "maximum": high}


QUARTER = {**count(0, 45), "enum": [0, 15, 30, 45], "description": "minute the waking window starts/ends (with start_hour/end_hour); end_hour 24 needs 0"}
RESEARCH = nullable({**obj([], weekday=count(0, 6), every_days=count(1, 30), hour=count(0, 23), run_now=BOOL),
                     "description": "research brief track: weekday (0-6, Monday 0) or every_days (1-30), hour (0-23, default 9); run_now tests it now; null stops the track"})


QUOTE = text(500, "the user's own words from their current message (or the message just offered) that state the price; the amount must appear in it")
SUBSCRIPTION = dict(name=text(subscriptions.NAME_MAX), amount=text(20, "decimal text in the currency, e.g. 12.99 (no float, no currency sign)"),
                    currency=text(3, "3-letter ISO code; omitted means the profile's subscription_currency"),
                    interval_count=count(1, 60), interval_unit=enum(*subscriptions.UNITS),
                    next_date=text(10, "YYYY-MM-DD: the next renewal as the user gave it; a date that already passed is fine"),
                    category=text(subscriptions.SHORT_MAX), color=text(7, "#rrggbb, lower case"), payment_label=text(subscriptions.SHORT_MAX, "e.g. Visa 4321; never a full card number"),
                    notes=text(subscriptions.NOTES_MAX), auto_renew={**BOOL, "description": "default true; false makes the reminder say is due instead of renews"},
                    heads_up_days={**count(0, 30), "description": "days before a renewal for the first reminder (default 7); one more comes 1 day before"})
ENTITY_KINDS = ("goal", "assignment", "notice", "candidate", "finding", "feed", "interest", "idea", "commitment", "annual_date", "watch", "source", "signal", "opportunity", "suggestion", "claim", "detector", "decision", "open_loop", "meeting", "reply_debt", "dated", "subscription")
CONTENT = {  # kind -> id description; paths under <home>/muse
    "note": "daily:YYYY-MM-DD, person:<name> or group:<name>",
    "dream": "YYYY-MM-DD",
    "alignment": "current",
    "tools_note": "current (TOOLS.md)",
    "working_lessons": "current (AGENTS.md)",
    "preferences": "current (read only; change it with preferences)",
    "goal_file": "<goal id>/<name>.md",
    "artifact": "<hex>: the name in a notice's `File: artifacts/<hex>.md` line (read and forget only)",
    "rules": "current (RULES.md: first-line JSON with executors and rules; a broken one is refused)",
    "decisions": "current (DECISIONS.md: what the user decided, in their words; read it before asking again)",
}
CRON_CONTENT = ("note", "dream", "alignment")
WRITABLE = tuple(k for k in CONTENT if k not in ("preferences", "artifact"))
FORGETTABLE = ("signal", "interest", "idea", "commitment", "annual_date", "opportunity", "feed", "note", "dream", "goal_file", "suggestion", "artifact", "claim", "detector", "open_loop", "meeting", "reply_debt", "dated", "subscription")

MAIN = {  # action: (kind, summary, data schema)
    "goal_create": ("write", "Create a goal the user accepted in this conversation; same title twice returns the existing goal.",
                    obj(["title", "criteria"], title=text(200), criteria=text(4000, "what done looks like"),
                        deadline=TIME, parent_id=ID, no_fade={**BOOL, "description": "only on the user's explicit request"},
                        research=RESEARCH)),
    "goal_update": ("write", "Change a goal for the user: status, waiting, deadline, owner or a progress note. status=done needs evidence. Any update moves the next check to tomorrow unless next_check_at is given.",
                    obj(["goal_id"], goal_id=ID, title=text(200), status=enum("active", "done", "cancelled"),
                        evidence=text(1000, "a link, commit, file path or one checkable observation that shows it is done"),
                        waiting_user=BOOL, deadline=nullable(TIME), no_fade=BOOL,
                        owner=nullable(text(200, "native delegation handle now working on it")),
                        next_check_at=TIME, progress_note=text(1000), research=RESEARCH)),
    "assignment_record": ("write", "Record an executor you started for an open goal, so it is followed up; native is Hermes' own delegation, others come from RULES.md.",
                          obj(["goal_id", "executor", "handle"], goal_id=ID, executor=text(100), handle=text(200, "what starting the executor returned"),
                              expected_end=TIME, note=text(1000))),
    "assignment_update": ("write", "Change an assignment for the user: their answer resumes it (running), or it is stopped, done (conclusion and evidence) or failed (conclusion).",
                          obj(["assignment_id", "state"], assignment_id=ID, state=enum("running", "waiting", "done", "failed", "stalled", "stopped"),
                              conclusion=text(2000), evidence=text(1000), expected_end=TIME)),
    "interest_record": ("write", "Remember a temporary interest (Feed and patrol use it); 14 days unless expires.",
                        obj(["title"], title=text(200), rationale=text(2000), expires=TIME)),
    "idea_add": ("write", "Keep an idea for later; 14 days unless expires.",
                 obj(["title"], title=text(200), rationale=text(2000), goal_id=ID, expires=TIME,
                     sources={"type": "array", "items": text(1000), "maxItems": 20})),
    "preferences": ("write", "Change proactive preferences; pause_jobs=true pauses every Muse job (after installation_prepare and the user's confirmation); reset_learning=true clears learned notice-rating history.",
                    obj([], start_hour=count(0, 23), end_hour=count(0, 24), start_minute=QUARTER, end_minute=QUARTER, ordinary_per_day=nullable(count(0, 50)),
                        time_sensitive_per_day=nullable(count(0, 50)),
                        urgent_per_day={**count(0, 50), "description": "urgent notices that may skip quiet hours per day; more are sent as time_sensitive"},
                        daily_max=nullable({**count(0, 50), "description": "notices Muse raises on its own per day; reminders, dates, the brief and health do not count; null or 0 is no limit"}),
                        min_gap_minutes={**count(0, 1440), "description": "minutes between messages with such notices; 0 is no gap"},
                        bundle_max={**count(1, 5), "description": "such notices in one message"},
                        topic_pause_after={**count(0, 10), "description": "ignored notices on one topic that pause it; 0 never pauses for this"},
                        topic_pause_days={**count(8, 90), "description": "days such a pause lasts (a delivered topic already rests 7); not_useful and stop still pause for 30 days"},
                        blocked_topics={"type": "array", "items": text(100), "maxItems": 50},
                        brief={**BOOL, "description": "the old name of briefing (the Dashboard still writes it): same switch"},
                        briefing={**BOOL, "description": "true turns on the Briefing: one message a day at the morning time (the code part: goals, questions, follow-ups, assignments) and, with briefing_live, what your live sources add; nothing is sent when nothing needs you, unless briefing_all_clear"},
                        briefing_time=nullable({"type": "string", "description": "HH:MM profile time of the morning Briefing inside the waking hours; null sends it once the waking hours have opened and there is something to say"}),
                        briefing_midday=nullable({"type": "string", "description": "HH:MM profile time of a midday Briefing, sent only when something is due within 4 hours or changed since the last one; null is off"}),
                        briefing_evening=nullable({"type": "string", "description": "HH:MM profile time of an evening Briefing about tomorrow; null is off"}),
                        briefing_days={**enum("daily", "weekdays"), "description": "the days a Briefing is sent; the evening one is for the next such day"},
                        briefing_live={**BOOL, "description": "true lets the check-in job read your live sources first and add what it found to the Briefing (one model run per Briefing); false keeps every Briefing code-only, with no model run"},
                        briefing_all_clear={**BOOL, "description": "true also sends a short note when nothing needs you; false keeps quiet days silent"},
                        work_days={"type": "array", "items": count(0, 6), "minItems": 1, "maxItems": 7, "uniqueItems": True, "description": "which days you work, 0-6 with Monday 0 (default [0, 1, 2, 3, 4], Monday to Friday; [6, 0, 1, 2, 3] is Sunday to Thursday); weekdays Briefings and repeats use only these days and keep-in-touch offers land on the others"},
                        clock=nullable({**enum("24h", "12h"), "description": "how Muse writes a time of day to you: 24h is 18:30, 12h is 6:30 PM; null (default) keeps each message in its usual style, mixed"}),
                        briefing_weekly=nullable({**count(0, 6), "description": "weekday 0-6 (Monday is 0) for the weekly plan; null is off"}),
                        checks={"type": "array", "maxItems": fence_rules.MAX_CHECKS, "description": "things the patrol reads on a schedule and compares with a limit (disk use, backup age); the patrol runs the read named by how, which must be one it is already allowed (a built-in, or a command or tool added in the Dashboard), and a reading past above or below reaches you as a notice; Muse never fixes anything",
                                "items": obj(["name", "how"], name=text(40, "a-z 0-9 -"), how=text(128, "the name of a read the patrol may use"), hint=text(200, "what to read, e.g. percent used on /"),
                                              every_hours=count(1, 168), above=nullable({"type": "number"}), below=nullable({"type": "number"}))},
                        calendar_guard={**BOOL, "description": "true adds a Calendar line to the evening Briefing (the morning one without an evening slot) naming tomorrow's overlapping meetings, long runs without a break and an important meeting with under 15 minutes to prepare; suggestions only, nothing in your calendar is changed (needs a calendar source)"},
                        meeting_prep={**BOOL, "description": "true lets the patrol prepare a short file shortly before an important meeting (needs a calendar source; sent as one notice)"},
                        meeting_capture={**BOOL, "description": "true asks one short question after an important or prepared meeting, an in-person event or a trip's return (All good, Need a follow-up, Not now buttons); Need a follow-up sets a reminder for tomorrow"},
                        reply_debt={**BOOL, "description": "true lists mail threads where you owe a reply, or are owed one, for 3 or more days in the daily brief and weekly report (never one notice per thread)"},
                        runway={**BOOL, "description": "true sends one nudge 7 days and one 2 days before an open goal's deadline or a dated commitment"},
                        interactive={**BOOL, "description": "true (default) prepares due reminders, open loops and dates with one read-only check before they go, and lets a reply to a delivery in a messaging chat continue as a conversation; false sends the plain text as before"},
                        keep_in_touch={**BOOL, "description": "true nudges you at most once a day about a person page with a Cadence: line you have not mentioned for longer than that, or someone you usually mention and have not for much longer (their rhythm is learned from your messages; buttons offer a reminder)"},
                        decision_review={**BOOL, "description": "true asks at most once a day whether a decision in DECISIONS.md with a Review: date (or written after this was turned on) still holds"},
                        renewals={**BOOL, "description": "true lets the patrol note trial ends, renewals and expiries from your mail and reminds you before them; Muse never changes a subscription"},
                        subscriptions={**BOOL, "description": "true (default) lets Muse offer to track a subscription you mention, remind you before each one renews (7 days and 1 day by default) and add a Renewals line to the morning Briefing; false silences all of it; Muse never pays, cancels or changes a plan"},
                        routines={**BOOL, "description": "true (default) lets Muse notice a reminder you keep setting by hand at a regular rhythm, or date-only reminders you keep moving to the same hour, and offer once (at most one offer a week) to make it repeat or to use that hour; two no's pause offers for 30 days; false stops them. Needs proactive. Nothing changes until you say yes"},
                        subscription_discovery={**BOOL, "description": "true (default) lets the patrol spot a new subscription in a charge, receipt or renewal mail and ask once whether to track it, with the price the mail shows for you to confirm; needs subscriptions; false stops it; Muse never pays, cancels, replies or marks mail read"},
                        logo_fetch={**BOOL, "description": "true (default) fetches the icon of a subscription Muse has no bundled logo for from that service's own website (a network call, a few a day, kept on this device); false shows letter tiles; each of those websites sees a request from this device"},
                        subscription_currency={"type": "string", "maxLength": 3, "description": "3-letter ISO code (default USD) used when a subscription is added without a currency"},
                        travel={**BOOL, "description": "true lets the patrol note departures, check-ins and returns from your travel mail and reminds you before them"},
                        fence_hq={**BOOL, "description": "true lets Muse job runs use the Hermes HQ app's read-only device tools (location, calendar, reminders, alarms, health summary, photo search, music now, contacts, motion); false (default) refuses them. Chat may only turn it off; turning it on is done in the Dashboard"},
                        drafts={**BOOL, "description": "true lets the patrol attach a ready-to-send reply draft to a notice; nothing is sent until you say send in your own chat turn"},
                        timed_reminders_quiet_hours={**BOOL, "description": "true (default) sends a reminder you gave an exact time at that time, even in quiet hours (a trip's departure and check-in-opens reminders count as timed); false makes every reminder wait for the waking window"},
                        recheck={**enum("off", "shadow", "on"), "description": "a second check of the notices Muse wrote before they are sent: shadow only logs what it would do"},
                        shadow={**BOOL, "description": "true runs the notices Muse raises on its own without sending them; the count of what it withheld is an upper bound on what it would send (cooldowns, budgets and bundles are not applied). Reminders, dates, health and work you asked for still arrive"},
                        proactive={**BOOL, "description": "false stops the notices Muse raises on its own; reminders, dates, health and work you asked for still arrive"},
                        editions={**BOOL, "description": "true delivers the notices Muse raises on its own in morning, afternoon and evening windows instead of as they come"},
                        edition_editor={**enum("off", "shadow", "on"), "description": "with editions, a model may drop, order or shorten what a window holds, never add to it; shadow only records what it would do"},
                        lookback={**BOOL, "description": "true lets the patrol review a private conversation 30 minutes after it goes quiet and raise something you have not handled"},
                        ingest={**BOOL, "description": "true lets the patrol take webhook deliveries instead of an agent turn each (every webhook route without skills that would start one); applies after a plugin or gateway reload"},
                        fence={**BOOL, "description": "true (default) keeps Muse's own job runs read-only; false runs them unfenced (their own toolsets still apply). Chat may only turn it on; turning it off is done in the Dashboard"},
                        fence_allow=nullable({"type": "array", "items": enum(*fence.NAMES), "maxItems": len(fence.NAMES), "description": "the built-in read commands, phone and HQ device read tools Muse job runs may use; a list keeps only those, [] none, null all"}),
                        fence_jobs={"type": "object", "description": "built-in command or tool name -> the jobs that may run it (default patrol, watch and checkin)"},
                        fence_commands={"type": "array", "maxItems": fence_rules.MAX_ENTRIES, "description": "read commands the user adds for job runs (they run unattended on mail and web content): one exact start of a command, positionals, declared flags; names unique; a shell, inline code or a write verb is refused",
                                        "items": obj(["name", "program"], name=text(64, "a-z 0-9 _ . -"), program={"type": "array", "maxItems": fence_rules.MAX_WORDS, "items": text(200), "description": "the command's words, e.g. [\"himalaya\",\"envelope\",\"list\"]; first word a program name or absolute path"},
                                                     min_args=count(0, 20), max_args=count(0, 20),
                                                     flags={"type": "object", "description": "flag -> none, number or text, e.g. {\"--page-size\": \"number\"}"},
                                                     required_flags={"type": "array", "maxItems": 20, "items": text(64)},
                                                     jobs={"type": "array", "items": enum(*fence_rules.JOBS), "description": "default patrol, watch and checkin"}, enabled=BOOL)},
                        fence_tools={"type": "array", "maxItems": fence_rules.MAX_ENTRIES, "description": "read-only tools the user adds for job runs by exact name (they run unattended on mail and web content); names unique; a name with a write word or of a refused family (shell, code, files, memory, cron, delegation, browser, web, Muse) is refused; a name with message, todo, connection or connector in it must also contain a read word (list, get, search...) and no action word (invoke, respond, done, close...)",
                                     "items": obj(["name"], name=text(128, "letters, digits, _ . : -"), jobs={"type": "array", "items": enum(*fence_rules.JOBS), "description": "default patrol, watch and checkin"},
                                                  args={"type": "object", "description": f"argument values every call must carry exactly, e.g. {{\"notify_when_ready\": false}} (at most {fence_rules.MAX_TOOL_ARGS}; text, number, true, false or null); a call without them is refused. Chat can add requirements but not remove them"})},
                        fence_web_jobs={"type": "array", "items": enum(*fence_rules.JOBS), "maxItems": len(fence_rules.JOBS), "description": "the jobs that may use the web tools (default research, feed, patrol, watch, checkin)"},
                        usage_probe={**BOOL, "description": "true reads the model provider's own account usage (a network call, at most once in 6 hours, after a Muse job run)"},
                        background_model=nullable(text(200, "Background model: the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model.")),
                        background_provider=nullable(text(200, "The provider of the background model, as Hermes names it (for example openrouter); empty uses your main provider. Only used together with a background model.")),
                        token_daily_max=nullable({**count(0, 10_000_000), "description": "tokens Muse's own job runs may use a day; once reached no new job run wakes the model until local midnight, except intake and the weekly report; reminders and delivery still run; null or 0 is no limit"}),
                        native_ui={**BOOL, "description": "true posts notices as cards in Bot Chat from the gateway, for Hermes Desktop or another client that draws cards (needs the conversation.cards grant; no effect on a messaging platform route); text delivery takes over whenever that cannot work"},
                        deliver=nullable(text(200, "route of the muse-deliver job (notices), e.g. bot-chat or telegram; applied from its next run, null keeps the job's route")),
                        goal_dormant_days=nullable(count(1, 365)), goal_fade_days=nullable(count(1, 365)),
                        fade_question=nullable(text(500, "dormancy question in the user's language with {title}, {days}, {date}")),
                        weather_context={**BOOL, "description": "allow weather checks for known plans (uses the user's location)"},
                        notes=text(8000, "free-text body of PROACTIVE_PREFERENCES.md: coverage scope, topics to avoid, Feed brief"),
                        pause_jobs=BOOL,
                        reset_learning=BOOL)),
    "feedback": ("write", "The user's reaction to a notice, interest, idea, commitment, annual date, review finding, workflow opportunity, suggestion or open loop; for an open loop useful means it is done and stop drops it; stop ends an interest/idea, drops a commitment or removes an annual date and withdraws an unsent notice; useful accepts an opportunity or a suggestion (creating its commitment or goal) and not_useful or stop dismisses either; answered records their answer to a sent question, or picks one of a notice\'s offers by choice (its exact label), which makes or moves that reminder; Not now settles the rest; on a notice with a card, start returns what to prepare (once; prepare only), hide drops it, undo takes a hide back within 10 minutes, and send or edit act on a draft card (send releases the exact draft once, for the user's own agent turn to send); useful or stop on a meeting marks it important or not; kind=review (id: a decision review's ref, decision:<hash>) with useful = still right, not_useful = revisit it in 30 days, stop = stop asking; kind=dated (a trip or renewal found in mail) with useful = handled, not_useful or stop = not relevant; kind=focus (id: a candidate of this week's plan) with useful or stop adds it to or takes it off the week's focus (at most 3); kind=promise (id: the notice that asks, or the promise itself) with useful = do it now (the promise is kept; then do it, read-only or as a draft) and stop = drop it.",
                 obj(["kind", "id", "value"], kind=enum("notice", "interest", "idea", "commitment", "annual_date", "finding", "opportunity", "suggestion", "open_loop", "meeting", "review", "dated", "focus", "promise"), id=ID,
                     value=enum("useful", "not_useful", "stop", "answered", "start", "hide", "undo", "send", "edit"), note=text(500),
                     choice=text(200, "answered: the option the user chose; one of the notice's options when it listed them"))),
    "commitment_update": ("write", "Change an open commitment for the user: done or dropped, or move its due time or wording, or set what to prepare and how it repeats. due_at is ISO 8601 (no offset: profile time); a new due_at clears the old reminder and withdraws its unsent notice. On a repeating one, done schedules the next occurrence, dropped ends the series, and due_at alone moves only this occurrence. prepare must be the user's own words (empty clears it); repeat none ends a repeat. A past or over-a-year due_at is refused: ask the user. Tell the user the result's `confirm` line, never an id.",
                          obj(["id"], id=ID, state=enum("done", "dropped"), due_at=TIME, what=text(commitments.WHAT_MAX),
                              prepare=text(commitments.PREPARE_MAX), repeat=enum(*commitments.REPEATS, "none"),
                              every_days=count(*commitments.EVERY_DAYS), output=enum(*commitments.OUTPUTS),
                              quote=text(commitments.QUOTE_MAX, "with repeat: the user's own words from their current message"))),
    "commitment_create": ("write", "Create a reminder or commitment from what the user said in their current message, e.g. after they answered a reminder offer or asked to be reminded. what is a short subject in your own words (e.g. 'Call the bank; pay the rent'), never the user's request sentence and never their answer; quote keeps their words. A date with no time is date-only: give the date without a time. quote and prepare must be the user's own words from that message (after an image offer with no typed words, quote may be 'image'; it is not stored); the id is returned. due_at in the past or over a year ahead is refused: ask the user. The same reminder at the same time returns result duplicate with duplicate_of instead of a second one. Tell the user the result's `confirm` line, never an id. Optional prepare is an instruction to carry out when it is due (needs due_at), repeat makes it a series.",
                          obj(["what", "quote"], what=text(commitments.WHAT_MAX), quote=text(commitments.QUOTE_MAX, "the user's own words from their current message"),
                              due_at=TIME, kind=enum(*commitments.KINDS), prepare=text(commitments.PREPARE_MAX),
                              repeat=enum(*commitments.REPEATS), every_days=count(*commitments.EVERY_DAYS), output=enum(*commitments.OUTPUTS))),
    "subscription_create": ("write", "Save a subscription the user told you in their current message (never one read from mail or a web page; quote must be their own words and hold the price; for an image they sent, preview every item read first, ask once with buttons, then quote may be exactly 'image' for the confirmed items only, the price and dates being what you read and they confirmed): Muse works out every renewal from it, and totals, next renewal and reminders come from code. amount is decimal text in the currency (12.99), no float; currency defaults to the profile's. If the currency, interval or date is unclear ask one short question first; if you inferred anything, repeat the exact record to the user before saving. The id and next renewal are returned.",
                             obj(["name", "amount", "interval_count", "interval_unit", "next_date", "quote"], quote=QUOTE, preview={**BOOL, "description": "true with quote 'image': save nothing, add this item to the offer for the image the user sent; call it once per item read, then ask ONE question listing the returned lines (several: Add all, Pick some, None; one: Yes, No) and save only the confirmed ones with quote 'image'"}, **SUBSCRIPTION)),
    "subscription_update": ("write", "Change a subscription for the user: any of the create fields, or state alone (active, paused or cancelled; active moves a passed renewal date forward). Forget it with forget. Same rules as subscription_create.",
                            obj(["id"], id=ID, state=enum(*subscriptions.STATES), quote={**QUOTE, "description": "needed with amount: " + QUOTE["description"]}, **SUBSCRIPTION)),
    "forget": ("write", "Delete what the user asked Muse to forget; content kinds need expected_revision.",
               obj(["kind", "id"], kind=enum(*FORGETTABLE), id=ID, expected_revision=text(80))),
    "watch_create": ("write", "Watch something for an open goal on a schedule; the run reports only when the stop condition is met or something changed.",
                     obj(["goal_id", "schedule", "prompt", "stop_condition"], goal_id=ID,
                         schedule=text(100, "Hermes cron schedule, e.g. every 2h or 0 9 * * *"),
                         prompt=text(4000, "what to check and how"), stop_condition=text(1000), expires=TIME)),
    "watch_stop": ("write", "Stop a watch.", obj(["watch_id"], watch_id=ID)),
    "feed_update": ("write", "Feedback on, pin, unpin or delete a Feed article.",
                    obj(["id", "change"], id=ID, change=enum("feedback", "pin", "unpin", "delete"), feedback=text(1000))),
    "content_write": ("write", "Write a note, person/group page, dream, alignment, TOOLS.md, AGENTS.md, RULES.md, DECISIONS.md or goal file; read it first for its revision ('absent' when new).",
                      obj(["kind", "id", "body", "expected_revision"], kind=enum(*WRITABLE), id=text(200),
                          body=text(60000), expected_revision=text(80))),
    "read": ("read", "Read Muse state: one entity or file by id, or a list (query filters, newest first). kind=trace follows a notice or packet item back to its packet, rule annotation, result and live notice (by id, or packet_id with ref). Text pages at 12k characters: pass next_offset as offset. kind=status gives health and counts.",
             obj(["kind"], kind=enum("status", "trace", *ENTITY_KINDS, *CONTENT), id=text(200), query=text(200),
                 limit=count(1, 100), offset=count(0, 10 ** 7),
                 packet_id=text(200, "trace: the packet holding the item"), ref=text(200, "trace: an item ref from that packet"))),
    "calendar_view": ("read", "Without window: the window for mode. With that window unchanged plus sources: the merged schedule.",
                      obj([], mode=enum("rolling", "month"), window={"type": "object", "description": "returned by calendar_view"},
                          sources={"type": "array", "items": {"type": "object"}, "description": "see the calendar reference"},
                          discovery_complete=BOOL)),
    "installation_prepare": ("read", "Read-only plan for disabling or removing Muse: owned jobs and the confirmed steps.",
                             obj(["operation"], operation=enum("disable", "remove"))),
}
# The writes a turn Hermes injected (caller `automation`: a finished background process, a delegation result) may make: the
# assistant's own follow-up of a goal and its executor. Each predicate refuses the part only the user decides. Reads are
# always allowed; every other write waits for the user's own turn (goals are accepted, set and forgotten by the user).
AUTOMATION = {
    "goal_update": lambda d: d.get("status") != "cancelled" and "research" not in d,  # cancelling and research are the user's decisions
    "assignment_record": lambda d: True,
    "assignment_update": lambda d: d.get("state") != "running",   # running resumes it with the user's answer
}
# Structured preferences the Dashboard may edit and write through PUT /preferences. Only the free-text `notes` body and the
# actions `pause_jobs` and `reset_learning` stay chat-only: they are not stored header fields.
PREFERENCES_UI = ("keep_in_touch", "decision_review", "renewals", "subscriptions", "subscription_discovery", "logo_fetch", "routines", "subscription_currency", "travel", "interactive", "native_ui", "proactive", "weather_context", "shadow", "editions", "edition_editor", "recheck", "lookback", "ingest", "usage_probe", "deliver", "goal_dormant_days", "goal_fade_days", "fade_question", "fence_hq", "background_model", "background_provider", "token_daily_max", "brief", "briefing", "briefing_time", "briefing_midday", "briefing_evening", "briefing_days", "work_days", "clock", "briefing_live", "briefing_all_clear", "briefing_weekly", "calendar_guard", "checks", "meeting_prep", "meeting_capture", "reply_debt", "runway", "drafts", "timed_reminders_quiet_hours", "start_hour", "end_hour", "start_minute", "end_minute", "ordinary_per_day", "time_sensitive_per_day", "urgent_per_day",
                  "daily_max", "min_gap_minutes", "bundle_max", "topic_pause_after", "topic_pause_days", "blocked_topics",
                  "fence", "fence_allow", "fence_jobs", "fence_commands", "fence_tools", "fence_web_jobs")


# Optional extra fields of an observed item; kept only when context.capture lists them (packets.observe).
EVENT = obj(["id", "start", "end"], id=text(200, "stable event id, without revision"), start={"type": "number", "description": "epoch seconds"},
            end={"type": "number", "description": "epoch seconds"}, attendees=count(0, 500),
            external=count(0, 500), response=enum(*packets.EVENT_RESPONSES),
            recurring={**BOOL, "description": "true for one occurrence of a repeating series"},
            in_person={**BOOL, "description": "true when it is at a physical place away from the user's home (not a call or video link); never write the place"})
EVENT["description"] = "a calendar event: external counts attendees outside the user's own domain or organisation, as you judge"
REPLY = obj(["thread", "owed_by", "last_at"], thread=text(200, "stable thread id"), owed_by=enum(*packets.REPLY_OWED),
            last_at={"type": "number", "description": "epoch seconds of the last message"}, name=text(80, "the other party's display name"),
            **{"with": {"type": "array", "maxItems": packets.REPLY_WITH_MAX, "items": text(packets.ADDRESS_MAX, "an address a reply would go to, no spaces")}})
REPLY["description"] = "a mail or chat thread: owed_by says who owes the next message"
DATED = obj(["type", "at"], type=enum(*dated.ALL), at={"type": "number", "description": "epoch seconds of the moment or day it happens, within a year"},
            ends={"type": "number", "description": "epoch seconds it ends (a trip's return), not before at"})
DATED["description"] = ("a trip leg, a trial end, a renewal or an expiry named in a mail or message, from the type list only; dates only: never an amount, "
                        "card number, booking code or address")
SUBSCRIPTION_HINT = obj(["name", "interval_count", "interval_unit"], name=text(subscriptions.NAME_MAX, "the service as the mail names it, without an amount or code"),
                        interval_count=count(1, 60), interval_unit=enum(*subscriptions.UNITS),
                        on={"type": "number", "description": "epoch seconds of the charge or renewal date the mail states; omit to use the mail's own time"},
                        amount=text(20, "the price the mail shows, decimal text (17.99), only when it is plain; the user confirms it"),
                        currency=text(3, "3-letter ISO code of that price"))
SUBSCRIPTION_HINT["description"] = ("only on a charge, receipt or renewal mail from a service the user pays for: the service, how often it bills and, "
                                    "if plain, its price; never a card number, code or address")

JOB_ACTIONS = {
    "read": ("read", "Original text of an intake or nightly review item beyond its excerpt (12k per call, 24k per item). "
                     "Only those items have it; every other packet, its context and its items are complete in Script Output.",
             obj(["packet_id", "ref"], packet_id=ID, ref=text(200), offset=count(0, 10 ** 7))),
    "observe": ("write", "Record one source check of a patrol packet with the items seen (upstream IDs as the source gives them).",
                obj(["packet_id", "source_id", "items"], packet_id=ID,
                    source_id=text(64, "<kind>:<account>, e.g. mail:work, calendar:home"),
                    items={"type": "array", "maxItems": packets.OBSERVE_MAX, "items": obj(
                        ["title"], upstream_id=text(500, "message-id, event id+revision, reminder id or URL"),
                        title=text(300), ts={"type": "number", "description": "epoch seconds"}, url=text(1000),
                        event=EVENT, reply=REPLY, dated=DATED, subscription=SUBSCRIPTION_HINT)},
                    measure={**obj([], value=nullable({"type": "number", "description": "the number read, null when there is only text"}),
                                     text=text(200, "what was read, short (e.g. 84% used)")),
                             "description": "only for a context.checks_due source (check:<name>); ignored on any other source"},
                    limitation_code=text(64, "a stable code when the source could only be read partly"),
                    error=text(300, "the source could not be read; start with rate_limit: when the provider throttles you"))),
    "submit": ("write", "Results for packet items, one per item; the packet's schema lists the shapes. Idempotent per item.",
               obj(["packet_id", "results"], packet_id=ID,
                   results={"type": "array", "maxItems": 100,
                            "items": {"anyOf": [{**s, "title": name} for name, s in packets.SCHEMAS.items()]}})),
}
TOOLS = {"muse_manage": MAIN, "muse_job": JOB_ACTIONS}
DESCRIPTIONS = {
    "muse_manage": "Hermes Muse: goals, interests, ideas, preferences, watches, Feed, notes and calendar for the user "
                   "of this private conversation. Arguments go inside data. Muse fills IDs, keys and next checks; only "
                   "content_write and content forget take an expected_revision (from read).",
    "muse_job": "Hermes Muse job runs only: read, observe and submit against the packet in this run's Script Output. "
                "Arguments go inside data; refs come from the packet.",
}


def union_data(actions):
    """`data` for the provider: every field name any action takes. A field with one schema wherever it appears keeps it
    (nested shapes stay visible); a field that differs per action gets only a description, so this union never raises an
    error of its own and the if/then below names the failing field."""
    seen = {}
    for name, (_, _, schema) in actions.items():
        for field, sub in schema.get("properties", {}).items():
            seen.setdefault(field, []).append((name, sub))
    props = {}
    for field, uses in seen.items():
        if all(sub == uses[0][1] for _, sub in uses):
            props[field] = uses[0][1]
        else:
            note = next((sub["description"] for _, sub in uses if "description" in sub), "")
            props[field] = {"description": f"{note} (used by {', '.join(n for n, _ in uses)})".strip()}
    return {"type": "object", "properties": props}


def tool_schema(tool):
    """Each action's `data` schema sits in a top-level if/then on `action`: Hermes's local validator then names the
    failing field (data.kind is not one of ...) where an anyOf on `data` only said "not valid under any of the given
    schemas". Hermes drops top-level allOf before sending to a provider, so `data` itself carries the union of fields."""
    actions = TOOLS[tool]
    lines = []
    for name, (_, summary, sc) in actions.items():
        required = sc.get("required", [])
        optional = [f for f in sc.get("properties", {}) if f not in required]
        fields = "; ".join(x for x in (", ".join(required), f"optional: {', '.join(optional)}" if optional else "") if x)
        lines.append(f"{name}{f' (data: {fields})' if fields else ''}: {summary}")
    return {"name": tool, "description": DESCRIPTIONS[tool] + "\n" + "\n".join(lines), "parameters": {
        "type": "object", "required": ["action", "data"], "properties": {
            "action": {"type": "string", "enum": list(actions)}, "data": union_data(actions)},
        "allOf": [{"if": {"properties": {"action": {"const": name}}, "required": ["action"]},
                   "then": {"properties": {"data": {**schema, "title": name}}}}
                  for name, (_, _, schema) in actions.items()]}}


# -- validation: the subset of JSON Schema the table uses ------------------------------------------
def fits(kind, value):
    return {"integer": type(value) is int, "number": type(value) in (int, float), "boolean": type(value) is bool,
            "string": isinstance(value, str), "array": isinstance(value, list), "object": isinstance(value, dict),
            "null": value is None}[kind]


def check(schema, value, path):
    """Raise DomainError naming the field and what it must be; nothing else is coerced or guessed."""
    if "anyOf" in schema:  # the branch whose required fields are present reports its error
        branches = sorted(schema["anyOf"], key=lambda b: -sum(f in value for f in b.get("required", ()))
                          if isinstance(value, dict) else 0)
        errors = []
        for branch in branches:
            try:
                return check(branch, value, path)
            except DomainError as exc:
                errors.append(exc)
        raise errors[0]
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds] if kinds else []
    if kinds and not any(fits(k, value) for k in kinds):
        raise bad(path, f"must be {' or '.join(kinds)}, got {type(value).__name__}")
    if value is None:
        return
    if "enum" in schema and value not in schema["enum"]:
        near = difflib.get_close_matches(str(value), [str(e) for e in schema["enum"]], 1)
        raise bad(path, f"{json.dumps(value, ensure_ascii=False)[:80]} is not valid; use one of: {', '.join(map(str, schema['enum']))}"
                  + (f" (did you mean {near[0]}?)" if near else ""))
    if isinstance(value, str) and len(value) > schema.get("maxLength", len(value)):
        raise bad(path, f"is {len(value)} characters; at most {schema['maxLength']}")
    if type(value) in (int, float) and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise bad(path, f"must be between {schema.get('minimum')} and {schema.get('maximum')}")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            raise bad(path, f"must have {schema.get('minItems', 0)}–{schema.get('maxItems')} items")
        for i, item in enumerate(value):
            check(schema.get("items", {}), item, f"{path}[{i}]")
    if isinstance(value, dict) and "properties" in schema:
        missing = [f for f in schema.get("required", ()) if value.get(f) in (None, "")]
        if missing:
            raise bad(f"{path}.{missing[0]}", "is required" + (f" ({schema['title']})" if "title" in schema else ""))
        extra = sorted(set(value) - set(schema["properties"]))
        if extra and schema.get("additionalProperties") is False:
            raise bad(f"{path}.{extra[0]}", f"is not a field here; fields: {', '.join(schema['properties'])}")
        for name, sub in schema["properties"].items():
            if name in value:
                check(sub, value[name], f"{path}.{name}")


def retry(code, message, field=None):
    """A weak model retries a refused call blindly; say once what to do."""
    if code != "invalid_argument":
        return message
    return f"{message.rstrip('.')}. Fix {'that field' if field else 'the problem above'} and retry once, or answer the user without Muse."


def bad(path, problem):
    return DomainError("invalid_argument", f"{path} {problem}", field=path)


def check_fade_question(text):
    if text:
        try:
            text.format(title="t", days=7, date="2026-01-01")
        except (KeyError, IndexError, ValueError, AttributeError, TypeError) as exc:
            raise ValueError(f"fade_question may use only {{title}}, {{days}} and {{date}}: {exc}") from None


def preferences_fields():
    """UI-editable preference field schemas, taken verbatim from MAIN so there is no second field table."""
    return {name: MAIN["preferences"][2]["properties"][name] for name in PREFERENCES_UI}


def check_preferences_changes(changes):
    """Validate a structured preferences write against the table; chat-only and unknown fields are refused."""
    if not isinstance(changes, dict) or not changes:
        raise DomainError("invalid_argument", "preferences changes must be a non-empty object", field="body")
    fields = preferences_fields()
    allowed = MAIN["preferences"][2]["properties"]
    valid = {}
    for key, value in changes.items():
        if key in fields:
            try:
                check(fields[key], value, key)
            except DomainError as exc:
                details = {k: v for k, v in exc.details.items() if k != "field"}
                raise DomainError(exc.code, str(exc), field=key, **details) from None
        elif key in allowed:
            raise DomainError("invalid_argument", f"{key} can be changed only in chat", field=key)
        else:
            raise DomainError("invalid_argument", f"{key} is not a field here; fields: {', '.join(PREFERENCES_UI)}", field=key)
        valid[key] = value
    try:
        check_fade_question(valid.get("fade_question"))
    except ValueError as exc:
        raise DomainError("invalid_argument", str(exc), field="fade_question") from None
    wrong = fence_rules.problem(valid, fence.BUILTINS, tuple(fence.HQ)) or fence_rules.checks_problem(valid)
    if wrong:
        raise DomainError("invalid_argument", f"{wrong[0]} {wrong[1]}", field=wrong[0])
    return valid


def day_of(name, shape):
    """A note or dream date (a trailing .md is the file name, not part of the id); a wrong one names the field."""
    try:
        return datetime.strptime(name.removesuffix(".md"), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise bad("data.id", f"must be {shape}, got {name[:80]!r}") from None


def content_path(kind, key):
    key = str(key)
    if kind == "note":
        category, _, name = key.partition(":")
        name = name.removesuffix(".md")
        if category == "daily":
            return f"memory/{day_of(name, 'daily:YYYY-MM-DD')}.md"
        if category in ("person", "group") and name and name.upper() != "INDEX":
            return f"memory/{'people' if category == 'person' else 'groups'}/{name}.md"
        raise bad("data.id", "must be daily:YYYY-MM-DD, person:<name> or group:<name> for kind=note")
    if kind == "dream":
        return f"dreams/{day_of(key, 'YYYY-MM-DD')}.md"
    if kind == "artifact":
        if not notifier.ARTIFACT_NAME.fullmatch(f"{key}.md"):
            raise ValueError("artifact id must be the 16-character name from the notice's File: line")
        return f"artifacts/{key}.md"
    if kind == "goal_file":
        goal, _, name = key.partition("/")
        if not goal or not name.endswith(".md") or "/" in name:
            raise ValueError("goal_file id must be <goal id>/<name>.md")
        return f"{goals.ROOT}/{goal}/files/{name}"
    return {"alignment": "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md", "tools_note": "TOOLS.md",
            "working_lessons": "AGENTS.md", "preferences": "PROACTIVE_PREFERENCES.md", "rules": rules.REL,
            "decisions": "DECISIONS.md"}[kind]


def page(field, text, offset):
    """At most READ_MAX characters of `text` from `offset`, with next_offset while more remains."""
    part = text[offset:offset + READ_MAX]
    return {field: part, **({"next_offset": offset + len(part)} if offset + len(part) < len(text) else {})}


def row(e):
    p = e["payload"]
    label = p.get("title") or p.get("label") or p.get("text") or p.get("message") or p.get("reason") or p.get("excerpt") or p.get("handle") or p.get("what") or ""
    if e["kind"] == "claim":
        stated = p.get("source_type") == "user_stated"
        label = " ".join(filter(None, (not stated and f"[{p.get('source_type')}]", p.get("subject"), p.get("predicate"),
                                       p.get("value"))))
    if e["kind"] == "subscription":
        label = p.get("name")
    return {"id": e["id"], "state": e["state"], "title": str(label)[:200], "updated": e["updated"],
            **({"deadline": e["deadline"]} if e["deadline"] else {})}


REMAINS = ("Messages already delivered to a chat, the original conversation, and anything written from it elsewhere "
           "(such as a goal, a note or a reminder you accepted) are not removed. A follow-up reminder you renamed after an event question stays.")


class Surface:
    def __init__(self, kernel):
        self.k = kernel
        self.files = Files(kernel.home)

    def now(self):
        return self.k.clock()

    def time(self, value):
        if value is None:
            return None
        try:
            at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"{value!r} is not an ISO 8601 time, for example 2026-12-27T09:00 (profile time)") from None
        return (at if at.tzinfo else at.replace(tzinfo=self.k.tz())).timestamp()

    def lock(self):
        return file_lock(self.k.home / "muse" / "mutations.lock")

    # -- entry -------------------------------------------------------------------------------------
    def handle(self, tool, args, caller):
        """{ok, result} or {ok: false, code, error[, field]}; `caller` is {kind: HostAdapter.caller(), session_id}.
        Any cron run (a Muse job or the user's own) may read, view the calendar and write notes/dreams/alignment;
        muse_job additionally needs a packet id of that run."""
        try:
            actions = TOOLS[tool]
            given = args.get("action") if isinstance(args, dict) else None
            if not isinstance(given, str) or given not in actions:  # a list or object is unhashable: never `in` the dict
                near = difflib.get_close_matches(str(given or ""), list(actions), 1)
                raise bad("action", f"{json.dumps(given)[:80]} is not valid; use one of: {', '.join(actions)}"
                          + (f" (did you mean {near[0]}?)" if near else ""))
            action, data = args["action"], args.get("data", {})
            schema = actions[action][2]
            check({**schema, "title": action}, data, "data")
            self.authorize(tool, action, data, caller)
            marker = install.migrating(self.k.home)
            if marker and not marker.get("error"):  # an install still running may be migrating the Store
                raise DomainError("host_unavailable", "Muse is installing or upgrading; try again in a minute")
            return {"ok": True, "result": clean(getattr(self, f"{tool}_{action}")(dict(data), caller))}
        except DomainError as exc:
            return {"ok": False, "code": exc.code, "error": retry(exc.code, str(exc), exc.details.get("field")), **exc.details}
        except PermissionError as exc:
            return {"ok": False, "code": "permission_denied", "error": str(exc)}
        except KeyError as exc:
            return {"ok": False, "code": "not_found", "error": str(exc.args[0] if exc.args else exc)}
        except subscriptions.FieldError as exc:
            return {"ok": False, "code": "invalid_argument", "error": retry("invalid_argument", str(exc), exc.field), "field": f"data.{exc.field}"}
        except ValueError as exc:
            return {"ok": False, "code": "invalid_argument", "error": retry("invalid_argument", str(exc))}

    @staticmethod
    def authorize(tool, action, data, caller):
        kind = caller.get("kind")
        if kind == "group":
            raise PermissionError("Muse is not available in group chats")
        if kind not in ("user", "cron", "child", "automation"):
            raise PermissionError(UNRECOGNIZED)
        if tool == "muse_job":
            if kind != "cron":
                raise PermissionError("muse_job belongs to a Muse job run")
        elif kind == "child":
            if MAIN[action][0] != "read":
                raise PermissionError("a delegated task may only read; changes belong to the parent conversation")
        elif kind == "automation":
            if MAIN[action][0] != "read" and not AUTOMATION.get(action, lambda d: False)(data):
                raise PermissionError(f"this turn answers a job, background process or delegation result, not the user: "
                                      f"{action} with these arguments waits for the user's own turn")
        elif kind == "cron" and action not in ("read", "calendar_view") and not (
                action == "content_write" and data.get("kind") in CRON_CONTENT):
            raise PermissionError("a job run may write only notes, dreams and alignment; it submits results through muse_job")

    # -- muse_manage writes ------------------------------------------------------------------------
    def muse_manage_goal_create(self, d, call):
        if d.get("parent_id") and not goals.read(self.k.home, d["parent_id"]):
            raise KeyError(f"unknown goal {d['parent_id']!r}")
        extra = {"deadline": self.time(d.get("deadline")), "parent_id": d.get("parent_id"), "no_fade": d.get("no_fade")}
        now = self.now()
        if d.get("research") is not None:
            extra["research"] = research.normalize(d["research"], now, self.k.tz())
        return goals.create(self.k, title=d["title"], criteria=d["criteria"], now=now, by="user",
                            session_id=call.get("session_id"), extra={f: v for f, v in extra.items() if v is not None})

    def muse_manage_goal_update(self, d, call):
        slug = d.pop("goal_id")
        for field in ("deadline", "next_check_at"):
            if d.get(field):
                d[field] = self.time(d[field])
        record = goals.update(self.k, slug, d, by="user", now=self.now())
        return {"result": "updated", "goal_id": slug, "status": record.get("status"), "next_check_at": record.get("next_check_at")}

    def muse_manage_assignment_record(self, d, call):
        e = assignments.record(self.k, d["goal_id"], executor=d["executor"], handle=d["handle"], expected_end=d.get("expected_end"),
                               note=d.get("note"), now=self.now())
        return {"result": "existing" if e["existing"] else "recorded", "assignment_id": e["id"], "next_check": e["deadline"]}

    def muse_manage_assignment_update(self, d, call):
        return assignments.report(self.k, self.entity("assignment", d["assignment_id"])["id"], d["state"], conclusion=d.get("conclusion"),
                                  evidence=d.get("evidence"), expected_end=d.get("expected_end"), by="user", now=self.now())

    def remember(self, kind, d, extra):
        return records.remember(self.k, kind, d["title"], rationale=d.get("rationale"), expires=self.time(d.get("expires")),
                                extra=extra, now=self.now())

    def muse_manage_interest_record(self, d, call):
        return self.remember("interest", d, {"session_id": call.get("session_id")})

    def muse_manage_idea_add(self, d, call):
        return self.remember("idea", d, {"goal_id": d.get("goal_id"), "sources": d.get("sources") or [], "origin": "user"})

    def muse_manage_preferences(self, d, call):
        pause = d.pop("pause_jobs", None)
        reset = d.pop("reset_learning", None)
        check_fade_question(d.get("fade_question"))
        wrong = fence_rules.problem(d, fence.BUILTINS, tuple(fence.HQ))
        if wrong:
            raise bad(f"data.{wrong[0]}", wrong[1])
        if widened := fence_rules.widens(fence.settings(self.k.home), d, fence.NAMES):
            raise PermissionError(f"data.{widened}: chat can only narrow background job permissions (turn the fence on, turn "
                                  "entries off, remove them or give fewer jobs); adding or widening them, or turning the fence "
                                  "off, is done in the Dashboard's Manage tab")
        notes = d.pop("notes", None)
        if d or notes is not None:
            with self.lock():
                current = preferences_kernel.snapshot(self.k.home)
                preferences_kernel.update(self.k.home, d, expected_revision=current["revision"], body=notes)
        if reset:
            records.reset_learning(self.k)
        paused = [job_id for job_id in self.k.adapter.cron.jobs() if self.k.adapter.cron.pause(job_id, "paused by the user")] if pause else []
        return {"result": "saved", "changed": sorted(d), **({"learning_reset": True} if reset else {}),
                **({"paused_jobs": paused} if pause else {})}

    def muse_manage_feedback(self, d, call):
        if d["kind"] == "focus":
            return brief.pick(self.k, d["id"], d["value"], self.now())
        if d["kind"] in ("review", "dated", "promise") and d["value"] not in ("useful", "not_useful", "stop"):
            raise bad("data.value", f"must be useful, not_useful or stop for kind={d['kind']}")
        if d["kind"] == "promise":  # one of the assistant's own timed promises (meta, not an entity)
            return promises.respond(self.k, d["id"], d["value"], self.now())
        if d["kind"] == "review":  # a decision review is a row of meta.reviews, not an entity
            return reviews.respond(self.k, d["id"], d["value"], self.now())
        return records.feedback(self.k, self.entity(d["kind"], d["id"]), d["value"], d.get("note"), now=self.now(), choice=d.get("choice"),
                                session_id=(call or {}).get("session_id"))

    def own_turn(self, call, quote, field, anchor=False):
        """Refuse unless `quote` is the user's own words in their live message (never pasted or injected text)."""
        turn = self.k.adapter.sessions.live_turn(call.get("session_id"))
        if turn and turn.get("status") == HOST_ERROR:
            raise DomainError("host_unavailable", "Muse could not read this conversation's latest message; try again")
        if not turn or turn["machinery"]:
            raise PermissionError("this turn is not the user's own message")
        said = commitments.text(quote, field, commitments.QUOTE_MAX, required=True)
        before = companion.offered(self.k, call.get("session_id"), self.now())  # the message a "Want a reminder?" was asked for
        brief = anchor and not before and companion.briefing_anchor(self.k, call.get("session_id"), self.now())
        if brief and not intake.own_words(turn["text"], said):  # accepting an offer of a delivered Briefing: a bare yes or the choice label picked; no quote is kept
            return {**turn, "ref": f"{brief['origin'].replace('_', '')}-{brief['notice'].split(':')[-1]}-{brief['n']}", "quote": None, "briefing": brief["notice"], "origin": brief["origin"]}
        if anchor and commitments.bare(said):  # a bare "Yes" is no quote: the row anchors to the offered message, else to this turn
            return {**(before or turn), "quote": None}
        if intake.own_words(turn["text"], said):
            return turn
        if before and intake.own_words(before["text"], said):
            return before
        if anchor and said.casefold() == "image" and before and before.get("image"):  # no typed words: the row keeps no quote
            return {**before, "quote": None}
        raise bad(f"data.{field}", "must be the user's own words from their current message: copy them, do not paraphrase")

    def muse_manage_commitment_create(self, d, call):
        if commitments.answer_like(d["what"]):
            raise bad("data.what", "must name the thing to remember (e.g. 'Dentist appointment'), not the user's answer")
        if commitments.request_like(d["what"]):
            raise bad("data.what", "must be a short subject in your own words (e.g. 'Call the bank; pay the rent'), not the user's request sentence; the quote keeps their words")
        turn = self.own_turn(call, d["quote"], "quote", anchor=True)
        if d.get("prepare"):
            self.own_turn(call, d["prepare"], "prepare")
        due, timed = commitments.settle(self.time(d["due_at"]) if "due_at" in d else None, d.get("due_at"), self.k.tz(),
                                        f"{d['quote']} {turn.get('text') or ''}", commitments.learned_hour(self.k))
        commitments.check_due(due, timed, self.now(), self.k.tz())
        ref = keys.signal_key(call["session_id"], turn["ref"])
        before = any(c["payload"].get("signal_ref") == ref for c in self.k.store.query("commitment"))
        twin = None if before else commitments.similar(self.k, d["what"], due, timed, self.k.tz())
        if twin:  # the same reminder on the same day from another message: one row, the model tells the user
            return {"result": "duplicate", "duplicate_of": twin["id"], "id": twin["id"], "due_at": self.iso(twin["payload"].get("due_at")),
                    "what": twin["payload"].get("what"), "confirm": commitments.confirm(twin["payload"], self.k.tz(), self.now(), clock_style(self.k.home)),
                    "note": "an open reminder already covers this, so nothing new was created; tell the user it is already set "
                            "(never show ids). To move the existing one use commitment_update; to add another, it needs a different time or wording"}
        private = bool((self.k.store.get(turn.get("briefing") or "") or {}).get("payload", {}).get("sensitive"))  # code-derived from the anchoring notice
        e = commitments.add(self.k, ref, kind=d.get("kind", "commitment"), what="Reminder for your appointment" if private else d["what"],
                            quote=turn.get("quote", d["quote"]), due_at=due,
                            timed=timed, extra={**commitments.extras(d, due, self.k.tz(), work_days(self.k.home)), **({"private": True} if private else {})},
                            origin=turn.get("origin", "chat"), now=self.now())
        if turn.get("briefing") and not before:
            companion.briefing_used(self.k, turn["briefing"], turn["origin"])
        return {"result": "existing" if before else "created", "id": e["id"], "due_at": self.iso(e["payload"].get("due_at")),
                "repeat": (e["payload"].get("repeat") or {}).get("every"),
                "confirm": commitments.confirm(e["payload"], self.k.tz(), self.now(), clock_style(self.k.home)), "tell_user": TELL,
                **({"what": e["payload"].get("what"), "note": "this message already has this reminder; one reminder per message, "
                    "so nothing new was created (change it with commitment_update)"} if before else {})}

    def muse_manage_subscription_create(self, d, call):
        now = self.now()
        if commitments.answer_like(d.get("name")):
            raise bad("data.name", "must name the subscription (e.g. 'Streaming service'), not the user's answer")
        if d.get("preview"):
            return self.subscription_preview(d, call, now)
        self.own_amount(call, d, bare=True)
        if d["quote"].strip().casefold() == "image" and (twin := self.tracked(d["name"])):
            return {"result": "duplicate", "id": twin["id"], **self.subscription_view(twin, now),
                    "note": "this one is already tracked, so nothing was added; tell the user in your own words (never show ids)"}
        e, result = subscriptions.add(self.k, {f: v for f, v in d.items() if f not in ("quote", "preview")}, source="chat", now=now)
        return {"result": result, "id": e["id"], "state": e["state"], **self.subscription_view(e, now), "tell_user": TELL}

    def muse_manage_subscription_update(self, d, call):
        fields = {f: v for f, v in d.items() if f not in ("id", "state", "quote")}
        if commitments.answer_like(d.get("name")):
            raise bad("data.name", "must name the subscription, not the user's answer")
        if "amount" in fields:
            self.own_amount(call, d)
        if not fields and "state" not in d:
            raise bad("data.state", "give state, or at least one field to change")
        if "state" in d and fields:
            raise bad("data.state", "state cannot be combined with the other fields")
        e, now = self.entity("subscription", d["id"]), self.now()
        e, did = subscriptions.set_state(self.k, e["id"], d["state"], now) if "state" in d else subscriptions.update(self.k, e["id"], fields, now)
        return {"result": "unchanged" if did == "unchanged" else d.get("state", "updated"), "id": e["id"], "state": e["state"], **self.subscription_view(e, now), "tell_user": TELL}

    def own_amount(self, call, d, bare=False):
        """A subscription's price is the user's own: `quote` must be their words (this turn, or the message just offered) and
        must contain the amount, so a price read from mail or a page can never be saved. Only on create (`bare`) may the whole reply be
        just the number, and only as the answer to a mail suggestion that is waiting for its price, in the profile's own currency."""
        if not d.get("quote"):
            raise bad("data.quote", "is required: the user's own words that state the price")
        if bare and d["quote"].strip().casefold() == "image":
            return self.image_listed(call, d)
        self.own_turn(call, d["quote"], "quote")
        if not subscriptions.amount_in(d["quote"], d.get("amount")) and not (
                bare and subscriptions.bare_number(d["quote"], d.get("amount")) and suggestions.awaiting_price(self.k, d.get("name"), d.get("currency"))):
            raise bad("data.amount", "must be a number the user wrote in quote")

    NO_OFFER = ("no offer for an image is recorded, so nothing is saved: do not ask the user to type the price. Offer first: call "
                "subscription_create with preview=true and quote 'image' once per item you read in the image they sent (name, amount, "
                "how often, next date), then ask ONE question with buttons listing the returned lines (several: Add all, Pick some, "
                "None; one: Yes, No), and save the confirmed ones with quote 'image'")

    def tracked(self, name):
        """The active subscription this name is already, else None."""
        return next((e for e in subscriptions.active(self.k) if subscriptions.related(name, e["payload"]["name"])), None)

    def sub_fields(self, d, now):
        raw = {f: v for f, v in d.items() if f not in ("quote", "preview")}
        default = None if "currency" in raw else read_preferences(self.k.home)["subscription_currency"]
        return subscriptions.check(raw, subscriptions.today_of(self.k, now), default)

    def image_listed(self, call, d):
        """quote 'image': what the user said yes to is the listing shown for the image they sent, so the subscription must be one of
        its previewed items (name and amount); an image offered the older way (one item, no preview) still saves once, as before."""
        now = self.now()
        offer = companion.offered_items(self.k, call.get("session_id"), now)
        if offer is None:
            try:
                if self.own_turn(call, "image", "quote", anchor=True).get("quote") is None:
                    return
            except DomainError as exc:
                if exc.code != "invalid_argument":
                    raise
            raise bad("data.quote", self.NO_OFFER)
        live = self.k.adapter.sessions.live_turn(call.get("session_id"))
        if not companion.confirmed(offer, live and live.get("ref")):
            raise bad("data.quote", "was previewed in this same turn and the user has not answered the question yet: ask it now with buttons "
                      "and save only after their answer (their next message or an answered clarify)")
        if not companion.listed(offer["items"], self.sub_fields(d, now)):
            raise bad("data.name", "and amount were not in the offer the user saw: save only the items you previewed, with the same name and amount")

    def subscription_preview(self, d, call, now):
        """Record one subscription read from the user's image in the offer (nothing is saved) and return the line to show them."""
        sid, sessions = call.get("session_id"), self.k.adapter.sessions
        if d["quote"].strip().casefold() != "image":
            raise bad("data.quote", "must be exactly 'image' with preview")
        turn = sessions.live_turn(sid)
        if turn and turn.get("status") == HOST_ERROR:
            raise DomainError("host_unavailable", "Muse could not read this conversation's latest message; try again")
        if turn and turn["machinery"]:
            raise PermissionError("this turn is not the user's own message")
        pic = turn if turn and turn.get("image") else sessions.recent_image(sid, now - companion.EARLIER_IMAGE_AGE)
        if not pic:
            raise bad("data.preview", "needs an image the user sent in this chat; otherwise ask them for the price and use their own words as quote")
        p = self.sub_fields(d, now)
        count = companion.offer_item(self.k, sid, pic["ref"], turn and turn.get("ref"), p, now)
        today = subscriptions.today_of(self.k, now)
        facts = subscriptions.facts({**p, "anchor_day": subscriptions._anchor_day(p["anchor"], None)}, today)
        return {"result": "offered", "items": count, "already_tracked": bool(self.tracked(p["name"])),
                "line": f"{p['name']}: {facts['price']} {facts['every']}, next on {subscriptions.plain_day(facts['next'], today)}",
                "note": "nothing is saved. Preview every item first, leave out the already tracked ones, then ask ONE question listing the lines "
                        "(several: Add all, Pick some, None; one: Yes, No) and save the confirmed ones with quote 'image'"}

    def subscription_view(self, e, now):
        """What the model repeats of a saved subscription: code-made price and next renewal."""
        p = e["payload"]
        today = subscriptions.today_of(self.k, now)
        facts = subscriptions.facts(p, today)
        return {"name": p["name"], **facts, "confirm": f"{p['name']}: {facts['price']} {facts['every']}, next on {subscriptions.plain_day(facts['next'], today)}"
                if e["state"] == "active" else f"{p['name']}: {e['state']}"}

    def iso(self, at):
        return datetime.fromtimestamp(at, self.k.tz()).isoformat() if type(at) in (int, float) else None

    def muse_manage_commitment_update(self, d, call):
        fields = {"state", "due_at", "what", *commitments.EXTRA_FIELDS}
        if not (fields & set(d)):
            raise bad("data.state", "give at least one of state, due_at, what, prepare, repeat, every_days or output")
        if "state" in d and ((fields - {"state"}) | {"quote"}) & set(d):
            raise bad("data.state", "state cannot be combined with the other fields")
        if commitments.answer_like(d.get("what")):
            raise bad("data.what", "must name the thing to remember, not the user's answer")
        if commitments.request_like(d.get("what")):
            raise bad("data.what", "must be a short subject in your own words (e.g. 'Call the bank; pay the rent'), not the user's request sentence; the quote keeps their words")
        if d.get("prepare"):
            self.own_turn(call, d["prepare"], "prepare")
        e = self.entity("commitment", d["id"])
        if d.get("quote"):
            self.own_turn(call, d["quote"], "quote")
        elif d.get("repeat") not in (None, "none") and not e["payload"].get("repeat"):
            raise bad("data.quote", "a new repeat needs quote: the user's own words from their current message asking for it")
        now = self.now()
        before = e["payload"].get("occurrence")
        if e["state"] != "open":
            if d.get("state") != e["state"]:
                raise ValueError(f"commitment is {e['state']}, not open")
            result = "unchanged"
        elif "state" in d:
            commitments.close(self.k, e["id"], d["state"], now)
            result = d["state"]
        else:
            turn = self.k.adapter.sessions.live_turn(call.get("session_id")) if "due_at" in d else None
            due, timed = commitments.settle(self.time(d["due_at"]), d["due_at"], self.k.tz(), f"{d.get('quote') or ''} {(turn or {}).get('text') or ''}", commitments.learned_hour(self.k)) \
                if "due_at" in d else (commitments.UNSET, False)
            if "due_at" in d:
                commitments.check_due(due, timed, now, self.k.tz())
            commitments.update(self.k, e["id"], what=d.get("what"), due_at=due,
                               timed=timed, every_days=d.get("every_days"),
                               **{f: d.get(f, commitments.UNSET) for f in ("prepare", "repeat", "output")}, now=now)
            result = "updated"
        row = self.k.store.get(e["id"])
        p = row["payload"]
        note = {}
        if row["state"] == "open" and d.get("state") == "done" and p.get("repeat"):
            if p.get("occurrence") != before:
                result = "next"  # the series advanced to its next occurrence
            else:
                result = "unchanged"
                note = {"note": "the current occurrence is not due yet, so nothing moved; it will remind at its time"}
        due_at = self.iso(p.get("due_at"))
        return {"result": result, "id": e["id"], "state": row["state"], "due_at": due_at,
                "what": p.get("what") or "", "confirm": commitments.confirm(p, self.k.tz(), self.now(), clock_style(self.k.home)), "tell_user": TELL, **note}

    def muse_manage_forget(self, d, call):
        kind = d["kind"]
        if kind in CONTENT:
            if not d.get("expected_revision"):
                raise ValueError("forgetting a file needs expected_revision from read")
            records.forget_content(self.k, content_path(kind, d["id"]), d["expected_revision"], now=self.now())
            return {"result": "deleted", "kind": kind, "id": d["id"]}
        return {**records.forget(self.k, self.entity(kind, d["id"]), now=self.now()), "remains": REMAINS}

    def muse_manage_watch_create(self, d, call):
        slug = d["goal_id"]
        n, key = goals.watch_slot(self.k, slug)
        job = install.ensure_watch(self.k.adapter, ROOT, key, schedule=d["schedule"], check=d["prompt"],
                                   stop_condition=d["stop_condition"])
        if not job:
            raise DomainError("host_unavailable", "Hermes did not create the watch job; nothing was saved")
        e = goals.add_watch(self.k, slug, n, job_id=job["id"], key=key, schedule=d["schedule"], check=d["prompt"],
                            stop_condition=d["stop_condition"], expires=self.time(d.get("expires")), now=self.now())
        return {"result": "created", "watch_id": e["id"], "job_id": job["id"], "expires": e["deadline"]}

    def muse_manage_watch_stop(self, d, call):
        e = self.entity("watch", d["watch_id"])
        moved, paused = goals.stop_watch(self.k, e, reason="user", now=self.now())
        return {"result": "stopped" if moved else "not_active", "watch_id": e["id"], "job_paused": paused}

    def muse_manage_feed_update(self, d, call):
        e = self.entity("feed", d["id"])
        if d["change"] == "delete":
            records.delete_feed(self.k, e, now=self.now())
            return {"result": "deleted", "id": e["id"]}
        if d["change"] == "feedback" and not d.get("feedback"):
            raise bad("data.feedback", "is required for change=feedback")
        return records.mark_feed(self.k, e, d["change"], d.get("feedback"), now=self.now())

    def muse_manage_content_write(self, d, call):
        rel = content_path(d["kind"], d["id"])
        goal = d["id"].partition("/")[0] if d["kind"] == "goal_file" else None
        if goal and not goals.read(self.k.home, goal):
            raise KeyError(f"unknown goal {goal!r}")
        if d["kind"] == "rules":
            rules.parse(d["body"])
        if call.get("kind") != "user" and d["expected_revision"] == "absent" and records.page_forgotten(self.k, rel):
            raise PermissionError("the user forgot this page; only their own turn may write it again")
        raw = d["body"].encode("utf-8")
        with self.lock():
            changed = self.files.replace(rel, raw, d["expected_revision"])
        if goal:  # the main session working on a goal's files is activity
            goals.touch_if_open(self.k, goal, self.now())
        return {"result": "written" if changed else "unchanged", "path": rel, "revision": revision(raw)}

    # -- muse_manage reads -------------------------------------------------------------------------
    def muse_manage_read(self, d, call):
        kind, limit, query = d["kind"], d.get("limit", 25), (d.get("query") or "").casefold()
        if kind == "status":
            return self.status()
        # why / why not is the user's to ask: a job run or a delegated task gets no decision log
        user = call.get("kind") == "user"
        if not user and (kind == "decision" or str(d.get("id") or "").startswith("decision:")):
            raise PermissionError("the decision log is read only in the user's own conversation")
        if not user and (kind == "subscription" or str(d.get("id") or "").startswith("subscription:")):  # amounts are the user's, and job runs may reach the web
            raise PermissionError("subscriptions are read only in the user's own conversation")
        view = (lambda e: e) if user else claims.veil(self.k)
        if kind == "trace":
            packet_id, ref = d.get("packet_id"), d.get("ref")
            if packet_id or ref:
                if d.get("id"):
                    raise bad("data.id", "cannot be combined with packet_id/ref for kind=trace")
                if not (packet_id and ref):
                    raise bad("data.ref" if packet_id else "data.packet_id", "is required with the other selector for kind=trace")
                return why.trace(self.k.store, self.now(), packet_id=packet_id, ref=ref, view=view, tz=self.k.tz())
            if not d.get("id"):
                raise bad("data.id", "is required for kind=trace (or pass packet_id and ref)")
            out = why.trace(self.k.store, self.now(), entity_id=d["id"], view=view, tz=self.k.tz())
            return out if user else {f: v for f, v in out.items() if f not in ("decisions", "lines")}
        if kind in CONTENT:
            return self.read_content(kind, d, user)
        store, offset = self.k.store, d.get("offset", 0)
        # a job run's notices are proactive: it never sees a claim about a person on a Sensitive page
        shown = claims.offerable(self.k) if kind == "claim" and call.get("kind") != "user" else lambda e: True
        if kind in ("meeting", "reply_debt", "dated") and call.get("kind") != "user":  # words that name a hidden person, or are Sensitive, are not for a job run
            fields, ok = ("title", "name") if kind == "reply_debt" else ("title",), claims.offerable(self.k)

            def shown(e):
                words = " ".join(str(e["payload"].get(f) or "") for f in fields)
                return ok({"payload": {"subject": words, "private": None}}) is True and not claims.sensitive(words)
        if d.get("id"):
            e = self.entity(kind, d["id"])
            if not shown(e):
                raise KeyError(f"unknown {kind} {d['id']!r}; list them with read(kind={kind})")
            out = {**view(e), "events": store.events(e["id"])[-10:]}
            if kind == "decision":
                out["line"] = why.say(e["payload"], self.k.tz())
            found = kind == "goal" and goals.read(self.k.home, e["natural_key"])
            if found:
                out.update(record=found[0], **page("body", found[1], offset))
            if kind == "feed":
                out["path"] = records.feed_path(e)
            if kind in ("goal", "assignment"):
                out["links"] = assignments.links(self.k, e)
            return out
        if kind == "decision":
            rows = [r for r in why.decisions(store, tz=self.k.tz())
                    if not query or any(query in str(r[f]).casefold() for f in ("stage", "reason", "category"))]
        elif kind == "candidate":
            rows = [row(e) for e in store.query("candidate", state="logged")
                    if not query or any(query in str(e["payload"].get(f) or "").casefold() for f in journal.SEARCH)]
        elif kind == "subscription":
            today = subscriptions.today_of(self.k, self.now())
            rows = [{**row(e), **subscriptions.facts(e["payload"], today)} for e in reversed(store.query(kind))
                    if not e["payload"].get("forgotten") and (not query or query in json.dumps(e["payload"], ensure_ascii=False).casefold())]
        elif kind == "opportunity":  # query order is newest first already
            rows = [row(e) for e in store.query("opportunity")
                    if not query or query in json.dumps(e["payload"], ensure_ascii=False).casefold()]
        else:
            rows = [row(e) for e in map(view, reversed(store.query(kind)))
                    if shown(e) and (not query or query in json.dumps(e["payload"], ensure_ascii=False).casefold())]
        items, chars = [], 0
        for r in rows[offset:offset + limit]:
            chars += len(json.dumps(r, ensure_ascii=False, default=str))
            if items and chars > READ_MAX:
                break
            items.append(r)
        more = {"next_offset": offset + len(items)} if offset + len(items) < len(rows) else {}
        return {"kind": kind, "items": items, "total": len(rows), **more,
                **({"summary": subscriptions.summary(self.k, self.now())} if kind == "subscription" else {})}

    def entity(self, kind, entity_id):
        bare = entity_id.removeprefix(f"{kind}:")  # a packet ref (commitment:<id>) may carry one more `<kind>:` than the id
        e = (self.k.store.get(entity_id) or one(self.k.store, kind, entity_id) or self.k.store.get(f"{kind}:{entity_id}")
             or (bare != entity_id and (self.k.store.get(bare) or one(self.k.store, kind, bare))))
        if not e or e["kind"] != kind:
            raise KeyError(f"unknown {kind} {entity_id!r}; list them with read(kind={kind})")
        return e

    def private_files(self):
        """Paths of the prepared files of private notices (never for a job run)."""
        return {(e["payload"].get("artifact") or {}).get("path") for e in self.k.store.query("notice", contains='"artifact"') if e["payload"].get("private")}

    def read_content(self, kind, d, user=True):
        if not d.get("id") and kind in ("note", "dream", "goal_file", "artifact"):
            base = {"note": "memory", "dream": "dreams", "goal_file": goals.ROOT, "artifact": "artifacts"}[kind]
            hidden = {p.rsplit("/", 1)[-1] for p in self.private_files()} if kind == "artifact" and not user else set()
            return {"kind": kind, "names": [n for n in self.files.names(base) if n not in hidden and f"{n}.md" not in hidden][-(d.get("limit", 25)):]}
        rel = content_path(kind, d.get("id") or "current")
        if kind == "artifact" and not user and rel in self.private_files():  # a private notice's file is for the user alone
            raise PermissionError("this file belongs to a private notice; a job run cannot read it")
        if kind == "artifact" and not user and any(  # a draft's body and recipients are for the user alone
                "draft" in ((e["payload"].get("card")) or {}) and (e["payload"].get("artifact") or {}).get("path") == rel
                for e in self.k.store.query("notice", contains=rel)):
            raise PermissionError("this file is a draft for the user to approve; a job run cannot read it")
        try:
            raw = self.files.read(rel)
        except FileNotFoundError:
            return {"kind": kind, "path": rel, "revision": "absent", "body": ""}
        return {"kind": kind, "path": rel, "revision": revision(raw), **page("body", raw.decode("utf-8"), d.get("offset", 0))}

    def status(self):
        open_states = {"goal": ("active", "waiting"), "notice": ("drafted", "scheduled", "sending", "unknown"),
                       "finding": ("open",), "watch": ("active",), "interest": ("active",), "idea": ("active",),
                       "commitment": ("open",), "annual_date": ("active",), "opportunity": ("open",),
                       "signal": ("new", "parked"), "suggestion": ("pending",), "open_loop": ("open", "snoozed")}
        counts = {kind: {s: len(self.k.store.query(kind, state=s)) for s in states} for kind, states in open_states.items()}
        return {"health": health.summary(self.k.home), "open": counts, "learned": notifier.learned_summary(self.k.store, self.now()),
                "reminder_hour": commitments.learned_hour(self.k), **self.shadow_status()}

    def shadow_status(self):
        try:
            on = read_preferences(self.k.home)["shadow"]
        except ValueError:  # Health and the settings view report it
            return {}
        if not on:
            return {}
        state = self.k.store.meta("shadow") or {}
        since = state.get("since")
        return {"shadow": {"on": True, "since": since and datetime.fromtimestamp(since, self.k.tz()).isoformat(),
                           "withheld": state.get("withheld", 0)}}

    def muse_manage_calendar_view(self, d, call):
        from . import calendar
        now = self.k.adapter.now()
        if "window" not in d:
            return {"window": calendar.window(now, d.get("mode", "rolling")),
                    "next": "query every calendar source for this window, then call calendar_view with this window unchanged and sources"}
        if "sources" not in d:
            raise bad("data.sources", "is required with window")
        return calendar.assemble(d, now)

    def muse_manage_installation_prepare(self, d, call):
        jobs = self.k.adapter.cron.jobs()
        return {"operation": d["operation"], "read_only": True,
                "owned_jobs": [{"id": i, "name": j.get("name"), "enabled": j.get("enabled")} for i, j in jobs.items()],
                "steps": ["Confirm with the user in this conversation.",
                          "muse_manage preferences {pause_jobs: true} pauses the jobs above.",
                          f"The user then runs: hermes plugins {d['operation']} hermes-muse. Muse data stays in <home>/muse."]}

    # -- muse_job ----------------------------------------------------------------------------------
    def muse_job_read(self, d, call):
        return self.k.read(d["packet_id"], d["ref"], d.get("offset", 0))

    def muse_job_observe(self, d, call):
        return self.k.observe(d["packet_id"], d["source_id"], d["items"], d.get("limitation_code"), d.get("error"), measure=d.get("measure"))

    def muse_job_submit(self, d, call):
        return self.k.submit(d["packet_id"], d["results"])


# -- registration and the generated reference --------------------------------------------------------
def register(ctx, kernel):
    """Register muse_manage and muse_job on a Hermes plugin context (called by runtime.register)."""
    surface = Surface(kernel)

    def handler(tool):
        def run(args, **kwargs):
            session_id = kwargs.get("session_id") or ""
            caller = {"kind": kernel.adapter.caller(session_id=session_id, task_id=kwargs.get("task_id") or ""),
                      "session_id": session_id}
            return json.dumps(surface.handle(tool, args, caller), ensure_ascii=False, default=str)
        return run
    for tool in TOOLS:
        ctx.register_tool(name=tool, toolset="muse", schema=tool_schema(tool), handler=handler(tool))
    return surface


def describe(schema):
    kinds = schema.get("type")
    kind = "|".join(kinds) if isinstance(kinds, list) else kinds or "any"
    bits = [" / ".join(map(str, schema["enum"]))] if "enum" in schema else [kind]
    if "maxLength" in schema:
        bits.append(f"≤{schema['maxLength']} chars")
    if "minimum" in schema:
        bits.append(f"{schema['minimum']}–{schema['maximum']}")
    if schema.get("type") == "array" and "properties" in schema.get("items", {}):
        bits.append("of {" + ", ".join(f + ("*" if f in schema["items"]["required"] else "") for f in schema["items"]["properties"]) + "}")
    return "; ".join(bits) + (f" — {schema['description']}" if schema.get("description") else "")


def fields_table(schema):
    lines = ["| field | | type |", "|---|---|---|"]
    for name, sub in schema["properties"].items():
        lines.append(f"| `{name}` | {'required' if name in schema.get('required', ()) else ''} | {describe(sub).replace('|', '/')} |")
    return lines


def reference():
    """skills/companion/references/interface.md, generated; tests/surface_acceptance.py fails when it is stale."""
    out = ["<!-- Generated by `python -m hermes_muse.surface`; do not edit. -->", "# Muse tool interface", "",
           "Every call is `{action, data}`. Muse fills IDs, keys, next checks and managed revisions; errors name the field.", ""]
    for tool, actions in TOOLS.items():
        out += [f"## `{tool}`", "", DESCRIPTIONS[tool], ""]
        for name, (kind, summary, schema) in actions.items():
            out += [f"### `{name}` ({kind})", "", summary, "", *fields_table(schema), ""]
    out += ["## submit result shapes", "", "One result per packet item. The packet's `schema` names the shapes its items take.", ""]
    for name, schema in packets.SCHEMAS.items():
        out += [f"### {name}", "", *fields_table(schema), ""]
    out += ["## Content kinds", "", "| kind | id |", "|---|---|", *(f"| `{k}` | {v} |" for k, v in CONTENT.items()), ""]
    return "\n".join(out)


if __name__ == "__main__":
    REFERENCE.write_text(reference(), encoding="utf-8")
    print(f"wrote {REFERENCE.relative_to(ROOT)}", file=sys.stderr)
