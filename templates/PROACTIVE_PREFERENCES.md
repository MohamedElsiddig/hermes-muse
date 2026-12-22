<!-- hermes-muse {"start_hour": 9, "end_hour": 22, "ordinary_per_day": null, "time_sensitive_per_day": 3, "blocked_topics": [], "feed_brief": "", "brief": false, "daily_max": 3, "min_gap_minutes": 180, "bundle_max": 3, "proactive": true, "recheck": "off", "editions": false, "topic_pause_after": 2, "topic_pause_days": 14} -->
# Proactive and Feed preferences

These are assembly defaults, not learned user facts. Change them when the user expresses a preference. Match the user's language; concise facts, sources when useful, no repeated nagging. Explicit promised reminders follow their agreed schedule. Urgent matters need genuine evidence of urgency.

## Additional explicit preferences

None recorded yet.

## Coverage scope

No additional scope refinements recorded. When this section is unfilled, follow the profile's already declared responsibilities and explicit user requirements; a role restriction does not require this section. A general assistant without explicit exclusions keeps full default coverage: all authorized personal calendars for the complete next 30 local days with pagination/timezones and day-8 through day-30 preparation, mail, reminders and useful travel preparation, even without goals. Narrow coverage only for explicit responsibilities or exclusions, not apparent relevance or call savings. Connector availability does not expand scope. See companion proactivity.md §Coverage scope for source states and accepted-goal exceptions.

Record any user-declared source inclusions/exclusions here as free text. This is not a JSON field or permission grant. blocked_topics controls notification topics; feed_brief controls only Feed themes. brief is off by default; when true, Muse sends one daily brief in the waking window from due and waiting goals, open questions, commitments, annual dates and assignments, without using the ordinary daily budget. Notice ratings (useful, not_useful, stop) are learned per notice category over 30 days: one stop or two not useful cap that category at ordinary priority, two stop or three not useful quiet it, and the chat preference reset_learning clears that history.

Pacing applies to the notices Muse raises on its own (patrol, goals, work it handed out, Feed), not to reminders, dates, the brief or health: daily_max is how many a day (null or 0 is no limit; one is kept back until 18:00), min_gap_minutes the time between two messages (0 is no gap) and bundle_max how many go in one message. proactive: false stops those notices altogether (answers about work you asked for still come). recheck (off, shadow, on) has a second run look at each such notice before it is sent; shadow only logs what it would have done. editions (off by default) delivers them in morning (07:00-10:00), afternoon (12:30-16:00) and evening (18:00-21:30) windows, one message each, within waking hours; urgent notices, reminders and work you asked for do not wait. topic_pause_after (default 2, 0 is never) ignored notices on one topic pause it for topic_pause_days (default 14).
