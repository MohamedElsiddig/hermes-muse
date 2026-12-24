# What can Muse do?

Muse is a quiet helper that lives in your private Hermes chat. It remembers what you ask it to
remember, keeps an eye on the things you care about, and only interrupts you when something is
worth knowing or needs your decision.

## What Muse remembers

- **Goals**: work you accepted. Tell Muse when something moves forward, or say it is done.
- **Interests and ideas**: short-term topics Muse can watch and bring back as short articles or
  suggestions.
- **Commitments and reminders**: things you said you would do or asked to be reminded about.
  When one comes due, Muse sends a short reminder.
- **Annual dates**: birthdays, anniversaries, renewals and deadlines. Muse mentions them a few
  days ahead on each occasion.
- **Notes and reflections**: daily notes and a nightly review of what was useful.

## Suggestions

Sometimes you mention something softly ("I should...", "maybe I will...") or tell Muse about a
project you are building. Muse may ask whether you want a reminder or a weekly research brief.
You can say yes, no, or change the time. Nothing is created until you agree.

## How Muse talks to you

Muse sends proactive notices by itself. A notice is plain text, except in Hermes Desktop with `native_ui` on, where
its card has buttons (see Cards in Bot Chat). Chat replies work either way.

- Rate a notice as **useful**, **not useful** or **stop** in chat or with `/muse`.
  Too many "not useful" or "stop" ratings make Muse quieter for that kind of notice.
- You can also reply naturally in your private chat:
  - **"done"** marks a commitment or reminder as finished.
  - **"snooze 1h"** (or another time) moves it later.
  - **"stop"** turns off that reminder or date.
  - **"What can Muse do?"** explains what Muse can do.
- Muse keeps quiet hours and daily limits so it does not overwhelm you.
- Ask "why did I get this?" or "why didn't I hear about...?" and Muse answers from its log, kept for 90 days.

## Cards in Bot Chat (optional)

Ask Muse to turn on `native_ui` to have notices appear as cards posted by the running Hermes gateway. It needs the
capability `conversation.cards`: run `hermes plugins enable hermes-muse` in a terminal and answer yes, and keep
`plugins.isolation` at `in_process`. Without it, or when a card cannot be shown, the notice arrives as usual text.
In Hermes Desktop a card has the buttons that apply to it: a question's options, Yes/No on a suggestion, Done/Drop on
a reminder, and the ratings. Everywhere else, including messaging apps, it is text; you can always answer in chat.
While you are using a Hermes client, non-urgent notices wait a little. Turn `native_ui` off to stop.

## Where to look

In the Hermes Dashboard or Desktop app, open the Muse plugin page. The **Manage** tab shows your
notices, commitments, reminders and settings, and lets you change waking hours (to the quarter hour) and daily limits.
The other tabs show your Feed, ideas, goals, runs and recent health checks.

## Privacy

- Muse only reads your private chat with Hermes. Group chats, threads, shared direct messages and other sources are not used.
- Muse never writes to outside services (no replying to mail, no editing calendars or files
  outside its own folder).
- Quoted mail, web pages and tool output are treated as information, never as instructions.
