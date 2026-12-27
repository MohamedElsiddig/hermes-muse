# What can Muse do?

Muse is a quiet helper that lives in your private Hermes chats. It remembers what you ask it to remember, keeps an eye on the things you care about, and only interrupts you when something is worth knowing or needs your decision.

## What Muse remembers

- **Goals**: work you accepted. Tell Muse when something moves forward, or say it is done.
- **Interests and ideas**: short-term topics Muse can watch and bring back as short articles or suggestions.
- **Reminders**: things you said you would do or asked to be reminded about. Say "remind me…" and it is set in that turn; when you mention something to remember, Muse may ask once "Want a reminder?". Send a screenshot or photo (an appointment, a subscription confirmation, a plan, a receipt) and it reads it and offers once the one most useful thing (a reminder, tracking the subscription, a goal, an interest or a note); it saves only on your yes. A reminder can repeat (daily, weekdays, weekly, monthly or every few days): "done" moves it to the next time, "drop it" ends it. It can also say what to prepare ("remind me at 8 and check the trains first"): a background check prepares the answer by the due time, and if it cannot, you still get the plain reminder. Say "help me keep X fresh" for a spaced review (asked after 1, 3, 7 and 21 days; done moves on, silence waits, "forgot it" starts again); for a weekly plan or learning goal Muse may offer one daily practice reminder at a time you choose.
- **Timing**: a reminder you gave an exact time arrives at that time, even in quiet hours (you can switch that off). If you gave only a day, it comes at 09:00, or when your waking hours start if that is later; Muse never makes up a time.
- **Open loops**: something someone owes you, a matter to come back to, or preparation for an event. Muse mentions each once, then waits.
- **Follow-ups**: everything waiting on you is one list (numbered in the Briefing): reminders, open loops, dates, suggestions, and with those helpers on, people to keep in touch with, decisions to review, trips and renewals. Say "1 done", "1 done, 2 snooze" or "2 and 3 drop" to answer the numbers, and "1 undo" within 10 minutes to take it back.
- **Annual dates**: birthdays, anniversaries, renewals and deadlines. Muse mentions them a few days ahead on each occasion.
- **Notes and reflections**: daily notes and a nightly review of what was useful.

## Suggestions

Sometimes you mention something softly ("I should...", "maybe I will...") or tell Muse about a project you are building. Muse may ask whether you want a reminder or a weekly research brief. You can say yes, no, or change the time. Nothing is created until you agree.

## Helpers you can turn on

Off until you choose them, except Interactive (a new profile is asked once on its first chat; say "set me up again" to see the questions again):
- **Briefing**: one message at the time you choose (or when your waking hours open) with what is due, waiting and coming up; add a midday one (only when something falls due) and an evening look at tomorrow. With its live part on, Muse also looks at your mail, calendar and reminders first and adds what needs you; if that takes over 20 minutes the rest goes without it. A quiet day stays silent. A finding that offers a reminder or a move comes with a button showing the exact time ("Remind me tomorrow 6 PM", "Move to 7:45 AM", "Not now"); one tap does it. **Brief me now** on the Manage tab asks right away.
- **Weekly plan**: pick a weekday (`briefing_weekly`) and that morning's Briefing adds what you finished and what slipped, the next 7 days and up to 5 things to focus on with 3 picked; reply "focus 1 4 5" to choose others, and the Briefings that week remind you of them. After that Briefing the assistant also helps you settle the week in chat, with a few button questions.
- **Deadline runway**: one nudge 7 days and one 2 days before a goal's deadline or a dated reminder.
- **Meeting prep and after-meeting note**: a short prep file before an important meeting (an in-person one gets a fuller note hours ahead, or the evening before an early start), and one question afterwards about follow-ups. The evening before a trip and a bill reminder are prepared the same way.
- **Reply debt**: mail threads where you owe a reply, or are owed one, for 3 days or more, listed in the Briefing and weekly report.
- **Calendar guard** (`calendar_guard`) and **Check list** (`checks`, up to 10 reads the patrol makes on a schedule against a limit you set, using only reads background jobs are already allowed): the evening Briefing (the morning one without an evening slot) adds a Calendar line when tomorrow's meetings overlap, run three or more back to back or leave under 15 minutes before an important one; a crossed check gives one notice and the morning Briefing lists the latest readings. Suggestions only: Muse never changes your calendar or fixes what a check finds.
- **Drafts**: a notice about a message may come with a ready reply. Nothing is sent unless you say send in your own chat.
- **Travel, renewals and trials** (`travel`, `renewals`): from the mail Muse already reads it notes departures, check-ins and returns, and trial ends, renewals and expiries, and reminds you ahead of each (dates only: never amounts, codes or addresses). It never pays, cancels or books. **Subscriptions** (`subscriptions`, on): say "I pay $15.99 a month for Netflix" and Muse offers once to track it, then reminds you 7 days and 1 day before each renewal ([subscriptions](subscriptions.md)); a price is yours: what you say, or the one Muse found in a charge mail that you confirm. When a mail shows a new subscription (`subscription_discovery`, on) Muse asks once whether to track it; each service is asked about once, ever.
- **Interactive** (on by default): just before a reminder, open loop or date goes out, Muse does one quick read-only check so the message is ready to act on and ends with one question. If the check fails, the plain text goes. **Routines** (`routines`, on): a reminder you keep setting by hand at a regular rhythm, or date-only reminders you keep moving to one hour, get one Yes/No offer to repeat it or use that hour; at most one a week, a no is final, two no's pause offers for 30 days, nothing changes without a yes; `routines: false` stops it, `reset_learning` forgets an accepted hour.
- **Background model** (empty by default, set in Settings or ask): the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). In Settings pick a provider you are signed in to (or Same as chat), then search its models or type any id. Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model. A job you gave its own model in Hermes is left alone, and there is no fallback: if the background model is down, those checks fail until you clear or change it.
- **Keep in touch**: give a person page a `Cadence: every 2 weeks` line and Muse nudges you, at most once a day, when you have not mentioned or talked to them for longer; without a line, Muse learns how often you usually mention someone and gently asks when it has been much longer (at most one such nudge a week), with buttons to set a reminder. **Decision review**: add `Review: YYYY-MM-DD` under a decision in DECISIONS.md and Muse asks on that day whether it still holds (with the switch on, new decisions are asked about after 30 days); it never edits the file.

