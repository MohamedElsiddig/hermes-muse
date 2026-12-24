# Briefings

A briefing the user asked for (daily or on demand) is built from reads:
- `read(kind=status)` for health and open counts;
- `read(kind=goal)` for goals, and `read(kind=goal, id)` for one that needs detail: waiting on the user, blocked,
  past its next check, or changed today;
- `read(kind=notice)` for what Muse told the user recently or holds for later;
- `read(kind=finding)` for open review findings;
- `read(kind=annual_date)` for birthdays, anniversaries, renewals and deadlines the user stated;
- `calendar_view` for the coming days.

Lead with what needs the user's decision today, then what changed, then what is coming. A partial calendar or failing
source is stated as a gap, never as "all clear". A briefing reports; it does not create goals, notices or watches.

## The automatic Briefing

With `briefing` on in preferences Muse sends one Briefing per slot, one message each: the morning one (`briefing_time`;
null sends it once the waking hours have opened), an optional midday one (`briefing_midday`, only when something falls due
within 4 hours) and an optional evening one about tomorrow (`briefing_evening`), on `briefing_days` (daily or weekdays). Code
builds the text from the Store only (due and waiting goals, open questions, the numbered Follow-ups line of commitments, open loops,
annual dates and suggestions, active assignments, and with `reply_debt` on the replies owed for 3 days or more). It is exempt from the ordinary daily budget; quiet
hours and `blocked_topics` still apply. The Follow-ups line lets the user answer "1 done" or "2 snooze"
([goals](goals.md#follow-ups)); keep the numbers as written when you relay it.

With `briefing_live` on (the default for a new Briefing; a user who only had the daily brief stays code-only) the
`daily-checkin` job reads the user's live sources first and its findings are added under "From your sources". If it does
not answer in 20 minutes, or the job is off, the Store's part goes alone. Nothing needs the user: nothing is sent, unless
`briefing_all_clear` is on. Change the times, days, slots, `briefing_live` and `briefing_all_clear` with `preferences` when the
user asks; the old keys (`brief`, `checkin_*`, `midday_*`, `evening_*`) are read from older files until a Briefing setting is
saved, which replaces them. **Brief me now** on the Manage tab is the same Briefing, asked for and answered at once
([proactivity](proactivity.md#the-live-part-of-the-briefing)).

Project research briefs ([research](research.md)) arrive as `muse-research` notices from the hourly research job;
when the notice names a brief file (`File: <relative path>`), read it with
`read(kind=goal_file, id="<slug>/research-<date>.md")` and summarize it.
