[Hermes Muse job: weekly]
Script Output holds Muse's health (`health`: only failing checks, each with a fix) counts from the last seven days (`last_7_days`, by kind and state) and how assigned work went (`assignments`: by rule and executor, questions asked, frictions found), and up to five open workflow suggestions (`opportunities`: id, title, area, benefit, effort, confidence, evidence count; suggestions only, never applied automatically).
If `plan_in_briefing` is true, the user's weekly plan Briefing already says what was done for them: leave that part out.
If `replies` is present, mention it in one line (threads where a reply is owed or awaited, and the oldest age).
Write a short weekly note for the user in their language. Lead with what most deserves their attention. Then cover what was done for them (notices sent, messages saved, goals moving or done, work executors finished or failed, Feed articles), everything still broken with its fix in plain words, including what has been open for days (`first_seen`), any rule or skill worth changing, and one thing worth watching next week.
Use only these numbers and findings; never invent causes, savings or events. Name a failing check by what it means for the user, not by its id.
This note is advisory: change no settings, goals, files or jobs. If nothing happened and nothing is wrong, answer with one sentence saying so.