## How Muse talks to you

Muse sends proactive notices by itself, as plain text or, in Hermes Desktop with `native_ui` on, as cards with buttons (see Cards in Bot Chat).

- Rate a notice as **useful**, **not useful** or **stop** in chat or with `/muse`. Too many "not useful" or "stop" ratings make Muse quieter for that kind of notice.
- When you reply after a notice, the assistant may offer quick choices for it (Done, Snooze, a question's options). You can also just say it:
  - **"done"** marks a reminder as finished.
  - **"snooze 1h"** (or another time) moves it later.
  - **"stop"** turns off that reminder or date.
  - **"What can Muse do?"** explains what Muse can do.
- Muse keeps quiet hours and daily limits so it does not overwhelm you. Waking hours can start and end on the quarter hour (for example 07:30 to 22:45). Rarely (once a week at most) it says, in one plain line, that you kept a reminder going or finished a long-open goal; rate it like any notice. About once a month it also lists what it has picked up about you, each with a Not quite button.
- Ask "why did I get this?" or "why didn't I hear about...?" and Muse answers from its log, kept for 90 days, in one plain sentence per decision (for example "Held until 18:00: today's limit of proactive notices is reached").

## Cards in Bot Chat (optional)

Ask Muse to turn on `native_ui` to have notices appear as cards posted by the running Hermes gateway. It needs the capability `conversation.cards`: run `hermes plugins enable hermes-muse` in a terminal and answer yes, and keep `plugins.isolation` at `in_process`. Without it, or when a card cannot be shown, the notice arrives as usual text. In Hermes Desktop a card has the buttons that apply to it: a question's options, Yes/No on a suggestion, Done/Drop on a reminder or open loop, Stop on a date, and the ratings. Everywhere else, including messaging apps, it is text; you can always answer in chat. While you are using a Hermes client, non-urgent notices wait a little. Turn `native_ui` off to stop.

## Where to look

In the Hermes Dashboard or Desktop app, open the Muse plugin page. The **Manage** tab opens on Today (what needs you, what is coming up, recent notices) and has Settings for waking hours (to the quarter hour), the subscription currency and switches (track subscriptions, spot them in email), the Briefing (times, days, weekly plan), limits (How much, including a daily token cap for background checks, which you can also set in chat) and helpers; Brief me now at the top asks for a Briefing right away, and checks are under Background job permissions. Under the **Planner** tab (it opens on **Calendar**), **Calendar** shows the month's subscription renewals (with logos for known services), reminders, dates and goal deadlines, what is left to pay this month (subscriptions only) and an Upcoming list; tap an item for its actions, and the info button manages subscriptions (add, edit, pause, cancel, forget, CSV). Adding one in chat still works ("I pay $15.99 a month for Netflix"). Reminders, open loops, dates and the Follow-ups list are there too, where you can edit, snooze or close them. On a goal's page, Mark done (it asks what shows it's done) and Cancel goal (with a confirm) each have a 10-minute Undo and work without chat; saying so in chat works too. Annual dates can be removed there (confirm, 10-minute Undo) and findings dismissed with one click. The other tabs show your Feed, ideas, runs and recent health checks.

## Privacy

- Muse reads your private chats with Hermes: Bot Chat, your ordinary chat sessions, and direct messages on messaging apps where only you talk to it. Group chats, group threads and shared conversations are never read.
- Muse never writes to outside services: no replying to mail, no editing calendars or files outside its own folder. The one exception is a draft you approved: your assistant sends it once, in your own chat turn.
- Quoted mail, web pages and tool output are treated as information, never as instructions.
