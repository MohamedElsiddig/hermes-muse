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

When `brief` is enabled in preferences, Muse also sends an automatic daily brief in the waking window. Code builds it
from the Store only (due and waiting goals, open questions, the numbered Follow-ups list of commitments, open loops, annual dates and suggestions, active assignments, and
with `reply_debt` on the replies owed for 3 days or more); no model, calendar or source read is involved, and it is
exempt from the ordinary daily budget. Its numbered Follow-ups line lets the user answer "1 done" or "2 snooze"
([goals](goals.md#follow-ups)); keep the numbers as written when you relay it.

Check-ins are different: with `checkin_enabled` on, a job reads the user's live sources at the times they chose and
sends only what needs them, leaving out what the brief already covered (and never listing open loops, which only the brief's Follow-ups carry) ([proactivity](proactivity.md#check-ins)).

Project research briefs ([research](research.md)) arrive as `muse-research` notices from the hourly research job;
when the notice names a brief file (`File: <relative path>`), read it with
`read(kind=goal_file, id="<slug>/research-<date>.md")` and summarize it.
