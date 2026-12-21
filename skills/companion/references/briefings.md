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
from the Store only (due and waiting goals, open questions, commitments and annual dates due, active assignments);
no model, calendar or source read is involved, and it is exempt from the ordinary daily budget.

Project research briefs ([research](research.md)) arrive as `muse-research` notices from the hourly research job;
when the notice names a brief file (`File: <relative path>`), read it with
`read(kind=goal_file, id="<slug>/research-<date>.md")` and summarize it.
