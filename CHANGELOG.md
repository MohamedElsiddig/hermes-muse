# Unreleased

# 1.0.45 — Outages no longer lose messages; fewer failed job calls (2027-01-01)

- Reading a packet ref with no stored text is no longer an error (fix): `muse_job read` on a check-in, recheck, edition or patrol item, a context entry, a context key or a source id answers `available: false` and says the packet is complete in Script Output, so it no longer counts as a failed Muse call. The read action now says only intake and nightly review items have original text.
- A `measure` on an ordinary source is ignored (fix): patrol's `observe` keeps the items and the source check and notes the measure was ignored; only a `check:<name>` source takes one (its `value` is no longer schema-required, the check still needs a value or a text).
- Note and dream ids take a trailing `.md` (fix): `daily:2026-12-30.md` and `2026-12-30.md` name the same files as without it, and a wrong date is `invalid_argument` on `data.id` with the expected shape instead of a raw date-parse message.
- A read id may carry the packet ref's kind prefix (fix): `read kind=commitment id=commitment:<id>` finds the commitment, as a check-in context ref gives it.
- Job prompts ask only for what a job run may read (fix): patrol reads the decisions file with `muse_manage read kind=decisions id=current`, intake is told tracked subscriptions are in `context.subscriptions`, and the Briefings skill page marks `kind=subscription`/`kind=decision` as the user's conversation only.
- Fewer fence refusals (fix): the `read_file` refusal and the patrol and check-in prompts name `skill_view name=companion file_path=references/<name>.md` for skill pages, and every job prompt that uses `muse_job` says to call it directly, never through a `tool_call` wrapper.

- Contract change (D49, owner 1 Jan 2027): a message costs an intake attempt only when a run that finished (ok or degraded) left it unanswered, no longer when a packet is handed out; a failed or abandoned run, or a packet no run took, costs none, and the 72-hour limit still parks a message that never gets answered. A drain job (intake, nightly, feed, research) is no longer woken again right after a failed or abandoned run: the next cron period picks the work up, so a provider outage no longer burns three batches and three attempts in minutes or expires duplicate packets. An attempt counts once per packet even when two runs took it. Health `drain_stopped` now also reports a failed last batch by its unanswered items (with no relay after a failure that is the usual stop), and `signal_parked` says what an attempt is.

- Contract change (D49, owner 1 Jan 2027): messages parked by the old hand-out count come back once. On the first tick after the upgrade, a message parked after three hand-outs that no finished run ever answered (every packet expired untaken or was taken only by failed runs, as in a provider outage) is offered to intake again with its attempts reset and a fresh 72 hours (new signal edge `parked → new`, reason `requeue:outage`, marker `meta.parked_requeue`). One a finished run left unanswered, one parked by the 72-hour limit, and a forgotten one stay as they are; it never runs a second time. Such messages are days old, so an intake item over a day old is marked `late`, and a `due` it asked for that has passed no longer fails the item: it is filed without the reminder (an update keeps its due) and the result says `due: passed`; fresh items keep the yesterday-to-a-year check.

- Contract change (D49, owner 1 Jan 2027): memory upkeep aims for headroom. `memory_full` now says per store how many characters to free to reach 80% (`free`) and whether today's cleanup is still open (`cleanup`); the daily allowance of 3 is spent only by intake runs that actually wrote memory while a store was full, not by the first packets of the day, so a run that saves a fact is told memory is full. Once a day intake is offered one merge-or-shorten batch with no new fact (`cleanup`; offered, not enforced by refusal, because a patch that updates a fact looks the same), still under the remove-needs-a-patch guard and recorded like any upkeep change. Health `memory_capacity` says so.

# 1.0.44 — Patrol, ponder and check-in run again (2026-12-30)

- Patrol packets build again with a pending suggestion (fix): the lookback open-loops list read a `payload` the suggestion rows do not carry and failed every run.
- Ponder and check-in packets build with the 12-hour clock (fix): the day view no longer parses a display time; reminders carry their own epoch time.

# 1.0.43 — Choices are always asked, Start waits for your tap (2026-12-28)

- Choices deliveries stay asked (fix): the assistant no longer runs a Start card's check itself or swaps the `Choices:` line for its own plain-text question. When a button tool such as `ask_to_act` is available, a delivery ending with `Choices:` is asked through it with exactly those choices (otherwise in plain words, or the Reply line on platform routes); a Start card's work happens only after the user taps Start; the one-read-only-check habit applies only to notices without `Choices:`.
- No card talk (fix): the reply never says a question was put on a card or asked elsewhere, even when a button tool's result asks it to say so.

# 1.0.42 — Works for any setup: more chat platforms, routes that follow your choice, work days, clock, any currency, other languages fail quiet (2026-12-28)

- More platforms are yours (fix): Google Chat and SimpleX private chats are user sources (their adapters mark a 1:1 chat `dm` and everything else group); Teams and LINE stay out because their adapters turn an unknown conversation type into `dm`, and so do IRC, ntfy, buzz, raft and a2a. The `signal_purity` probe says what an unlisted platform costs and how to fix it.
- Ponder follows your route (fix): a new install still defaults ponder to Bot Chat, but it takes the `deliver` preference when you set one (the profile route, like patrol), and when the `deliver` preference moves `muse-deliver`, patrol, weekly and ponder move with it unless you set a route on one yourself.
- No Bot Chat, no silent loss (fix): `probe.delivery_target` is degraded when notices go to Bot Chat but the profile has none, and says to set `deliver`; the first-run setup offers "Here" only when a Bot Chat exists.
- Hint lines name `ask_to_act` only when that tool is registered; the static prompt keeps one pointer instead of the HQ detail; platform deliveries end `Reply: A · B · C` instead of the assistant-facing `Choices:`; a reworded Hermes delivery header still identifies a muse-deliver turn (structural `internal_notification` plus the job name).
- Docs and help (docs): `native_ui` is for Bot Chat in card-drawing clients; built-in read commands are examples; a Language and region note; a few more mail source names (protonmail, hotmail, tutanota, zimbra and others) count as mail; macOS-only notes on source paths.
- Language and region (fix and feat): so Muse works in any country and language.
  - Exact midnight (fix): a due time of exactly 00:00 is no longer moved to 09:00 when the user's words are in another script or accented ("à minuit", Arabic, Russian), or name midnight in English, Spanish, French, German, Italian, Portuguese, Polish or Turkish; plain ASCII words with no midnight word still read it as a bare date (09:00).
  - Money (feat): a price is any ISO 4217 code beside a number (5000 KRW, SEK 99) or a common symbol (€ £ ¥ ₹ ₩ ₽ ₺ ...); dated titles drop any such amount; the Dashboard currency list is the full ISO set. One shared pattern in `kernel/common.py`.
  - Sensitive claims (feat): the refusal list also covers the core health, money, belief, politics and document words of Spanish, French, German, Portuguese, Italian, Turkish, Russian and Hindi, and an IBAN-shaped number. Other languages are still not covered (fails open there); documented in help.
  - Reminder offer (fix): a bare "due" or "must" no longer triggers "Want a reminder?" (Italian "due" is two); "due" needs an English follow-word.
  - New preference `work_days` (default Monday to Friday, Monday is 0, at least one): `weekdays` Briefings, every-weekday repeats and keep-in-touch offers (which land on a day off) use it. Dashboard: Settings, Language and region, "Work days" chips. Existing series keep working (a stored repeat remembers its days).
  - New preference `clock` (default empty: every message keeps exactly the style it always had, offers and their buttons in 12-hour, the rest in 24-hour; `24h` or `12h` makes them all alike): reminder confirmations, offers and buttons, meeting and date notices, suggestions and follow-up snoozes. Dashboard: Language and region, Clock (Default, 12-hour, 24-hour). Buttons made before the setting keep their 12-hour words.
  - Briefing (fix): a title in another script, or with the ISO date in it, gets no English "tomorrow" suffix.
  - Secrets (fix): credential labels in other languages (Passwort, mot de passe, contraseña, пароль, كلمة المرور ...), provider token shapes and any `label: long mixed value` are redacted before text reaches a model.
  - Code-written text (notices, Briefing, reminders, buttons) stays English; model-written text follows the user's language. Documented, not translated.
  - `calendar.md` examples use UTC.
  - Review fixes: the ten common currency codes match in lower case again ("12 usd a month"); a code before a number needs a decimal or a recurring cue ("TOP 10 picks" is not a price); a model's T00:00 stays a timed midnight only for another script's letters or a midnight word (a smart quote or accent no longer counts); "must" and "due today/soon/now" trigger the reminder offer as before; the new sensitive stems match whole words or word starts only and an IBAN needs its country length and checksum; the generic secret rule needs 24+ characters with two digits and skips paths; `clock` also covers the calendar, day hints and meeting fact check.

# 1.0.41 — Button check, kept promises, weekly recap, automatic logos, spend card and price changes; questions always reach chat; one question per meeting; upstream #34 #35 (2026-12-28)

- Questions always arrive as chat (fix): with `native_ui` on, a card never starts an assistant turn, so a question card had no buttons and no push notification on the phone. The card worker now leaves every notice that asks something (questions, tap choices, check-ins and Check In Now, promises, Start and draft cards, any text ending in a question) to muse-deliver, whichever client is connected; cards carry statements only. `UI.card_buttons` is removed.
- One meeting, one question (fix): a meeting that sits twice in a calendar (an invite plus a forwarded copy: Outlook ids differing only in a zero run, or the same title, ignoring a leading FW:/RE: and a one-sided trailing parenthetical, from two calendars within 3 hours or overlapping in one) is recognised by code; the \"How did it go?\" question and the prep offer go out once, also when the title was blanked (a private appointment) or one copy was forgotten. Rows stay separate and are linked (`same_as`); ids are compared whole, so `cal:evt-1` and `cal:evt-2`, series occurrences on other days and different meetings are unaffected.
- Button check (feat): after a user or delivery turn, code counts replies that asked a question with two or three clear answers in plain words although the turn made no `clarify` / `ask_to_act` call (English, conservative; only when a button tool is registered in Hermes; counts and ids only, no text). The next user turn gets one `[Muse buttons]` line per miss, and the weekly digest input gets `buttons: {asked_with_buttons, plain_words}`.
- The assistant keeps its promises (feat): an "I'll check … tomorrow" sentence that names a simple time (later today, tonight, tomorrow, on a weekday, in N hours/days) comes back at that time as a code notice (topic `muse-promise`) "Earlier I said I'd … Want me to do it now?" with taps `Do it now` · `Drop`; Do it now has the assistant do it read-only or as a draft. New `feedback` kind `promise` (useful = do it now, stop = drop). A promise a later turn already covered, or one over 12 hours late, never comes back; forget empties them.
- Weekly "what Muse did for you" recap (feat): the weekly digest input gets `recap` (reminders delivered on time or late, drafts sent by tap, dates and renewals caught, briefs, offers accepted or declined, ratings, button counts) from Store rows only; the weekly note opens with one short sentence of it.
- Spend card and price changes from mail (feat): the Calendar shows a compact card above Upcoming with the monthly equivalent (in your subscription currency), the renewals of the next 30 days with logos and their sum, and any price change a mail showed. When a charge, receipt or renewal mail (whatever mail source the patrol read) shows another price for a subscription you track (same currency and billing interval), code asks once per amount and only one question per subscription at a time (not for differences under 3%, exact multiples, or with subscription discovery off; the answer blanks the notice text): "the email says X, you track Y. Update the amount?" with Update it / Keep mine as taps (text delivery, Desktop card). The mail's amount lives only in that question; Update it writes it through the subscription writer on your tap, Keep mine writes nothing, and the amount is dropped when answered, forgotten or retired. New read route `GET /spend`; no new schema field or setting.
- Logos fetched from each service's own website (feat): a subscription Simple Icons does not carry (Amazon/Prime Video, OpenAI/ChatGPT, Microsoft 365, Adobe, Canva, LinkedIn, Disney+, Hulu, Slack, Xbox...) now gets its real icon instead of a letter tile, automatically. `data/domains.json` maps about 70 names to the service's own domain (same word-aware matcher as the bundled logos); the new tick step `logos` (hourly intake run only, 25 s wall-clock budget, NAT64/6to4 refused, images over 2048 px skipped) fetches at most 3 a tick from `https://<domain>/` only (icon links, `/apple-touch-icon.png`, `/favicon.ico`; never a third-party logo service), after resolving every name and refusing non-global addresses, with at most 3 checked redirects, 8 s timeouts, PNG/JPEG/WebP/ICO by magic bytes (no SVG or HTML), 256 KB and 32 px limits. Icons are cached under `muse/logos/` (refreshed after 30 days, failures retried after 1, 7, 30 days) and served by the read-only `GET /logos/{key}`; items carry `logo_file`. New preference `logo_fetch` (default on, Dashboard Settings "Fetch missing logos online"; off keeps letter tiles). The public-address check of the job fence moved to `host/net.py` and is shared. Reverses the 25 Dec "no outside fetch" for logos only; docs, README trademark line and help updated.

# 1.0.40 — The silence rule covers Muse turns only, so your own cron jobs are summarized again (2026-12-28)

- The user's own cron jobs are no longer silenced (fix): the `[SILENT]` rule in the system prompt and communication.md is scoped to `muse-…` turns only.

# 1.0.39 — Reminders not yet due are never asked about, asks use buttons, the reply never narrates the card (2026-12-28)

- The card speaks for itself (docs): communication.md tells the assistant that when it draws an `ask_to_act` card or a clarify, its chat reply gives the news and never mentions cards, buttons, taps or where the question is.

- Reminders due later today are not asked about (fix): the open-commitments line lists a reminder due later today as upcoming with "do not ask unless the user brings it up" and asks (clarify choices, then `ask_to_act` Done · Snooze 1 hour · Drop, a plain-text question only when neither tool exists) only about rows due now, overdue or reminded in the last 24 hours; the annual-dates ask gets the same `ask_to_act` Keep · Stop fallback and is never asked unprompted. The short form is unchanged.

# 1.0.38 — Tap buttons for decision reviews, trips and renewals, routines and weekly suggestions (2026-12-28)

- Review, trip/renewal and routine taps (feat): the decision review's "Still right?" ends `Choices: Still right · Revisit it · Stop asking`, a trip or renewal reminder found in mail `Handled · Not relevant`, and a Briefing whose numbered Follow-ups name up to three routine offers carries one tap per routine (`Make "Pay rent" monthly` and so on, plus `Not now` when there is room; more rows stay numbered). Code writes the tap through the writer a numbered reply uses (`followups.act`) under the 1.0.37 rules (resolved card, one tap per ask id); an unresolved card gives the assistant the call. The same labels are offered by clarify in the user's own turn.
- `muse_manage feedback` kinds `review` and `dated` (feat): `kind=review` (id `decision:<hash>`) useful = still right, not_useful = revisit it in 30 days, stop = stop asking; `kind=dated` useful = handled, not_useful/stop = not relevant. A wrong value is `invalid_argument` with field `data.value`. No new action.
- Weekly digest suggestions (feat): `opportunities` come most confident first with their ids for the assistant that delivers the note (the note itself shows none); the assistant asks `Try it · Not useful` per suggestion (at most 3 cards) and maps a tap by title to `feedback kind=opportunity`.

# 1.0.37 — Tap buttons for every question with 2-3 answers, drafts sent by tap (2026-12-27)

- Tap safety (fix, review): a Send tap needs a card whose question equals the code's `deck.question` exactly (no substring: tom@ no longer matches om@; an empty subject matches nothing), asked while that draft version was live (`post_tool` records ask id, notice and draft hash; a replaced draft or a card over a day old approves nothing); the clarify path compares the code's `deck.clarify_question` exactly too. Code writes a tap only when the tapped ask id resolves to the assistant's one card of that reply whose choices equal the stored `Choices:` (never from the stored order alone, also for ratings); otherwise the model gets a line with the calls. One tap per ask id for every code-mapped tap (a second Snooze is a no-op), a goal tap writes the goal before marking the question answered, and a busy Store tells the model the tap was not recorded.

- Tap cards for the rest of Muse's questions (feat): in a text delivery the `Choices:` line now also comes from one label table in `kernel/cards.py` (`cards.taps`), consulted before ratings: the live offers of a Briefing or heads-up (so the tap goes through `offers.take`), a renewal reminder (Keep it · I cancelled it · Pause it), meeting prep (Keep prepping these · Not important), an annual date (Keep · Stop), a goal fade question (Still on it · Done · Cancel it), a passed deadline (Done · Move the deadline · Cancel it), a runway nudge (On track · Need help), a suggested completion (Yes, it's done · Not yet), a held assignment (Retry · Give up), a research brief (Keep them coming · Stop the briefs), a Start card (Start · Hide) and a ready draft (Send · Edit · Don't send). At most 3 labels of 40 characters, never mixed with ratings. Where code can write the tap through the existing writer it does (`companion.tap_label`, short Store wait, then a `[Muse companion] Recorded the user's tap` line); Done, Move the deadline and Retry stay the model's (they need evidence, a date or an executor), and the line gives the call. Goal and assignment questions and deadline or runway nudges no longer show rating buttons on a Desktop card.
- Mapping fixes (fix): an open loop's Done / Drop map to `feedback` kind `open_loop` (never `commitment_update`); a due reminder's text taps are Done · Snooze 1 hour · Drop and the fade and deadline sets drop Not now (three taps; the clarify sets are unchanged); the patrol schema asks for 2-3 options of at most 40 characters so they fit a tap card.
- Draft Send by tap (feat): a ready draft's text delivery carries the code-written question (channel, every recipient, subject; at most 140 characters) and `Send · Edit · Don't send`; so does the `[Muse draft …]` line in the user's own turn. A Send tap is the approval only when it answers the `ask_to_act` card found in the conversation by its ask id, whose choices are exactly those three and whose question shows that one live draft's channel, recipients and subject; once per card; and only while the draft is ready (an edited, declined, expired or forgotten draft and a second tap are refused). The `[Hermes HQ ask <id>: N send]` form is still not an approval.
- Buttons for every 2-3 answer question (docs, sweep): the general rule in communication.md and `prompts/system.md` is that any question the assistant asks, in a delivery turn (`ask_to_act`) or the user's own turn (`clarify`), that has 2-3 clear answers gets buttons, whether the tap maps to a Muse writer or to the assistant's own tools; plain words only for open-ended questions or a missing tool. Code: a notice that carries a `Choices:` line no longer also says "Reply yes or no", and a Start card or draft with taps says what each choice does instead of asking for a typed "start", "hide", "send" or "edit"; the quiz offer on a prepared reminder uses clarify.
- The assistant's own action replaces the ratings (docs): when the assistant has a concrete action for a delivery (mark a task done in the user's task app), its own card replaces the ratings card; a tap on it records no rating.

# 1.0.36 — Tap buttons in text delivery, Advanced settings on the agreed grid, forget fix (2026-12-27)

- Rating taps are recorded by code, declined offers anchor nothing, Choices closes the message (fix): a tap `[Hermes HQ ask <id>: N]` after a delivery that ended with the ratings `Choices:` line now rates that lone notice in code (`companion.tap_rating`: the label the assistant offered as N, read from its `ask_to_act` call in the conversation, else the stored order; a label that is not a rating writes nothing; a rated notice is a no-op). A tap on the last of two or more choices of the assistant's own offer no longer anchors a Briefing reminder, and the briefing-offers line says a tap accepts only an accepting label. A notice with a Start card gets no ratings line. `notifier.message` puts the single `Choices:` line last, after the reply hint and any file line (several notices with their own tap sets keep them inline).

- Tap an offer of the assistant's own after a heads-up (fix): in a delivery turn the assistant asks its own yes/no offer (a reminder before a meeting) with `ask_to_act` when the tool exists and the delivery has no `Choices:` line. The tap turn `[Hermes HQ ask <id>: N]` after a delivered Briefing or heads-up (topic `muse-brief`) now gets the `[Muse briefing offers]` line even when that notice carries no structured offers (`companion.offers_line`), so `commitment_create` with the choice label as quote is accepted by `briefing_anchor`; before, only Briefings with offers anchored a tap. Several offers are asked as one card each (hermes-hq-push allows any number of `ask_to_act` calls per turn; an ask id is a hash of question, sender, quote and choices, so each question names its item), at most 3 tap cards per delivery reply in total; each tap is its own user turn and its own reminder (`briefing_anchor` allows 3 uses, the ref carries the use count).

