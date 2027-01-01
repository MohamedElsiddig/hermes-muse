# Briefings

A briefing the user asked for (daily or on demand) is built from reads:
- `read(kind=status)` for health and open counts;
- `read(kind=goal)` for goals, and `read(kind=goal, id)` for one that needs detail: waiting on the user, blocked,
  past its next check, or changed today;
- `read(kind=notice)` for what Muse told the user recently or holds for later;
- `read(kind=finding)` for open review findings;
- `read(kind=annual_date)` for birthdays, anniversaries, renewals and deadlines the user stated (a goal's own deadline belongs to the goal, never a separate date; say it with the goal);
- `read(kind=subscription)` for what the user pays for, with its code-made `summary` ([subscriptions](subscriptions.md)); the user's own conversation only: a job run is refused it (and `kind=decision`), so a Briefing run works from its packet;
- `calendar_view` for the coming days.

Lead with what needs the user's decision today, then what changed, then what is coming. A partial calendar or failing
source is stated as a gap, never as "all clear". A briefing reports; it does not create goals, notices or watches.

## The automatic Briefing

With `briefing` on in preferences Muse sends one Briefing per slot, one message each: the morning one (`briefing_time`;
null sends it once the waking hours have opened), an optional midday one (`briefing_midday`, only when something falls due
within 4 hours) and an optional evening one about tomorrow (`briefing_evening`), on `briefing_days` (daily or weekdays). Code
builds the text from the Store only (due and waiting goals, open questions, the numbered list ("On your list:", one follow-up a line) of commitments, open loops,
annual dates and suggestions, a Renewals line for subscriptions renewing in the next 3 days, active assignments, and with `reply_debt` on the replies owed for 3 days or more). It is exempt from the ordinary daily budget; quiet
hours and `blocked_topics` still apply. The Follow-ups line lets the user answer "1 done" or "2 snooze"
([goals](goals.md#follow-ups)); keep the numbers as written when you relay it.

The morning and evening Briefings connect the coming day and a half (the bills, reminders, trips and meetings Muse knows, what the user said in chat) in the live part: the delivered Briefing may end findings in offers; see [proactivity](proactivity.md). Each offer the run gives (`offer`: remind or move) is also a card button made by code (12-hour labels, "Not now" last); a tap or `feedback kind=notice value=answered choice=<label>` makes or moves the reminder, so after a card tap say nothing more about it and never also `commitment_create`. When the user answers one in chat, act on a yes and otherwise ask with `clarify` buttons.

On a packed day (5 timed things, or 4 hours of meetings) the morning Briefing ends with one line, "Busy one today — N things on, so I'll keep the small stuff for tomorrow.", and Muse keeps only nice-to-know notices (`delight`, `connection`) for tomorrow; everything else is delivered. Do not repeat the line or promise more than that. On a light day it ends with one thing that has waited a week or more ("Quiet day today. "<title>" has been waiting 11 days.") and buttons Remind me / Not now (they only set or move a reminder; never offer to mark it done or drop it); when the user answers one in chat, use the offers line as for any Briefing offer. Never name a private or sensitive item.

With `briefing_live` on (the default for a new Briefing; a user who only had the daily brief stays code-only) the
`daily-checkin` job reads the user's live sources first and its findings follow the opener, then one line of what could not be checked ("I couldn't check Mail (not connected)", written by code from the failing sources) and what it reported reading ("I also checked Home and Tasks"). Name sources the way the user does (their TOOLS.md headings), never `mail:work`. If it does
not answer in 20 minutes, or the job is off, the Store's part goes alone. Nothing needs the user: nothing is sent, unless
`briefing_all_clear` is on. Change the times, days, slots, `briefing_live` and `briefing_all_clear` with `preferences` when the
user asks; the old keys (`brief`, `checkin_*`, `midday_*`, `evening_*`) are read from older files until a Briefing setting is
saved, which replaces them. **Brief me now** on the Manage tab is the same Briefing, asked for and answered at once
([proactivity](proactivity.md#the-live-part-of-the-briefing)).

Project research briefs ([research](research.md)) arrive as `muse-research` notices from the hourly research job;
when the notice names a brief file (`File: <relative path>`), read it with
`read(kind=goal_file, id="<slug>/research-<date>.md")` and summarize it.

## Weekly plan

With `briefing_weekly` set to a weekday (0 to 6, Monday is 0; null is off) that day's morning Briefing adds a **Week** block,
built by code (no model run): what was done and what slipped in the last 7 days, the next 7 days by day (follow-ups, dates and
meetings), and **Focus**, up to 5 numbered candidates (overdue commitments, goal deadlines within 14 days, waiting goals, open
loops) with the top 3 starred as picked. If the user answers "focus 1 4 5" (a whole message, 1 to 3 different numbers) Muse
replaces the picks by code and you confirm in one line; with no reply the starred 3 stand. The following Briefings that week
show `Focus: <titles>` for picks still open, and the live check reads them first. On that morning the live run also sees the next 7 days and the focus candidates (`context.week`): give the one to three things that matter most this week, as to a person, and make no offer. After the Briefing is delivered a `[Muse week plan]` line (18 hours, at most 6 of the user's own turns) tells you to settle the week in the chat: at most 3 questions in all, each one native `clarify` call with at most 4 button choices and "Not now" first, never choices typed as text; change something only on a picked choice or a clear yes (`commitment_create`/`commitment_update` for reminders, `goal_create`, `feedback` kind=focus with the candidate's number as id and value useful or stop for the focus, at most 3 picked); end with one short recap in plain words, never an id; if the user has moved on, ignore the line. Example: "When should I nudge you about the report?" [Not now, Mon 09:00, Tue 18:00, Pick a time]; the label picked is their answer. With `briefing_weekly` set the weekly note leaves out what was done for the user.
Change the weekday with `preferences`
(`briefing_weekly`); it only appears on a day a morning Briefing is sent. Once, when a focus item is something the user wants
to practise daily, you may offer a repeating reminder for it ([goals](goals.md#follow-ups)); never repeat the offer.

## Calendar guard

With `calendar_guard` on (off by default; Dashboard or `preferences`), the evening Briefing (the morning one when there is no
evening slot) ends with one `Calendar:` line about the day ahead, worked out by code from the calendar events the patrol
already reads: two meetings that overlap by 5 minutes or more, three or more back to back (or 3 hours without a break), and an
important meeting with less than 15 minutes free before it. These are suggestions to look at, such as "Two meetings overlap at
14:30". Say so plainly when asked; do not offer to move anything: Muse never changes a calendar, and it keeps no locations, so it
does not know travel time. A declined meeting is not counted. It needs a calendar source the patrol can read.

A brief reads like a person: the weekday opener, one follow-up per line, each day said once. A finding that only restates a listed follow-up is dropped by code, so a live run adds what the list does not say.