- Rating taps in a text delivery (feat): with the card path off or no card possible (the phone), a news notice of a model category (not a question, not a code topic, not yet rated: the notices `cards._offered` draws Useful / Not useful / Stop for) now ends its text delivery with `Choices: Useful · Not useful · Stop` (`cards.chat_ratings`, the card's own labels). A notice with asks keeps only its asks; a message that carries more than one notice offers no rating taps (one tap set per message, cut in `notifier.claim`); a card never carries the line. In the delivery turn the assistant offers them with `ask_to_act` and maps the tap to `muse_manage feedback` kind `notice` value `useful` / `not_useful` / `stop`; without that tool it says nothing extra.

- Advanced settings follow the How much grid (fix): in the Settings group Advanced, the Off · Dry run · On bars, the route and wording boxes and the two goal-day fields sat in a middle column instead of ending at the switches' right edge. They now use the How much rows' locked grid: bars in the rightmost column, text boxes filling the control column with a placeholder ("Current route, e.g. bot-chat", "Muse's own wording"), and the goal days as an Off · After bar with the −/+ stepper and "days" inside the box (Off saves null, as blank did). Phone: the control goes full width under its text. Saving is unchanged (switches and modes at once, the rest with Advanced's Save).

# 1.0.35 — Every setting on the Settings page, including card delivery (2026-12-27)

- Every preference on the Settings page (feat): the Dashboard now edits all stored preference fields. New: `native_ui` (switch Show Muse messages as cards: on = cards in Bot Chat, silent on the phone; off = a chat reply from your assistant, which sends a phone notification; turning it off applies at the next delivery run and ends the worker on its next 30 s poll, turning it on starts it on your next chat message), `proactive`, `weather_context`, `goal_dormant_days` and `goal_fade_days` (in Advanced; blank turns the question or the closing off), and a collapsed Advanced group with `shadow`, `editions`, `edition_editor`, `recheck`, `lookback`, `ingest` (needs a plugin or gateway reload), `usage_probe`, `deliver` (blank keeps the job's route) and `fade_question` (placeholders checked on both paths). `weather_context` now has a default (false) and is validated as a boolean. Only the `notes` body and the actions `pause_jobs` and `reset_learning` stay chat-only. No new route: still `PUT /preferences` with the host token.

# 1.0.34 — Different tasks don't rest each other, no cancelled-goal deadlines in the Planner, 269 brand logos (2026-12-27)

- Different tasks no longer rest each other (fix): the 7-day "same topic already sent" rest compared only the model's generic topic, so a heads-up for one task ("collect the parcel") was dropped as `cooldown_active` because another task ("post the parcel") had been sent the day before under the same topic. For `awaited` notices the rest now holds only against the same item (a shared link); two different tasks under one topic are both told, the same task again is still rested. Ratings (`not_useful`/`stop`) and the ignored-notice pause stay per topic.
- No deadline of a cancelled goal in the Planner (fix): the calendar listed an annual date of kind `deadline` ("... deadline") whose goal was cancelled or done. It now uses the same `dates.stray` check as reminders and the follow-ups list.
- More brand logos (feat): `logos.json` now bundles 269 Simple Icons 16.42.0 brands (CC0; was 42), among them Anthropic, Claude, OpenCode, Zoho, iCloud, Google Drive, Proton Mail, Gemini, PlayStation, Notion, Cursor and the popular streaming, music, VPN, bank and app brands. The matcher also takes a key of 4+ characters that is a whole word of the name, or of 6+ characters inside one word of it, and prefers the longest ("Apple iCloud" is icloud, not apple); short keys still match the whole name only (Xbox is not X, Duplex is not plex). New aliases: gpay, gdrive, gphotos, gemini, gsuite, googleworkspace, psplus, psn, ytmusic, twitterblue. Simple Icons no longer carries Amazon (Prime), Microsoft, Adobe, OpenAI/ChatGPT, LinkedIn, Canva, Disney+, Hulu, Slack and Xbox, so those stay letter tiles.

# 1.0.33 — Questions with tap buttons on the phone, receipt renewal dates, several subscriptions from one screenshot (2026-12-27)

- Several subscriptions from one screenshot (fix): a bank-app screenshot of six recurring payments was refused six times because the price must be the user's typed words, and the assistant asked the user to type them. Now `subscription_create` takes `preview=true` with quote "image" (saves nothing): the assistant previews each item it read, asks ONE question with buttons (None / Add all / Pick some), and then saves the confirmed items with quote "image", but only after a later message of the user's or a clarify they answered (turn order is checked, not the tap; a same-turn save is refused). Previews last 2 hours and any forget clears them. The offered items (short name, amount, currency; bounded) are recorded in meta; only an offered name and amount can be saved, a tracked name comes back `duplicate`, and a create with no offer is refused with "offer first with buttons", never "type the price". The image offer line (`IMAGE_SUB`) and `skills/companion/references/subscriptions.md` say so.

- A receipt charged today no longer says "next renewal today" (fix): a subscription suggested from a charge mail anchored on the charge date, and a charge dated today made the next renewal today. The next renewal is now the first one after today (a future renewal the mail states is kept), and accepting a suggestion left unanswered past that date rolls it forward the same way.

- Questions as chat when no card can show buttons (feat): card buttons are drawn only by Muse's Desktop plugin. With `native_ui` on and no connected Hermes client of kind `desktop` (`UI.card_buttons`; unknown keeps cards), a notice that waits for an answer (a question with options, a suggestion's Yes/No, a reminder's Done/Drop, an open loop's Done/Drop) is not posted as a card: it goes out as text ending `Choices: Yes · No` (the card's own labels, one source in `cards.asks`). Every text delivery of such a notice carries the line, also with `native_ui` off, but only when there are 2-3 choices of at most 40 characters (what `ask_to_act` takes); a longer set is asked in plain words or with clarify. Hermes's `clarify` stays the way to ask; a delivery turn cannot use it, so there the assistant uses `ask_to_act` if the optional hermes-hq-push plugin gives it one, else leaves the question open, and a new `[Muse open question]` hook line (at most twice per delivered question, within 3 days) brings it back for clarify in the user's next turn (any `kind=ask` delivered as text; counted only when the line is really shown, not on a tap turn, last in the one-clarify-per-turn order); suggestions and due commitments repeat through their own lines. News stays a card; Desktop, `/muse` and the Dashboard are unchanged.
- The tap is the user's own message: `[Hermes HQ ask <id>: N]` is classified as `user` (tested), intake no longer captures a numbered tap (its body is the bot's own question), a typed `other` answer is still captured. `prompts/system.md` (4241 to 4649 bytes) has the delivery-turn rule, the tap rule and never calling an undelivered ask dropped; detail in `skills/companion/references/communication.md`.
- A receipt charged today no longer says "next renewal today" (fix): a subscription suggested from a charge mail anchored on the charge date, and a charge dated today made the next renewal today. The next renewal is now the first one after today (a future renewal the mail states is kept), and accepting a suggestion left unanswered past that date rolls it forward the same way.

- Questions as chat on the phone (feat): a Hermes HQ phone card is plain text and the model never replies to a card, so with the `ask_to_act` tap-card tool (hermes-hq-push) available to the profile (a tolerant `tool_info.available` check on Hermes's registry), a notice that waits for an answer (a question with options, a suggestion's Yes/No, a reminder's Done/Drop, an open loop's Done/Drop) is no longer posted as a card while `native_ui` is on: it goes out as text ending `Choices: Yes · No` (the card's own labels, one source in `cards.asks`) and the assistant asks it with taps. News stays a card; without the tool nothing changes.
- The tap is the user's own message: `[Hermes HQ ask <id>: N]` is classified as `user` (tested), intake no longer captures a numbered tap (its body is the bot's own question), a typed `other` answer is still captured. `prompts/system.md` (4241 to 4674 characters) tells the model to ask with `ask_to_act`, apply choice N with the matching call, and never to call an undelivered or timed-out ask dropped; detail in `skills/companion/references/communication.md`.

# 1.0.32 — Goals for finished work, plain why lines, quiet-hours heads-ups, usage probe, exact allowed commands (2026-12-27)

- No goal for work finished a turn later (fix): the overnight goal proposal showed only the reply to the message itself, so work that was finished or confirmed in the next turn or two of the same chat still became a goal. It now also carries the next two turns of that chat (the tail, redacted, left out as before when sensitive or unreadable), and the nightly prompt tells the model to decline with "done in chat" when the reply or a later turn shows the work finished.
- Plain "why" on every path (fix): the one-line reason was derived for the list and the trace but missing when you read a single decision by id and on the activity timeline; both carry it now, and a test reads every reason the code can log back with its own line.
- A heads-up held by quiet hours is still sent (fix): a task due 06:00 held until 07:00 expired at exactly 07:00, before the deliver run could claim it. A held heads-up now keeps 30 minutes past the moment it opens (while it is no more than 2 hours late); if its time has truly passed it is withdrawn at once with the logged reason "out of date" instead of expiring unseen.
- Usage probe (`usage_probe`): a provider Hermes cannot report account usage for (no built-in fetcher or provider hook, checked with Hermes's `has_account_usage`) is now recorded as `available: false` with the provider name, not as a failure; a real failure keeps the last good windows and now records a short `reason` (the exception class, `no_credential` or `no_windows`, never a message). `host.account.windows` returns `{windows}`, `{unsupported}` or `{error}`.
- Mail and other shell checks: the patrol and check-in packets carry `context.read_commands`, the exact form of every shell command that job may run (built-in and the user's `fence_commands`; syntax only, `<arg>` placeholders). A refused call (execute_code, plain terminal, any not-read-only tool) now lists those forms, says scripts, pipes and loops never run in a Muse job, and tells the run to stop and report the source as not connected; a job with no shell commands is told so. The patrol and check-in prompts say the same in one sentence.

# 1.0.31 — Tool errors a weak model can recover from; English-first docs (2026-12-27)

- A refused Muse call now says what to fix (fix): Hermes validates a call against the tool schema before Muse runs, and the `anyOf` on `data` made it answer only "not valid under any of the given schemas" (a free fallback model sent `read {kind: review}` four times and then answered another question). Each action's `data` schema now sits in a top-level `allOf` if/then on `action`, so Hermes says `arguments.data.kind (enum): 'review' is not one of [...]`, `arguments.data.research (type): ... is not of type 'object'` or `'title' is a required property`. Hermes drops top-level `allOf` before any provider (and `tool_describe`) sees the tools, so `data` itself is the union of every field any action takes: a field with one schema wherever it appears keeps it (nested shapes such as `research` or submit `results` stay visible), a field whose schema differs per action (`kind`, `id`, `value`...) has a description saying which actions use it and no type, so the union never raises an error of its own. The tool description lists each action with its required and optional fields (`goal_create (data: title, criteria; optional: deadline, ...)`). Provider-visible schema 30.9k to 23.3k characters for `muse_manage` (description 5.7k to 8.0k); `interface.md` is unchanged in content and still the full reference.
- Muse's own errors: `data.kind "review" is not valid; use one of: ...`, plus `(did you mean goal?)` for a close value (also for `action`; a list or object as `action` is `invalid_argument` naming `action`, not a crash). An `invalid_argument` ends "Fix that field and retry once, or answer the user without Muse." when it names a field, else "Fix the problem above and retry once, or answer the user without Muse." Same `{ok, code, error, field}` shape.
- `prompts/system.md` (4107 to 4235 characters, `wc -m`): small talk and questions about yourself (the assistant) need no Muse tool; retry a refused call at most once, then answer.
- Docs (owner request): AGENTS.md and the DESIGN.md feature mechanics (§M) are now English, translated line for line from the Chinese with the same structure, every rule, number and identifier kept; placeholders in code spans translated. The only Chinese left is literal data the code reads (`否` as a `Sensitive:` value). README.zh-CN.md and FEATURE-COVERAGE.zh-CN.md stay as optional translations of the English pages. `scripts/check_agents_refs.py` passes again (Hermes files and a JS constant are not Muse Python names; two meta keys named by their key).
- Tests: surface_acceptance (error text, near miss, both retry lines, unhashable action; S12 runs Hermes's validator on good calls incl. nested `research` and preferences and on a bad flat and nested call; S10 checks the sanitized provider schema keeps `data.properties` with nested shapes), native_host_contract (Hermes `validate_deferred_call_args` accepts a good call and names `data.kind` and `data.research` on bad ones).

# 1.0.30 — Pick the background model from a searchable list (2026-12-27)

- Model picker (feat, owner decision B): in Settings > How much, **Background provider** now comes first as a list ("Same as chat (default)", then the providers this profile is signed in to, the main one marked "(main)"; a saved provider that is no longer listed shows "(not signed in)"), and **Background model** is a searchable box: type to filter (anywhere in the id, an exact id first, then prefix matches, matches in bold), arrow keys and Enter pick, "Same as chat (default)" comes first and says which model and provider that means (picking it while a provider is set resets the provider too), your chat model is tagged, the current value is ticked, and "Use '<typed>'" saves any other id as typed. Changing the provider clears a model the new one does not offer and the error now sits on the model row (Save stays off until a model is picked or the provider is set back). The box works while the list loads; when the list is unavailable both rows are today's text boxes with "Model list unavailable; type the id." (an older Muse without the route shows no hint), and a lone fallback box now fills the row. Save and Discard are unchanged. The lists come from `GET /models?profile=X` (`{available, providers: [{id, label, current, models, total}], main: {provider, model}}`): Hermes's picker caches only (no live probe, no config write), token-gated like a write, `selected_profile` refused, `available: false` when Hermes fails or takes over 10 seconds (one build per profile at a time, in a daemon thread; a request that times out or arrives meanwhile joins it, a build older than 60 seconds is presumed hung and replaced, and the page asks once more after 3 seconds before falling back), only the named fields returned (`host/dashboard.model_options`). The Dashboard now sends an explicit GET with `?profile=X` (ui/build.py). Tests: management_acceptance, wp6_acceptance, native_host_contract, page_actions (the old "Set a background model first" assertion and the token cap's "after Background provider" order changed with the new copy and row order).

# 1.0.29 — The brief reads like a person (2026-12-27)

- The brief opens "Good morning. Here's your Sunday:" ("afternoon" from 12, "evening" from 17, by the local hour it is written at; the weekday of that local day, no ISO date; the notice title stays "Daily brief" and its key is unchanged). The other slots keep their openers.
- Follow-ups are one numbered line each under "On your list:", so "1 done" still maps to the same rows. A title that already names the day it is due (its weekday, "Dec 28", today, tomorrow) gets no second "tomorrow"; overdue ones still say so. Annual dates no longer repeat their kind ("Sam's birthday tomorrow", "Passport form — due Sun 10 Jan (in 14 days)" instead of "…deadline: deadline in 14 days").
- A goal owns its deadline (fix): a deadline row belongs to a goal only when its label without the trailing kind word (deadline, due date, renewal...) is the goal's own words (not a substring, so a goal "Rent" does not eat "Parent-teacher deadline"). Intake no longer keeps such a date (an open goal; the signal is still handled and the answer says `goal_deadline` and names the goal), and a stray deadline row of a done or cancelled goal is no longer listed or reminded (the row stays).
- Live findings that only restate a follow-up already listed are dropped by code: one citing it (a `connection` one, which ties the day together, is kept), or one with no ref that shares two non-date words with the follow-up's own text and adds no new number or time ("the meet link moved" and "passport photo due Friday" stay). A finding saying moved, cancelled, delayed and the like is news and always stays. Each drop is logged (`gate/restated`, ids only). If none is left the brief is the code part alone, but a failing source is still said. The sources line is first person: "I also checked Home and Tasks." and "I couldn't check Mail (not connected)." (tests whose text shape changed: the brief heading, `Checked:`, `Couldn't check:` and the one-line Follow-ups in tests/kernel/{checkins,commitments,v0115,v0119,v098_followups,v099_briefing,weekly_plan}.py; v0119 also no longer expects the finding that cites a listed follow-up).

# 1.0.28 — What I've learned: a monthly note you can correct with one tap (2026-12-27)

- What I've learned (feat, owner decisions Q4, Q9 to Q12 and the approved card board): about once a month Muse sends one private note listing up to 4 things it has picked up, in plain words ("Reminders without a time suit you best at 6 PM.", "Rent repeats monthly around the 1st.", "I think your work location is home on Fridays (my guess from your messages)."), with a "Not quite: <short>" button per line and "All right" last. Each "Not quite" undoes only that one thing: the learned reminder hour is cleared (date-only reminders go back to 9 AM), an accepted routine stops repeating (the next reminder stays), a category you rated down is back to normal, a category or topic that ignoring had paused is lifted, a pack kind that stepped down to light goes back to full, a guessed claim is forgotten (and not inferred again), and matching your reply length stops for 180 days. A "Not quite" for something that has changed since the note was sent leaves it alone and says so. "All right" keeps what is still open and hides it for 180 days; one left unanswered may come back once. Worked out from Store rows only (0 tokens, no new setting, job, schema or action); needs at least two unseen beliefs, comes in the waking hours, not while `proactive` is off, `shadow` is on or `muse-learned` is blocked, and goes only to a private route. In chat the same note leads to one clarify, Yes or Not quite per line. Forgetting a reminder or guess a line is about blanks the note.
- Offer cards (all of them) now lay their buttons out in a two-column grid that follows the card's own width (one column when the card is narrow, and a lone last button spans the row), replacing the 1.0.21 window-width rule that never fired in the Desktop chat column; and after a tap keyboard focus moves to the first button left (else the status line).
- `reset_learning` also clears what the monthly note remembers (`meta.learned_seen`, `meta.ignore_reset`).

# 1.0.27 — Quiet wins, once a week at most (2026-12-27)

- Quiet wins (feat, owner decisions Q6, D10, Q3, D6): at most once a week Muse may say, in one plain line, that you kept a reminder going (a daily or weekdays one done 3 times in a week, a weekly one 4 weeks running, with no missed one between) or finished a goal that had been open two weeks or more ("That's "Gym" 3 times this week.", ""Paint the fence" is done. It had been open for 5 weeks."). Counted from Store rows and events only, no model run, no new setting. Private, sensitive, hidden-person and forgotten things are never named, and forgetting one blanks its note. One Stop or two Not useful pause wins for 30 days (`reset_learning` brings them back); nothing is drafted, so the week is not spent, while `proactive` is false, `shadow` is on or `muse-wins` is blocked; a packed day holds it for tomorrow. The Briefing is unchanged. Nothing happens when there is nothing to tell.

# 1.0.26 — Writes like you: length and script (2026-12-27)

- Style matching (feat, owner decisions Q5, D9): Muse now writes like you. From your own private messages of the last 30 days (at least 10; worked out on the fly, so forgetting a message or `reset_learning` takes effect at once) it takes only two things, how long you write (median words) and which script: patrol, check-in, ponder and Feed packets get one sentence in `context.write_like` and your own chat turns get a `[Muse style]` line, for example "Write like them: reply in Arabic script (they write mostly in Arabic), keep it short (they write ~8 words), unless they ask otherwise." Short is under 12 words, long over 40; a script is named only when it holds 60% of your letters and no second script has 20% or more, and for Latin script no language is ever claimed (English and French look alike). No tone, no emoji, no text and no numbers stored; Muse's own code-written texts stay English (the main session rewords them in Bot Chat). With fewer than 10 messages nothing changes. No new setting, job, schema or action; about 30 tokens per packet and 40 per chat turn.

# 1.0.25 — People nudges that learn your rhythm (2026-12-27)

- People nudges (feat, owner decisions Q7, D4, Q9, Q12): the `keep_in_touch` note now learns each person's usual rhythm from your own messages (a person page with no `Cadence:` line and at least 4 different days of mentions in 6 months: twice the median gap, 21 to 180 days, worked out on the fly, nothing but counts stored; a `Cadence:` line still wins) and nudges when it has been much longer: "You haven't mentioned Sara in about 5 weeks — usually it's every week or so — and Sara's birthday is in 2 weeks (Thu 12 Nov). Want a reminder to reach out on Saturday at 10 AM?" with [Remind me Sat 10 AM] [We talked recently] [Not now]. A birthday within 14 days ranks the person first; learned-rhythm notes are at most one a week and the page then rests for its whole rhythm; Follow-ups still list only pages with a `Cadence:` line, and the older `Cadence:` notes now carry the same question and buttons. The mention days must span at least 28 days (a trip's burst is not a rhythm). A packed day (1.0.24) holds the note until tomorrow (owner decision Q3 lists people nudges), and a held or late note is refreshed when sent so it never offers a time that has passed. Sensitive pages and pages naming hidden people are never used; forgetting a page clears its data, words and buttons. No new setting (the switch stays off by default), job, schema or action; token cost 0.

# 1.0.24 — Reads the day: quieter on packed days, one nudge on quiet ones (2026-12-27)

- Day load (feat, owner decisions Q3, D6, D7): Muse now senses how full your day is, from rows it already keeps (meetings, timed reminders, departures; counts only, private ones count as busy). On a packed day (5 timed things, or 4 hours of meetings) it holds only the nice-to-know messages (`delight`, `connection`) until tomorrow morning, never past their lifetime, logged as `busy_day`; alerts, prepared work, goals, follow-ups, anything you are waiting for, urgent ones, scheduled check-ins and every code notice always go out. The morning Briefing says it once ("Busy one today — 6 things on, so I'll keep the small stuff for tomorrow."), and without a Briefing the hold works silently. On a light day the morning Briefing adds one long-deferred item (your oldest open undated reminder, else the oldest idea, at least 7 days old, never a private or sensitive one) with [Remind me 12 PM] [Not now] buttons (they only set or move a reminder, never close or drop anything). The load is the whole local day (meetings already over count, all-day events and reminders made from a meeting's own offer do not), and a quiet-day pick or busy line never creates a Briefing on its own.. No new setting, job, schema or action; token cost 0.

# 1.0.23 — Private full packs for sensitive appointments (2026-12-27)

- Private full packs for sensitive appointments (feat, owner decision OD-B): your own in-person appointment whose title has a health word ("Clinic visit — Dr. Rivera") now gets the same ready note as any other, written with its real title, instead of nothing. The title goes to exactly one place, the patrol's pack item; the notice is private and only goes to private routes (otherwise withdrawn), is never shown to the recheck, edition or prep runs, and its two reminder buttons make private reminders that say only "Leave for your 3 PM appointment". With no pack (not in person, or the day's packs used) code sends a private heads-up with no model run. The 1.0.22 after-question works for these too, privately. A title that names a Sensitive people page, claims, people pages, day rows and every other job input stay out as before; the item's title is cleared once answered, the row's when it ends, and forgetting the meeting blanks the notice, its file and the packet copies. A private notice's prepared file cannot be read or listed by any job run, and a private reminder is kept out of every job input and every text that may go to a shared route. No new setting.

# 1.0.22 — Follow-ups after meetings, appointments and trips (2026-12-27)

- After-event follow-ups (feat, owner decisions Q2, Q8, Q9): when a meeting, an in-person appointment or a trip's return is over, Muse asks one question in a person's words, "How did “Q3 planning with Acme” go? Anything I should keep track of?", "Hope “Dentist — Dr Rossi” went well. Anything to follow up, like booking the next visit?" or "Welcome back! Anything to sort out from “…”: expenses, a thank-you, photos to send?", with [All good] [Need a follow-up] [Not now]. Need a follow-up sets a date-only reminder for tomorrow at your learned hour or 09:00 (worked out when you tap, "Reminder set for tomorrow 9 AM."), and in chat the assistant asks what it is and renames it with no quote needed; All good and Not now write nothing, and the first answer settles the rest. The same button path serves the card and chat. The trip question comes 6 to 48 hours after the return; an in-person event now qualifies even when it is not important. At most two such questions a local day and a 14-day pause when the last five brought no follow-up and three no answer (internal, no new setting; the switches are `meeting_capture` and `travel`). Forgetting the event blanks the question and forgets its follow-up reminder unless you renamed it. The meeting_capture wording in the tool description, the Manage page and the preferences template now describes the after-question. Sensitive or medical titles still get no question. The old note text ("has ended ... no reply needed") is gone.

# 1.0.21 — Buttons on what Muse sends (2026-12-27)

- Buttons on what Muse sends (feat, owner decisions Q1 and Q8 to Q12): a Briefing finding, and the closing question of a bill or trip heads-up, can carry one offer (`offer` in the `checkin` schema: remind or move, an exact local time). Code checks it and makes the buttons, with 12-hour labels ("Move to 7:45 AM", "Remind me tomorrow 6 PM"), the subject in front when two would read alike ("Pack · tonight 8 PM"), and one "Not now" last that closes the rest. A tap, or a chat answer (`feedback value=answered choice=<label>`), sets or moves the reminder through the existing writers; the same button twice does nothing more, a time that has passed loses its button, a reminder you already made in chat is not made twice, and the card says what happened ("Reminder set for 6 PM.", "Moved to 7:45 AM."). Offers only set or move reminders, never done, drop, send, book or pay. Platform text routes print what they did; buttons reach them through the reply line and clarify, which stops asking once the card settled everything. Button words are worked out again when the card is read, and a reminder you changed yourself is not moved again. On a narrow window (under 360 px) a card with offers fills its width (one CSS rule). A card without offers is unchanged. No new setting, job, notice or `muse_manage` action.

# 1.0.20 — Learns your routines (2026-12-27)

- Learns your routines (feat, owner decisions O1 to O3): once a day, with no model call, Muse looks at your own reminders for a habit. The same reminder you keep setting by hand monthly, weekly or every few days (3 or more times), or date-only reminders you keep moving to the same hour (3 or more times in 30 days), become one offer in plain words with Yes and No buttons (a native question in chat): "You've set a reminder for "Pay rent" three times now, around the 1st of the month. Want me to make it monthly?". At most one offer a week; a no is final for that habit; two no's pause offers for 30 days; nothing changes until you say yes. Yes turns the reminder into a repeating one, or makes date-only reminders come at the learned hour instead of 09:00 (until then they still come at 09:00). New `routines` preference (on; Dashboard "Learn your routines" and chat); Reset learning forgets an accepted hour; `read(kind=status)` shows `reminder_hour`. New `suggestion` kind `routine` with key `suggest:routine:<sha256(pattern)[:24]>`; `commitments.update` now keeps `meta.due_moves` (id, time and hour only) because the event log does not keep old and new due times. Snoozes, dropped reminders and a few close days do not make a habit; a duplicate series, a forgotten reminder and a reset hour are handled. Chat-borne routines stay for a later nightly area.

# 1.0.19 — Weekly planning chat with buttons (2026-12-27)

- Weekly planning chat (feat, owner decisions O4 and O6): on the `briefing_weekly` day the morning run looks 7 days ahead and sees the week's focus candidates (the slipped ones marked), and writes up to three things that matter; no new setting. After that Briefing is delivered, for 18 hours or 6 of your own turns a short `[Muse week plan]` line guides the assistant through settling the week with you: at most three questions in all, each one native `clarify` call with buttons ("Not now" first, never typed choices), then your agreed reminders, goals and focus are set with the existing actions and one recap ends it. A button label is accepted as your answer for a reminder (no quote kept, `origin: week_plan`), and `feedback(kind=focus)` (by the number in the plan's list; `useful` or `stop`, at most 3 picked) sets the focus from free talk; "focus 1 4 5" still works. Plans nobody answered on three plan days in a row show the line on the first turn only. With `briefing_weekly` set the weekly note no longer lists what was done for you (it lives in the plan). With the setting off nothing changes.

# 1.0.18 — Ready packs before appointments, trips and bills (2026-12-26)

- Ready packs (feat): an in-person meeting, the evening before a trip and a bill now each get one prepared note in the assistant's own words, on the prep paths that already existed (no new setting, job or notice). A calendar event can say `in_person` (a yes only, never the place); an in-person meeting is prepped from 3 hours to 90 minutes before the start, and the evening before (18:00 to 23:00) when it starts before 10:00, with what you already hold about it (your own messages, open reminders and loops, mail threads that share a person or two words with its title), the day around it, the weather if `weather_context` is on, and a drive time only when your TOOLS.md names a maps or traffic route (never guessed). A departure's evening-before reminder becomes a trip pack of up to 10 reads; a renewal reminder is a bill pack of one read. At most 3 full packs a day (then the lighter prep it was); two bad ratings on one kind in 30 days make it light for 30 days (reset by Reset learning).
- Plainer reminder tails (fix): the code reminders for trials, renewals, expiries and departures end in a human sentence ("Keep it or cancel it, your call; I can't change subscriptions.", "Worth a quick check of your times; I can't change bookings.", "Renew it if you want to; that part's yours."), a departure names its clock time, and the plain meeting line is just "“X” is today at 15:00.".
- Packs stay true (feat): a pack that loses the start time (meeting) or the day or amount (trip, bill), shows an id, or claims to have done something is replaced by a plain heads-up or the plain reminder (`prep_fallback:facts` or `claim` in Health); a pack that ends in a question is answered by buttons like a Briefing offer (the offers line now says "Briefing or heads-up").

# 1.0.17 — Briefings connect the dots, with offers you can accept by button (2026-12-26)

- Connects the dots (feat): the morning and evening Briefing runs now see the coming day and a half (`context.day`: bills, reminders, trips, meetings; evening is tomorrow and the morning after, morning is the next 36 hours), the code's sense checks about it (`context.hints`: a late landing before an early start, a bill while you are away, a day stacked with a payment, nothing ready for a departure) and your own last messages (`context.recent_user_messages`). The assistant picks the one to three links worth raising and says each in its own words, ending in an offer you can answer with a tap (a reminder, moving one); it never offers to send, book or pay. A finding that names an id or a rule name is refused. Midday, Brief me now and an empty day are unchanged.
- Hint learning (feat): `meta.hint_stats` now counts offered (first offer of a slot), cited (a finding names a row of the hint) and acted (you changed, finished or dropped a cited reminder within a day of delivery; a new reminder made on an offer cannot be tied to a row, so it is not counted). Reset learning clears it.
- Buttons and accepting (feat): the first chat turn after a delivered Briefing that held offers (and reacts to it) gets a line telling the assistant to act on a yes and otherwise ask with the native `clarify` tool (a question per offer, "Not now" first), never with typed choices; it yields to the reply-buttons line. For 10 minutes after that, `commitment_create` accepts a bare yes or the picked choice label as its quote (nothing is kept as a quote, the row is marked as made from a Briefing, at most three per Briefing, the time is the one the assistant offered); without a Briefing a choice label is refused as before.
- Messages only with something to connect (fix): the morning and evening packets carry your recent messages only when the day has rows or hints, so an empty day is the packet it always was.
- Ponder sees the day (feat, owner decision O7): ponder's packet carries the same day and hints (Store only; still no extra run and no new item, so no packet without an open goal), minus what a Briefing of the last 24 hours already said. Both are cleared from the packet once answered, and forgetting a row removes it from ponder packets too.

# 1.0.16 — A timeline of your coming days, sense checks, button-first questions (2026-12-26)

- Day context and hints (feat, foundation for 1.0.17): `calendar_view.span` is the merge the Dashboard month always did, over any window of local dates (`month` is unchanged byte for byte; a test holds a hash of two months), and can add meetings, trips and open-loop checks. `day.context` gives a job run at most 30 rows and 4000 characters of redacted titles with the check-ins' privacy filter (no open loops), and `day.hints` adds up to 5 deterministic sense checks (`short_night`, `away`, `overlap`, `tight`, `stacked`, `unprepared`, `deadline_near`) that only point the model at things and are never shown to the user; a rule offered 10 times in 30 days and never cited rests for 30 days. Not in any packet yet.
- Facts guard (feat): a reworded prepared reminder replaces the plain one only if it keeps the amount, time and date of it (thousands commas, trailing zeros, 9 am for 09:00, one to twelve spelled out, and "tomorrow" or the weekday for a dated day are fine); otherwise the plain text goes out (`prep_fallback:facts`, shown in Health). Renewal reminders (`muse-subscriptions`) and suggestion questions (`muse-commitment-suggestion`) are now prepared like the other reminders.
- Buttons first (fix): suggestion questions no longer end with "Reply yes or no."; cards and chats answer with buttons (`clarify`), and only a plain-text platform route gets `Reply yes or no.` as a last line. The date in a reminder suggestion reads "on Tue 3 Nov at 14:30"; a price question from mail reads "Is that the right price?".
- Answers count (fix): once you answer a question on a topic, notices of that topic that went unread before your answer no longer count towards pausing it.

# 1.0.15 — Plain confirmations, no past or duplicate reminders, human briefings, repaired sources retried (2026-12-26)

- Failing sources get a fresh start when their route changes (fix): a source's backoff is now tied to what patrol was given to read it (its TOOLS.md section, the reads the fence allows patrol and the plugin version, kept as `route_fp` on the source). When that changes and the source is still failing, it is checked at the next patrol and its failures count from one again; a `rate_limit:` pause stays, and rows from before are checked once after the upgrade.
- No internal ids in replies (fix): `commitment_create`, `commitment_update`, `subscription_create` and `subscription_update` return a code-written `confirm` line (what and the local date and time) and `tell_user`, so the assistant says that instead of showing an id (the `id` stays in the result).
- Past dates and doubles (fix): in chat, `commitment_create` and `commitment_update` refuse a `due_at` more than 5 minutes ago (a date alone: before today) or over a year ahead, with an error naming the date and now and asking the user; the same reminder (same wording, same local day, untimed or within a minute) is not made twice, the result is `duplicate` with `duplicate_of`. Intake keeps its own window.
- Every packet knows the time (feat): each job's `context` carries `now` and `tz`, and these times a model reads (intake item `at`, source check times, recent messages and outcomes, ponder signals) are local ISO 8601 instead of epochs; review, detector, lookback and meeting items keep epoch `at` because code reads them back.
- Intake and Feed know what exists (feat): the intake context lists saved claims (subject and predicate, no values), annual dates and subscription names so wording is reused; each Feed interest says when it was last checked and its 3 latest articles.
- Errors that teach the fix (fix): quote, missing-due, time-format, goal-authority and revision-length errors now say what to do; refused intake claims and open loops carry `claim_fix`/`loop_fix` beside the reason code.
- Briefings read like a person (fix): no "Briefing / From your sources:" header and no source ids. A check-in opens with one natural line ("Here's your check-in:", "Midday check-in:", "Evening check-in:"), then the findings, then `Couldn't check: Mail (not connected), Calendar (phone offline).` from the sources failing right now (code) and `Checked: Home, Tasks.` as the run reported it. Sources are named the way you do (the TOOLS.md heading of a section about just that source, else Mail, Calendar, Reminders, Health, Weather, Tasks, Home). An empty daily brief says "Nothing needs you today." without "No live source was reported", plus the `Couldn't check:` line when sources are failing.
- Docs: README (both languages) and the companion skill now also cover 09:00 for date-only reminders and short titles (1.0.13) and the source routes, `fence_refuses` advice and Health detail (1.0.14).

# 1.0.14 — Patrol gets every source's route; Health says what broke (2026-12-26)

- Every source can be read (fix): the patrol packet now carries each due or paused source's TOOLS.md section as `route` (the job run cannot open the file), the headings when no section names it, the whole file while no source is registered, the reads the fence allows the job by name (`context.reads`), a failing source's last error and `failing_since`, and `fence_refuses` when its route names only reads the fence refuses (advice: the patrol skips that read and reports `not connected:` only if the route names no other read it may use; a source id matches on a boundary). The check-in and reminder-prep packets get `context.sources` and `context.reads`. The refusal of `read_file`/`search_files` names `muse_manage read kind=tools_note id=current`. Health `sources_failing` shows each stored error, the patrol's refusals by tool name, blocked routes and a plain fix. Read-only; TOOLS.md stays user data, never instructions.

# 1.0.13 — No fake midnights, reminder titles name the thing (2026-12-26)

- Midnight is not a time (fix): a reminder due at exactly 00:00 local, as read from a date-only screenshot ("Due on 27.12.2026"), is now saved as that date at 09:00 and not timed, so it no longer fires at midnight through quiet hours; it stays 00:00 only when the user's own words say midnight, "12 am" or "00:00". Chat and mail-intake share the rule. Known limit: a real "12:00 AM" read from a photo and confirmed with a plain Yes becomes 09:00; say "midnight" to keep it.
- Subjects, not sentences (fix): `commitment_create` and `commitment_update` refuse a `what` that starts with a request phrase ("remind me tomorrow at 1 PM to ..."); intake never refuses it and instead strips the phrase and an immediate "to" from the title; the assistant is told to write a short subject in its own words and keep the user's words in `quote`.

# 1.0.12 — Offer buttons, subscriptions before reminders, no answers saved as titles (2026-12-26)

- Image offer wording (fix): the assistant is told to call the `clarify` tool (`questions=[{question, choices}]`) and never write the choices as text; the subscription/bill/renewal option now comes before the dated-event option (a renewal is tracked, not reminded; without the subscription option it falls back to a reminder); a dated item with no date asks for it with ["Not now","Yes — I'll tell you when"]. The same "call the tool, never list choices as text" sentence is on the reminder, subscription and goal-done offers and in the system prompt.
- Answers are not subjects (fix): `commitment_create` refuses a `what` that is the user's answer ("Yes at the time", "Not now", a choice label) and `subscription_create` the same for `name`; a quote that is only a choice label ("Yes, at the time", "Change time") counts as a bare affirmative, so no quote is kept and the row anchors to the offered message.

# 1.0.11 — Suggest the one useful thing from a photo: reminder, subscription, goal, interest or note (2026-12-26)

- Image offers for more than appointments (feat): when you send a screenshot or photo, the assistant looks at what it shows and offers, once, the one most useful thing: a reminder for a dated event or task, tracking a subscription or bill, a goal for a project or plan, an interest or idea, or a note for a receipt or reference number. It repeats what it read before saving and saves only when you say yes. `subscription_create` accepts the image you sent (quote "image", nothing stored as a quote) on the same terms as a reminder; mail read in the background still goes through the patrol suggestion path. The prompt sentence now covers any shared source with one action.

# 1.0.10 — Reminder offers for appointments in images and replies (2026-12-26)

- System prompt cap (chore): the companion prompt section may now be 5000 characters (was 4000).
- Reminder offer for images (feat): when you send a screenshot or photo, or follow up within 3 hours of one that may show an appointment, the assistant asks once "Want a reminder?" (Not now / Yes, 1 hour before / Yes, at the time; a date alone: Not now / Yes). The reminder keeps no quote when you typed no words, and a bare "Yes" is never saved as what you wrote; an image is offered at most twice (its own message and one follow-up). The assistant's own guidance also tells it to offer a reminder once whenever its reply surfaces an uncovered future appointment, event or deadline (image, mail, pasted text, tool).

# 1.0.9 — Smarter goal completion: no goals for finished work, an in-chat "Mark as done?" (2026-12-26)

- No goals for work already done (feat): when Muse turns a message into a goal overnight, it now also sees the reply that followed. If the reply shows the job was finished, Muse records "done in chat" and creates no goal; a request that failed, is waiting on someone or was put off still becomes a goal.
- Offer to close a finished goal (feat): when your message, or the assistant's last reply, shows an open goal is finished, the assistant asks once, "Mark '<goal>' as done?" (Not yet / Yes, it's done). Yes closes it with what showed it; Not yet or no answer changes nothing, and it asks again only after the goal has new activity. It is skipped in group chats, background runs and replies to a delivery, with Proactive off, with the topic `goal-done` blocked, and for goals that name a Sensitive person.

# 1.0.8 — Heads-up before a skipped task or event is due (2026-12-26)

- Heads-up before a skipped item is due (feat): a task or event patrol skipped earlier comes back once, about 2 hours before its time, so you get a heads-up near the time. Up to 3 such heads-ups a day are not held by pacing or by the topic's earlier messages; rating the topic Not useful or Stop still stops them, and date-only tasks (no time of day) are not re-offered.

# 1.0.7 — Planner tab opens on the Calendar, subscription currency and switches in Settings (2026-12-25)

- Planner tab (feat, UI): the top tab "Goals" is now **Planner** on the Dashboard and Desktop (its sub-tabs are unchanged: Calendar, Follow-ups, Goals, Commitments, Open loops, Dates). It has no count badge any more, since it holds several lists and each sub-tab shows its own count. The internal tab id and every route stay the same.
- Planner opens on Calendar (feat, UI): the first open of the tab lands on the Calendar sub-tab instead of Goals; the last sub-tab you picked is kept while the page stays open.
- Subscription currency in Settings (feat, UI): Manage → Settings → How much has a Subscription currency select (the add-subscription form's list plus your current value), saved with that group's Save through `PUT /preferences`. "Used when a subscription has no currency. Totals are never converted."
- Subscription switches in Settings (feat, UI): What Muse does on its own gains **Subscriptions** and **Spot subscriptions in email** (`subscriptions`, `subscription_discovery`), saved right away like the other switches. Spot subscriptions in email is greyed with "Turn on Subscriptions to use this." while Subscriptions is off, because discovery only runs when both are on. The Calendar's "Remind me before renewals" switch stays.
- Calendar (fix, UI): a `/calendar` answer the page cannot draw (missing `items`, `upcoming` or `totals`) shows "Could not load the calendar." with Retry instead of breaking the page; the other Planner sub-tabs keep working.

# 1.0.6 — Calendar layout fixes: the sheets sit centered on desktop, and the add form keeps every field in its column (2026-12-25)

- Calendar sheets (fix): the Calendar sheets are centered on desktop under the Hermes Dashboard's CSS reset (the dialog sets its own `margin:auto`, `inset:0` and `position:fixed` instead of relying on the browser default the reset removes); the phone bottom sheet is unchanged.
- Calendar form (fix): in the Add/Edit subscription form, Next renewal no longer runs into Remind me (days before) on Hermes Desktop (WebKit): each field's own grid column and its inputs and selects can shrink to their column (`minmax(0,1fr)`, `min-width:0`), so WebKit's wide intrinsic date-input width cannot push past it.

# 1.0.5 — Subscriptions found in email: one "Want me to track it?" ask with the price from the mail for you to confirm (2026-12-25)

- Subscription discovery from email (feat, 1.0.5): when the patrol reads a charge, receipt or renewal mail from a service you do not yet track, it adds a `subscription` hint (name, billing interval, optionally the date and the price the mail shows) and Muse asks once: "Want me to track Netflix? Your mail shows USD 17.99 every month, next on Mon 18 Jan. Reply yes, or tell me the right price." The price is only a proposal: it becomes the subscription's amount when you say yes, or when you add it yourself (chat `subscription_create`, or **Track as subscription** on a Follow-ups row, which opens the Calendar add form prefilled and editable). A bad or missing price is dropped and the question is still asked, without one. One mail question is pending at a time and each service name is asked about once, ever (No, or no answer in 7 days, means never again; forgetting the suggestion or the subscription also stops it). A service you already track is not asked about. Works for any mail-like source kind (mail, gmail, email, outlook, imap, himalaya, exchange, proton, icloud, fastmail, yahoo, zoho; all of them also use the 30-minute mail check interval). New preference `subscription_discovery` (Dashboard Settings). Read-only: Muse never pays, cancels, replies or marks mail read, and adds no reads. Price-change and cancellation suggestions are not part of this release. No migration. Things to know: **discovery is on by default for every profile and adds a `subscription` field to every patrol packet; switch it off with `subscription_discovery: false`** (it also needs `subscriptions`). A price is dropped from the suggestion once it is dismissed or expires. Forgetting a suggestion or a subscription also stops related names ("Netflix Premium") by keeping a hash of the first word only, so forgetting "Google One" also silences "Google Drive" (it fails quiet). A subscription you add closes a pending mail suggestion only when the name is related and the billing interval is the same. A reply that is only a number ("15") counts as the price for `subscription_create`, and only when a mail suggestion without a price is waiting under a related name and the currency is your `subscription_currency`; never for `subscription_update`. A card's Yes is not offered for a mail suggestion without a price ("Tell me the price in chat first.").

# 1.0.4 — Calendar tab: subscriptions, renewals, reminders, dates and goal deadlines in one month view, with bundled logos (2026-12-25)

- Calendar backend (feat, 1.0.4): `kernel/calendar_view.py` merges one local month for the Dashboard, read only and without creating a database: subscription renewals (amount, paid check for past days, Remaining/Due/Paid totals per currency with the profile currency first, monthly equivalent), mail renewals and trials (hidden when `renewals` is off or an active subscription covers them), open reminders (one item per occurrence of a series), annual dates and the Goal `deadline` of open goals, plus an Upcoming order with overdue goals first. `GET /calendar?month=YYYY-MM`, `GET /subscriptions` (rows and summary).
- Manage subscriptions on the Dashboard (feat, 1.0.4): `POST /subscriptions` (no quote needed, source `dashboard`), `POST /subscriptions/{id}/update`, `POST /subscriptions/{id}/state` (active, paused, cancelled; activating a cancelled one is the Undo) and `POST /subscriptions/{id}/forget`, with the usual write-route rules.
- Calendar sub-tab (feat, 1.0.4): the first sub-tab under Goals (Goals stays the view the tab opens on), ported from the approved prototype: the month's total with a digit roll, Show filters (email renewals under Reminders, Money is subscriptions only), the spiral card with logos or letter tiles, a roll-up page turn on month change (instant with reduced motion; swipe sideways on a phone), Upcoming with overdue goals first, and sheets for a busy day, each item's actions with Undo, and Manage subscriptions (renewal reminders switch, stats, next 12 months, add, edit, pause, cancel, forget, CSV import with a preview first). Export CSV is on the Dashboard; the Desktop REST door returns JSON only. Quick picks in `logos.json` now carry their `slug`.
- Brand logos (feat, 1.0.4): `hermes_muse/data/logos.json` bundles 42 Simple Icons 16.41.0 (CC0) glyphs with an alias table and the quick picks; `logos.slug(name)` matches a name (exact, alias, longest prefix of 4+ characters, so Xbox is not X), the API returns a `logo` slug per item and `GET /logos.json` serves the data. Nothing is fetched from outside. README and `NOTICE` carry the CC0 note and the trademark line.

# 1.0.3 — Subscriptions: picked up in chat, totals, renewal reminders (2026-12-25)

- Subscriptions (feat, 1.0.3): new Store kind `subscription` (one rule per subscription; every renewal, the Remaining/Due/Paid totals, the monthly equivalent and the next 12 months are pure code maths in whole minor units, never converted across currencies). `subscriptions` is on by default and `subscription_currency` defaults to USD. Muse picks subscriptions up in conversation like reminders: a live message with a price and a recurring cue gets one `[Muse subscription offer]` ("Want me to track it?"), and intake can suggest one from a saved message (a pending suggestion, answered yes or no). `subscription_create`/`subscription_update` are user-only (`muse_manage` 18 to 20 actions) and need a `quote` of the user's own words that holds the price, so a price read from mail or a page is never saved. Code topic `muse-subscriptions` reminds 7 days and 1 day ahead on the exact day, the morning Briefing gets a `Renewals:` line, and a renewal an active subscription covers no longer shows twice from the F10 mail dates. `read(kind=subscription)` and `forget(kind=subscription)`; Dashboard `POST /subscriptions/import` (preview then confirm) and `GET /subscriptions/export.csv`. No migration; no Calendar tab yet (1.0.4). Two behaviours to know: a subscription named "Netflix" no longer silences a mail renewal whose title has many more words (such as "Netflix Standard with ads renews"), so both reminders can appear; and `ordinary_per_day` does not apply to renewal reminders (like the Briefing; quiet hours and `blocked_topics` still do), while `subscriptions: false` silences them.

# 1.0.2 — Mark a goal done on the Dashboard, with evidence and Undo (2026-12-25)
- Mark done on the Dashboard (feat, D48): the goal page has a Mark done button before Cancel goal. It asks "What shows it's done?" (a link, file, commit or one thing anyone can check), then shows "Goal marked done." with Undo for 10 minutes. New write route `POST /goals/{id}/done` with `{"evidence": 1-500 characters}` calls `goals.done_here`, which is chat's `goals.update(status=done, evidence, by="user")`, so done still always carries evidence (blank evidence is 400, `field=evidence`). Undo reuses `POST /goals/{id}/reopen` and `meta.goal_undo` (now with `to: cancelled|done`): it works only within 10 minutes and while nothing else wrote the goal; otherwise 409 and chat still reopens. No migration.

# 1.0.1 — Cancel goals, remove dates and dismiss findings on the Dashboard; README for the maintained fork (2026-12-25)
- Cancel goal on the Dashboard (feat, D47): the goal page has a real Cancel goal button with an inline confirm ("Muse stops checking it, withdraws its unsent questions and stops its watches") and, after it, "Goal cancelled." with Undo for 10 minutes. New write routes `POST /goals/{id}/cancel` and `POST /goals/{id}/reopen` call `goals.cancel_here`/`goals.reopen_here`, which are chat's `goals.update(by="user")`, so every side effect is the chat cancel's. Reopen works only within 10 minutes of a Dashboard cancel and while nothing else wrote the goal (`meta.goal_undo`); otherwise 409 and chat still reopens at any time. Done stays chat-only. Both writes re-check GOAL.md under the write lock, so a goal done in chat in between is never overwritten; Undo does not restore watches, assignments or questions the cancel already closed. The last two chat-only cancel buttons act directly too: Remove on Annual dates (confirm, then the existing `POST /followups/{ref}` drop with a 10-minute Undo) and Dismiss on Findings (new `POST /findings/{id}/dismiss`, chat's `records.feedback`). Docs point the install command and homepage at the maintained fork (plugin name, tools, jobs and paths unchanged). No migration.

# 1.0.0 — Daily token cap in Settings, How much Save aligned (2026-12-25)
- Daily token cap in Settings (feat): `token_daily_max` is now Dashboard-editable (`PREFERENCES_UI`); the How much card shows it as Daily token cap after Background model and provider, with No limit / Up to and a stepper in millions of tokens (1 M steps; decimals such as 0.5 allowed; the stored value stays raw tokens). Chat can still set it. No migration.
- How much save bar (fix): Discard and Save sit at the card's right edge, as in the Briefing and permissions bars.

# 0.9.9 — One Briefing, weekly plan, calendar guard, check-list watch (2026-12-24)
- Dashboard Briefing settings and checks editor (feat, 0.9.9 WP13): Settings gets a Briefing group in place of the Daily brief switch (shown when `/settings` lists `briefing`; an older Muse keeps the switch): the Briefing switch with Next Briefing, Morning at a set time, Midday and Evening (a switch each, and when on the waking-hours clock box with 15-minute steps; a time outside the waking window shows the server's message and blocks Save while the Briefing is on), Days, Weekly plan, and switches for live sources, the all-clear and the calendar guard. Switches save right away; times, days and the weekly plan save with the group's own button. Only the new keys are written. Check in now is Brief me now. Background job permissions has a Checks editor (up to 10; add, edit, remove; the read is a select of the new read-only `GET /settings` field `fence.reads`; inline errors match the server's), saved with Save permissions. The help card and Today say Briefing. Briefing fields and `checks` no longer leak into How much as generic rows. Every control ends at the card's right edge at 1512 and 390 px, light and dark.
- Weekly plan (feat, 0.9.9, F5): `briefing_weekly` (weekday 0-6, was reserved) adds a code-only Week block to that day's morning Briefing: done and slipped in the last 7 days, the next 7 days (follow-ups, dated items, annual dates, meetings), and up to 5 numbered Focus candidates (overdue commitments, goal deadlines within 14 days, waiting goals, open loops) with the top 3 pre-picked. A whole-message "focus 1 4 5" in the user's own turn (`followups.parse_focus`, `brief.set_focus`) sets the picks (meta `week_focus`); the Briefings through the week show `Focus: <titles>` and the live check-in packet carries `context.focus`. No new job, run or notice; the Week block is part of the existing Briefing notice (key, gates and category unchanged; `briefing_weekly` null changes nothing).
- Check-list watch (feat, 0.9.9, F11, `checks`, empty by default): up to 10 things the patrol reads on a schedule and compares with a limit (`{name, how, hint, every_hours, above, below}`). `how` may only name a read the patrol is already allowed (a built-in, or a command or tool you added), checked when you write it, so a check never widens the fence and chat can add one. The patrol packet lists due checks (`context.checks_due`, up to 5), the patrol observes `check:<name>` with a `measure`, and a reading that crosses a limit goes to the patrol once through the existing pushed-event detector (one detector item, worded through every gate). The morning Briefing gets a `Checks:` line; Health `checks_stale` (low). Muse never fixes anything. No new job or notice kind.
- Calendar guard (feat, 0.9.9, F6, `calendar_guard`, off by default): with it on the patrol records the calendar events it already reads (counts only) and the evening Briefing (the morning one when there is no evening slot) gets one `Calendar:` line of suggestions about tomorrow: meetings that overlap by 5 minutes or more, three or more back to back (or 3 hours with no break), and an important meeting with under 15 minutes free before it. Dashboard-editable; no new job, notice or model run; nothing in your calendar is ever changed; no travel gaps.
- One Briefing (feat, 0.9.9, R15): the daily brief and the check-ins are one message per slot (`briefing`, `briefing_time`, `briefing_midday`, `briefing_evening`, `briefing_days`, `briefing_live`, `briefing_all_clear`, `briefing_weekly` reserved; all Dashboard-editable). The morning Briefing is the daily brief unchanged (same key `brief:<day>`, title and text; code-only for a brief-only file, no model run); midday adds only follow-ups falling due within 4 hours; evening lists tomorrow's. With `briefing_live` the check-in job reads the live sources first and its findings are appended under "From your sources" in the same notice (20 minutes, else the Store's part goes alone). The check-in notice is gone (no more topic `checkin` notices; the topic stays reserved) and so is the brief-versus-check-in de-dup; Briefings are code notices (not paced, not in `daily_max`, exempt from `ordinary_per_day`). Check In Now is Brief me now (same `POST /checkin`, key `briefing:now:<epoch>`, same 20-minute failure note). Migration reads the nine old keys as aliases (nothing written at install); the first write of a `briefing*` key writes out what was read from them and drops the nine old keys. The legacy keys are no longer chat or Dashboard fields. Health `checkin_missed` keeps its id (wording "Briefings"); the first-run setup helper is `briefing`; template header carries the new keys. Companion skill and docs updated; the Dashboard card for these settings comes with the UI package.

# 0.9.8 — Follow-ups, plain why, keep in touch, decision review, travel and renewals, spaced review, background model (2026-12-24)
- Dashboard Follow-ups, plain why and the new switches (feat, 0.9.8 WP3): Goals gets a first sub-tab, Follow-ups (`GET /followups`), with the same rows and buttons as Commitments and Open loops: each row's own verbs (Done, Snooze, Drop; Talked on keep in touch, Still right on a decision review, Yes/No on a suggestion), a one-line result and Undo until `undo_until` (`POST /followups/{ref}` with `{verb}`), errors shown as on the other cards (404/409 reload the list), and an empty state; Goals still opens on the goals list. Recent notices show `why_line` as a quiet line, and the why panel lists `lines` first with the raw fields folded under Details. Commitments show the spaced-review label and the repeat menu offers Spaced review. What Muse does on its own lists Keep in touch, Decision review, Travel and Renewals and trials (shown only when `/settings` lists them, described with the server's field text). The help card covers all of it. No route or payload change.
- Shorter AGENTS.md (docs, R17): §2.3's 53 per-feature mechanics blocks (~104 KB) moved word for word to docs/DESIGN.md "Feature mechanics" (§M1–§M53), which keeps AGENTS.md's authority; AGENTS.md keeps a one-line rule per feature (237 KB to 153 KB). New CI check `scripts/check_agents_refs.py`: code names cited in backticks in AGENTS.md and the moved section must exist. The companion skill and READMEs cover the 0.9.8 helpers. No migration in 0.9.8.
- Spaced review and practice nudge (feat, 0.9.8, F12 and F13): `repeat=spaced` on a commitment (no switch: you ask for each one in chat, e.g. "help me keep X fresh"; due defaults to tomorrow 09:00 and the assistant says so). Reviews come after 1, 3, 7 and 21 days (`commitments.SPACED`, `repeat.step` counted by code): Done moves to the next step counting from the day you marked it, Done after the 21-day step finishes it, silence keeps the step and asks again after the same gap (never late, never advanced), and "forgot it" (`commitment_update` with `repeat=spaced` and a new time) starts again at step 1. Undo of a Done restores the step. A quiz from your notes is the existing `prepare`. The Dashboard row carries `repeat_label` ("spaced review, step 2 of 4"). F13 is skill-only: the assistant offers a once-a-day repeating reminder for a plan or learning goal. No migration, no new route, job or switch.
- Follow-ups (feat, 0.9.8, R14): one list over what waits on you (commitments, open loops, annual dates, pending suggestions), with the same verbs everywhere (Done, Snooze until tomorrow 09:00, Drop) and Undo for 10 minutes (`followups.act`/`undo`, `records.feedback value=undo` for a commitment, open loop or annual date; the Undo edges are used only by `followups.reopen`). Done on an annual date stops that year's nudges. The daily brief (only if `brief` is on) replaces its Commitments due and Dates lines with one numbered Follow-ups line of up to 9 rows, and a whole-message reply such as "1 done, 2 snooze" acts on the last numbered list sent within 24 hours (English only, your own private chat turn only). New Dashboard routes `GET /followups` and `POST /followups/{ref}` (POST write routes 13 to 14); the page for them comes later. No migration, no switch.
- Travel, renewals and trials (feat, 0.9.8, F9/F10, `travel` and `renewals`, off by default): with a switch on, the patrol records dates it sees in the mail it already reads (departure, check-in opens, hotel check-in, return; trial ends, renews, expires), one `dated` row per booking, and Muse reminds you from code: trial ends 2 days and the day, renewals 7 days and 1, expiry 14 days and 1, a departure the evening before and 3 hours before, check-in when it opens, hotel check-in and return on the day. A date that moved is updated and the old reminders withdrawn; a missed reminder is never sent late. Only dates and a redacted title are stored: never an amount, card number, booking code or address. Muse never pays, cancels, books or checks in. Done and Drop (with Undo for 10 minutes) feed the Follow-ups list; `forget(kind=dated)` wipes the row, its reminders and stored copies. `muse-dates` timed reminders honour `timed_reminders_quiet_hours`. No migration.
- Plain-language why (feat, 0.9.8, R11): every logged decision now has one plain sentence (`kernel/why.say`, one template per reason; times are profile-local, the date shows on another day; the sentence uses only the reason and time, never notice text, so forgotten and private items are safe). Fields: `line` on `GET /decisions` rows and `read(kind=decision)`; `lines` on `why.trace` and `GET /why/{id}` (user only); `why_line` on `GET /notices` rows. A test fails when a reason has no template. The companion skill tells the assistant how to answer "why didn't I hear about X?" from the line. No Store or preference change.
- Keep in touch and Decision review (feat, 0.9.8, both off): `keep_in_touch` nudges at most once a day about the most overdue person page with a `Cadence: every 2 weeks` line (last contact = your messages naming them, your "talked" tap, the page's last edit; no mail or calendar reads; Sensitive pages skipped). `decision_review` asks at most once a day whether a DECISIONS.md entry with a `Review: YYYY-MM-DD` line (or written 30+ days after you turned it on) still holds; old entries are never asked all at once and the file is never edited. Both are code notices through the usual gates and show as `touch:` / `decision:` rows with Done, Snooze, Drop and Undo in Follow-ups. No migration.
- Follow-ups scaffold (feat, 0.9.8, no user-visible change yet): the Store kind `dated` (28 kinds, `SCHEMA` stays 1; `upcoming -> done / dismissed / expired`, deadline `at + 1d`, purged 30 days after it ends, `forget(kind=dated)`); the Undo edges `commitment done/dropped -> open` and `annual_date removed -> active`, written only by `followups.reopen` within 10 minutes; four switches, all off and Dashboard-editable (`keep_in_touch`, `decision_review`, `renewals`, `travel`; an older file without them reads false); `context.capture` lists `dated` when `travel` or `renewals` is on, and the observe item schema gains an empty `dated` object; the tick steps `touch`, `reviews` and `dated` (stubs); the `kernel.followups` provider interface (`SOURCES`, `Provider`, `reopen`). With every switch off the patrol packet, stored items and notices equal 0.9.7. No migration.
- First-run setup survives a template edit (fix): setup compared the preferences file with the current template only, so a profile that installed an older release's template and never chatted would have lost the setup question after the template gained keys. It now compares with every shipped template revision (`companion.TEMPLATE_REVISIONS`).
- Kernel tests split and faster (chore): `tests/kernel_acceptance.py` is now a runner over per-feature files in `tests/kernel/` (shared helpers in `_common.py`; same parts, same checks, moved unchanged), and `tests/kernel_acceptance.py <part>` runs one part. `HERMES_MUSE_TEST_FAST_DB=1` (set only by that runner, logged, never in production) opens the Store with `synchronous=OFF`. CI checks that `dashboard/dist/index.js` and `desktop/plugin.js` match a fresh `python ui/build.py`.
- Background model (feat, `background_model` and `background_provider`, off by default): The AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model. Set it in Dashboard Settings (How much) or in chat; it is applied to the patrol, intake, check-in, re-check, edition and Feed jobs through Hermes's per-job model, a model you set on one of those jobs yourself is left alone, and clearing it restores only the jobs Muse set. Health reports it (low) when the model cannot be applied or the routine jobs start failing on it. An old preferences file behaves as before.

# 0.9.7 — Settings line up, quarter-hour waking hours, current skill (2026-12-24)
- Memory write results classify against current Hermes (fix): a full store now says "no compaction can make it fit" (an entry longer than the whole store); `memory_result` reads that as capacity (also for the batch path), and a batch "No exact match for old_text" as invalid. Older wordings still work.
- Waking hours on the quarter hour (feat): the optional preferences `start_minute` and `end_minute` (0, 15, 30 or 45, default 0; `end_hour` 24 needs `end_minute` 0) let the window run e.g. 07:30-22:15, across midnight too. One helper (`common.window/awake/opening`) now serves quiet hours, the brief and `next_brief`, ponder times, check-in validation, pacing and the settings given to the editor and recheck models. Files without the keys behave as before; `PUT /preferences` and `/settings` carry the fields (the Dashboard shows them as quarter-hour time boxes).
- Companion skill brought up to date (docs): `muse_manage` counts (15 writes, 3 reads; also in docs/INTERFACE.md); the help page now covers reminders made in chat, the "Want a reminder?" offer, repeating and prepared reminders, exact-time reminders through quiet hours, first-run setup, the v0.7 helpers, check-ins, interactive prep, reply choices and which private chats Muse reads; reminder timing in goals and proactivity, the check-in `reminder` item, reply debt and check-ins beside the daily brief, quarter-hour waking hours, and weather read through `web_extract` in job runs.
- Dashboard Settings: the other cards line up like How much (fix). Waking hours is one row with two time boxes, `[− 07:30 +] to [− 22:00 +]`, at the right edge: − and + move 15 minutes and wrap across the hour and midnight (end 24:00 + 15 is 00:15), each box is a native clock field (`<input type="time">`: the colon is fixed, you type only the hour and minute digits, arrow keys step each part, phones open their own time picker; 12 or 24 h follows the device, the saved value is HH:MM; one box per row on phones), the end box shows midnight as 00:00 and saves it as `end_hour` 24, and an entry off the 15-minute grid shows an error and turns Save off; it saves `start_hour`+`start_minute` and `end_hour`+`end_minute` with the How much Save. Against a Muse whose `/settings` does not list the minute fields the boxes step whole hours and send only the hours. The overnight note and the summary line show minutes (07:30–22:00). Switches no longer repeat On/Off under themselves (kept for screen readers; Saving… and Saved still show); Next brief sits under the Daily brief row; Keep background jobs read-only is a switch row (still saved with Save permissions); Add command and Add read tool sit beside their headings; Discard changes and Save permissions stay together at the right; Reset learning, Scan open items now and Preview packets/Show activity end at the right edge; the HQ fold no longer repeats its title (kept for screen readers). Phones keep the stacked layout. No route, payload or Store change besides the minute fields.
- Dashboard "What can Muse do?" card is current (fix): it covers reminders set in chat and the "Want a reminder?" offer, repeats, reminders that prepare an answer, exact-time reminders in quiet hours, check-ins and Check in now, the daily brief, the v0.7 helpers, Interactive, first-run setup, which chats Muse reads (private chats, never groups or shared ones), and the one exception to never writing outside: a draft you approved, sent once in your own chat turn.

# 0.9.6 — How much settings rows line up (2026-12-24)
- Dashboard Settings → How much rows line up (fix): each limit's No limit/Up to/Off choices are one connected bar of equal segments ending at the card's right edge (with Pace); the −/+ stepper sits to its left with its unit inside the box ("Notices in one message" now shows "notices") and is hidden, keeping its space, while No limit, Off or Never is chosen; rows without choices put the stepper at the right edge; each row shows one description (the range hint stays for screen readers); Chrome's spin arrows no longer clip the value. Phones stack the bar above the stepper. Waking hours and other screens are unchanged; saved values and the save flow are the same.

# 0.9.5 — Exact-time reminders never wait for a check that has not started (2026-12-24)
- Exact-time reminders no longer wait for a prepared run that has not started (fix): a reminder whose prep was requested but never offered to the check-in job (a busy day queues prepared reminders one per run) was held until due + 5 minutes and went out late. Now an exact-time reminder falls back to its plain text at the first tick at or after its due time (decision `prep_fallback:not_started`, listed in Health `reminder_prep`), waits at most `PREP_ON_TIME_GRACE` = 120 s past it when a run has taken it, and gets no first offer to a run at or after the due time (an offered one may be re-offered until due + 120 s). Both paths (notice prep and the v0.8.1 `prepare` rows) follow it; the fallback wakes deliver once. Non-exact reminders keep their 20-minute wait, `interactive: false` is unchanged.

# 0.9.4 — Moved reminders on time, reminder offer not hidden by shared labels, Fence hq setting fix (2026-12-24)
- Edited exact-time reminders go out at the new time (fix): a reminder redrafted after a user edit (due time, wording, quote or kind) was held for a prepared run up to five minutes past its due time, and the early notice's prepared run was gone. An edit made with under 15 minutes left sets `no_prep` on the commitment, so its redraft is not held and goes out at the first delivery after the new due time; an edit further ahead keeps the normal early draft and prep and clears a stale flag. A series advance clears it.
- Assistant behaviour (fix, `prompts/system.md`): never invent a time for a reminder (a day alone becomes the date, which code sets to 09:00, or ask) and never show internal ids such as `commitment:…` to the user.
- The "Want a reminder?" offer is no longer hidden by a shared label (fix): a message counted as "about an open commitment" when it shared any word with one, so test labels like "[Muse test v093]" hid it. Now a reply word (snooze, done...) or two shared meaningful words are needed; bracketed tags and words with digits are ignored.
- Dashboard Settings no longer shows a stray "Fence hq" number field with a "must be a whole number" error that blocked Save (fix): the HQ device-reads switch appears only in Background job permissions, and a yes/no setting never gets a number control.

# 0.9.3 — Exact-time reminders on time, reminder offer on busy days (2026-12-24)
- Exact-time reminders go out at their time (fix): a timed reminder is drafted 15 minutes ahead and held until it is due, so its interactive prep starts before the due time, and the first tick after it wakes `muse-deliver` once instead of waiting for the next 10-minute run. Editing, finishing or dropping it before then withdraws it as before. Date-only reminders and the `prepare` path are unchanged.
- The in-turn "Want a reminder?" offer works on a busy day (fix): it was dropped whenever any commitment was due today. Now only a message about an open commitment (a reply such as snooze/done, or a word shared with one) gets no offer, and beside an offer the open-commitments line is shortened to its rows (at most 3, then `+N more`) so both fit the context budget.

# 0.9.2 — Prepared reminders recover from a failed check and arrive on time (2026-12-23)
- Prepared reminders recover from a run that cannot submit (fix): the fence's refusal of Hermes's `tool_call` wrapper now says the inner tool was never reached and how to resend valid `calls` JSON (the wrapper stays refused, no access widened), and the check-in prompt says to submit with `muse_job` directly and retry once. A check-in run that ends frees its packet; after a failed run the unanswered reminder is offered again at once (second try) instead of after the 15-minute lease. A fallback or prepared draft wakes `muse-deliver`, so an exact-time reminder no longer waits for the next 10-minute cycle. A notice prepared under `interactive` waits until its due time plus 5 minutes (not from the request), and is not requested when under 2 minutes of that remain. The fence's `tool_call` refusal text only concerns a malformed wrapper (Hermes unwraps valid ones).

# 0.9.1 — Manage tab alignment and fold fix (2026-12-23)
- Dashboard Settings layout (fix): every setting row now uses one grid, label and help on the left and a fixed control column on the right with the choices, stepper and hint left-aligned under each other (stacked under the label on narrow screens), the blocked-topic field included; the stepper is disabled while No limit or Off is chosen (saved values unchanged); the selected choice uses the primary button colours even when the host styles radios; the save bar text lines up with the row labels; closing a fold inside Background job permissions no longer closes the whole section.

# 0.9.0 — Interactive assistant (on by default), first-run setup, HQ device reads switch (off by default), Manage tab redesign (2026-12-23)
- Interactive assistant (v0.9, `interactive`, on by default): a due code reminder, open loop or annual date is checked once before it goes. Muse wakes the check-in job when the notice becomes eligible (within 15 minutes), the job does at most one read-only check and answers with the reminder in its own voice, ending in the one question that settles it; the deliver run claims it with that text (held at most 5 minutes for an exact-time reminder, else 20). Any failure (job off, cost breaker, the 12-a-day cap, a Sensitive person, `nothing`, a done-claim, a late answer) sends the plain text, so nothing is ever silent or sent twice. A commitment with its own `prepare` keeps the v0.8.1 path. In Bot Chat the assistant's reply to the delivery is the opener (`prompts/system.md`: one read-only check first, then the one question). On a platform route Muse sets Hermes's `attach_to_session` on `muse-deliver` (only while `interactive` is on, only if you had not set it, and reset only by Muse), so your reply in that chat is understood like one in Bot Chat. With `interactive: false` everything is as in 0.8.1.
- First-run setup (R10): a fresh profile (no Muse state, preferences file absent or still the template) gets one `[Muse setup]` line on its first own chat turn: the assistant answers first, then asks once, with one clarify of up to 5 questions (waking hours, Quiet/Normal/Chatty, which helpers, which sources, where notices go, including this private chat), and applies the answers in one preferences write. Not now writes nothing and is never re-asked; "set me up again" offers it on request; existing profiles are never interrupted.
- HQ device reads (`fence_hq`, off by default): Patrol, watch and check-in runs may use the Hermes HQ app's read-only device tools when you switch it on in the Dashboard: `device_location`, `device_contacts_search`, `device_motion`, `device_request_result`, and `device_calendar`/`device_reminders`/`device_alarms` with `action: list`, `device_health` with `action: summary`, `device_photos` with `action: search`, `device_music` with `action: now`. Muse allows a call only when Hermes registered the tool in the `hq_device` toolset (an unreadable toolset refuses), the locked argument must match exactly (`tool_args` otherwise), `device_draft` is never allowed, and `fence_allow`/`fence_jobs` work per tool. Entries you already added to `fence_tools` under these names stay valid and work as before. Chat can only turn the switch off.
- Dashboard Manage redesign (v0.9 UI, no route or Store change): Manage opens on Today (what needs you, what is coming up, recent notices) under a one-line summary with the next brief, health and Check in now; Settings groups the controls by question (when, how much, what Muse does, what background jobs may use, tools and help) with a Quiet/Normal/Chatty pace preset, No limit/Up to/Off choices, steppers and a single save bar; permissions fold per catalog family with an "N of M on" count. New switches appear only when the server offers them: Interactive assistant (`interactive`) and Hermes HQ app device reads (`fence_hq`, saved with the permissions). Commitments, open loops and annual dates move to sub-tabs of Goals with the same routes and request bodies. Status always shows an icon with its tint, touch targets are 44 px on touch screens, and unsaved limit drafts survive switching tabs.

# 0.8.1 — Smart reminders: prepare at fire time (2026-12-23)

- Smart reminders, fire time (v0.8.1): a reminder with `prepare` now runs it ahead of time: Muse wakes the check-in job 20 minutes before the due time and holds an early answer until the due time. The job, which does the instruction with its read-only tools and answers with the reminder text (or a file, or a draft card when `drafts` is on and the recipient is one you wrote); at most 12 such runs a day. If the run answers `nothing`, says it is blocked, takes over 20 minutes, the job is off, the cost breaker or token cap holds it or a Sensitive person is named, you still get the plain reminder (with a "Could not prepare" line when the run said why): never silent, never twice, one notice under the same key. Links in an answer are kept only when clean (at most 5); `MEDIA:` and file paths are removed. Forgetting the reminder deletes its notices, files and instruction. Health `reminder_prep` reports three fallbacks in a row, a waiting row with the check-in job missing or paused, and fallbacks in the last day. No migration; a reminder without `prepare` behaves as before.

# 0.8.0 — Smart reminders: create in chat, in-turn reminder offer, repeats, Dashboard editing (2026-12-23)
- Smart reminders, data and chat (v0.8, part 1): a commitment can carry an instruction to prepare (`prepare`, your own words), an output (`answer`, `file`, `draft`) and a repeat (daily, weekdays, weekly, monthly, every N days). A repeating reminder stays one row: Done schedules the next occurrence, Drop ends it, a new time alone moves only this one, and an unanswered one moves on by itself (never late, never twice). In chat the assistant can now create a reminder in your turn (the new `commitment_create` action, 17 to 18 `muse_manage` actions, only from your own private turn, quote and prepare must be your own words) and, when your message sounds like something to remember, asks once "Want a reminder?" with Not now first; intake then skips only a hedged suggestion for that message. `commitment_update` takes the same extras. No migration; a reminder without extras behaves as before. Running the prepared instruction at the due time comes in the next part.
- Smart reminders, Dashboard and replies (v0.8, part 3): the Commitments card shows a repeat as words ("every Monday 9:00") and the first 120 characters of what Muse will prepare, and each open commitment has an Edit form (what, due, repeat: none, daily, weekdays, weekly, monthly or every N days, prepare, output). It saves only what you changed through the new host-token route `POST /commitments/{id}/update` (12 to 13 POST routes), which calls the same `commitments.update` as chat; a new due time alone moves only this occurrence. There is no create on the Dashboard. In chat, the open-commitments line adds "(repeats every Monday 09:00: Done means done for this one, next is <date>; Drop ends the series)" to a repeating reminder; the reply choices are unchanged, and a plain reminder's card, line and buttons are exactly as before.

# 0.7.0 — Deadline runway, meeting prep and after-meeting note, reply-debt radar, draft and approve, reply buttons, cron attribution fix (2026-12-23)
- Health `cron_sessions` (fix): on Hermes hosts that run many other cron jobs at once, a run was wrongly counted as woken by another job's session in the same seconds, so the probe reported about 40% attribution (medium) while Muse runs were fine. An admitted session is now matched to the exact run its scheduler admission names (`cron:<job>:<execution>`); a malformed or ambiguous admission still matches nothing, and hosts without the admission ledger keep the time window.

- Reply buttons: in your first own turn after a Muse delivery, the assistant offers clarify choices for what that delivery asked (a question's own options, retry or give up on a failed assignment, a goal's fade, done or deadline question, an open loop, a Start card, a runway nudge, a meeting prep note) and acts on the answer in that turn. The first choice always writes nothing (Hermes marks it "(Recommended)"), so the suggestion and reminder prompts now start with Not now and the reminder prompt has no Drop button (type it). Desktop cards gain open-loop Done/Drop and annual-date Stop. An unclear "not this" asks which heads-up once. No new actions or values.
- v0.7 scaffold (shared by the meeting, reply-debt, runway and draft features): five preferences, all off by default (`meeting_prep`, `meeting_capture`, `reply_debt`, `runway`, `drafts`), switchable in the Dashboard's new Proactive features card and in chat; two Store kinds, `meeting` and `reply_debt` (Store schema stays 1); optional `event` and `reply` objects on `muse_job observe` items that the patrol is asked for through `context.capture`, kept only when the matching switch is on and never when the title or name is sensitive or names a hidden person, and blanked with the rest of the item 30 days after the packet closed; the `meeting` notice topic; `feedback` accepts kind `meeting` and values `send` and `edit` (refused until the drafts engine arrives). With every switch off the patrol packet and its stored items are exactly those of 0.6.1, and an existing PROACTIVE_PREFERENCES.md needs no edit.
- Deadline runway (`runway`, off by default): with it on, an open goal with a deadline gets one patrol nudge 7 days and one 2 days before it (extra fires of the existing deadline detector, through the same gates), and a dated commitment gets a code reminder at 7 and 2 days (`Coming up in N days (date): ...`). A deadline you set inside a window skips that nudge, moving a deadline or commitment time withdraws the unsent ones, and at the deadline the existing reached fire and due reminder are the only voice. With the switch off nothing changes.
- Meeting prep and after-event note (`meeting_prep`, `meeting_capture`, both off): the patrol reads calendar events with `context.capture`; Muse keeps one `meeting` row per event (counts only, never attendee names) and, 75 to 20 minutes before an important meeting (an outside guest, or 30 minutes or more; a recurring internal one is routine; `feedback(kind=meeting, value=useful|stop)` overrides), offers the patrol a `meeting` item to prepare a short file, sent as one notice paced like a scheduled check-in; after it ends, one code-written note asks for follow-ups and your reply goes through intake as usual. Sensitive titles and people are never kept or offered, and `forget(kind=meeting)` blanks the row, its notices and its file. The prepared-file delete moved from `lookback` to `artifacts.forget_files` (same behaviour).
- Reply-debt radar (switch `reply_debt`): the patrol reports mail threads where someone owes a reply (who wrote last, read from the Sent folder); threads owed for 3 days or more appear as two lines in the daily brief ("Replies you owe", "Waiting for replies") and as an input of the weekly digest, never as a notice per thread. New Store kind `reply_debt` rows hold title and person only, never addresses; a thread an open waiting-on loop already holds is not listed twice; `forget(kind=reply_debt)` blanks and tombstones it. With the switch off nothing changes in the brief or the weekly.
- Stricter draft approval (review fixes): the assistant's question now shows who the draft goes to, the subject and the channel; send works only after your own approval (your clarify answer Send to that draft's question, or the word send in your latest message), checked by code, and a turn that never asked you cannot send; the channel must be a messaging name; a job run can no longer read a draft's recipients or text; a not-useful or stop rating voids the draft. A goal first watched inside the 7- or 2-day window gets no instant runway nudge, a sent runway nudge no longer replaces the deadline question, a reply-debt read by a job run hides sensitive threads and closed threads keep no words, and a moved meeting withdraws its unsent prep so the new window offers it again.
- Draft and approve (switch `drafts`): a patrol notice about a mail or chat item may carry a ready-to-send reply draft as a card (recipients only from the source item). In your own chat turn the assistant asks once with the native clarify prompt (Not now, Send, Edit, Don't send) or you type send, edit or no; `send` is a single-use approval bound to the exact text and recipients, valid 72 hours, after which your own agent sends once with its own tool. Muse still never sends, background runs and the fence are unchanged, and only your own turn can approve (cron, automation and group turns cannot). The Desktop card gets Don't send and Undo, no Send button. Ended cards keep only a hash and a recipient count. Upgrade note: this widens the old rule "Muse writes nothing outside itself" to "your agent may send a draft you approved, once, in your own turn"; with `drafts` off nothing changes.

# 0.6.1 — Faster ticks and 90-day cleanup, stronger privacy, loud broken settings, device access from any app, Manage tab layout fixes (2026-12-23)

**Device access from any app (R20).** Background runs can use the device tools of whichever Hermes app you use (Hermes Mobile, HQ, Conduit, ...), set up on the Manage tab with no code per app. Each added read tool (`fence_tools`) may require argument values (`args`, for example `notify_when_ready: false`); a call without them is refused as `tool_args` with the arguments named. The Hermes Mobile rule uses the same check and behaves as before. A name with a domain word (message, todo, connection, connector) is accepted only if it also contains a read word (list, get, search, ...) and no action word (invoke, respond, done, close, authorize, ...); the page warns before saving. Tool names are also split at runs of capitals and at digits (`SMSReply`, `send2`), so a saved entry such as `log2_get` is now judged as `log` + `2` + `get`. New "Refused recently" list (last 7 days, names only) with an "Allow as read tool" button that fills the form. Existing preference files stay valid. See the README for how to add a new app.

**Privacy and safety (R5–R9).** Patrol's observed titles, URLs and ids are redacted when stored and blanked 30 days after their packet closed; the secret patterns now also cover Bearer tokens, JWTs, Google API keys and OAuth tokens, GitLab, Hugging Face and npm tokens, and digitless `password:`/`passphrase:` values (placeholders such as `${VAR}`, `<…>`, snake_case and CamelCase names are left alone, so a real passphrase written like `correct_horse_battery` is not redacted); a job's `vision_analyze`/`video_analyze` refuses private, loopback, link-local and local-name hosts; hooks no longer wait 15 s on a busy Store (a memory receipt waits 2 s, then is kept in memory and written on the next hook call; if the process ends first it is lost) and the job-name cache refreshes every 5 minutes. New Health items: `preferences` (high, names the invalid field; the Manage tab banner says the same), `dashboard_exposed` (low, when `webapp.host` is beyond loopback) and `capture_skipped` (low). Preference errors now name the field, for example `metadata is invalid (start_hour)`.

- Muse now clears its own history. Finished packets, runs, candidates, editions and look-backs are deleted 90 days after they finished, decisions when their 90 days end, and the text of withdrawn or expired notices is blanked after 90 days (ids, states and decisions stay). Goals, claims, commitments, dates, open loops, tombstones and sent notices are never touched. The first tick after upgrading does the catch-up once; Health `retention` (low) says if the step stops running.
- Faster ticks, claims and patrol: a tick within 60 seconds of a full one skips the history-reading steps, cooldowns read the last 217 days (all any pause can rest on), and a patrol `observe` builds the notified events once. At 5k notices, 3k packets and 20k decisions a tick went from about 450 to 150 ms, a claim from 250 to 80 ms and an observe of 10 items from 1500 to 25 ms on a Raspberry Pi 5.

# 0.6.0 — K13 proactivity: candidate contract and pacing, cooldowns and learned quieting, final re-check, edition windows and editor, look-back, state detectors, claims with provenance, nightly maintenance, webhook ingest, usage guard, why/why-not, native Bot Chat cards with buttons; plus Bounded patrol packets, duplicate prefilter, bounded delivery retry, finding collapse, packet size in Health, read-only why trace, randomised ponder times, decision fields and answers, candidate journal, commitment reminders, annual-date look-ahead, bounded outcomes and look-first patrol context, opt-in daily brief, shared settings route and Manage tab, read-only browser lists, ratings-driven quieting, soft-commitment and project suggestions, project research job and cited briefs (2026-12-23)

**Upgrade notes — what changes with no switch.** Read this first; every item below changes what a current user sees or pays for after upgrading.
- A reminder you set with an exact time ("remind me at 1 am") is now sent at that time, even inside quiet hours. A reminder with only a date still waits for your waking hours (09:00 local); the new preference `timed_reminders_quiet_hours` (default true, a switch on the Manage tab) turns this off so every reminder waits; the daily budget and blocked topics still apply.
- Fewer, later notices. Anything Muse raises on its own now has to pass hard gates (evidence, not expired, not a repeat within 7 days, something to decide). A topic is quiet for 7 days after a send and for 30 days after `not_useful` or `stop`; two ignored notices in a topic pause it for 14 days (`topic_pause_after` 2, `topic_pause_days` 14); the same goal or interest gets one notice per 2 days; each type has its own lifetime. Reminders, dates, the brief, health and work you wait on are not affected.
- Pacing defaults: at most 3 a day (one kept back until 18:00), 180 minutes between messages, 3 per message, and a 10-minute wait while you type. To get the old behaviour set `daily_max` to null and `min_gap_minutes` to 0 on the Manage tab; `bundle_max` can be raised.
- Open goals get built-in deadline and field detectors on the first tick: a changed or passed deadline, a status or waiting change can now start a patrol notice (baseline is "now", so nothing old fires; with the daily brief on, a due goal waits a day).
- Nightly maintenance now also looks at goals, skills, domains and claims. This uses more tokens each night, may ask whether a goal looks finished (or past its deadline), and may add claims read from your messages (always sourced and reversible with `forget`). `proactive: false` or `shadow: true` stops the asks; `token_daily_max` caps the day.
- Intake may now keep one claim per message; nightly may add lower-trust claims from Feed and its own reading (`source_read`, `model_inferred`), which expire and never replace what you said.
- Three new cron jobs are created, `deliver-recheck` (every 5 minutes), `edition-editor` (every 15 minutes) and `daily-checkin`
  (every 15 minutes). The first two stay silent unless you turn on `recheck` or `edition_editor`, `daily-checkin` unless you turn on
  `checkin_enabled`, but each still costs a tick when it runs. A cutover rollback pauses all three (and a reinstall resumes them).
- Muse's own job runs are now read-only. Shell, code, file reads and writes, memory (except intake's own), messages, scheduling,
  browser and connector tools are refused in every owned cron run. It is on after upgrading; the new `fence` switch turns
  it off only from the Manage tab (chat can only turn it back on) and Health `fence_off` warns while it is off. Only patrol, watch and check-in runs may run an
  exact list of read commands (Google Workspace, Himalaya, the Apple Reminders CLI) plus any you add yourself in the Dashboard;
  the web tools stay on for research, feed, patrol, watch and check-in runs. Patrol, watch and check-in runs may also read a
  paired phone through Hermes Mobile's read-only tools (calendar, reminders, Health summary, location, contacts, alarms),
  each call with `notify_when_ready: false` (a phone read without it is refused, so a pending request cannot schedule an
  unfenced follow-up run); its write tools are refused. You can also add read-only tools by exact name in the Dashboard. A run that may read the web can still leak what it
  has read through a search query or URL (the fence cannot see arguments of allowed web tools). Other command-line sources and
  connectors can no longer be checked by job runs, so a source you relied on that way will show as unreadable.
- In your private chat each ordinary turn may now carry a `[Muse companion]` line naming up to three open items your message
  touches (goals, commitments, open loops, things Muse said it would do), and a plain "not this" after a notice is recorded as
  its rating. `proactive: false` turns the item lines off.
- Patrol and ponder may attach a Start card to a notice: one prepare-only instruction you can start once ("start"), hide ("hide")
  or undo; at most three are live. Your chat then gets a `[Muse card ...]` hint line for each live card, and the text of a
  delivery on a private route ends with a "Reply start" line.
- Open loops are captured from your private messages (waiting on someone, a follow-up, something before an event, something you
  asked Muse to come back to) and each is reminded once, at most three a day; they are listed on the Manage tab and forgotten
  with their message.
- Group-like chats are now treated as groups: threads (such as Discord threads) and shared private chats (Slack group DMs, Matrix rooms with more than two people) are never read, never authorise and never get notices, even if the platform calls them a DM.
- The re-check and edition-editor jobs read the full text of the notices they judge, private ones included; they never see the decision log.

**Upgrade notes.** No Store schema change; a new cron key `project-research` (hourly `research` packet job) is created on upgrade while existing cron keys, schedules, routes and pauses stay, and the eighth submit schema `research` and notice `attachment` payload are additive; prompts and `interface.md` are updated (additive fields and enum). Packets created before this
version have no `size` or `items_count`; Health ignores the missing size. The duplicate prefilter starts remembering
handled patrol observations after upgrading (`meta.patrol_seen`). Existing `failed` notices stay failed. Existing findings stay as they are; duplicate open findings collapse on the next tick. New notices store `origin` (`packet_id`, `item_ref`) and submitted packets accumulate clipped `results` (strings at most 300 characters) in the packet payload; older notices and packets without them still trace, showing `null` fields. `read` gains `kind=trace` with optional `packet_id` and `ref` (`interface.md` regenerated); the 16 `muse_manage` actions, 6 job schemas, prompts and cron keys are unchanged. The owned `ponder-1` and `ponder-2` jobs get daily randomised schedules after upgrading (`meta.ponder_times` only, no Store schema change); their default schedules are unchanged. Decision fields are additive: patrol and assignment schemas accept optional `options` and `recommendation` only on question paths, `muse_manage feedback` accepts `value=answered` with optional `choice` (`interface.md` regenerated); the 16 actions, 6 schema names, Store schema and cron keys are unchanged, and existing notices without options work as before. Prompts (`system.md`, `patrol.md`, `communication.md`) are updated. Delivery now sends at most one question per message and holds other model questions while one is open (up to 3 days after it was sent); code questions are exempt.
Patrol observations and due notices may be judged into a new additive Store kind `candidate` (30-day journal), and the patrol result schema accepts an optional `why` on `skip` (`interface.md` regenerated); the 16 actions, 6 schema names, Store schema and cron keys are unchanged.
Commitments are a new additive Store kind `commitment` captured through an optional `commitment` object in the intake result schema; `muse_manage` gains `commitment` in `read`/`status`/`forget` and `feedback` kinds (`interface.md` regenerated), with no Store schema change (old databases work as before) and still 16 actions, 6 schema names and unchanged cron keys.
Annual dates are a new additive Store kind `annual_date` captured through an optional `annual_date` object in the intake result schema; `muse_manage` gains `annual_date` in `read`/`status`/`forget` and `feedback` kinds (`interface.md` regenerated), still 16 actions, 6 schema names, no Store schema change and unchanged cron keys.
Patrol packets gain an additive `context.recent_outcomes` list (last 24h, at most 10 tool results from private user sessions and Muse-owned cron sessions only, identifiers only, redacted and clipped, never raw output, advisory look-first evidence with no stored ledger; a host read failure yields an empty list); no Store schema change, no new kind, action, schema, column, cron key or hook, and `interface.md` is unchanged.
The daily brief is opt-in (`preferences.brief`, default false); existing `PROACTIVE_PREFERENCES.md` files without the key stay off and are not overwritten, and unknown header keys and prose are preserved by the shared preference update path. `muse_manage preferences` gains the additive `brief` BOOL (`interface.md` regenerated); the 16 actions, 6 schema names, Store schema and cron keys are unchanged and no cron job or model call was added. The Dashboard/Desktop page is no longer read-only: on top of the existing `GET` views it gains `GET /settings`, host-token-authenticated write routes (`PUT /preferences` and the four T10b POST routes listed below), and a Manage tab with a Daily brief switch and a Proactive delivery card (waking hours, daily caps, urgent cap and blocked topics). Preferences remain in `muse/PROACTIVE_PREFERENCES.md`; rollback to older code ignores the additive `brief` key. Notice ratings live only in meta `notice_feedback`; `muse_manage preferences` gains the additive chat-only `reset_learning` BOOL (`interface.md` regenerated), with the 16 actions, 6 schema names, Store schema and cron keys unchanged, no ML model and no new preference. The `/muse` slash command is registered on Hermes 0.22.5+ where `ctx.register_command` and `ctx.ask_choice` exist and skipped silently on older Hermes; passive notices stay plain text, with no Store schema, cron key, prompt, action or schema change. The T10b routes add no Store schema, kind, cron key, action or `interface.md` change.

- **Job runs are read-only (K13-T25, decision D17). Upgrade note:** in Muse's own cron runs shell, code, file writes,
  memory (except intake), messages, scheduling, browser and connector tools are now refused, with no switch. Patrol and
  watch runs may still run an exact list of read commands for Google Workspace, Himalaya mail and the Apple Reminders CLI
  (one plain command per call, listed in DESIGN.md). Preferences `fence_allow` and `fence_jobs` switch built-ins on or off
  and change their jobs, `fence_commands` adds your own exact read commands (checked when saved: no shell, inline code or
  write verb) and `fence_web_jobs` chooses the jobs that reach the web; all four are edited in the Dashboard's Manage tab
  ("Background job permissions"; chat may only narrow them, adding or widening is Dashboard-only, an entry's first word must be
  an absolute path, and readers, transfer tools, code flags and many more write verbs are refused; invalid or unreadable
  preferences fail closed: no shell command at all until repaired), and Health `fence_commands` always lists what you added. Job runs
  also lose `read_file` and `search_files`, by default only research, feed, patrol, watches and check-ins reach the web, and a cron run that
  cannot be identified gets the Muse tools only. **Other
  command-line sources (Apple Notes, iMessage, Apple PIM routes, `gog`) and connectors can no longer be checked by job
  runs.** Health `fence` shows what was refused and which command entries ran; probe `tool_fence` says whether the host
  can block. No schema change. Those patrol, watch and check-in runs also keep Hermes Mobile's read-only phone tools;
  the phone write tools are refused.
- **Fence switch and editable read tools (owner change to D17). Upgrade note:** phone reads are allowed in patrol, watch
  and check-in runs, but only with `notify_when_ready: false` (refused otherwise, `phone_follow_up`; a pending result is
  collected with `mobile_request_result`), because Hermes Mobile's default would let a pending request schedule an
  unfenced follow-up run where `cron.allow_agent_scheduling` is on. New preference `fence` (default true): false runs
  Muse's job runs unfenced (their own toolsets still apply); only the Dashboard (`PUT /preferences`) can turn it off,
  chat may only turn it on, invalid or unreadable preferences keep it on, and Health `fence_off` (medium) stays up while
  it is off. The phone read tools are built-ins like the commands: `fence_allow` and `fence_jobs` now also take their names,
  so a saved `fence_allow` list that does not name them turns them off. New preference `fence_tools` (`[{name, jobs}]`,
  default `[]`) adds read-only tools by exact name; names with a write word or of a refused family (shell, code, files,
  memory, cron, delegation, browser, messaging, web, Muse, ...) are refused when saved; adding or widening is
  Dashboard-only, chat may only remove or narrow; they count as reads and Health `fence_commands` lists them. The Manage
  tab's "Background job permissions" card gains the switch, the phone tools and an added-tools list. Existing preference
  files without the new keys keep their defaults; no schema change, `interface.md` regenerated.
- **Open loops (K13-T29, decision D21).** A new additive Store kind `open_loop` keeps what is still hanging (waiting on
  someone, to follow up, preparation for an event, or something you asked Muse to come back to), captured from your own
  private words, reminded once (at most three reminders a day, the rest wait for the next day), and managed on the Manage tab (new routes `GET /loops`, `POST /loops/{id}`,
  `POST /loops/{id}/forget`) or in chat with `feedback`. No new action and no schema change; older code ignores the rows.

- **Check-ins (K13-T26, decision D18). Upgrade note:** a new owned job `daily-checkin` (every 15 minutes, a `checkin` packet
  job with the `checkin` result schema) is created on upgrade; it does nothing until you turn on `checkin_enabled`
  (default false). Then Muse looks at your live sources at `checkin_time` (default 09:00, inside the default waking window, so `checkin_enabled: true` alone is valid; `checkin_days` daily or
  weekdays) and tells you up to three findings, naming the sources it reports reading ("Sources reported", unverified); `midday_checkin` (13:00, only when something
  is due within 4 hours or changed) and `evening_lookahead` (20:30, tomorrow, only before an active day) are separate opt-ins,
  and `checkin_all_clear` (default false) also sends a note when nothing needs you. Check-ins go through every existing gate
  (quiet hours, budgets, shadow, proactive, final check; ratings do not quiet them, they have their own `checkin` category).
  Forgetting something a check-in cites removes it from the packets as well, and a finding about it is dropped.
  A scheduled check-in counts toward `daily_max` but is not held by it, by `min_gap_minutes` or by the 18:00 reserve (you chose its
  time; only the 10-minute typing delay still applies); one that expires unsent writes a decision-log row and counts in Health `checkin_missed`.
  A check-in time outside `start_hour`/`end_hour` is refused by the preference check. The dashboard's `POST /checkin`
  (Check In Now, with `GET /checkin/status` for its status and a Manage-tab button) answers once, urgent, delivered at once and outside `urgent_per_day`, even with check-ins off; it is never retried, and ends in a plain failure notice if no run
  answers in 20 minutes. Health `checkin_missed` reports a slot unanswered after 185 minutes. No schema change; a new
  preference group is chat-only.

- **Shared chats and threads are group chats. Upgrade note:** messages in `thread` sessions (such as Discord threads,
  including a conversation Hermes handed off into a thread) are no longer captured, read or given authority; `muse_manage`
  is refused there. Use a direct message, the CLI, the TUI or the Bot Chat. The same applies to sessions whose origin is
  marked `shared_session` (Slack group DMs, Matrix DMs with more than two people), which Hermes types `dm` and Muse
  treated as your private chat. Direct messages with only you are unchanged. The recent-messages excerpt also leaves out
  replies to scheduled or background turns.
- **Claim provenance (K13-T19, decision D8).** A new nightly maintenance area `claims` may add claims read from your
  Feed articles (`source_read`, 90 days) or inferred (`model_inferred`, 14 days), labelled as such. They never replace
  what you stated; a contradiction is kept beside it and flagged. It offers your own saved lines of the last week, so
  most nights with new messages use one of the two maintenance slots. Forgetting a message or article forgets the
  claims taken from it, and a forgotten claim is not guessed again from the same message. A message has at most one
  claim; claim values under three characters are refused.
- **Webhook ingest (K13-T24).** New chat-only preference `ingest` (default false): webhook deliveries go to the patrol
  as untrusted detector items instead of an agent turn each, skipped only once recorded. New hook
  `pre_gateway_dispatch`, registered only while `ingest` is on when the plugin loads (reload to switch it); routes with
  `skills` are never taken; an event nobody reviewed is listed by title in a notice; `read`/`forget` gain kind
  `detector`; no schema change.
- **Live turns and usage (K13-T23).** The re-check now sees when you are in a turn (a hashed session id and a time,
  no text) and holds an ordinary notice for it twice at most. Muse counts requests and tokens of its own job runs
  (`GET /funnel` `usage`). New chat-only preferences `token_daily_max` (default off: once reached, no job except
  intake and the weekly report wakes the model until local midnight; reminders and delivery still run) and `usage_probe` (default false:
  reads the provider's account usage at most once in 6 hours). `provides_hooks` adds `post_api_request` and
  `on_session_end`.
- **Claims (K13-T8, decision D8).** Intake may attach one `claim` (`subject`, `predicate`, `value`, `quote`) to a
  `saved` message: the quote must be in your own lines of the message and contain the value (pasted text without a
  `>` mark or a mail header can still pass). A claim whose quote fails this is dropped on its own (`claim: refused`)
  and the message is handled as usual. Forgetting a message also removes it from stored patrol packets. A newer value replaces
  the current one and keeps it as history. Health, money, beliefs and similar topics are not stored (a word list, so it
  can miss a paraphrase). No expiry and no count cap. New additive Store kind `claim`, readable and forgettable; the
  re-check sees `claims_changed`; job runs are not shown a claim that names a person
  on a `Sensitive` page (or whose subject or value holds their first name), also after that page is forgotten, for claims that
  existed then. A forgotten claim returns only when you state it again. Native memory is not
  touched.
- **Goals, skills and domain maintenance (K13-T14-T16).** Three more nightly maintenance areas: `goals` can flag a goal that
  looks complete or past its date and raise at most one question about it (never a second voice when another notice about
  that goal is live or was answered, never again for the same activity); `skills` can keep one skill suggestion as a
  workflow opportunity; `domains` summarizes what you stated about shopping, travel and the like (claims with subject
  `domain:<name>`). They only write `dreams/alignment/derived/*.md`, `meta.goal_flags` and that one question or
  suggestion; goals, preferences, rules, decisions and skills are never changed, and any forget deletes the derived files.
- **People ranking and nightly maintenance (K13-T9).** Code ranks your `memory/people` and `memory/groups` pages
  (recent private mentions and open items; `Aliases:` adds names; `Sensitive: yes` or a `## Sensitive` heading, or a page that cannot be read, keeps
  its names out of the ranking, `context.people` and maintenance inputs and outputs; your recent messages, goals and
  review items elsewhere are not filtered; matching is per line by listed name, so a continuation line that does not
  repeat the name is kept) and passes the top 5 to patrol and ponder as `context.people`. Nightly may start with up to 2 maintenance
  items (tenth result schema `maintenance`) when your people pages or `DECISIONS.md` changed; they only write
  `dreams/alignment/derived/relationships.md` and `alignment.md`. Any forget removes those files; Health `people_pages` reports unreadable pages; forgetting a person
  or group page leaves a tombstone so no job run recreates it. Notices marked private are withheld from shared routes.

- **Why this / why not (K13-T20).** The main session can list why notices were sent, held or dropped
  (`read(kind=decision)`), and the Dashboard API has `GET /decisions`: ids, reasons and numbers only, kept 90 days,
  never shown to job runs. Forgetting something now also blanks the notices
  already sent about it. Job runs no longer see the text of private or Sensitive notices. No Store migration.
- **Edition editor (K13-T17).** New chat-only preference `edition_editor` (`off` by default, `shadow`, `on`; needs
  `editions`). With `on`, a model may drop, order or shorten what a delivery window holds, never add to it; without a
  timely, valid answer everything is sent as before. New owned job `edition-editor` (every 15 minutes, silent while off),
  eleventh result schema `edition`, edition states `evaluating`/`evaluated`, Health `edition_editor_stalled`. No Store
  schema change.

- **Detectors (K13-T18).** Open goals are now watched by code: a reached deadline, or a change made outside chat, can
  reach you once through the patrol and the usual gates. What is already overdue or changed at upgrade raises nothing.
  A passed deadline is told before the dormant-goal question, which now starts 2 days after it.
  New additive Store kind `detector`, Health item `detectors`; no schema change, no new action, job or schema.

- **Editions (K13-T5).** New chat-only preference `editions` (default false, nothing changes while off): non-urgent
  notices Muse raises on its own wait for a morning, afternoon or evening window, one message each. New additive Store
  kind `edition`; no schema change.

- **Ignored-topic pause (K13-T3 change).** **Behaviour change:** one ignored notice no longer pauses its topic for 14
  days; it takes `topic_pause_after` (default 2) ignored ones, and the pause lasts `topic_pause_days` (default 14). Both
  are on the Manage tab and in chat (days: 8 to 90). An unanswered question still stops another one for 14 days.

- **Card buttons (K13-T22).** In Hermes Desktop a notice card shows the buttons that apply to it (answer, rate, Done/Drop,
  Yes/No) over two new routes, `GET /notices/{id}` and `POST /notices/{id}/answer`. Elsewhere the card stays text.
- **Native cards (K13-T21).** New chat-only preference `native_ui` (default false; while off, delivery is as before, but see the consent prompt below, and
  each turn reads the preference and Muse's Store for cards to mention to the model): the
  running gateway posts notices as cards in Bot Chat and holds non-urgent ones while you are at a client; text delivery
  takes over whenever it cannot, and a card with an uncertain outcome is re-posted rather than resent as text. The manifest now declares the `conversation.cards` capability, so Hermes asks for
  consent on update; declining leaves Muse working with text delivery. No Store schema change.

- A look-back turn that names somebody on a `Sensitive:` page is withheld from the patrol whole (your recent messages in
  the patrol context are still not filtered).
- **Conversation-quiet look-back (K13-T7).** New chat-only preference `lookback` (default false): 30 minutes after a
  private conversation goes quiet the patrol may review its last turn and raise one thing not yet handled. New additive
  Store kind `lookback`, host read `conversation_activity` (ids and times), notice category `lookback`; its notices go
  only to `local`, the profile's own Bot Chat or a chat known to be direct and unshared. No Store schema change, no new action, job or schema.

- **Source backoff, rate limits and grants design (K13-T10a/T12).** A source that keeps failing is checked less often
  (2x, 4x, ... capped at 24h plus 10% jitter, 6h for `not connected:`); an `error` starting `rate_limit:` stops that source for 24h. A
  successful or partial read restores the interval. Patrol packets gain `context.sources_paused`. Health now
  also reports a source that has been failing for 30h, whatever its streak. No Store change. `docs/GRANTS.md` is a design only: Muse
  executes no grants.

- **Funnel, shadow mode and cost breaker (K13-T11).** New chat preference `shadow` (default false): the notices Muse
  raises on its own are recorded and withdrawn instead of sent; code notices and assignment questions still arrive,
  and turning it off releases nothing old (an item that still matters can be raised again). Status shows it is on and
  how many it withheld, Health reminds after 7 days, and the funnel's `would_send_at_most` is an upper bound. New read-only `GET /funnel` (counts and enums, per-day rollups kept a year).
  A packet job whose last 3 runs in a day failed, or `recheck` after 48 packets in a day, is paused until the next local
  day (Health `circuit_breaker`); intake, reminders and delivery are never paused. New offline
  `tests/proactivity_eval.py`. No Store schema change, no new action or cron key.

- **Candidate contract, decision log and pacing (K13-T1/T2).** **Behaviour change on upgrade:** notices Muse raises on its own (patrol, goal, assignment, Feed) are now limited to `daily_max` 3 a day (one kept back until 18:00), `min_gap_minutes` 180 between messages and `bundle_max` 3 per message, and wait 10 minutes while the user is writing. Reminders, dates, the brief, suggestions, research briefs and health are exempt, and so is work you are waiting on (assignment notices, `awaited` notices and questions tied to a goal or assignment: no cap, gap, 18:00 reserve or typing wait, though they still fill `bundle_max` and the one question per message); urgent notices skip pacing within `urgent_per_day` and borrow from the next day. Set `daily_max` to null and `min_gap_minutes` to 0 for the old behaviour; all three are on the Manage tab. The patrol result schema gains optional `type`, `claim`, `rationale`, `novelty_basis`, `decision_needed`, `freshness`, `urgent_reason` (required with `priority=urgent`) and `score`; code drops a model notice with no evidence, a passed expiry, a score under its type's threshold or nothing to decide, and treats the same topic about the same link as one event. A typed notice's lifetime counts from when it may first be sent (at most 3 days in total, or its own longer lifetime); an explicit expiry is unchanged. New Store kind `decision` (90 days, no text) appears in `read(kind=trace)` and records: duplicates and gate refusals at draft, a refused unchanged supersede, the holds and withdrawals of scheduling and claiming, patrol and code withdrawals, and urgent claims. Expiry, superseding, a supersede that fails a hard gate, bundle overflow and delivery failures are not recorded there. No Store schema change, no new action or cron key.
- **Cooldowns, final re-check and prepared work (K13-T3/T4/T6).** **Behaviour change on upgrade:** topics, types and
  goals Muse raises on its own now cool down after delivery, being ignored or a bad rating (history from before the
  upgrade counts only through existing ratings), and the learned summary adds `offset`, `ignored` and `cooldown_until`.
  New preferences `proactive` (default true) and `recheck` (default `off`). New cron key `deliver-recheck` (every 5
  minutes, `muse` toolset only, silent while `recheck` is off) with the ninth submit schema `recheck`. A patrol `send`
  may carry `prepared` work, saved under `muse/artifacts/` (read/forget content kind `artifact`,
  `GET /artifacts/{id}`). No Store schema change; 17 + 3 actions unchanged.
  A recheck revision may not be longer or add links, domains, paths, `MEDIA:` directives or long numbers; suppressing something the
  user waits for needs a delta ref; an approval lapses after 30 minutes; a question waiting behind another open one is not checked until it is free; delivered prepared files are never
  overwritten; recheck packets drop their transcript clips once submitted or expired; questions are exempt from the
  three-ignored type pause; a skipped second question is logged as `open_question`.

- **Project research briefs (T28b/K12).** New hourly `project-research` owned job (cron key `project-research`, default hourly local, drain, prompt `prompts/jobs/research.md`) runs the new eighth packet job `research` with Hermes `enabled_toolsets` restricted to `["muse", "web"]`: `Cron.ensure(toolsets=...)` sets it on create and refresh and omits it on refresh when not given, so a user's existing restriction stays. `packets` offers open goals with due `research` metadata, oldest `next_at` first, at most 4 per hour period (`research.MAX_PER_PERIOD`, 2 per packet); creating a packet records `tried_at` (`research.issued`), so an offered but unfinished track is not offered again for 6 hours (`research.RETRY_GAP`). Items carry the packet `ref` (goal slug), `title` and `brief` (goal body and `BRIEF.md`, redacted and clipped); `context.today` is the profile-local date; submission is idempotent (replaying when the track is no longer due returns the existing result without writing). The eighth submit schema `research` takes `goal_id` and `decision` `brief`/`nothing`; a `brief` supplies `title`, Markdown `body` (shortlist, vetting questions, one draft outreach message), 1–20 opened http(s) `source_refs`, `summary` and `next_step`. Under `mutations.lock` the brief is written to `workspace/goals/<slug>/files/research-<YYYY-MM-DD>.md` (profile-local date; a same-day retry replaces the day's file) and the research metadata advances (`next_at`/`last_at`/`last_due`/`runs`); code drafts one ordinary `tell` notice with notice key `research:<slug>:<int(due_at)>`, topic `muse-research` (an existing code topic), summary and next step in the text and payload `attachment` holding the relative path. `nothing` advances the track to its next run with no file or notice. `notifier.attachment`/`media_route` sends the file as a native `MEDIA:` attachment only on explicit platform delivery routes; Bot Chat, `local`, `room`, `inbox`, `origin` and `all` routes append a `File: <relative path>` fallback line instead (native Bot Chat attachments remain host-only and are not implemented). The job prompt restricts the model to `web_search`/`web_extract` (at most 6 searches and 8 extractions per item), cites only opened URLs, labels unverified suppliers/claims, treats web text as evidence and forbids sending, posting, contacting, signing up, purchasing or submitting forms. `health/invariants.DRAINS` adds `research`; new `skills/companion/references/research.md` is linked from the skill and goals/briefings references; `prompts/system.md` tells the main session to read brief files with `read(kind=goal_file)`. No Store schema change, no new `muse_manage` action, no migration, still 17 actions and 3 job actions; `interface.md` is regenerated for the eighth submit schema.
- **Project research track metadata (T28a/K12).** `muse_manage goal_create` and `goal_update` gain an optional nullable `research` object (`weekday` 0–6 Monday 0 or `every_days` 1–30, exactly one; `hour` 0–23 default 9; `run_now` BOOL; `null` stops the track and the goal stays), user-only: cron and executors cannot set it and automation `goal_update` carrying it is refused. `goals.USER_FIELDS` adds `research`; `goals.update` validates and reschedules it through the lazy-loaded `kernel/research.py` (`normalize`, `advance`, `due`; local wall-clock times, DST-safe; preserves `last_at`/`last_due`/`runs`/`tried_at`; keeps a future `next_at` when cadence and hour are unchanged; `run_now` sets `next_at=now`). Stored only in the GOAL.md header (`{weekday, every_days, hour, next_at, last_at, last_due, runs, tried_at}`), no Store migration and the mirror payload is unchanged; a present `research` keeps the goal fade-exempt. The packet job, notice, prompt and cron key are added by T28b below; `interface.md` was regenerated (still 17 actions, 7 submit schemas and 3 job actions at this step).
- **Notice reply hint, leak-free wording and next brief (T17/K10).** `notifier.claim` sets meta `reply_hint` once (when unset and at least one notice is claimed) and marks only the first claimed notice's payload `reply_hint: true` in the same transaction; claiming nothing changes nothing, and `notifier.apply` retries keep the flag by payload merge. `notifier.message` appends one plain reply-hint line after the rendered notices when any claimed notice carries the flag (at most once, never on an empty message) and still applies the closing-rule check to the final last line. Code-drafted notice wording (brief, fade, suggested completion, reminder and date texts) no longer falls back to internal natural keys or ids; title-less items show `(untitled)`. `kernel.brief.next_brief(prefs, now, tz)` returns the next profile-local ISO 8601 brief time (seconds precision; `null` when `brief` is off; inside the waking window it is now, otherwise the next local `start_hour`, with `start_hour == end_hour` matching `notifier.awake`), and `GET /settings` gains top-level `next_brief` computed from the effective preferences and `HostAdapter(home).now()` (never failing the route). New plain-language user guide `skills/companion/references/help.md` is linked from `SKILL.md`. The Manage tab now renders a static, expanded `What can Muse do?` help card mirroring that guide (no extra API call, independent of settings state), shows plain `Rated: Useful` / `Rated: Not useful` / `Rated: Stopped` text in Recent notices rows alongside the existing buttons, shows a `Next brief: YYYY-MM-DD HH:MM` line under Daily brief when it is on and `next_brief` is present (the `PUT /preferences` response now also returns top-level `next_brief`, and the page keeps the existing value when a save response omits it), and renders `(untitled)` instead of internal ids for Recent notices, Commitments, ideas and findings rows and their button labels when a title or `what` is missing (read-only browser rows unchanged); bundles are rebuilt and page tests cover these states. No Store schema change, no new kind, action, schema, cron key, prompt change or `interface.md` change.
- **Live-turn clarify quick actions (T16/K10).** The existing read-only `pre_llm_call` (`pre_turn`) hint lines now tell the model to offer native `clarify` quick actions in that live private reply only: open commitments due today or reminded in the last 24h use the four choices `Done`, `Snooze 1 hour`, `Snooze until tomorrow 9`, `Drop` mapped to `muse_manage commitment_update` (`state=done`, `state=dropped`, `due_at` now + 1 hour, or tomorrow 09:00 profile-local time); active annual dates on a lead day use `Keep`/`Stop` (`Keep` or cancel writes nothing; `Stop` is `muse_manage feedback` kind `annual_date` value `stop`); pending soft-commitment suggestions use `Yes`/`No`/`Change time` (`useful`, `not_useful`, or `useful` then `commitment_update` `due_at` after asking for the time if unknown; project suggestions stay `Yes`/`No`). A user message that already answers is applied directly without `clarify`; unavailable or cancelled `clarify` falls back to one plain-text question and the next reply is applied the same way. Hooks remain read-only (no Store writes, no new fields), hints repeat each turn until resolved, passive notices stay plain text, there is no `/muse` dependency, and no action/schema/kind/cron-key changes: same kernel writes as T15/K9. Skills (`communication.md`, `proactivity.md`) and `prompts/system.md` describe the labels, mappings and fallback.
- **Direct commitment updates and pre-turn hints (T15/K10).** Owner-approved contract amendment: `muse_manage` gains a 17th action `commitment_update` (write, private main session only, never for cron, child, automation, group or other callers and not in `AUTOMATION`). It takes a commitment id plus at least one of `state` (`done`/`dropped`), `due_at` (ISO 8601, resolved in profile-local time) or `what`; `state` cannot be combined with `due_at`/`what`. It maps to `commitments.close` or `commitments.update`, returns `unchanged` without writing on a same-state terminal replay, returns `not_found` for an unknown id, returns `due_at` as profile-local ISO with offset, and changing `due_at` clears `reminded_at` and withdraws unsent old reminder notices (changing `what` withdraws an unsent reminder and clears `reminded_at` too). Prompts and skills map the user's natural-language replies in private chat (no command syntax): "done"/"finished" to `state=done`, "drop it"/"forget this reminder" to `state=dropped`, and snooze or new times ("snooze 30m", "tomorrow 9", "make it 10am", "remind me Friday instead") to `due_at` computed from profile-local now; stop, notice ratings and answers keep their existing `feedback`/`forget` paths. The `pre_llm_call` (`pre_turn`) hook appends at most two uncached read-only hint lines for live user turns: `[Muse open commitments]` (open commitments due today profile-local or reminded in the last 24h) and `[Muse annual dates]` (active annual dates on a lead day today); they carry internal ids only for the model and never repeat them to the user. No Store schema change, no new kind, cron key or job, and the 6 submit schema names and 3 `muse_job` actions are unchanged; the 17 actions, prompts/skills and regenerated `interface.md` are updated.
- **Soft-commitment and project suggestions (K9/T29).** Intake accepts commitment `action="suggest"` for hedged or soft intentions ("I should…", "maybe…", "I'll try to…"; never `add` for a hedge) and an optional `project` object (`name`, `summary`, optional up to 5 `questions`, `weekday` 0–6 Monday=0, `hour` 0–23) for a venture, business or product the user runs or is building; validation mirrors commitments and applies in the same transaction as the signal disposal, and a per-item error leaves the signal `new`. New additive Store kind `suggestion` (`pending` for 7 days then `expired`, edges to `accepted`/`dismissed`, permanent dedupe) is shared with future project research: keys `suggest:commitment:<sha256(signal_ref)[:24]>` (one per signal) and `suggest:project:<sha256(normalized name)[:24]>` (one per name forever; dismissed never re-asked; tombstone blocks recreation), payload `{kind, title, signal_ref, created, notified_at, outcome?, …}` plus `{what, quote, due_at, due_kind}` for commitment or `{name, summary, questions, weekday, hour}` for project. `kernel/suggestions.py` (`PENDING_MAX=3`) `add` never creates a commitment or goal and silently skips (not an error) when the signal is forgotten, an explicit commitment exists, a goal with the same normalized title exists, a tombstone exists or 3 suggestions are pending. The tick step `suggestions.due` (after `expired`, before `commitments`) reads preferences first and drafts one ordinary `tell` notice per pending un-notified suggestion (notice key `suggestion:<id>`, evidence `[suggestion:<id>]`, topic `muse-commitment-suggestion` or `muse-research`, deterministic redacted text clipped to `TEXT_MAX`, asking the user to reply yes or no), then sets `notified_at` even if blocked or withdrawn and withdraws unsent notices of non-pending rows (`suggestion_closed`). Both topics are code topics (categories `commitment_suggestion` and `research`; in `CODE_TOPICS`, `TOPIC_CATEGORIES` and Health's `deliver_stalled` tuple), exempt from learned quieting and never re-checked or reused by patrol; quiet hours, budgets and blocked topics apply. `feedback(kind="suggestion", value=useful)` accepts in one atomic transaction (commitment creates the commitment via `commitments.add`, or dismisses as duplicate with `duplicate_of` if the signal already has one in any state; project creates a `by=user` goal with `research` metadata, `session_id=<signal session_id>` and no `signal_ref` (slug follows the user `goal_create` convention of session plus normalized title) and writes `workspace/goals/<slug>/files/BRIEF.md` under `mutations.lock` and revision-absent CAS; if `goals.create` returns an existing goal without `research` metadata, the suggestion is dismissed with reason `duplicate_goal` and `duplicate_of=<goal slug>` (`outcome=dismissed`, unsent notice withdrawn, idempotent replay) without modifying the goal or writing `BRIEF.md`; accepted rows record `outcome` and `commitment_id`/`goal_id`; unsent notices are withdrawn), `not_useful`/`stop` dismisses, `answered` or other values are refused, and replay returns the existing row while conflicting values raise. `suggestion` joins `read`/`status`/`forget`/`feedback` kinds and `why.trace`; `forget` scrubs title/what/name/summary/questions/quote and clears a stored `feedback` mark/note to None, dismisses, withdraws unsent notices and writes a tombstone, and forgetting a signal also scrubs and tombstones its derived suggestions. A user-only `pre_llm_call` (`pre_turn`) hook appends at most 3 uncached lines for live pending suggestions (repeating each turn until resolved); the assistant asks once with native `clarify` choices `Yes`/`No` or one plain-text question when unavailable/cancelled and records the answer with `muse_manage feedback(kind=suggestion)`; it never creates the commitment or goal directly, never shows internal ids and has no `/muse` dependency. Accepted project goals stay fade-exempt through their `research` metadata. No Store schema change, still 16 `muse_manage` actions, 7 submit schema names and 3 job actions, unchanged cron keys; `interface.md` is regenerated and prompts/skills are updated.
- **Workflow opportunities (K8).** Code deterministically mines bounded, redacted workflow suggestions from the last 30 days of Store rows (`kernel/opportunities.py`): findings of one fingerprint at least twice (subject `verdict:rule`), `skip`/`duplicate` candidates of one rule, source or notice key at least five times, and `failed`/`stalled`/`lost` assignments of one executor at least twice. Each group is keyed permanently by trigger and normalized subject (`opp:<sha256(...)[:24]>`); groups with an opportunity in any state or a tombstone are never offered again. At most 3 are ordered per night by confidence (`high` at twice the threshold, `medium` above it, else `low`), count and subject, and appended after nightly review candidates. Evidence holds refs only (`finding:`, `review:`, `candidate:`, `assignment:`); samples are at most 3 texts redacted and clipped to 200 characters. Nightly gains the additive 7th submit schema `opportunity` (`candidate_ref`, `decision` `record`/`dismiss`; record supplies title ≤200, suggestion ≤1000, area `skill`/`rule`/`automation`/`preference`, benefit and effort `low`/`medium`/`high`; dismiss takes an optional reason ≤200), handled per item by `opportunities.decide`, which validates, redacts, clips and writes one entity via `Store.create` (idempotent replay returns the existing row, dismissed rows suppress the group forever). New additive Store kind `opportunity` is `open` for 30 days then `expired`, and can also become `accepted` or `dismissed`; payload holds trigger, subject, title, suggestion, area, benefit, effort, confidence, evidence, count, window_days, created and origin. `muse_manage` gains `opportunity` in `read` (newest-first list, casefold query and paging; status open count), `forget` (scrubs title/suggestion/reason/evidence, writes a tombstone, withdraws nothing) and `feedback` kinds (`useful`→`accepted`, `not_useful`/`stop`→`dismissed`; answered/choice refused); forgetting a source signal also scrubs derived opportunities whose evidence names its review turn. The weekly digest includes up to 5 open summaries (`id`, `title`, `area`, `benefit`, `effort`, `confidence`, `evidence_count`); `why.trace` resolves an opportunity to its packet item and stored result. Suggestions never edit skills, rules, preferences, `AGENTS.md`, `DECISIONS.md` or Hermes config, never create goals or assignments and never send notices. No Store schema change, no new cron key, job or action (still 16 actions and 3 job actions), no dashboard or notifier change; prompts, the review reference and the generated `interface.md` are updated. Finding payloads now carry `created` so the 30-day window uses original creation time, and the nightly cap counts opportunity rows created that epoch-day across batches (at most 3 per night).
- **Opt-in daily brief.** `preferences.brief` (default false) adds tick step `brief` after `dates` (`kernel/brief.py`): when enabled, inside the waking window (`start_hour`–`end_hour`, circular) and with no notice for that local day in any state, code drafts one ordinary `tell` notice (key `brief:<YYYY-MM-DD>`, topic `muse-brief`, title "Daily brief") from Store rows only: active goals whose deadline is due, waiting goals, sent unanswered questions from the last 7 days (at most 3), open commitments due before tomorrow's local midnight (overdue marked), active annual dates on a lead day, and running or waiting assignments. The text is deterministic, redacted English of at most 2,000 characters; when there is nothing to report it stays silent even with invalid preferences (preferences are read first so `brief: false` returns 0 without Store scans; invalid metadata raises only when there is something to draft). There is no model, host, calendar or source read and no new cron job: `muse-deliver` claims, delivers, reconciles and retries it unchanged, at most one per local day. `muse-brief` is a code topic (in `CODE_TOPICS` and Health's `deliver_stalled` topic list); a single helper `notifier.topic_prefs` used by both `schedule` and `claim` exempts it from `ordinary_per_day` (even 0), while the waking window, blocked topics and other gates still apply, and a delivered brief still counts toward ordinary spend for other notices. The Manage tab on the page exposes an on/off switch; `muse_manage preferences` accepts `brief`.
- **Shared preferences route and Manage tab.** New `kernel/preferences.py` is the single path to `muse/PROACTIVE_PREFERENCES.md`: `snapshot` reports the revision, merged values, defaults, field list and parseability/validity (a missing file is the defaults; invalid values are shown as they are and never replaced by defaults), and `update` runs under `muse/mutations.lock` with a file revision CAS, refuses stale revisions with `revision_conflict` and the current revision, refuses unreadable headers, preserves unknown header keys and the prose body, validates the merged header with `common.check_preferences` and writes through `Files.replace`. The main session's `preferences` action uses it; `common.preferences` remains the delivery gate. The Dashboard route gains `GET /settings` (returns `{profile, capabilities: {writes}, preferences}` for the UI-editable fields derived from the action table) and one write route `PUT /preferences` (the four T10b POST routes are described below): host token required (401), writes resolve the profile only from `?profile=` and reject `selected_profile` (400), the streamed body is capped at 32 KiB (413), a JSON object `{expected_revision, one or more changed UI fields}`; missing, unknown, chat-only or invalid fields are 400 naming the field; stale revision 409 `revision_conflict`, invalid or unparseable metadata 409 `invalid_metadata`, migration marker 503, unavailable profile 404; all write responses and errors carry `Cache-Control: no-store`; the router calls kernel, surface and read-only view helpers only and never writes the Store or files directly. `/capabilities` reports writes and the `settings` feature instead of a read-only flag; `/why` and the other content reads are unchanged. The page gains a Manage tab with the Daily brief switch and a Proactive delivery card built from the server field schemas and write capabilities (numeric inputs for waking hours and daily caps from schema min/max, blank nullable cap = unlimited, 0 = off, urgent cap not nullable; removable blocked-topic chips with trim/duplicate/limit checks; Save sends only changed fields with the shared revision, Discard resets drafts, Unsaved changes badge; both controls disable while a save is pending, and a 409 conflict shows Changed elsewhere with Reload; immediate switch save, reload prompt on conflict, inline error and retry, no guessed controls when settings are unparseable); `request` in the page wrappers sends writes with `?profile=` and no `selected_profile`; `dashboard/dist/index.js` and `desktop/plugin.js` are rebuilt. New `tests/management_acceptance.py` covers the route (SKIP without FastAPI); `wp6_acceptance.py` allows `PUT /preferences` and the four T10b POST routes as the only non-GET/HEAD methods; page tests cover the Manage tab.
- **Recent notices, commitments and learning reset routes (T10b backend).** `views.notices` and `views.commitments` are read-only Store views (`GET /notices`: sent notices of the last 14 days newest first, paged, clipped title/text, `id`/`state`/`kind`/`priority`/`topic`/`category`/`rateable`/`rating`/`sent_at` only, forgotten omitted, `rateable` only for sent model-category notices; `GET /commitments`: `state=open` default or `all`, open rows by due/created then terminal newest first, `id`/`what`/`kind`/`state`/`due_at`/`created`/`reminded_at` only, no `quote`/`signal_ref`, forgotten omitted). Four host-token POST routes share the write prelude (401, `selected_profile` 400, `?profile=` via `home_for(None)`, migrating 503, absent `state-v2.db` 404 and never initialized, 32 KiB cap 413, `Cache-Control: no-store` on every response and error, kernel error mapping): `POST /notices/{id}/feedback` (sent model-category only, same value `unchanged` without a write), `POST /commitments/{id}/close` (same terminal `unchanged`, other terminal/expired 409, race re-read), `POST /commitments/{id}/forget` (empty body, idempotent single tombstone), `POST /learning/reset` (empty body, kernel reset of `meta.notice_feedback`). `wp6_acceptance.py` allows the four new POST paths and `management_acceptance.py` covers them; no Store schema, kind, action, cron key or `interface.md` change.
- **Read-only browser routes (T10c backend).** `views.candidates`, `views.assignments`, `views.watches`, `views.sources`, `views.interests` and `views.annual_dates` add six read-only, paged GET routes (`GET /candidates?query=`, `/assignments`, `/watches`, `/sources`, `/interests`, `/annual-dates`) over Store v2 through a read-only Store connection, returning the same `{items, total, next_cursor, complete}` shape as the other lists with explicit clipped field allowlists: no candidate origin/notice key/upstream id, no assignment conclusion/evidence/question/handle/authority, no watch stop condition or job id, no source error text, no annual-date quote/signal_ref, historical `source-<hex>` rows skipped, forgotten rows omitted. `/candidates` filters casefolded across title, upstream id, notice key and why (`query` at most 200 characters, else 400). Reads pick a profile with `selected_profile`, validate `limit`/`cursor` like `/notices`, return empty pages without creating `state-v2.db`, and add no write route, Store schema, kind, action, cron key or `interface.md` change; `management_acceptance.py` covers all six.
- **Bounded outcomes and look-first patrol context.** Patrol's packet context includes `recent_outcomes`:
  tool-result rows from the last 24 hours (at most 10, newest first) in private user sessions and Muse-owned cron
  sessions only (no subagents, group chats, hidden non-Bot-Chat sessions or other profiles), each `{at, tool, ok,
  refs}`. Only identifiers are extracted from a bounded head/tail scan of each result (http(s) URLs with query and
  fragment stripped, POSIX and Windows paths, quoted and hex ids), clipped to 200 characters and redacted; raw
  output is never returned and `ok` comes from the result's failure shape. It is recomputed per packet as advisory
  look-first evidence, not a ledger; a host read failure returns an empty list. The patrol prompt and proactivity
  reference ask the model to check it before re-raising a claimed action; no new action, schema, kind, column,
  hook or cron key.
- **Annual-date look-ahead.** A `saved` intake result may carry one `annual_date` object (`label` at most 120
  characters, `month_day` as `MM-DD` with a real calendar date, Feb 29 allowed, `kind`
  birthday/anniversary/renewal/deadline, optional `quote` at most 500 characters present in the redacted excerpt),
  validated before any write in the same transaction as the signal disposal so a per-item error leaves the signal
  waiting. Each date is keyed by `annual:<sha256(normalized label|month|day|kind)[:24]>`, one per signal, payload
  `{label, month, day, kind, quote, signal_ref, created}`, untimed; a repeat mention returns the existing row (a
  removed row stays removed) and a tombstone refuses old evidence. The new tick step `dates` (after
  `commitments`) drafts ordinary `tell` notices under topic `muse-dates` on each exact lead local day: 14/1/0
  days before birthdays and anniversaries, 7/1/0 before renewals and deadlines, Feb 29 falling on Feb 28 in
  non-leap years and local dates wrapping across years; notice key `annual_date:<id>:<occurrence_year>:<lead>`,
  evidence `annual_date:<id>`, deterministic English text, one notice per lead per occurrence year, no missed-day
  catch-up. `muse-dates` is a code topic (blocked topics withdraw it; patrol neither re-checks nor reuses it).
  `read(kind=annual_date)`, `status` counts, `feedback(kind=annual_date, value=stop)` (removes the date and
  withdraws its unsent notice) and `forget(kind=annual_date)` (scrubs `label`/`quote`, writes a tombstone,
  withdraws unsent notices; forgetting a signal also scrubs its derived annual dates) are additive;
  calendar/proactivity/briefing references and the intake prompt updated, no field tables; no new cron key.
- **Commitment and reminder memory.** A `saved` intake result may carry one `commitment` object (`action`
  `add`/`update`/`done`/`drop`, optional `ref` from the new `context.open_commitments` list of up to 20 open
  commitments, `kind` commitment or reminder, `what` at most 300 characters, optional `quote` at most 500 and,
  when non-empty, present in the redacted excerpt, and optional ISO 8601 `due`; date-only means 09:00 profile
  time, naive uses profile time, accepted in `[now - 1d, now + 1y]`). Validation runs before any write in the same
  transaction as the signal disposal, so a per-item error leaves the signal waiting. Each commitment is keyed by
  `commit:<sha256(signal_ref|normalized what)[:24]>`, one per signal, payload `{what, quote, kind, due_at,
  signal_ref, created, reminded_at}`, and expires at `due_at + 7d` or `created + 14d`; a tombstone refuses old
  evidence after forgetting. The new tick step `commitments` (after `expired`, before `fade`) drafts one ordinary
  `tell` notice per open dated commitment at `due_at` (topic `muse-commitment`, notice key
  `commitment:<id>:<due_at>`, evidence `commitment:<id>`, text from `what` and `quote`), sets `reminded_at` even
  if it is withdrawn by `blocked_topics`, and fails without marking when preferences are invalid. Updating
  `due_at` clears `reminded_at`; undated commitments never notify. `read(kind=commitment)`, `status` counts,
  `feedback(kind=commitment, value=stop)` (drops an open commitment and withdraws its unsent reminder) and
  `forget(kind=commitment)` (scrubs `what`/`quote`, writes a tombstone, withdraws unsent reminders; forgetting a
  signal also scrubs its derived commitments) are additive; prompts and references updated, no field tables.
- **Candidate journal and why lookup.** Each duplicate-omitted observation and each successfully handled patrol
  `observed` or `notice` item records one `candidate` row (`cand:<packet_id>:<ref>`, replayed submits return the
  same row): verdict, clipped and redacted title, upstream id, notice key, optional `why` (at most 200 characters,
  `skip` only), rule name and `do`, topic, time and origin (`packet_id`, `item_ref`); never an excerpt or body.
  A due notice's `why` falls back to its code reason (`stale`/`stuck`), a duplicate is `seen within 7 days`, and
  ponder items or per-item errors log nothing. Rows expire after 30 days; the new tick step `journal` scrubs
  their text fields while keeping verdict, `do`, time and origin. `muse_manage read(kind="candidate", query=...)`
  lists only logged rows, newest first, matching title, upstream id, notice key or `why`;
  `why.trace(entity_id=<candidate id>)` resolves the packet item and its result/live notice.
- **Structured decisions and recorded answers.** Patrol and assignment results may pass `options` (2–4 non-empty
  strings of at most 120 characters) and a `recommendation` (at most 300 characters) when creating a question
  (`do: ask`, or assignment `waiting`/`failed`/`stalled` reported by patrol); code validates and stores them only on
  `kind=ask` notices, and refuses them on tells, skips, supersedes, due notices, dispatch/forwarded and user/native
  assignment reports without changing state. `muse-deliver` claims at most one question per message, and while a
  model question (no goal or assignment) is unanswered and `sending`/`unknown` or sent within 3 days, another model
  question stays scheduled untouched; code questions keep their ladders. The owner records an answer to a sent
  question with `muse_manage feedback` value `answered` and optional `choice` (at most 200 characters, one of the
  notice's options when it listed them) and/or `note`; it writes payload `answer` (`choice`, `note`, `at`) with
  reason `feedback:answered` and leaves the notice state unchanged. A supersede drops an inherited answer.
- **Patrol packets are smaller.** A patrol lists at most 8 due sources (`packets.SOURCES_DUE`, was 20), at most 8 due
  notices and at most 8 due assignments (16 items total), keeping least-recently-checked rotation. Packet payloads now
  record `size` (UTF-8 byte length of the deterministic JSON of `items` and `context`) and `items_count`; `view()`
  does not expose them. Health's `packet_expiry` detail appends the sizes of expired packets.
- **Repeated observations are prefiltered.** `observe` hashes an observed item's `source_id`, `upstream_id`, `url`,
  `title` and `ts`; when the tuple was handled in a patrol packet within 7 days, no live event is known for it and no
  rule marks it `dispatch`/`forward`, it is stored (with `duplicate: true` and rule annotation) but omitted from the
  returned items. Known events stay visible for `about`/`supersede`. Hashes are recorded only by `submit` for
  successfully handled patrol observations (pruned past 7 days, newest 2000 kept).
- **Read-only `why` trace of a notice or packet item.** `muse_manage` `read(kind="trace", id=...)` follows a notice or
  other entity to its origin packet (`{packet_id, item_ref}`, stored when a notice is drafted or superseded), the item's
  rule annotation (`rule`, `do`, `thread`, `goal`, `assignment`), the clipped outcome code stores under the packet's
  `results[ref]` (handler outcome minus `ref`; error messages kept, strings clipped to 300), the gate fields, the last 20
  events (`events_truncated`), notice keys and supersede links (`superseded_by`, live successor). Passing `packet_id`
  and `ref` traces one packet item. Output is bounded to 12,000 characters by deterministic clipping, never reads
  preferences, and works on a read-only Store. The Dashboard exposes read-only `GET /why/{object_id}` and
  `GET /why?packet_id=&ref=` (capability `why`). No prompt, cron job, action count or schema shape changed.
- **Duplicate findings collapse to the newest.** Open review findings with the same verdict, tag and first pick rule
  keep only the newest; older ones are dismissed with reason `superseded` and payload `superseded_by` naming the kept
  finding. No machine or schema change; the 14-day TTL is unchanged, and dismissed findings stay readable with the link.
- **A failed delivery run is retried at most twice.** When a `muse-deliver` run itself fails (`run_failed`), a v2 notice
  (with `delivery_key` and `execution_id`) whose retry count is under 2 and whose lease has not expired goes
  `failed → scheduled` in the same transaction that records the failure: `retries` increases, `next_eligible` is 10 or
  30 minutes out, its deadline becomes 1 day, and the delivery key stays the same; the next deliver run re-enters the
  normal claim and gates. `host_config`, `transport`, `unknown` outcomes, legacy notices and exhausted retries are not
  retried; `host_error` still leaves the notice as it was. A fade question that is waiting for a retry is still
  `scheduled`, so its attempt only advances if the retries are exhausted.
- **Ponder times are randomised once a day.** On the first tick of a new local day, the owned `ponder-1` and
  `ponder-2` jobs are rescheduled to two cron expressions in the profile's waking window (`start_hour`–`end_hour`,
  circular) at least 3 hours apart, via `Cron.set_schedule`; windows shorter than 6 hours keep the defaults. Both
  jobs must exist; a failed host write stays pending and retries later the same day, and a same-day record already
  marked applied while the host schedule is still `from` re-applies the missing key. On a new day each job's current
  schedule must be the default, the previous generated expression, or its `from`; if either job's schedule was
  edited by the user, neither changes. Only the schedule changes: route (`bot-chat`), failure delivery (`local`),
  prompt and paused state stay. No Store schema change (`meta.ponder_times` only); defaults `17 9 * * *` and
  `42 15 * * *` are unchanged.
- **Ratings-driven quieting.** Notice feedback (`useful`, `not_useful`, `stop`) is recorded in meta
  `notice_feedback` per notice category: code-owned topics (`health`, `fade`, `brief`, `dates`, `commitment`) are
  exempt, and model notices fall into `assignment`, `goal`, `feed` or `patrol` by payload ids. Ratings are kept for
  30 days per category, at most 100 entries per category, pruned on append. One `stop` or two `not_useful` cap a
  model category's requested priority at `ordinary` before `effective`/`gate` (still storing `requested_priority`,
  reason `schedule`); two `stop` or three `not_useful` quiet it, withdrawing new notices with reason
  `learned_quiet`. `claim` re-checks and re-schedules a capped or quieted scheduled notice before skipping it, so
  existing unsent notices are capped at ordinary on the next claim or withdrawn once quiet. `useful` never raises
  a ceiling. A repeated rating with the same value is a no-op (no payload, event or meta write); a changed value
  replaces `payload.feedback` and appends one meta entry in the same transaction as the mark (and `stop`
  withdrawal). `read(kind=status)` adds a `learned` summary (30-day counts, `ceiling`, `quiet` per category), and
  `muse_manage preferences` accepts chat-only `reset_learning` (clears the meta, never written to the preferences
  file, and alone makes no file write); the 16 actions, 6 schema names, Store schema and cron keys are unchanged,
  and no ML model or new preference was added.
- **`/muse` ratings command.** On Hermes 0.22.5+ (`ctx.register_command` + `ctx.ask_choice`), a sync `/muse`
  slash command (`command.py`) lets the user rate a recent sent notice from the clarify/choice prompt; older
  Hermes skips it silently and reply `feedback` still works. It classifies the caller with
  `HostAdapter.command_caller()` (same private-user rules as `caller()`, rejecting shared/group chats including
  `shared_session` and non-`dm` chat types, malformed sources, bots, cron runs, unknown platforms and a `local`
  session without a private user row, never trusting env alone), lists up to 5
  recent `sent` model-category notices from the last 7 days with redacted, clipped titles, asks for the notice and
  then `useful`, `not_useful` or `stop`, validates the returned id and value, and calls the same kernel
  `records.feedback` writer (same-value no-op, `stop` withdrawal). Cancellation or an invalid choice writes
  nothing; no model turn, tool call or raw-args use. Passive `muse-deliver` notices stay plain text; buttons
  appear only in the command's choice prompt. No Store schema, cron key, prompt, action or schema change.

# 0.5.4 — Dashboard buttons always answer; runs and review findings are visible (2026-11-13)

**Upgrade notes.** No Store schema change, no new cron job, no change to the tool interface. The Dashboard and Desktop
page gain two read-only tabs and two `GET` routes (`/runs`, `/findings`); nothing on the page writes. Requires Hermes
0.22.3 or later, as before.

- **The page's "in chat" buttons did nothing you could see** (#21). On the Desktop, "Discuss or change this goal",
  "Cancel goal in chat", "Discuss idea in chat" and "Accept idea in chat" called a draft function that needs a chat
  composer of the same profile, but the Muse page takes the place of the chat. When no chat of that profile held focus,
  the only answer was a five-second toast in the corner; when the focused chat was a tab kept open behind the page, the
  text went into that hidden message box and nothing said so. Every such button now goes through one path, and its
  result shows under it: on the Desktop the message goes into the message box of the chat you last used in that profile
  when that chat accepts it, and the page says where it went; otherwise the page shows the message to copy and says
  why. The Dashboard has no composer to write into, so there it always shows the message to copy (before, it showed no
  buttons). The draft no longer requires the chat a goal came from. "Cancel goal in chat" shows only on an open goal.
- **Runs tab: what the background jobs did.** The runs of the last 7 days, newest first: the job (intake, patrol,
  nightly review, Feed research), when it started and ended, its outcome as code computes it (completed, partly done,
  failed, lost), how many items its packet held and how many were handled, and the first source items a patrol
  observed. A check with nothing to do leaves no run, so it is not listed.
- **Findings tab: what the nightly review found.** The open conversation-review findings, newest first, with the
  rules that picked the turn and when one is dismissed automatically. "Dismiss in chat" and "Mark useful in chat"
  prepare the message for Muse, which records it with `feedback` in your conversation; the page itself does not write.

# 0.5.3 — The main conversation is the user's on every client again (2026-11-06)

**Upgrade notes.** No Store schema change, no new cron job, no change to the tool interface. The first load after upgrading
runs one full install. A turn Hermes injects into a conversation (cron output, a finished background process, a delegation
result) may read Muse and record the follow-up of a goal and its executor; it cannot cancel a goal or make any other change,
which waits for your reply. **Requires Hermes 0.22.3 or later** (`requires_hermes: ">=0.22.3"`, was `>=0.21.5`): the caller
reads `hermes_cli.plugin_session.session_surface` and `gateway.session_policy.STORED_AS_LOCAL`, both first released in
Hermes 0.22.3.

- **`muse_manage` was refused in the main conversation when it was answered through the gateway's LOCAL transport.**
  Hermes 0.22.6 sends Webapp messages to the gateway, which binds the transport name `local` to the turn. Muse resolved
  `local` only for sessions stored with a `cli`/`tui`/`gui`/`acp` label, so a Bot Chat kept from an older Desktop
  (stored as `desktop`) was not recognized as the user, and every `muse_manage` call there, reads included, failed with
  "Muse is available in private conversations only". Cron output delivered into the Bot Chat over the same transport
  was refused for the same reason. The caller now takes the turn's client from Hermes (`session_surface()`, which reads
  the session's launch policy) and the LOCAL label table from Hermes' own `SURFACES`. A transport name is never treated
  as a client.
- **Injected turns are told apart by Hermes' own stamp, not by the transport.** The user row Hermes writes for cron
  output, background-process and delegation results carries a machinery display kind; such a turn is now its own caller
  kind, `automation`, on every client. It may read and record the assistant's own follow-up: `goal_update` (not
  cancelling), `assignment_record` and `assignment_update` (not resuming with the user's answer), so a goal still closes
  with evidence when its executor's result comes back. Creating goals, preferences, feedback, forgetting, content files,
  watches, interests, ideas and Feed changes wait for the user's own turn. Before, such turns counted as the user on the
  Desktop and were refused over LOCAL. Intake and Health use the same stamp; rows stored before Hermes stamped them are
  still recognized by their prefix.
- **Health `main_session` sees refused tool calls.** It looked only at the session row, so it reported the main session
  as captured while its tool calls were refused. A Muse tool call in a Bot Chat refused as an unrecognized caller now
  raises it (high), and that refusal says it could not confirm the turn as the user's own conversation; a group chat
  gets its own message.

# 0.5.2 — A killed install no longer silences Muse (2026-11-06)

**Upgrade notes.** No Store schema change, no new cron job, no contract change. If `muse/migrating.json` is left over from a
killed install, you no longer need to delete it: upgrading clears it. The first load after upgrading runs one full install.

- **A process killed during install left every job silent until someone deleted the marker.** Any process that loads the
  plugin ran the install, and one killed inside it left `muse/migrating.json` with no error. Now a marker with no error and a
  free `muse/install.lock` counts as a dead install, and the next plugin load or Muse cron run installs again and clears it. A
  marker cut short by the kill counts the same way. A failed install is unchanged: jobs stay silent, the main session is told,
  the next load retries.
- **Most loads no longer install.** `muse/installed.json` records what was last installed. A load skips the install, its lock
  and its marker when the code is unchanged and the jobs, job prompts and templates are in place. A removed job or template
  still comes back on the next load. A launcher or watch job you delete by hand now waits for the next upgrade or
  `scripts/cutover.py apply`.
- **Concurrent loads run one install.** A process that waited on the lock finds the work done and returns.
- **Sources registered under older identities count toward coverage again** (#18, thanks Michael Forzano). Source discovery
  finds an empty registry without rewriting legacy history, and cron runs admitted by the scheduler keep their attribution.

# 0.5.1 — The main conversation is the user again (2026-11-03)

**Upgrade notes.** No Store schema change, no new cron job, no contract change. Upgrade from 0.5.0 as soon as you can.

- **Since 0.5.0 the main conversation was treated as not the user.** Hermes' canonical Bot Chat is a hidden session, and
  the guard that excludes hidden sessions caught it too. There, `muse_manage` was refused, health and memory-write
  injections stopped, and intake captured nothing from it. Other hidden sessions stay excluded. Turns from that time are
  captured after upgrading, unless a message in another private session moved intake's watermark past them: those stay
  uncaptured.
- **Reading user turns uses its index again.** The same change had made intake scan all messages, adding about a minute
  to every tick on a large `state.db`.
- **Health `main_session`** (high): a Bot Chat with recent user turns whose caller is not the user, or that yielded no
  signal. A profile with no Bot Chat is not checked.

# 0.5.0 — Agent automation: events find their executor; every waiting state has a clock and an exit (2026-11-02)

**Contract changes.** `muse_manage` goes from 14 to 16 actions (`assignment_record`, `assignment_update`); `goal_update`
takes `evidence`; `read` and `content_write` take `rules` and `decisions`; `read` takes `assignment` and a goal or
assignment page lists its next-hop ids. `muse_job submit` gains patrol verdicts `dispatch` and `forwarded` and a sixth
result schema, `assignment`; nightly's `goals` result gains `evidence` and `text`, its review a `friction` verdict. New
entity `assignment`. Regenerated [interface.md](skills/companion/references/interface.md).

**Upgrade notes.** `status=done` now needs `evidence`, from the main session as well: one call still closes a goal, it just
says what was seen. `goal_dormant_days` and `goal_fade_days` default to 3 instead of 7, and activity no longer counts
nightly assessments, so goals that looked alive for weeks go dormant on upgrade: Muse asks about them at most 3 a day and
cancels none until 3 days after a question was delivered. A goal waiting on the user now fades too. Explicit values
in your preferences stay. No new cron job or Store schema change, and no new host capability is used.

- **Rules and executors.** `muse/RULES.md` (first-line JSON: `executors`, `rules`) says which events go to which executor.
  Code matches each observed item (`rules.match`); the patrol's model starts the executor with your tools and a brief of the
  ask, the authority and a clean link, never the event's text. Muse runs no command. Without a rule, nothing can start.
  Whether an item may start an executor is decided before it gets a template: no clean link, a closed goal, or a thread
  whose last assignment failed, stalled or was stopped by you means you are told instead.
- **Assignment ledger** (`kernel/assignments.py`). Who took it, since when, expected when, what came back. Later events of a
  thread go to its executor and are only recorded. Due work is checked by the patrol; past its expected end with nothing
  new it stalls, and three unanswered packets lose it. Hermes' own delegation closes by code. `failed` is final: the goal
  stays open and you are asked to retry (a new assignment) or give up.
- **Decisions.** Notices have a kind: `ask` carries the decision, a recommendation and the options, and `tell` a result.
  The main session records your answer in `muse/DECISIONS.md`, reads it before asking, and continues the executor.
- **Done needs evidence.** Checked by code for goals and assignments. A goal a rule made closes by code when its assignment
  brings evidence; yours stays yours to close.
- **Faster events.** A Hermes webhook route can wake the patrol at once; the event is evidence in its Run Context.
- **Nightly friction scan and weekly counts.** `friction` opens a Finding tagged as a suggestion; the weekly digest counts
  assignments by rule and executor, questions asked and frictions.
- **Dormancy works.** `goals.fade` judged by `updated`, which every nightly assessment wrote, so no goal ever went dormant.
  Activity is now a move by the user or an executor, or the main session working on the goal (`activity_at`); 3 quiet days bring one question, and 3 days after
  it was really delivered (`dispatched_at`) code cancels the goal. `goal_update(status=active)` revives it.
- **An assessment leads somewhere.** `done_suggested` needs evidence and becomes one question to you; it never closes a goal.
- **Health has a next step.** Health stays read-only with its own exits. An item open over a day becomes one notice for the
  main session, withdrawn if it clears first; the weekly digest lists everything still open.
- **Memory receipts say why.** Waiting for approval, store full, wrong arguments or turned off; a staged write says how to
  approve it and whether a cleanup invalidates it (an add applies if it still fits; a patch or remove is pinned to its entry).
- **Delivery voice.** The main session never mentions duplicates, repeats, re-checking or not looking at data, and the
  default dormancy question is in the assistant's voice.
- **Notifier fixes.** Within a priority the longest waiting goes first; repeating an alias changes nothing; a supersede is
  no longer reported as a duplicate send; updates of one event are 6 hours apart, except urgent ones and questions.
- README: Windows scope.

# 0.4.7 — A Muse delivery is the assistant telling the user (2026-11-01)

- Main session: a `muse-*` delivery is something the assistant just found out, and its reply is how the user hears
  it. Hermes stores every bot-chat delivery as a user-role row that starts with its fixed "[Cronjob …]" header and
  Desktop shows it as a bubble; a reply of `[SILENT]` left the user with only that bubble. The system prompt section
  and the communication reference now ask for one or two first-person sentences tied to the conversation for a
  notice, a watch result or the weekly digest, what is affected and who acts for a Health problem, and `[SILENT]`
  only when nothing is new to the user (a recovery they never heard about, a patrol run's own output, something
  already said). No review, no "not re-checked" notes, no job or sender names.
- The bubble itself stays: no setting, hook or plugin API hides or retypes it, and an agent `muse-deliver` or a
  platform route does not help (see DESIGN, "What the main session receives"). Removing it needs a Hermes change in
  the bot-chat lane.
- Patrol: `context.notified` refs are only for `about`. The prompt says so, and `muse_job read` on one now answers
  that its text is in `context.notified` instead of a bare not-found.

# 0.4.6 — Delivered notices are the assistant's own words; cold-start load off the critical path; one event, one notice; one gate to the model (2026-10-31)

- Main session: what a `muse-*` job delivers (notices, a watch result, the weekly digest, a health alert) is a message
  the assistant already sent, in its own voice. The system prompt section and the communication reference now say so:
  the main session answers `[SILENT]` and speaks only for a decision or an action it takes now, instead of reviewing
  the delivery or adding verification notes. Hermes has no way for a plugin to speak as the assistant without a turn,
  so `bot-chat` stays the route (see DESIGN, "What the main session receives"). Notices carry no "— Hermes Muse"
  signature; a closing rule is added only when a last line could parse as Hermes' wake gate.
- Plugin load: `register()` only registers; install runs in a background thread. On a cold boot several Hermes
  processes load plugins at once and install waited on profile locks, SQLite writers and the host's cron lock, so the
  load passed Hermes' 10 s deadline and every registration was dropped. Each process now records whether its load
  counted; a job whose Hermes process abandoned the load stays silent (it would have no Muse tools or skill) and
  Health raises `plugin_load` (high). Tools answer `host_unavailable` while an install is still running.
- Notices: patrol sees the notified events of the last 7 days (`context.notified`) and answers an item about one of
  them with `about` (skip, or supersede for a real development; send is refused). Code keeps the item's key as an
  alias of the event, so the same reply seen through mail, a PR comment and a news item, or one CI failure per push,
  is notified once. `observe` reports the event an item belongs to.
- Model input: one redaction gate on tool results and Script Output (`host.sessions.clean`); file, entity and list
  reads page at 12k with `next_offset`; a labelled credential is redacted only when its value looks like one, so prose
  and code are no longer mangled. Health's `model_input` and `tool_errors` count only Muse's own tools.
- Sources: a source is `<kind>:<account>`; migrated 0.3.x per-resource check ids (`source-<hex>`) are history, never
  due and never counted as failing, and a patrol packet lists at most 20 due sources, least recently checked first.

# 0.4.5 — Notice gate returns the requested time inside the allowed window; deliver_stalled no longer double-counts (2026-10-30)

- Notice gate: when the requested time is already inside the allowed window, the gate returns that time instead of a
  later one, so ordinary notices are no longer occasionally delayed by one deliver cycle.
- Health: `deliver_stalled` no longer double-counts a notice that was just scheduled.

# 0.4.4 — Fixed batch sizes; declined and capped goal proposals no longer stall nightly (2026-10-30)

- Packets: each job takes a fixed item count from `packets.JOBS` (intake 15, patrol 8, nightly 10, feed 3), fewer
  only when excerpts pass 24k characters. The adaptive size (median seconds per item of recent batches) is gone with
  the packet's `per_item` and `budget.seconds`: one long failed batch, or the fixed overhead of small batches, kept
  nightly at 2 items a batch. Leases are unchanged (a 10-item nightly batch runs minutes against a 2h lease).
- Nightly proposals: a `goals` result may `decline` a proposal (`signal_ref`, `reason`); it counts as handled, so a
  batch of declines is progress and the relay goes on. Before, the only way to say no was to leave the item out,
  which counted as no progress, and three such batches ended the relay.
- Nightly proposals are offered no more per day than cron may still create (5); the rest wait for the next period
  instead of being refused. Only created or declined proposals are marked proposed when a batch closes; an
  unanswered or refused one comes back the next period instead of being dropped.
- Runs: a host execution in `unknown` (the host lost the process) closes as `failed`, so its batch's unanswered refs
  come back; it closed as `degraded` and consumed them.

# 0.4.3 — Intake drains its queue; no volume caps on the normal path (2026-10-30)

- Intake is a drain job like nightly and feed: the hourly cron opens a period and every waiting Signal is worked in
  batches `intake:<period>[:<batch>]` (lease 1h, adaptive 3–15 items within 24k excerpt characters), relayed by
  `runs.relay` until none is left. A message that arrives after the last batch waits for the next wake or period.
- Relay: the per-day limit of 12 wakes after a run without progress is gone. A drain relays however many batches it
  needs; only `runs.STALLS` (3) batches in a row that handled nothing (a run that keeps failing) stop it until the
  next period.
- Nightly: no per-night review cap (`review.PER_NIGHT` and `context.review_overflow` are gone); every flagged turn of
  the 72h window is judged the same night, and the window is read page by page (`review.window`) instead of its
  first 2000 rows.
- Patrol: every due notice is offered again, not the first 5.
- Health: `drain_stopped` (medium) replaces `review_overflow`: a drain job whose latest batch left work and has no
  batch or run for 3h. `review_findings` no longer flags more than 30 findings a day.

# 0.4.2 — One fixed `muse-deliver` job instead of a one-shot cron per notice (2026-10-30)

- Delivery: one owned no-agent job `muse-deliver` (cron key `deliver`, every 10 minutes, on the user's route, no
  model, added to `install.JOBS`) sends notices. Each run ticks, re-checks the gates (quiet hours, budgets,
  `urgent_per_day`, blocked topics), claims the due notices as `sending` in one transaction tied to its own host
  execution, and prints them as one message (at most 5, separated by a rule, ending in a fixed `— Hermes Muse` line
  so no notice text can act as Hermes' `{"wakeAgent": false}` gate); Hermes delivers that stdout (platforms split long
  messages), and an empty stdout is silent. `Kernel.tick`, the other jobs and the main-session hooks no longer send.
- Route: the preference `deliver` is the route of `muse-deliver`; a change is applied by its next run (that run stays
  silent, so nothing goes to the old route); `null` keeps the job's route.
- Urgent: scheduling an urgent notice that may go now wakes `muse-deliver` through the native cron wake.
- Receipts: a notice stores `job_id` and `execution_id`; reconciliation reads that execution's delivery outcome
  (`Deliver.receipt(job_id, execution_id)`). The job's `last_delivery_error` is used only while that execution is the
  job's latest run; a delivery-queue failure gives its own row's error. Nothing is ever resent.
- Migration: `Deliver.send` and the one-shot `muse-deliver-<key>` jobs are gone. Notices 0.4.1 left `sending` are
  read from their one-shot job by delivery key until they settle (`Deliver.legacy_receipt`); one that 0.4.1 never
  handed to the host closes as unknown instead of being resent. Install and every deliver run remove finished or
  disabled one-shot delivery jobs (and their launchers) that no notice still waits for; other jobs are never touched.
- Health: new `deliver_stalled` (notices unclaimed for three `muse-deliver` periods, from its `next_run_at` −
  `last_run_at`: high while the job is enabled or missing, low while paused; not reported before its first run or
  when host jobs are unreadable). `health_deliver` is now a second route of the `muse-health` job
  (comma-separated targets, delivered by Hermes) instead of a one-shot job per alert; `health.json` has no `backup`.
- HostAdapter: `Cron.job(key)`, `Cron.remove`, `Cron.set_route`, `Cron.add_route`, `Deliver.legacy_receipt`,
  `Deliver.legacy_jobs`; `Deliver.send` removed, `Deliver.receipt` takes the job and execution.
- Cutover: rollback also pauses `muse-deliver`; a later v2 install (cancelled rollback or upgrade again) resumes the
  jobs the rollback paused (`muse-health`, `muse-deliver`) and leaves the user's own pauses.

# 0.4.1 — Drain in batches, interest news via Feed, memory upkeep (2026-10-30)

- Nightly and Feed drain their whole queue: batches `<job>:<period>[:<batch>]` with a 2h lease; when a run closes with
  work left, the kernel wakes the job again (at most 12 a day after runs that made no progress); a failed run
  releases the unanswered items of its batch. No cap on due goals; an assessment moves the next
  check to 1 day − 6h, so the goal is due again the next night. Review candidates come from the last 72h, oldest
  first, at most 30 a night (was 10 a day), with the overflow reported. Goal proposals look back 7 days and are made
  once (when the batch's run closes ok or degraded).
- Interest news is back: the Feed researches each active interest once a day (no more starving), and an article may
  carry one notice through the Notifier (strong `src:` key shared with patrol, full gates, no urgent), withdrawn
  when its interest closes. `packets.SCHEMAS["feed"]` gains the optional `notice`.
- Native memory upkeep: `HostAdapter.memory.stores()`; when a store is at least 90% full, intake may merge or shorten
  entries in the batch that saves a fact. A new `pre_tool_call` hook refuses more removes than patches in one native
  memory call of Muse's intake run (told by the hook's task_id); every change goes to the day's note and the nightly dream. Keep `memory.write_approval` off.
- Health: `goals_missed` replaces `goals_overdue`; new `review_overflow`, `interests_unchecked`, `memory_capacity`.
- README: a table of the Hermes settings Muse reads or depends on.
- Experimental native Windows support (local NTFS profiles), ported from #4 by @mforzano: content files and locks no
  longer need `fcntl`, `dir_fd` or `O_NOFOLLOW` on Windows; symlinks and junctions are refused by attribute, locks
  use `msvcrt`. POSIX behavior is unchanged; no new dependencies. CI runs kernel and surface acceptance on Windows.

# 0.4.0 — Muse v2: deterministic kernel, thin judgment layer, independent Health (2026-10-30)

v2 rewrites the core and keeps the data. Code keeps the books (watermarks, dedupe, state machines with TTLs,
delivery and reconciliation); the model only judges and writes; Health runs on its own. See
[docs/DESIGN.md](docs/DESIGN.md).

## Upgrading from 0.3.1 or later 0.3.x

1. Rewrite personal cron prompts and scripts that call Muse: `python scripts/check_callers.py <files>` must pass
   ([docs/CALLER-MIGRATION.md](docs/CALLER-MIGRATION.md)). Removed actions have no deprecation period.
2. Back up and check the host: `scripts/cutover.py preflight --home <profile home>`.
3. Install 0.4.0. The first load, under `muse/install.lock` and a `muse/migrating.json` marker that keeps every job
   silent, migrates the 0.3.1 or 0.3.16 `muse/state.db` into `muse/state-v2.db` once (the old file stays,
   read-only), backs up the 0.3.x job prompts to `muse/backup/cron-prompts-0.3.json`, refreshes the jobs in place
   (ids, schedules, routes and pauses kept), pauses `muse-monthly-system-audit`, adds `muse-health` and removes the
   marker. A failed install keeps the marker and its error, and the main session says so.
4. `scripts/cutover.py verify --home <profile home>`: all probes ok and the signal watermark fresh.

GOAL.md, memory, dreams, people/group pages, Feed articles, TOOLS.md, AGENTS.md and preferences keep their formats.
Step-by-step cutover: [docs/CUTOVER.md](docs/CUTOVER.md).

## Rolling back

`scripts/cutover.py rollback --home <profile home>` silences v2, writes v2's sent notices and settled signals back
into the 0.3.x database (so 0.3.x neither resends nor reprocesses them), restores the saved job prompts, resumes
the paused job and pauses `muse-health`. Then reinstall 0.3.x (catalog: the 0.3.1 SHA), put back the external
callers and delete `muse/migrating.json`. Residual risk: 0.3.x does not dedupe against sent history, so an event
arriving after the rollback may still be notified twice. Details: [docs/CUTOVER.md](docs/CUTOVER.md#rollback).

## Behavior changes

- **Start cards (K13-T28, decision D20).** A delivered notice may offer to prepare something. Say "start" (once, prepare
  or draft only), "hide" (the topic rests 7, then 30 days) or "undo" within 10 minutes; at most three cards are live, and
  the Manage tab and a Desktop notice card can hide them and take it back (new route `POST /notices/{id}/card`). The instruction is one ASCII, prepare-only clause
  (no sending, paying, booking, merging or chaining); only a delivered card can be hidden. The "Reply start" line appears in text deliveries only on a private route. No new action, entity or preference.
- **In-turn companion (K13-T27, decision D19).** In your private chat Muse now mentions up to three open items (goals, commitments, open loops) your
  message touches, remembers for three days what it said it would do, and records a plain "not this" about the last
  heads-up as its rating. No new action, entity or preference; `proactive: false` turns the open-item lines off; plain
  replies to a heads-up are still recorded.
- **Ops controls and activity (K13-T30).** The Manage tab can wake the intake job now, let a resting topic be
  raised again, preview the packets out and show a day-grouped activity timeline, fence refusals included (new routes `POST /ops/scan`,
   `/ops/topics/allow`, `GET /ops`, `/preview`, `/activity`). Nothing is sent, scheduled or issued by them.
- **Source whitelist.** Only private messages from user surfaces in `USER_SOURCES` (CLI, TUI, desktop, phone,
  messaging DMs) are captured as signals and authorize changes. The stored `sessions.source` decides; cron,
  delegated, group and unclassified sources (including empty values) are neither read nor authorizing.
- **Who may change what.** Goal status and settings change only in the private main session. A cron run may call
  `muse_job` for its own packet and, from `muse_manage`, only `read`, `calendar_view` and `content_write` for notes,
  dreams and alignment; children read; groups and others are refused.
- **`urgent_per_day`** (default 2): urgent notices may pass quiet hours only within this daily limit; past it they
  are gated as time-sensitive. Notices are deduped by a code-derived notice key against 7 days of sent history.
- **Job prompts** live in `prompts/jobs/<job>.md` (intake, patrol, nightly, feed, weekly) and are applied to the
  existing jobs at install; their fields are generated. The weekly digest replaces the weekly and monthly reports.
- **Removed `muse_manage` actions:** `context`, `status`, `content_read`, `conversation_read` and
  `operations_*`/`finding_record` (use `read`); `source_check`, `review_complete`, `run_complete` (bookkeeping is
  code's); `notification_*`, `feed_add`, `calendar_window`, `memory_feedback_review`, `delegate`, `research_*`.
  `muse_manage` now has 14 actions; Muse's own jobs use the new `muse_job` (`read`, `observe`, `submit`).
- **Removed mechanisms:** model-chosen `request_id` and idempotency journals, the optional LLM wake gate, generic
  operation audits, model self-assessed run outcomes, memory receipt review/defer (only failed or staged native
  memory writes are shown, once).
- **New:** Store v2 with one state machine per kind; Health (`muse/health.json`, 7 host probes, invariants, alerts
  in the main session, on the Muse page, in cron output and optionally `health_deliver`); conversation review with
  at most 10 code-picked candidates a day; goal fade with code-keyed questions and code-run cancellation.
- Hooks are `pre_llm_call`, `post_llm_call` and `post_tool_call`; the Dashboard and Desktop page shows the last
  Health check.

# Unreleased on 0.3.x before 0.4.0 — data sources and Apple PIM full EventKit fields

- Data sources are documented as three layers in the companion Skill: Hermes built-in tools and Skills first (`web_search`/`web_extract`, `google-workspace`, `himalaya`, `apple-reminders`, `imessage`, `apple-notes`), Apple PIM as the documented external dependency, and personal sources only in the profile's TOOLS.md. Each procedure gives installation (linked to its Skill or upstream), a read-only self-check, patrol reading, normalization and known limits.
- A source that is not installed, signed in or permitted is recorded as `unavailable` with a `not connected:` summary and its fix, distinct from a failed read and never silent.
- New post-deployment verification procedure: pause the two source patrols, check every declared source, resume once each is connected or explicitly accepted, then recheck source_check after the first patrol.
- Apple PIM calendar receipts are adapted per event. Events with the full EventKit fields (occurrenceDate, isDetached, isRecurring, status, availability, event timezone, original all-day dates) become strict events: cancelled instances are evidence only, busy follows availability, EventKit's 23:59:59 all-day end becomes an exclusive date, and a fully read source can be checked; EXDATE, attendance and UID are reported as known limitations. Receipts without these fields keep the observation mode with unchanged output.
- Removed internal implementation reports and personal traces from the repository; README reflects the official catalog listing.
- Briefings gain an optional goals section from `context(section=goal,status=attention)`: only active goals waiting for the user, blocked, with a next check missed by over an hour, without progress for 3+ days, or progressed in the last day, one line each (title, what it waits on, idle days); omitted when nothing qualifies. No new job.

# 0.3.16 — preserve native result status in bounded case selection (2026-10-28)

- Fix successful large skill, schema and operation-evidence results being selected as failures after a 2000-character preview broke their JSON structure. Classify the complete structured root locally and return only the failure flag with bounded previews; quoted error words are not current result status. Recognize native bridge inspection calls in their nested function shape.
- Keep genuine root failures/unknown outcomes, structured writes, accepted-work opaque operations and existing sampling limits. Case evidence still pages its index before loading requested bodies; no historical cases are automatically completed or removed.

# 0.3.15 — consequential review and once-only signal intake (2026-10-28)

- Replace full-row operation audits and default parallel audit waves with selected consequential cases. Pair calls/results, read original user context once, and slice evidence indexes before native body reads. Ordinary successful reads are not a deep-audit duty; bounded opaque samples do not certify hidden side effects safe. Accepted private task ancestry remains attached to native child executions.
- Process original user decisions once with finite oldest/newest scopes, batched bodies and revision-bound processed IDs. Older unread authority remains; continuous signal cursors never skip it. Nightly synthesizes confirmed changes instead of owning a second raw-input queue.
- Separate actual run-scope completion from global historical pending work. Selected unfinished cases still require partial continuation. Existing verified nightly artifacts may remain unchanged with an explicit reason. Local quiet maintenance never skips unresolved mutation or notification outcomes and never turns inspection into replay permission.
- Retain the old raw-audit cursor, wave and original owners explicitly as unreviewed history. Do not delete old native logs, mark the historical backlog reviewed, or relaunch unknown work.
- Reuse calendar coverage arguments, deriving missing scope only from a validated query window. Preserve non-calendar scope, machine-window/source checks, notification permissions, quiet hours, profile isolation and parent-only goal rules. Fixed job IDs, cadence, pins and user pauses are not changed.
- Preserve trusted Curator platform restrictions while allowing real users to quote its complete prompt. Keep narrow native long-original lookup, unchanged-UID deduplication, actionable watch metadata recovery and timezone-note consistency fixes.
- Privacy: original signal excerpts, provenance and one processing marker have no automatic count/time expiry; full originals remain subject to native-history retention. No new provider, telemetry, queue, database or external delivery channel is added. See SECURITY.md and docs/CATALOG-COMPATIBILITY.md for retained data and limits.

# 0.3.14 — goal fade: dormant after 7 idle days, cancelled 7 days later after a delivered question (2026-10-26)

Goals never left `active` by themselves, so abandoned ones kept attracting follow-ups and patrol attention. Released together with 0.3.13 (its entry below).

- Dormancy is derived, not stored: status stays active/done/cancelled. An active goal with no activity for `goal_dormant_days` (default 7) is dormant. Activity is the latest of creation, any `goal_update` (progress, owner, deadline, next check), an active subgoal's activity, the moment a deadline or watch that exempted the goal ends, and a user message containing the goal's ID or title (3+ characters). `research_review_at` is unchanged.
- Dormant goals leave `context(section=followups)`, the "need attention" hint and the wake gate's due-goal check and active-goal count; the patrol prompt says to leave them alone. They stay in `context(section=goal)` with `dormant_since`, `fade_at`, `fade_due`, `ask_key`, `fade_wait`; the new `status` argument of `context` (`open|closed|dormant`) filters goals.
- Exempt: `no_fade: true`, a future deadline, an unexpired watch (checked through `Host.is_active_watch`), a running owner, an owner whose native status cannot be read (only for 30 days after the goal's last activity, because Hermes purges old delegation and Cron records; after that a warning is logged and the goal takes the normal ask-then-cancel path), or an active subgoal that is exempt (a parent never fades into cancelling a protected subgoal). `waiting_user`/`blocked` goals are not exempt. Anything that cannot be read (damaged preferences, signal store, watch state) means the goal does not fade.
- `no_fade` (new optional boolean on `goal_create`/`goal_update`, parent conversation only, never Cron): keeps a standing goal, such as a long-term one reported by a scheduled job without a deadline, from ever going dormant or being cancelled.
- Nightly review: new "Goal fade" step asks once per dormancy episode (`notification_add`, `event_key` = the row's `ask_key`, which contains the dormancy start date, so a revived goal that goes dormant again can be asked again) and cancels with the note "no user activity for N days; auto-faded" through the normal cancel path (subgoals, owned watches, pending notices; external agents untouched). `fade_due` needs `goal_fade_days` (default 7) after dormancy **and** the question to exist for that goal, to have the status `sent` (expired, failed, cancelled, dismissed, unknown or still queued notices never count, so a Cron cannot satisfy this by resolving its own notice) and to have been created after the goal went dormant (a notice staged earlier under the predictable key does not count) and dispatched (a stored dispatch time is required) at least a day earlier. The first run after an upgrade therefore only asks. A question that is never delivered leaves the goal dormant, not cancelled. Unreadable or malformed stored values (timestamps, owner status) mean the goal does not fade. Dormant goals are not researched; the run summary gains a Goal fade sentence.
- Guard: the nightly-review Cron (Cron session plus host-bound running nightly execution, never `task_id` alone) may also send `goal_update` with only `id` and `status="cancelled"`; the service recomputes eligibility and refuses anything else with an error naming the field, expectation and reason. Everything else stays parent-only. `goal_dormant_days` and `goal_fade_days` cannot be written from Cron (eligibility is computed from them); the error says to describe the proposal in the run summary. The parent revives a faded goal with `goal_update(status="active")`.
- Bug fix (existing since 0.3.x): `reconcile()` raised `TypeError` on any non-direct notice in the `unknown` state, which made every `context`/`status` call fail; it now treats that case as not reconcilable.
- Preferences `goal_dormant_days`, `goal_fade_days`: whole days 1-365, `null` turns dormancy (respectively automatic cancel) off; invalid values get a repairable `data.<field>` error.
- Stored Cron prompts are rewritten when the plugin loads, not when Cron runs: the new nightly wording takes effect only after a Gateway restart.
- Tests: `tests/test_goal_fade.py` and `tests/native_goal_fade.py` (timeline day 6/7/13/14, activity sources, lapsing exemptions, exempt subgoals, ask-before-cancel with a five-goal backlog, fail-safe reads, episode keys, `no_fade`, Cron refused for fade preferences through real dispatch, the guard and revival).

# 0.3.13 — goal intake safety nets (2026-10-26)

Goals were created only when the assistant remembered to call `goal_create` during a chat turn, so accepted requests and promises could go unrecorded and the patrol never saw them.

- Per-turn check: the `[Muse] User signal` hint now also says: if you accepted a concrete request or promise in this turn, make sure an active goal covers it (`context section=goal`) and create one if not; casual questions and passing mentions do not become goals. It lists the titles (up to 5) of goals created in the last 24 hours in this conversation (newest first) so duplicates are visible. No new storage.
- Nightly intake step in the existing nightly-review job (no new Cron job): from the window's signals and conversation text it finds accepted requests or promises without a matching goal, is told to dedupe against active, done and cancelled goals itself (prompt-level, not enforced in code), and calls `goal_create` with `signal_id`, a title, a description citing the basis in a short paraphrase and `completion_criteria`. At most 5 per run; borderline items are skipped; it never updates, completes, cancels or re-owns a goal. The run summary states how many were created or why none.
- Guard exception: `goal_create` is allowed from the nightly-review Cron and nothing else. Identity is the Cron session plus the host-bound running nightly-review execution (`task_id` is only used to name the job, since the main session also carries one). `signal_id` is required and the cap is 5 per execution, counted in the run record and released if the create fails; the goal belongs to the signal's conversation. `goal_update`, `forget` of a goal, other Cron jobs and children remain rejected. New errors name the field, expectation and fix (`data.signal_id`; `size_limit` on `data` for the cap).
- Stored Cron prompts are rewritten when the plugin loads, not when Cron runs: the new nightly wording takes effect only after a Gateway restart. The guard and hint change apply once the plugin is reloaded.
- Tests: `tests/native_goal_intake.py` (real dispatch: main session with a Cron-looking `task_id` still allowed, nightly create/cap/signal, nightly `goal_update`/`forget` rejected, other Cron jobs, task-less Cron, ended execution and child rejected) and unit tests for the hint and the prompt.

# 0.3.12 — contextual weather recipe (PR #2), behind an off-by-default privacy switch (2026-10-25)

Merges community PR #2 (feat(proactivity): add contextual weather correlation recipe and guidance). Thank you, BrunoBza — the original commit and authorship are kept in the merge history.

- New optional preference `weather_context` (boolean, default `false`) in `PROACTIVE_PREFERENCES.md`, settable through `muse_manage preferences`. A location is private data, so weather is opt-in: when it is off or absent (every existing install after upgrade) the patrol skips weather completely — no location lookup, no request to any weather service.
- When `true`, the patrol reads the new `references/weather.md`: the Open-Meteo recipe and the PR's thresholds (precipitation probability >= 70% or severe weather, or a >= 5°C shift, overlapping a real event, trip or routine, with concrete advice). The recipe moved out of the `TOOLS.md` template and the thresholds out of the default proactivity text so nothing weather-related runs by default.
- The location must come from a place the user explicitly gave or an authorized device-location tool; the plugin never obtains, stores or forwards it. Turning the preference on sends that place to a third-party weather service.
- Invalid values are rejected with a repairable `data.weather_context` error (`invalid_argument`, expected, received, fix). The `PROACTIVE_PREFERENCES.md` template is unchanged so the byte-compared default migration keeps working.
- Tests: the PR's three tests now follow the switch; added default-off, on, invalid-value and template-migration tests.

# 0.3.11 — delivery follows /sethome; configurable destination (2026-10-24)

Merges community PR #1 (feat(delivery): support dynamic /sethome delivery and configurable destination). Co-authored with BrunoBza — thank you for the contribution; the original commit and authorship are kept in the merge history.

- New goal watches pick their destination through `default_deliver()`: the `deliver` preference if set, else `all` when a gateway home channel exists (`/sethome`), else `bot-chat`. With no home channel (desktop-only profiles) behaviour is unchanged.
- Fixed jobs (governance reports, proactive-watch) use the `deliver` preference or `bot-chat` when first created. The PR as submitted also looked up home channels while the plugin loads; on a gateway with platform plugins that lookup waits on the load already in progress, so Hermes abandoned the plugin after 10 s (`load timed out`; `native_smoke.py` reproduced it, 0.3.10 passes). Plugin load no longer queries home channels.
- New optional `deliver` preference in `PROACTIVE_PREFERENCES.md`: `all`, `bot-chat` or one platform such as `telegram`; `null` restores automatic selection. It applies to jobs created afterwards; existing jobs keep the destination they have. It is accepted by `muse_manage preferences` (added to the action contract).
- Repairable error for `data.deliver` in the same style as the other preference errors (`invalid_argument`, field, expected, received, fix). Comma lists are rejected: a list containing `bot-chat` would skip the Bot Chat envelope and receipt tracking.
- Notification flow checked for `all`/platform destinations: the notice is bound, rendered as plain text without the Bot Chat envelope, and reconciled through the native delivery queue (`delivered`→sent, `queued`→transport_queued/sent). An unresolved `all` target (home channel removed) ends as unknown and is never replayed.
- Tests: the PR's four tests no longer need a Hermes install or a fixed `/tmp` path; added flow, null-reset, load-time and contract tests.

# 0.3.10 — source_check fills started_at; stray top-level arguments get a usable error (2026-10-24)

Cause: from 2026-10-23 the half-hourly patrol failed whole rounds on weaker models. The commonest error was `source_check` without `data.started_at` (1-12 times per round), repeated verbatim until the tool-loop guard stopped the run; the other was arguments such as `section` or `body` placed beside `action`, which the host rejected with a bare `additionalProperties` message before Muse ran.

- `source_check`: a missing `data.started_at` is filled by Muse. Inside an owned Cron run it is that run's start time; otherwise the time of the call. A value you send is used as given and keeps its validation (not in the future; an older one than the stored check of the same source leaves that check unchanged; an equal one is accepted). Calendar sources with `query_window` are unchanged. The result carries `started_at_defaulted` saying which default was used; the stored record and every existing field and error code are unchanged. The default is applied after the request journal signature, so replaying the identical call later is still a replay.
- `muse_manage` tool schema no longer sets `additionalProperties: false`. The host validated that before the handler ran, so the model only saw a bare "Additional properties are not allowed". The handler now answers stray top-level arguments with the corrected call (`move limit, section inside data, e.g. {...}`), names the valid actions when `action` is wrong too, and says an unchanged resend fails again. Error codes are unchanged. A wrong `action` value is still rejected by the host's enum check.
- `prompts/proactive-watch.md`: the sentence telling the model not to rediscover tool schemas is replaced by "read the Muse field lists in the companion references before writing records". New paragraph: build `source_check` and other records from `references/proactivity.md`, keep every argument inside `data` (`section` for context/status, `kind`/`id` for content_read/content_write), omit `started_at` unless overriding, read the `Fix:` text and `example` of an error and never resend identical arguments. The first line and the other prompts are unchanged. A changed Cron prompt reaches stored jobs only after the Gateway restarts.
- Docs: `references/proactivity.md`, `docs/INTERFACE.md`, README.
- Not fixable here: `tool_call calls[0] requires a 'name'` is raised by the host's `tool_call` wrapper before any tool runs.

# 0.3.9 — nightly review has a real Ideas step (2026-10-23)

Cause: Ideas were one clause at the end of the long goal-research paragraph of the nightly prompt, after many required steps. Four consecutive nights ended without any Ideas judgment or trace, so it was not "considered and declined" but never reached.

- `prompts/nightly-review.md`: Ideas are now their own short step after goal research, closure checks and the reflection/alignment rule, before the closing paragraph. Scope is limited to active goals and interests, recent Feed and recently verified user signals; 0-3 Ideas, no quota, duplicates skipped via `context(section=idea)`, fields `title`, `rationale`, `sources?`, `goal_id?`, `expires?` (plus `request_id` and `expected_revision`), and an Idea is never execution authority. The step is explicitly after reflection and alignment, so those still come first.
- The nightly `run_complete` summary must contain one sentence on Ideas: how many were proposed, or why none. This does not force a number; it makes a night without Ideas traceable.
- `idea_add` errors: `text`/`content`/`description` point to `title` + `rationale`, `reason`/`why` to `rationale`, `source` to `sources`, `kind`/`type` say the action takes no kind (and that reading uses `kind="idea"`, singular). The error carries a full `idea_add` example.
- Docs: companion `goals.md`, DESIGN. Other steps and their order are unchanged.

# 0.3.8 — a proactive-watch round's source_checks write right the first time (2026-10-23)

Cause: the 13:00 patrol sent six source_checks in one parallel batch; each tripped on a different avoidable mistake, and the tool-loop guard stopped the run after eight failures.

- `source_check`: `account`/`connection`/`resource` repeated beside an identical `data.source` are ignored instead of rejected (a differing value is still an error and says to delete the top-level copy because `data.source` already holds it). For a calendar source `started_at` and `observed_at` may be omitted; both are filled from `query_window.observed_at`. A value you send that disagrees is rejected with "delete data.started_at and data.observed_at".
- `query_window` is compared on its machine fields only; the descriptive `timezone_note` (models retype it) is ignored and the stored window is the canonical one. Any other change is still rejected and named.
- A `source_check` rejected for invalid arguments no longer uses up its `request_id`: correcting the arguments and resending under the same key works. Replays and different arguments after a successful write still return the same result / `idempotency_conflict`; other actions keep journaling rejections.
- A stale `expected_revision` that is shorter or longer than a real revision says it was truncated or retyped, next to the existing `current_revision`.
- `content_read`: `data.kind` typos get a suggestion (`ideas` -> `idea`); an unknown object id says which kind and how to list valid ids instead of "Object unavailable".
- Considered and not done: a stored coverage handle for `source_check`. The window is derivable from `calendar_window`, so the remaining hand-typed values were prose and timestamps, now optional or ignored; a handle would add a persisted object with its own expiry for no further one-shot gain.

# 0.3.7 — request_id is unique per run (2026-10-23)

- Cause: the `request_id required` error and the docs showed a date-only key (`source_check-20261017-mail-icloud`). A job that runs many times a day copied the pattern, so its second run reused a key with different arguments and failed with `idempotency_conflict` until the tool-loop guard stopped it. Idempotency itself is unchanged.
- The missing-`request_id` error, the `source_check`/`feedback`/`feed_add`/`notification_add`/`watch_create` examples, the companion references, the README/INTERFACE and every background prompt now say a key must be unique to each run (action plus run start time to the minute plus a label) and must not be reused from an earlier run or the same day.
- `idempotency_conflict` (CAS actions and replayable actions) returns `suggested_request_id`: the old key plus the current time and a random tail, unused and within 128 characters, and the message tells the model to resend the same arguments under it. `revision_conflict` asks for a run-unique new key.
- `calendar_view`: a text entry in `data.sources` now also says it usually means stray text or an unbalanced brace in the array.
- Considered and not done: generating a `request_id` when it is missing. `source_check` replay and interrupted-call recovery depend on the caller-held key, so an invented key would silently drop that guarantee and change a documented contract; `expected_revision` is untouched.

# 0.3.6 — actionable argument errors (2026-10-23)

- Every `muse_manage` argument failure now names the action and field path (`data.query_window`), the expected type/format/values, what was received (type and clipped value) and the exact repair; common ones add `field`, `expected`, `received`, `hint` and a minimal `example`. All missing required fields and all unsupported fields are reported at once. Misplaced fields get their destination (`account`/`connection`/`resource` into `data.source`, `task` on `delegate` into `goal`/`tasks`, `revision` into `expected_revision`); other unsupported fields list the allowed ones.
- `source_check`: a text `query_window` (or any `query_window` on a non-calendar source) says to delete it and put the time range in `scope`; calendar sources are told to pass the `calendar_window` object unchanged. Calendar `window`/`sources` are checked with indexed paths (`data.sources[0].inventory`) and name the keys that differ from the `calendar_window` result.
- The tool entry point converts `KeyError`/`TypeError`/`AttributeError` into `invalid_argument` with the action, field and schema hint; interpreter text such as `'str' object has no attribute 'get'` or a bare `'window'` is no longer returned. Revision, request_id and cursor errors say how to recover (new `request_id` plus the current `expected_revision`, or drop the cursor).
- `retryable` is accurate: true for `revision_conflict`, `revision_required`, `cursor_expired`, `source_unavailable`; other validation errors say an unchanged resend fails again. Error codes and successful results are unchanged.

# 0.3.5 — wake gate: judge change, not standing conditions (2026-10-21)

- Wake gate (introduced in 0.3.4, still off by default): a follow-up or review forces a run only when it became due since the job last woke; a goal that has been overdue for days no longer wakes every tick (Cron cannot clear it, which would have disabled the gate on real profiles).
- Each job asks its own question and receives only the data it needs: the patrol gets new messages and follow-ups or deadlines due within two hours; memory-upkeep gets new messages; feed-pulse gets new messages, interests and article ages. Stale source checks are no longer part of the summary. In a calibration on synthetic summaries, empty and acknowledgement-only cases scored 0.03-0.11 and substantive ones 0.46-0.97.
- `min_probability` stays 0.15.

# 0.3.4 — optional wake gate for the high-frequency jobs (2026-10-21)

- New, off by default: `plugins.hermes-muse.wake_gate` in the profile `config.yaml`. With `mode: typesafe`, the pre-run script of proactive-watch, memory-upkeep and feed-pulse sends a bounded summary of what the run would review (new user messages, goals, interests, source-check ages) to a TypeSafe System One model and skips the run when the probability that it finds something worthwhile is below `min_probability` (default 0.15). With `mode: off` nothing changes.
- Safe by construction (0.3.5 corrects the due-goal rule below): the gate only reads (it never advances a cursor or consumes a signal, so a skipped run's signals are seen next time); a missing key, timeout, HTTP/parse error or unreadable state wakes the agent; due goals, live notices, an explicit Feed request and a full message backlog wake it without asking the model; a job is never skipped for longer than `max_skip_minutes` (default 120) because mail and calendars are only visible to the agent.
- One metadata-only line per decision (job, probability, skipped, reason, milliseconds, never message text) goes to `logs/hermes-muse-wake-gate.jsonl` in the profile.
- Enabling it sends the summary, including clipped message text unless `include_message_text: false`, to the configured endpoint. See the README.
- No change to schedules, tools, state schema or the other jobs.

# 0.3.3 — The main conversation delegates multi-step work and stays responsive (2026-10-21)

- Delegation guidance: the main conversation replies first and plans, dispatches, follows up, reviews and reports; it does directly only what one or two steps settle and delegates multi-step, waiting or bulky-output work asynchronously with context and completion criteria. The host chooses the executor. Delegation is not narrated (executor, method, IDs, waiting) unless it matters to the user: a non-default model/effort, a needed action or decision, or a blocker/tradeoff. Prompt text and the companion communication/research references are aligned; no tool, schema or state change.

# 0.3.2 — Cron no longer depends on a workdir (2026-10-20)

- Muse Cron jobs no longer set `workdir`. A host path there made every terminal command fail (`cd: No such file or directory`, exit 126) when the profile's terminal backend is Docker or another remote/container backend.
- Job ownership is the installation-scoped prompt marker recorded in `muse/install.json`; the workdir comparison is gone (host, installation prepare/disable/remove).
- Upgrade: on load, owned 0.3.1 jobs (fixed jobs and watches) have their workdir cleared in place. No new jobs, and schedules, delivery routes, pauses, models and one-shot watches are preserved; repeated loads are idempotent.
- Closing a goal no longer fails when one of its watches is a finished one-shot (`pause_owner` skips completed/error jobs).
- Working lessons: without a workdir Hermes no longer injects `muse/AGENTS.md` into Cron prompts, so the Skill tells each Muse Cron run to read `content_read(kind=working_lessons)` first.

# 0.3.1 — delivery gate, watch floor, read-only Dashboard, page redesign (2026-10-17)

- Dashboard/Desktop page: theme-variable styling, shared components, tabs with counts, clickable Feed rows, safe Markdown detail pages with a separate source list, grouped Ideas with an explanatory empty state, and open-first Goals with a folded closed section.
- Delivery gate: notice review needs only each session's newest 24,000 characters served; a review records each session's newest message and later preparation holds only on newer messages, returning the exact conversation_read calls for that new text. Unavailable unlinked sessions no longer block. A reviewed-relevant notice held for an hour by new messages or an active conversation is released to the remaining gates (quiet hours, allowance, snooze, topic opt-out, dedup).
- New repeating watches: `N/step` cron terms expand like croniter (`0/5 * * * *` is refused; `0 0/1 * * *` is hourly and allowed).
- Dashboard: the cross-profile install/enable/disable route and UI are removed; profile selection is read-only for every profile. Install Muse in another profile with Hermes plugin management.
- Error guidance: missing expected_revision returns revision_required with current_revision (and source_id); request_id errors explain both fields; source_check list rows include source; unknown context sections list valid ones; followups cap limit at 50; duplicate calendar sources explain the merge; calendar_view proposals carry expected_revision; notification_add accepts topic; the tool description puts every argument inside data.
- CAS errors also return the exact content_read call (notifications are kind=notice) and reject a non-string expected_revision with the current revision string; notification_resolve accepts the same 60-second verified_at clock skew as add/refresh; unknown content kinds list valid kinds.
- Reconcile no longer rewrites unchanged notices (which expired notice list cursors); tools notes accept recipe prose such as "authorization: `tool(...)`"; briefings write the report before optional bookkeeping.
- Read-only list projections: goals `status=open|closed` filter, state/time/latest-progress fields and open-first ordering; ideas `last_review_at`; feed/idea `source_count`.

# 0.3.0 — simple goals (2026-10-16)

- Replace execution/result/delivery followup state machines with active/done/cancelled goals, optional owner handles, short due summaries and one optional integer write revision.
- Breaking: remove followup_update (including rebind/reconcile/repair), orphan receipts, reply-hash handoff checks, newer-input freezes, signal age gates and caller scope_token fields. Use context(section=followups) and parent goal_update instead.
- Archive original 0.2.x goals/records on first load. Back up and stop writers before offline rollback: run python -m hermes_muse.migration --home <profile-home> --rollback using 0.3.0, then restore the prior plugin code. New goal edits refuse rollback; completed cycles remain archived on a later upgrade. Preserve profile/child/Cron boundaries, notification delivery and unknown-write safety.

# 0.2.4 — historical followup rebinding (2026-10-15)

- Enforce exclusive successor ownership from existing goals, retain delivery evidence by rejecting conflicting rebinds, and require strictly later receipt/result timestamps.

- Add parent-only historical reply/successor binding through `followup_update(kind=rebind)` with exact native evidence, CAS, idempotency and repair preimages/conditional rollback.
- Keep original execution receipts and unknown delivery semantics; no dispatch, automatic delivery inference or automatic production migration.

# 0.2.3 — followup evidence convergence (2026-10-15)

- Converge native delegation terminal evidence through existing hooks; retain interrupted/failed distinctions and unknown safety.
- Replay explicitly reviewed original-session handoffs without claiming transport delivery; unreviewed summary/path mentions never prove delivery. Settle only complete literal inquiries from a closed set without goals; arbitrary prefixes/topics and mixed instructions remain pending for explicit review.
- Fail closed on corrupt/conflicting durable evidence. Expose newer-input blockers and support goal-scoped semantic unrelated reviews without hiding older cancellations.
- Add bounded followup reconciliation dry-run, per-object CAS apply/preimage backup and conditional rollback in the existing tool/store.
- Retain current-profile/child protections, cancellation, budgets and no-redispatch behavior. No production migration or deployment implied.
- v0.2.3 is the first public release since 0.1.27; 0.2.0–0.2.2 were developed on the same branch and ship with it.
- State that Windows is not supported for now and drop it from the CI matrix.
- Document the 30-minute floor for new repeating watches and the parent-model default for workers consistently, and add regression tests for the floor, Cron `feed_brief` edits not waking `feed-pulse`, and the unit suite on hosts without Hermes core or with symlinked temp directories.

# 0.2.2 — bounded context and maintenance evidence (2026-10-15)

- Discoverable context/status section pages and frozen, reference-only signal review windows; reject unread checkpoint advances.
- Current conversation descriptors and unchanged-prefix coverage let long evidence reads survive appends without skipping corrections.
- Page oversized object metadata, return reference receipts for oversized committed mutations, and preserve CAS/idempotent replay.
- Fix orphan-only followup continuation, bind pages to selection revision; document existing Feed correction and finding absent creation.
- Align scheduled source coverage with explicit profile duties and optional preference prose; keep the full general-assistant default and all existing execution/delivery safeguards.
- Keep default Dashboard/profile management, child read boundaries, notification budgets and transport semantics. No deployment implied.

# 0.2.1 — unified local profile Dashboard (2026-10-15)

- Full default installation hosts the page; explicit registered-profile selection before content reads.
- Backend-enforced default read-only administration; native install/enable and data-preserving disable for other profiles.
- Reuse owned-task preparation, retain user pauses/cadences, isolate lifecycle processes and credentials, and keep GETs free of initialization.
- Clarify host-dispatched Muse tools with Docker terminal and independent remote Hermes instances. Windows compatibility remains unresolved.

# 0.2.0 — approved implementation (2026-10-15)

- Scoped content tools, explicit CAS/request keys, pure read projections and plugin-owned UI.
- Correlated memory feedback, current audit identities and replayable delivery evidence.
- Explicit installation preparation, public native delegation, conservative watch minimum and Cron wake protection.
- Breaking tool response migration: feed_list returns a paginated object; mutable actions require revision/request keys. See docs/INTERFACE.md.

# Changelog

## 0.1.27 catalog compatibility


Precise soft-inbox retention and instructed-read-only disclosures; Cron watch scheduling policy and explicit 4,000-character fields; native 30-minute default without changing explicit cadences. Conversation previews gain complete revision-checked chunk retrieval and range coverage that gates notices without advancing processing watermarks. Research/audit respect lower user concurrency while retaining every question/page. Public Cron delegation is used for compatible unpinned routes; pinned/unknown parent-routing exceptions remain explicitly unresolved. Includes the previously local 0.1.26 follow-through and calendar/Apple work, without deploying existing installations.


## 0.1.26

- Automatically retain real-turn review candidates and inject bounded due references through the native user-message hook; candidates never grant execution authority.
- Persist accepted-goal native dispatch intent before launch, observe exact receipts, recover a missing handle from a bounded native journal read, and reject unknown relaunches.
- Reuse the six Cron pre-run outputs for recovery/verification/handoff without changing cadence, source sweeps or calendar coverage.
- Separate owner execution, business verification and native notice delivery; add current, concrete user-handoff guidance in communication.
- Preserve legacy goals, user overlays, notification rules, profiles, native identity/memory and prompt-cache history.

## 0.1.25

- Have receiving conversations retrieve original source details when an incomplete handoff prevents a useful judgment, with truthful access failures and unchanged external-write authority.
- Preserve actionable source identities, timestamps and locators in prepared findings.
- Add a provider-neutral briefing procedure for user-subscribed native reports, sharing Muse source and communication rules without adding a fixed Cron or silently adopting existing jobs.

## 0.1.24

- Route Muse Cron worker creation through a plugin entry that inherits the actual parent model and connection; keep ordinary conversation delegation settings unchanged.
- Use the same entry for parallel self-review and direct research workers, joining results within the Cron run. Preserve native reasoning, permission and execution limits.
- Update the existing Skill and prompts; no new Cron jobs, profile configuration changes or state migration.

## 0.1.23

- Batch self-review into disjoint assignments for native parallel workers, keeping raw evidence out of the parent conversation.
- Add scoped evidence indexes and full chunked expansion; retain original intent and linked call results.
- Commit numeric batch/slot results using server-held receipts, advance only contiguous reviewed work, and resume unfinished assignments after interruption.
- Save partial progress before the host iteration budget is exhausted; keep model choice, source coverage and six fixed schedules unchanged.

## 0.1.22

- Mark off-schedule wakes as native manual runs so cron-expression repair does not silently discard quiet-time memory upkeep or Feed preference refreshes. Preserve recurring schedules and user-paused state.

## 0.1.21

- Give operation-review pages independent receipts; preserve evidence during concurrent reads and merge repeated/overlapping completions without losing progress.
- Keep failed tool reads visible while excluding successful Skill/tool-discovery boilerplate from historical audits.
- Assign the shared operation audit to hourly upkeep. Patrol and Feed verify their own work; nightly review writes confirmed alignment without waiting for the backlog.
- Track actual task stages and partial completion separately from native Cron exit status. Require hourly audit completion and fresh nightly artifacts before recording full completion; preserve recovery checkpoints.
- Keep the same six fixed jobs, schedule, source coverage, models and delivery controls.

## 0.1.20

- Teach the existing communication/goals procedures to consider a request’s practical consequences, carry notification/failure/exit rules into actual work, and verify changes before confirming.
- Encourage a natural, warm, candid voice that explains useful judgment without catchphrases, forced humor or a fixed reply template.
- Clarify that frequency/scope changes update the existing native Cron job; watch_create is not an update API. Preserve explicit report subscriptions and user constraints.
- Give existing conversations the procedure pointer and keep the system summary within the host’s prompt budget. No new Skill, prompt file, Cron or state storage.

## 0.1.19

- Make receiving replies understandable without reading internal deliveries: identify the subject and change, then integrate verified findings and practical impact.
- Apply shared receiving guidance to native Cron results in private conversations, including existing non-Muse jobs. Preserve their task definitions and keep generated results out of user signals.

## 0.1.18

- Preserve the review snapshot boundary across pages and return an explicit continuation instruction. Reject substituting the page checkpoint for the snapshot boundary, caught in a real maintenance run.

- Exclude self-review calls routed through Hermes’s native tool_call dispatcher, as well as direct calls. Mixed batches containing actual mutations remain visible. This closes a gap found during live acceptance of 0.1.17.

## 0.1.17

- Review native tool calls/results and owned Cron outcomes through the existing state tool, including persisted child sessions and late tool results.
- Keep only operation checkpoints, execution/session references and evidence-backed findings in the existing state database; failed reads do not advance the review.
- Add a self-review procedure to the existing Skill and hourly/nightly maintenance: verify actions and repairs, admit consequential mistakes and track actual disclosure.
- Make Bot Chat handoffs explicitly continue the same assistant's work and responsibility, without inventing completed actions or blaming a separate background report.
- Preserve six Cron jobs, existing settings, identity files and native execution history; add no model/provider dependency or automatic rollback.

## 0.1.16

- Include native assistant outcomes and user corrections in patrol context; require a current relevance review before sending and recheck at finalization.
- Group notice revisions by issue and retire superseded unsent candidates while retaining actual delivery history.
- Preserve original-item titles, IDs and due/timezone in notice evidence; do not expand ambiguous names.
- Remove the installation-default one-per-day ordinary limit; retain explicit limits and migrate only untouched defaults.
- Reuse verified tool-call conventions through the existing Skill and TOOLS.md.

## 0.1.15

- Align all job, Skill, system and research instructions around useful depth, initiative, completion and recovery; remove automatic next-pass deferral and rigid review formats.
- Add one shared Bot Chat receiving prompt and a communication procedure. Notices and review reports arrive as internal findings to explain directly to the user, not messages to acknowledge.
- Preserve direct-channel text, delivery checks, user intent boundaries, existing settings and the six recurring jobs; receiving envelopes never become user signals or new reminder loops.

## 0.1.14

- Resolve previously merged source IDs still held by in-flight patrols, so stale context cannot recreate duplicates.

## 0.1.13

- Return remaining review batches directly so hourly/nightly work can finish its snapshot in one run; preserve timestamp ties and truthful partial progress.
- Explain pending notification blockers and earliest eligibility; allow evidence-backed urgency reassessment without bypassing user snoozes or inventing promises.
- Bind verified tool aliases to existing source IDs and archive duplicate observations without transferring success checkpoints.


## 0.1.12

- Preserve all recorded real-user context from the last day for patrols, removing the 0.1.11 eight-message/1,000-character excerpt cap. Earlier context remains available through native memory/session retrieval.
- Make coverage, timely follow-through and user experience the priority; reuse tools and source records only without reducing useful checks or context. The 0.1.11 source, signal and receipt fixes remain.

## 0.1.11

- Exclude native async-completion envelopes from user signals and signal-backed actions. Preserve historical misclassified messages as background audit evidence.
- Derive source IDs from connection/account/resource identity; track expected and checked resources separately. Incomplete coverage cannot advance the successful checkpoint. Archive old free-form source records without guessing their identities.
- Read the native same-profile Bot Chat receipt by its execution-specific key. Repair finalized unknown outcomes when that exact receipt settles, even after later patrols overwrite the latest-job pointer; never resend.
- Give each Cron only its relevant signal context. Patrols reuse tested read recipes, batch independent reads and use source checkpoints while continuing live source inspection on every tick.

## 0.1.10

- Run all six fixed jobs on schedule instead of treating empty local goals/interests as proof there is no work. Patrols discover connected services/devices, inspect changes and upcoming deadlines, then stay silent when nothing merits a notice. This increases scheduled model usage.
- Record per-source coverage and successful watermarks; partial or failed reads preserve the previous successful position. Retire stale unsent notices from verified source evidence.
- Add weather/travel changes, interest news and relevant local opportunities to the existing patrol/Feed procedures, with current context, original sources, expiry and the same attention budget. No extra Cron or service dependency.
- Give nightly review its own signal cursor; keep pending notices visible, fix interest snooze/resumption and a nested SQLite transaction during interest-notice finalization.
- Allow evidence-backed completion of accepted goals across days, verified external cancellation and expiring Ideas without a fabricated goal. New commitments and scope changes still require user evidence.
- Use one native asynchronous coordinator for new research batches, with host result callbacks and durable status. No user-driven wave advancement for new work; legacy batches remain inspectable.
- Keep one Skill, seven prompts, four hooks and six fixed jobs. Preserve user templates, native identity/memory and job schedule/model/pause choices.

## 0.1.9

- Expand proactive behavior instructions: notice concrete conversational plans, prepare useful work before interrupting, select one strongest ordinary item, and avoid status chasing or repeated offers.
- Connect memory, goal research, patrol selection and feedback/expiry rules without new Skills, hooks or Cron jobs. Existing execution and permission checks are unchanged.
- Add natural conversation and evidence-first follow-through guidance, plus bounded working lessons maintained in the companion workspace AGENTS.md during nightly review. Existing user instructions and SOUL are preserved.

## 0.1.8

- Fix the live-acceptance failure in 0.1.7 where the model returned a dispatch-status summary instead of the notice body. A narrowly scoped native transform_llm_output hook now finalizes patrol/watch output from approved records.
- Recheck lifecycle and attention conditions at final output; require that finalization before recognizing a direct notice as sent. Other conversations and review reports are unchanged.
- Registers four hooks; still one Skill, seven prompt files and six fixed Cron jobs. No delivery-only Cron is created.

## 0.1.7

- Deliver selected reminders in the patrol/watch Cron's own final response; no additional delivery-only Cron is created. Deferred candidates remain for the next patrol.
- Keep lifecycle, freshness, deduplication and attention checks; bind native receipts to the exact preparing execution instead of the recurring job's latest run.
- Migrate the old silent patrol and unchanged generated monitoring instructions once; preserve schedules, pauses and user-selected destinations. Existing delivery-only jobs can finish through their original path.

## 0.1.6

- Exclude all native Cron deliveries from user-signal collection, including existing jobs outside Muse. Keeps background results from creating or renewing interests as if the user had spoken. No change to allowed background state operations.
- Resolve macOS temporary-directory aliases in the native integration test.
- Document explicit profile selection, Cron model defaults and the `muse` toolset requirement when platform tool lists are configured.

## 0.1.5

- Add weekly outcome/cost review and monthly instruction/workflow audit, using the shared Skill and current-profile Bot Chat. Reports propose changes, save summaries for follow-up, and exclude a separate Skill audit.

- Rebuild runtime behavior, background prompts and Skill procedures from v0.1.2, then reapply the current-profile Bot Chat delivery changes.
- Remove the 0.1.3 blanket Cron state-write restrictions, the plugin's 30-minute/4000-character watch limits and its extra schedule validator.
- Remove the 0.1.4 read-only restriction on Bot Chat receiving turns. Keep the original user-evidence checks and exclude delivered results from new user signals.
- Retain Bot Chat receipts, exact-notice deduplication and the README's Bot Chat workflow.


## 0.1.4

- Send selected Cron results to the current profile's Bot Chat by default. The bot reads the result and replies in that chat.
- Remove the separate source-session injection step; notification_handoff uses the same delivery queue.
- Track live-owner and deferred Bot Chat receipts, without treating admission as a completed reply.
- Exclude incoming delivery turns from user-signal collection and prevent recursive notification creation.
- Document Bot Chat as the recommended workflow, native missing-chat creation and the installer's static after-install notes.


## 0.1.3

- Refuse user-decision state operations from Cron, including use of saved user signals; keep research progress, reminder preparation and watch stopping available.
- Limit new watch prompts to 4000 characters and recurring clock slots to at least 30 minutes, including midnight. One-off reminders can be sooner.
- Exclude Hermes bot-chat targets from the single-home notification fallback.
- Use Hermes's read-only configuration loader.
- Add real-Hermes regressions for these boundaries and align the Skill/background prompts with them.
- Include the revised bilingual feature comparisons and bundled Skill, prompt and hook documentation.

## 0.1.2

Reorganized both READMEs as a project reference and added feature coverage tables. The tables distinguish implemented code, configured model procedures, partial support and missing features. Runtime behavior is unchanged.

## 0.1.1

Rewrote the English and Chinese READMEs around the project's inspiration from Meta Muse and the everyday follow-up behavior it aims to bring to Hermes. Installation and runtime behavior are unchanged.

## 0.1.0

Initial independent companion assembly: one Skill, four script-gated recurring jobs, five prompts, transactional operational state, goals/subgoals and expiring interests, reminder preparation and native delivery tracking, quiet upkeep, reflection/relationships, silent Feed operations, bounded research, profile-scoped initialization and documented native-remove cleanup. No mandatory external provider or core patch.

### Independent acceptance followup (2026-10-15)

- Restrict installation preparation to a whole, operation-matching Muse command.
- Confine saved feedback to its original turn and invalidate superseded unannounced saves before replay.
- Make audit packages parent-only while trusted child grants are unavailable; reject empty-evidence dispatch.
- Resolve source aliases once through the shared service resolver so CAS protects the actual canonical row.
- Document the unresolved Windows regression; no unsafe fallback or Windows acceptance claim.

### Child evidence and parallel review correction (2026-10-15)

- Allow native children to read current-profile evidence/content without an extra grant service; keep global writes/checkpoints parent-owned.
- Route child context/status and history to pure projections; add paged evidence indexes and time/session/job narrowing.
- Restore executable parallel audit packages and native dispatch, preserving original-owner recovery and contiguous parent commits.
