"""Packets: bounded work packets per job and period, with code-filled refs, result schema and budget.

build(job) -> {id, type, items, schema, budget[, context]}. While a packet of the job is issued, every caller
gets that same packet; an empty intake/nightly/feed packet is not stored (id None) and the caller stays silent.
Patrol always gets a packet: only the model can read its sources.
A batch holds the job's fixed item count, fewer when its excerpts would pass EXCERPT_TOTAL chars.
Drain jobs (intake, nightly, feed, research) work their whole queue within one period in batches `<job>:<period>[:<batch>]`
(lease min(period, 2h)); a ref offered in a submitted batch is not offered again that period, the refs of an
expired batch are, and so are the unanswered refs of a batch whose run failed (close); runs.relay wakes the job
again while work remains. Work arriving after the last batch waits for the next wake or period.
read/observe/submit accept only refs that belong to the packet (trust boundary).
"""
import hashlib
import json
import re
from datetime import datetime

from .. import rules
from ..host.sessions import redact
from . import artifacts, assignments, candidates, checkins, checks, claims, commitments, dated, dates, day, deck, detectors, editions, goals, intake, journal, lookback, loops, maintenance, meetings, notifier, offers, opportunities, people, recheck, records, replies, research, review, routes, sources, style, subscriptions, suggestions, upkeep
from .common import D, H, local_day, local_midnight, one, patch, preferences
from .common import clip as shorten
from .pacing import tomorrow
from .store import keys, notice_key, paused

EXCERPT_TOTAL = 24000
READ_MAX, READ_TOTAL = 12000, 24000
TURN_TAIL = 1500  # tail of each of the reply and later turns a goal proposal carries
TURNS = 3  # the message's own turn and the next two: work often finishes a turn or two later
OBSERVE_MAX = 50
SOURCES_DUE = 8  # per patrol packet, least recently checked first, so a longer list rotates
PATROL_SEEN, SEEN_TTL, SEEN_MAX = "patrol_seen", 7 * D, 2000  # observed hashes {hash: at}; pruned on record
DUE_LEAD = 2 * H  # a skipped item comes back once this close to its time: sources are read about hourly, patrol runs every 30 min
JOBS = {  # cron period, packet lease, fixed items per packet (a batch when draining)
    "intake": {"type": "intake", "period": H, "lease": H, "items": 15, "drain": True},
    "patrol": {"type": "patrol", "period": 30 * 60, "lease": 30 * 60, "items": 8},
    "nightly": {"type": "nightly", "period": D, "lease": 2 * H, "items": 10, "drain": True},
    "feed": {"type": "feed", "period": D, "lease": 2 * H, "items": 3, "drain": True},
    "ponder": {"type": "ponder", "period": 6 * H, "lease": H, "items": 4},
    "research": {"type": "research", "period": H, "lease": H, "items": 2, "drain": True},
    "recheck": {"type": "recheck", "period": 300, "lease": 300, "items": 6},
    "edition": {"type": "edition", "period": 900, "lease": 900, "items": 1},
    "checkin": {"type": "checkin", "period": 900, "lease": 900, "items": 1},
}
# Optional extra fields of an observed item and the switches that keep them (empty: dropped, as in v0.6.1).
CAPTURE = {"event": ("meeting_prep", "meeting_capture", "calendar_guard"), "reply": ("reply_debt", "drafts"),
           "dated": ("travel", "renewals"), "subscription": ("subscription_discovery",)}
EVENT_RESPONSES = ("accepted", "tentative", "declined", "needs_action", "none")
REPLY_OWED = ("user", "other", "none")
REPLY_WITH_MAX, ADDRESS_MAX = 10, 320
EVENT_MAX_LEN, EVENT_AHEAD, EVENT_BEHIND = 12 * H, 14 * D, D  # an event is kept when end <= start + 12h and start is in [now - 1d, now + 14d]
PACKET_CAPS = {"recheck": 48}  # issued packets per local day; reaching it trips the job's breaker
NEVER_TRIPPED = ("intake",)    # what the user says must keep being read
CIRCUIT, COUNTS = "circuit", "packet_counts"  # meta: {job: {until, local, why}} and {job: {local day: issued}}
PROPOSE_WITHIN = 7 * D
CHECK_GAP = 20 * H  # an interest is researched at most once a day
FEED_NOTICES, FEED_PRIORITIES = 1, ("ordinary", "time_sensitive")
RESULT_TEXT = 300  # max chars of any string kept in a packet result outcome


def obj(required, **properties):
    return {"type": "object", "required": list(required), "properties": properties, "additionalProperties": False}


def enum(*values):
    return {"type": "string", "enum": list(values)}


S, REF = {"type": "string"}, {"type": "string", "description": "a ref from this packet"}
OFFER = obj(["action", "due"], action=enum(*offers.ACTIONS), due={"type": "string", "maxLength": 40, "description": "ISO 8601 local time to remind at or move to; code makes the label from it"},
            ref={"type": "string", "maxLength": 200, "description": "move: the commitment ref of this packet to move"},
            what={"type": "string", "maxLength": offers.WHAT_MAX, "description": "remind: a short subject in your own words, not a sentence"})
ASSIGNED = ("dispatch", "forwarded")  # patrol verdicts on an observed item that a rule sends to an executor
PREPARED = {**obj(["kind", "title", "body", "decision_needed"], kind=enum(*artifacts.KINDS),
                title={"type": "string", "maxLength": artifacts.TITLE_MAX},
                body={"type": "string", "maxLength": artifacts.BODY_MAX, "description": "the draft, options or findings themselves, in markdown"},
                decision_needed={"type": "string", "maxLength": artifacts.DECISION_MAX},
                commit_boundary={"type": "string", "maxLength": artifacts.BOUNDARY_MAX, "description": "what has not been done and waits for the user"},
                checked_at={"type": "string", "maxLength": artifacts.CHECKED_MAX},
                options={"type": "array", "minItems": artifacts.OPTIONS_MIN, "maxItems": artifacts.OPTIONS_MAX,
                         "items": obj(["label", "verification"], label={"type": "string", "maxLength": artifacts.LABEL_MAX},
                                      verification={"type": "string", "maxLength": artifacts.VERIFICATION_MAX, "description": "how you checked it, or unverified"})},
                send=obj(["channel", "to"], channel={"type": "string", "enum": sorted(deck.CHANNELS),
                                                     "description": "the tool the user's agent will send with, for example email"},
                         to={"type": "array", "minItems": 1, "maxItems": REPLY_WITH_MAX, "items": {"type": "string", "maxLength": ADDRESS_MAX},
                             "description": "recipients: only addresses from this item's reply.with"},
                         subject={"type": "string", "maxLength": deck.SUBJECT_MAX})),
          "description": "send of an observed item: work you already did for it, kept as a file that goes with the notice"}


SCHEMAS = {  # design 2.6: one result shape per item kind group
    "intake": obj(["ref", "disposition"], ref=REF, disposition=enum(*intake.DISPOSITIONS),
                  facts={"type": "array", "items": S, "maxItems": 20},
                  goal_hint={"type": "string", "description": "the id of the context.open_goals entry this message is about, or 'new' to propose a goal"},
                  open_loop=obj([], action=enum(*intake.LOOP_ACTIONS), ref={"type": "string", "maxLength": 200, "description": "resolve/drop: an id from context.open_loops"},
                                kind={**enum(*loops.KINDS), "description": "add: who has the ball"},
                                what={"type": "string", "maxLength": loops.WHAT_MAX}, quote={"type": "string", "maxLength": loops.QUOTE_MAX, "description": "the user's own words from the excerpt"},
                                counterparty={"type": "string", "maxLength": loops.WHO_MAX}, due={"type": "string", "maxLength": 40, "description": "ISO 8601; required for pre_event"}),
                  claim=obj([], subject=S, predicate=S, value=S,
                            quote={"type": "string", "description": "the user's own words from the excerpt"}),
                  commitment=obj([], action=enum(*intake.ACTIONS),
                                 ref={"type": "string", "maxLength": 200, "description": "an id from context.open_commitments"},
                                 kind=enum(*commitments.KINDS),
                                 what={"type": "string", "maxLength": commitments.WHAT_MAX, "description": "the commitment or reminder in your words"},
                                 quote={"type": "string", "maxLength": commitments.QUOTE_MAX, "description": "the user's own words from the excerpt"},
                                 due={"type": "string", "maxLength": 40, "description": "ISO 8601 due time or date (a date alone means 09:00 profile time and waits for waking hours; with a time of day it is sent at that time)"},
                                 prepare={"type": "string", "maxLength": commitments.PREPARE_MAX, "description": "add/update: what to prepare at the reminder, copied from the user's own words in the excerpt; needs due"},
                                 repeat={**enum(*commitments.REPEATS), "description": "add/update: only when the user asked for a repeating reminder; needs due and quote"},
                                 every_days={"type": "integer", "minimum": commitments.EVERY_DAYS[0], "maximum": commitments.EVERY_DAYS[1], "description": "repeat=days only"},
                                 output=enum(*commitments.OUTPUTS)),
                  annual_date=obj(["label", "month_day", "kind"],
                                  label={"type": "string", "maxLength": 120, "description": "the occasion or deadline label in your words"},
                                  month_day={"type": "string", "maxLength": 5, "description": "MM-DD"},
                                  kind=enum(*dates.KINDS),
                                  quote={"type": "string", "maxLength": 500, "description": "the user's own words from the excerpt"}),
                  subscription=obj(["name", "amount", "interval_count", "interval_unit", "quote"],
                                   name={"type": "string", "maxLength": 80, "description": "the service, e.g. the name the user gave"},
                                   amount={"type": "string", "maxLength": 20, "description": "decimal text exactly as the user wrote it, e.g. 12.99"},
                                   currency={"type": "string", "maxLength": 3, "description": "3-letter ISO code when stated or plain from a symbol; otherwise leave out"},
                                   interval_count={"type": "integer", "minimum": 1, "maximum": 60}, interval_unit=enum("week", "month", "year"),
                                   next_date={"type": "string", "maxLength": 10, "description": "YYYY-MM-DD only when the user said when it renews; never guessed"},
                                   quote={"type": "string", "maxLength": suggestions.QUOTE_MAX, "description": "the user's own words from the excerpt; they must contain the amount"}),
                  project=obj(["name", "summary"],
                              name={"type": "string", "maxLength": suggestions.NAME_MAX, "description": "the venture, business or product name"},
                              summary={"type": "string", "maxLength": suggestions.SUMMARY_MAX, "description": "what it is, its customer, problem and goal"},
                              questions={"type": "array", "items": {"type": "string", "maxLength": suggestions.QUESTION_MAX},
                                         "maxItems": suggestions.QUESTIONS_MAX, "description": "open questions to research"},
                              weekday={"type": "integer", "minimum": 0, "maximum": 6, "description": "weekly brief day, 0-6 with Monday 0"},
                              hour={"type": "integer", "minimum": 0, "maximum": 23, "description": "weekly brief hour, 0-23 profile local time"})),
    "patrol": obj(["candidate_ref", "verdict"], candidate_ref=REF, verdict=enum(*notifier.VERDICTS, *ASSIGNED),
                  text={"type": "string", "maxLength": notifier.TEXT_MAX}, priority=enum(*notifier.PRIORITIES),
                  topic={"type": "string", "maxLength": 100,
                         "description": "short topic label; the exact context.blocked_topics entry when the item is about one"},
                  about={"type": "string", "description": "a context.notified ref: the notified event this item is about"},
                  why={"type": "string", "maxLength": journal.WHY_MAX, "description": "skip only: one short reason why you skipped this item"},
                  type={**enum(*candidates.TYPES), "description": "send: what kind of notice this is; it sets how long it stays worth sending"},
                  claim={"type": "string", "maxLength": candidates.TEXTS["claim"], "description": "send: the one fact the notice rests on"},
                  rationale={"type": "string", "maxLength": candidates.TEXTS["rationale"], "description": "send: why the user would want it now"},
                  novelty_basis={"type": "string", "maxLength": candidates.TEXTS["novelty_basis"], "description": "send: what is new since they last heard"},
                  decision_needed={"type": "string", "maxLength": candidates.TEXTS["decision_needed"], "description": "send of type prepared, goal or followup: what the user has to decide"},
                  freshness={**enum(*candidates.FRESHNESS), "description": "send: how fast the evidence ages"},
                  urgent_reason={"type": "string", "maxLength": candidates.TEXTS["urgent_reason"], "description": "priority=urgent: the concrete harm of waiting; required"},
                  score=obj(candidates.COMPONENTS, **{c: {"type": "number", "minimum": 0, "maximum": 1} for c in candidates.COMPONENTS}),
                  start={"type": "string", "maxLength": deck.PROMPT_MAX, "description": "send: offer a Start card; one English instruction to draft, prepare, summarize, research or check something, never to send, pay, book or delete"},
                  prepared=PREPARED,
                  handle={"type": "string", "maxLength": 200, "description": "dispatch: what the executor's run template returned"},
                  executor={"type": "string", "maxLength": 100, "description": "dispatch: the rule's executor"},
                  expected_end={"type": "string", "maxLength": 40, "description": "dispatch: ISO 8601, only when the executor gave an estimate; otherwise the rule's expect applies"},
                  options={"type": "array", "items": {"type": "string", "maxLength": notifier.OPTION_MAX}, "minItems": notifier.OPTIONS_MIN, "maxItems": notifier.OPTIONS_MAX,
                           "description": "question (do=ask): 2–3 short choices of at most 40 characters, so they fit a tap card (up to 4 are accepted, but a tap card needs 3 at most)"},
                  recommendation={"type": "string", "maxLength": notifier.RECOMMENDATION_MAX,
                                  "description": "question (do=ask): your recommended choice and why"}),
    "goals": obj([], goal_id=REF, assessment=enum(*goals.ASSESSMENTS), progress_note=S,
                 evidence={"type": "string", "maxLength": 1000, "description": "done_suggested: a link, commit, file path or checkable observation"},
                 text={"type": "string", "maxLength": notifier.TEXT_MAX, "description": "done_suggested: your question to the user"},
                 create=obj(["signal_ref", "title", "criteria"], signal_ref=REF, title=S, criteria=S),
                 decline=obj(["signal_ref", "reason"], signal_ref=REF, reason={"type": "string", "maxLength": 500})),
    "review": obj(["candidate_ref", "verdict", "reason"], candidate_ref=REF, verdict=enum(*review.VERDICTS),
                  reason={"type": "string", "maxLength": 500}),
    "feed": obj(["interest_ref"], interest_ref=REF,
                article=obj(["title", "body", "source_refs"], title=S, body=S, source_refs={"type": "array", "items": S, "minItems": 1}),
                notice=obj(["text", "source_ref"], text={"type": "string", "maxLength": notifier.TEXT_MAX},
                           source_ref={"type": "string", "description": "one of this result's article.source_refs"},
                           priority=enum(*FEED_PRIORITIES), topic={"type": "string", "maxLength": 100})),
    "assignment": obj(["assignment_ref", "state"], assignment_ref=REF, state=enum(*assignments.REPORTS),
                      conclusion={"type": "string", "maxLength": notifier.TEXT_MAX, "description": "what it found or did, in your own words to the user; required for done and failed, and for running past its expected end"},
                      evidence={"type": "string", "maxLength": 1000, "description": "done: a link, commit, file path or checkable observation"},
                      question={"type": "string", "maxLength": notifier.TEXT_MAX, "description": "waiting or failed: the decision for the user, your recommendation, why, and the options"},
                      expected_end={"type": "string", "maxLength": 40, "description": "ISO 8601, only when the executor gave a new estimate"},
                      options={"type": "array", "items": {"type": "string", "maxLength": notifier.OPTION_MAX}, "minItems": notifier.OPTIONS_MIN, "maxItems": notifier.OPTIONS_MAX,
                               "description": "waiting/failed/stalled question: 2–3 short choices of at most 40 characters, so they fit a tap card (up to 4 are accepted, but a tap card needs 3 at most)"},
                      recommendation={"type": "string", "maxLength": notifier.RECOMMENDATION_MAX,
                                      "description": "waiting/failed/stalled question: your recommended choice and why"}),
    "opportunity": obj(["candidate_ref", "decision"], candidate_ref=REF, decision=enum(*opportunities.DECISIONS),
                       title={"type": "string", "maxLength": opportunities.TITLE_MAX,
                              "description": "record: the improvement in a short phrase"},
                       suggestion={"type": "string", "maxLength": opportunities.SUGGESTION_MAX,
                                   "description": "record: what to change and where it applies"},
                       area=enum(*opportunities.AREAS), benefit=enum(*opportunities.LEVELS), effort=enum(*opportunities.LEVELS),
                       reason={"type": "string", "maxLength": opportunities.REASON_MAX, "description": "dismiss: optional one-line reason"}),
    "research": obj(["goal_id", "decision"], goal_id=REF, decision=enum(*research.DECISIONS),
                    title={"type": "string", "maxLength": research.TITLE_MAX, "description": "brief: the research brief title"},
                    body={"type": "string", "maxLength": research.BODY_MAX, "description": "brief: the research brief in markdown"},
                    source_refs={"type": "array", "items": {"type": "string", "maxLength": research.REF_MAX},
                                 "minItems": research.REFS_MIN, "maxItems": research.REFS_MAX,
                                 "description": "brief: 1-20 clean http(s) links the brief cites"},
                    summary={"type": "string", "maxLength": research.SUMMARY_MAX, "description": "brief: a short summary for the notice"},
                    next_step={"type": "string", "maxLength": research.NEXT_STEP_MAX, "description": "brief: one concrete next step"}),
    "recheck": obj(["notice_ref", "verdict", "reason"], notice_ref=REF, verdict=enum(*recheck.VERDICTS), reason=enum(*recheck.REASONS),
                   text={"type": "string", "maxLength": notifier.TEXT_MAX, "description": "revise: the corrected text, no longer than the original"},
                   defer_until={"type": "string", "maxLength": 40, "description": "defer: ISO 8601 within 24 hours"},
                   delta_ref={"type": "string", "maxLength": 200, "description": "already_handled, or suppressing something the user waits for: the delta.delta_refs entry that shows it"}),
    "maintenance": obj(["candidate_ref", "area", "decision"], candidate_ref=REF, area=enum(*maintenance.AREAS),
                       decision=enum(*maintenance.DECISIONS),
                       title={"type": "string", "maxLength": maintenance.TITLE_MAX, "description": "record: a short heading"},
                       summary={"type": "string", "maxLength": maintenance.SUMMARY_MAX, "description": "record: the whole summary; it replaces the file"},
                       source_refs={"type": "array", "items": {"type": "string", "maxLength": maintenance.REF_MAX},
                                    "maxItems": maintenance.REFS_MAX, "description": "record: ids from this item's inputs"},
                       flags={"type": "array", "maxItems": maintenance.INPUTS, "description": "record, area goals: at most one per goal input",
                              "items": obj(["goal_id", "flag"], goal_id=REF, flag=enum(*maintenance.FLAGS),
                                           evidence={"type": "string", "maxLength": maintenance.EVIDENCE_MAX,
                                                     "description": "possibly_complete: the checkable observation from the inputs"})},
                       propose={"type": "boolean", "description": "record, area skills: also keep title and summary as a skill suggestion"},
                       claims={"type": "array", "maxItems": maintenance.CONSOLIDATE, "description": "area claims only",
                               "items": obj([*claims.LIMITS, "source_type", "source_ref"],
                                            subject={"type": "string", "maxLength": claims.SUBJECT_MAX},
                                            predicate={"type": "string", "maxLength": claims.SUBJECT_MAX},
                                            value={"type": "string", "maxLength": claims.VALUE_MAX},
                                            source_type=enum(*claims.TRUST),
                                            source_ref={"type": "string", "maxLength": maintenance.REF_MAX},
                                            quote={"type": "string", "maxLength": commitments.QUOTE_MAX,
                                                   "description": "user_stated: the user's own words holding the value"})},
                       retractions={"type": "array", "maxItems": maintenance.CONSOLIDATE, "description": "area claims only: claim input ids",
                                    "items": {"type": "string", "maxLength": maintenance.REF_MAX}}),
    "edition": obj(["slot_ref", "verdict"], slot_ref=REF, verdict=enum(*editions.VERDICTS),
                   order={"type": "array", "items": {"type": "string", "maxLength": 100}, "maxItems": 5,
                          "description": "candidate refs, the most important first; at most context.bundle_max"},
                   drop={"type": "array", "maxItems": editions.CANDIDATES,
                         "items": obj(["ref", "reason"], ref={"type": "string", "maxLength": 100}, reason=enum(*editions.DROP_REASONS))},
                   rewrite={"type": "array", "maxItems": editions.CANDIDATES,
                            "items": obj(["ref", "text"], ref={"type": "string", "maxLength": 100},
                                         text={"type": "string", "maxLength": notifier.TEXT_MAX, "description": "no longer than the original, nothing new in it"})}),
    "checkin": obj(["slot_ref", "verdict"], slot_ref=REF, verdict=enum("send", "nothing"),
                   findings={"type": "array", "maxItems": checkins.MAX_FINDINGS, "description": "send: what needs the user, most important first",
                             "items": obj(["text", "category"], text={"type": "string", "maxLength": 300}, category=enum(*checkins.CATEGORIES),
                                          ref={"type": "string", "maxLength": 200, "description": "a context ref this finding is about"},
                                          offer={**OFFER, "description": "the one reminder this finding offers; code makes the button"})},
                   sources={"type": "array", "maxItems": checkins.MAX_SOURCES, "items": {"type": "string", "maxLength": 100},
                            "description": "the live sources you read, by name as you report them; empty when none"},
                   text={"type": "string", "maxLength": commitments.PREP_TEXT, "description": "reminder: the prepared answer"},
                   blocked={"type": "string", "maxLength": commitments.BLOCKED_MAX, "description": "reminder: what you could not read"},
                   offer={**OFFER, "description": "reminder with a trip or bill pack: the one reminder its closing question offers (remind only)"},
                   prepared={**PREPARED, "description": "reminder with output file or draft: the work as a file that goes with the reminder"}),
}
KIND_SCHEMA = {"intake": "intake", "observed": "patrol", "notice": "patrol", "lookback": "patrol", "detector": "patrol", "meeting": "patrol", "goal": "goals", "signal": "goals",
               "review": "review", "interest": "feed", "assignment": "assignment", "opportunity": "opportunity",
               "research": "research", "recheck": "recheck", "maintenance": "maintenance", "edition": "edition", "checkin": "checkin", "reminder": "checkin"}
TYPE_SCHEMAS = {"intake": ("intake",), "patrol": ("patrol", "assignment"), "nightly": ("goals", "review", "opportunity", "maintenance"),
                "feed": ("feed",), "ponder": ("patrol",), "research": ("research",), "recheck": ("recheck",),
                "edition": ("edition",), "checkin": ("checkin",)}


# -- builders: (items, context) ----------------------------------------------------------------------
KNOWN_CLAIMS, KNOWN_DATES = 30, 20  # what intake is told already exists, so it reuses the wording instead of adding a second row


def known(k):
    """What the user already has saved, by name only (claims without values), for intake to reuse: the same
    subject/predicate, annual date label and subscription name. Nothing naming a Sensitive page, nothing private."""
    ok = claims.offerable(k)
    newest = sorted((e for e in k.store.query("claim", state="active") if e["payload"].get("source_type") == "user_stated" and ok(e) is True),
                    key=lambda e: (-(e["payload"].get("stated_at") or 0), e["id"]))[:KNOWN_CLAIMS]
    dated = sorted((e for e in k.store.query("annual_date", state="active") if ok({"payload": {"subject": e["payload"].get("label")}}) is True),
                   key=lambda e: (e["payload"]["label"].casefold(), e["id"]))[:KNOWN_DATES]  # sorted before the cap: the same 20 every time
    subs = sorted((e for e in subscriptions.active(k) if ok({"payload": {"subject": e["payload"].get("name")}}) is True),
                  key=lambda e: (e["payload"]["name"].casefold(), e["id"]))[:KNOWN_DATES]
    return {**({"claims": [{"subject": e["payload"]["subject"], "predicate": e["payload"]["predicate"]} for e in newest]} if newest else {}),
            **({"annual_dates": [{"label": e["payload"]["label"], "month_day": f"{e['payload']['month']:02d}-{e['payload']['day']:02d}",
                                  "kind": e["payload"]["kind"]} for e in dated]} if dated else {}),
            **({"subscriptions": [e["payload"]["name"] for e in subs]} if subs else {})}


def intake_items(k, n, now, offered):
    """New signals not offered this period, oldest first."""
    rows = sorted((e for e in k.store.query("signal", state="new") if e["natural_key"] not in offered),
                  key=lambda e: (e["payload"].get("created") or 0, e["id"]))
    return [{**i, "at": routes.stamp(k, i["at"]), **({"late": True} if (i["at"] or now) < now - D else {})}  # late: its asked time may be over
            for i in map(intake.item, rows)], {"open_goals": goals.open_list(k), "open_commitments": commitments.open_list(k),
                                                  "open_loops": loops.open_list(k), **known(k)}


def patrol_items(k, n, now, offered):
    recent = [{"at": routes.stamp(k, t["at"], "seconds"), "text": shorten(t["text"], 500)} for t in k.adapter.sessions.user_turns(now - 6 * H)
              if not intake.forgotten(k.store, keys.signal_key(t["session_id"], t["ref"]))][-5:]
    due = assignments.due(k, now, n)
    due_notices = notifier.due_items(k, now)[:n]
    quiet, around = lookback.items(k, now)
    capture = capture_fields(switches(k))
    meet = meetings.items(k, now)
    overrides = k.settings().get("source_intervals")
    fps = routes.fingerprints(k, [e["natural_key"] for e in k.store.query("source") if sources.listed(e["natural_key"])])
    return due_notices + due + quiet + detectors.items(k, now) + meet, {
        **around, **meetings.around(k, meet), **({"capture": capture} if capture else {}),
        **({"pack": {"day": day.context(k, now, now + 36 * H, now)["rows"], "weather_context": bool(preferences(k.home).get("weather_context")),
                  "max_reads": max(i["max_reads"] for i in meet if i.get("pack"))}}
           if any(i.get("pack") for i in meet) else {}),
        "rules": assignments.rule_context(k, due),
        "sources_registered": (registered := sum(sources.listed(e["natural_key"]) for e in k.store.query("source"))),
        **routes.patrol_context(k, sources.due(k.store, now, overrides, fps)[:SOURCES_DUE],
                                sources.paused(k.store, now, overrides, fps)[:SOURCES_DUE], registered),
        "notified": notifier.recent(k.store, now, claims.veil(k)),
        "recent_user_messages": recent, "send_limit": n, "blocked_topics": blocked_topics(k),
        "recent_outcomes": [{**o, "at": routes.stamp(k, o.get("at"))} for o in k.adapter.sessions.recent_outcomes(now - D, limit=10)[:10]], **people_context(k, now), **checks.context(k, now)}


def switches(k):
    """The capture switches that are on; none when the preferences are invalid (the patrol keeps the v0.6.1 shape)."""
    try:
        prefs = preferences(k.home)
    except ValueError:  # invalid preferences hold every notice anyway
        return set()
    on = {name for names in CAPTURE.values() for name in names if prefs.get(name)}
    if not prefs.get("subscriptions"):  # discovery works only with subscriptions on
        on.discard("subscription_discovery")
    return on


def capture_fields(on):
    """The extra observe fields (`event`, `reply`) those switches ask the patrol for: empty when all are off."""
    return [field for field, names in CAPTURE.items() if on.intersection(names)]


def _field(value, label, kind):
    """One validated field of an event or reply: a bool is not a number, nothing is coerced."""
    if kind == "text":
        ok = isinstance(value, str) and value.strip()
    elif kind == "number":
        ok = type(value) in (int, float) and value == value and abs(value) != float("inf")
    else:  # count
        ok = type(value) is int and 0 <= value <= 500
    if not ok:
        raise ValueError(f"{label} must be " + {"text": "a non-empty string", "number": "a number (epoch seconds)",
                                                      "count": "an integer 0-500"}[kind])
    return value


def _event(raw, path, now):
    """The kept form of an observed `event`, None when it fails the checks the code owns (a malformed one is an error)."""
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be an object")
    start, end = _field(raw.get("start"), f"{path}.start", "number"), _field(raw.get("end"), f"{path}.end", "number")
    out = {"id": redact(_field(raw.get("id"), f"{path}.id", "text").strip())[:200], "start": float(start), "end": float(end),
           "attendees": _field(raw.get("attendees", 0), f"{path}.attendees", "count"),
           "external": _field(raw.get("external", 0), f"{path}.external", "count"),
           "response": raw.get("response", "none")}
    if type(raw.get("recurring", False)) is not bool:
        raise ValueError(f"{path}.recurring must be true or false")
    if raw.get("recurring"):  # kept only when true, so an event without it is stored as before
        out["recurring"] = True
    if type(raw.get("in_person", False)) is not bool:
        raise ValueError(f"{path}.in_person must be true or false")
    if raw.get("in_person"):  # 1.0.18: only the yes is kept, never a place
        out["in_person"] = True
    if out["response"] not in EVENT_RESPONSES:
        raise ValueError(f"{path}.response must be one of {', '.join(EVENT_RESPONSES)}")
    if not start < end <= start + EVENT_MAX_LEN or not now - EVENT_BEHIND <= start <= now + EVENT_AHEAD:
        return None
    return out


def _reply(raw, path):
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be an object")
    owed = raw.get("owed_by")
    if owed not in REPLY_OWED:
        raise ValueError(f"{path}.owed_by must be one of {', '.join(REPLY_OWED)}")
    to = raw.get("with") or []
    if not isinstance(to, list) or len(to) > REPLY_WITH_MAX or not all(
            isinstance(a, str) and 0 < len(a) <= ADDRESS_MAX and not any(c.isspace() for c in a) for a in to):
        raise ValueError(f"{path}.with must be at most {REPLY_WITH_MAX} addresses of {ADDRESS_MAX} characters without spaces")
    name = raw.get("name")
    if name is not None and not isinstance(name, str):
        raise ValueError(f"{path}.name must be a string")
    return {"thread": redact(_field(raw.get("thread"), f"{path}.thread", "text").strip())[:200], "owed_by": owed,
            "last_at": float(_field(raw.get("last_at"), f"{path}.last_at", "number")), "name": redact(name or "").strip()[:80], "with": list(to)}


def capture_extras(k, fields, items, clean, now, on):
    """Per observed item (same order as `clean`), the `event`, `reply`, `dated` and `subscription` it keeps: only the fields the switches ask for, and
    never one whose words are Sensitive or name a hidden person (but an `event` that is only word-Sensitive is kept with `sensitive: true`);
    anything else is dropped without an error."""
    extras = [{} for _ in clean]
    if not fields:
        return extras
    ok = None  # the people pages are read when the first extra is judged
    for i, (raw, item) in enumerate(zip(items, clean)):
        for field in fields:
            if raw.get(field) is None:
                continue
            path = f"items[{i}].{field}"
            value = {"event": lambda: _event(raw[field], path, now), "reply": lambda: _reply(raw[field], path),
                     "dated": lambda: dated.capture(raw[field], path, now, on),
                     "subscription": lambda: subscriptions.capture(raw[field], path)}[field]()
            if value is None or field == "dated" and not item["upstream_id"]:  # a dated row is keyed by the source's own item id
                continue
            words = f"{item['title']} {value.get('name', '')}".strip()
            ok = ok or claims.offerable(k)
            if ok({"payload": {"subject": words, "private": None}}) is not True:  # a hidden person, or the pages cannot be read: nothing is kept
                continue
            if not claims.sensitive(words):
                extras[i][field] = value
            elif field == "event":  # OD-B: the user's own appointment keeps its row, flagged, for the one private pack path (meetings._own)
                extras[i][field] = {**value, "sensitive": True}
    return extras


def people_context(k, now):
    """{people: top ranked pages} for patrol and ponder, or nothing."""
    top = people.top(k, now)
    return {"people": top} if top else {}


def blocked_topics(k):
    try:
        return preferences(k.home)["blocked_topics"]
    except ValueError:  # invalid preferences hold every notice anyway (notifier); the patrol still runs
        return []


def nightly_items(k, n, now, offered):
    """The whole queue, obligations first: due goals (earliest first), goal proposals (no more than cron may still
    create today; the rest wait for the next period), then review candidates oldest first up to the per-night cap
    (review.REVIEW_PER_NIGHT; turns left over wait for the next night and may age out of the 72h window), then mined
    workflow opportunities. Up to maintenance.SLOTS changed maintenance areas go in front of all of these."""
    due = [goals.item(k, e) for e in k.store.due(now, kind="goal") if e["natural_key"] not in offered]
    proposals = [{**intake.item(e), "kind": "signal", "facts": e["payload"].get("facts", [])}
                 for e in reversed(k.store.query("signal", state="disposed", since=now - PROPOSE_WITHIN))
                 if e["payload"].get("goal_hint") == "new" and not e["payload"].get("proposed_at")
                 and not goals.read(k.home, goals.slug_for(e["natural_key"]))][:goals.cron_creates_left(k, now)]
    ok = claims.offerable(k)
    for i in proposals:  # the reply that followed shows whether the work is already done
        turn = proposal_turn(k, i["pointer"], ok)
        if turn:
            i["turn"] = turn
    slots = max(0, review.REVIEW_PER_NIGHT - sum(1 for r in offered if r.startswith("review:")))
    return maintenance.items(k, now, offered) + due + proposals + review.candidates(k, now, skip=offered, limit=slots) + [
        i for i in opportunities.mine(k, now) if i["ref"] not in offered], {
        "memory_changes": upkeep.unreported(k, now), "review_results": review.unreported(k, now)}


def proposal_turn(k, pointer, ok):
    """The tail of the assistant reply that followed a user message and of the next two turns of that chat ("" when the host cannot read it, or the text is
    sensitive or names a person on a Sensitive page): the same host read the review items use."""
    page = k.adapter.sessions.read(pointer, 0, READ_MAX, turn=True, turns=TURNS) if pointer else {}
    reply = (page.get("text") or "").partition("\n\nassistant: ")[2] if page.get("available") else ""
    if reply and page.get("more"):  # a long turn: its end is on a later page, which starts mid-reply
        page = k.adapter.sessions.read(pointer, max(0, page["total"] - READ_MAX), READ_MAX, turn=True, turns=TURNS)
        reply = (page.get("text") or "") if page.get("available") else ""
    if not reply or claims.sensitive(reply) or ok({"payload": {"subject": reply, "private": None}}) is not True:
        return ""
    # each turn keeps its own end: one shared tail would let a long later turn push out the line that says the work finished
    return "\n\n".join(t[-TURN_TAIL:] for t in re.split(r"\n\n(?=(?:user|assistant): )", reply))


def feed_items(k, n, now, offered):
    """Active interests not researched for CHECK_GAP, longest unchecked first."""
    rows = sorted((e for e in k.store.query("interest", state="active")
                   if e["id"] not in offered and (e["payload"].get("checked_at") or 0) <= now - CHECK_GAP),
                  key=lambda e: (e["payload"].get("checked_at") or 0, e["state_since"]))
    written = {}  # what each interest already got in the last 30 days, newest first, so "new" means new since then
    for f in sorted(k.store.query("feed", state="published", since=now - 30 * D), key=lambda f: -(f["payload"].get("created") or 0)):
        written.setdefault(f["payload"].get("interest_id"), []).append(f)
    return [{"kind": "interest", "ref": e["id"], "title": e["payload"].get("title"), "rationale": e["payload"].get("rationale"),
             "last_checked": routes.stamp(k, e["payload"].get("checked_at")),
             "earlier": [{"title": f["payload"].get("title"), "sources": [str(u)[:200] for u in (f["payload"].get("sources") or ())[:2]]}
                         for f in written.get(e["id"], ())[:3]]}
            for e in rows], {"blocked_topics": blocked_topics(k), "notice_limit": FEED_NOTICES}


def ponder_items(k, n, now, offered):
    """Open goals (items and context), recent live notices and a recent-signals summary; no source checks."""
    open_goals = goals.open_list(k)[:n]
    items = [{"kind": "observed", "ref": g["id"], "title": g["title"] or g["id"], "upstream_id": f"goal:{g['id']}"}
             for g in open_goals]
    rows = sorted((e for e in k.store.query("signal", since=now - 2 * D)
                   if (e["payload"].get("created") or 0) >= now - 2 * D),
                  key=lambda e: e["payload"].get("created") or 0, reverse=True)[:5]
    signals = rows
    return items, {
        "goals": open_goals,
        "notices": notifier.recent(k.store, now, claims.veil(k))[:10],
        "signals": [{"at": routes.stamp(k, e["payload"].get("created")), "state": e["state"],
                     "disposition": e["payload"].get("disposition"), "goal_hint": e["payload"].get("goal_hint"),
                     "excerpt": shorten(intake.item(e)["excerpt"], 300)} for e in signals],
        "send_limit": n, "blocked_topics": blocked_topics(k), **people_context(k, now), **(day.ponder_view(k, now) if open_goals else {}),
    }


BUILDERS = {"intake": intake_items, "patrol": patrol_items, "nightly": nightly_items, "feed": feed_items,
            "ponder": ponder_items, "research": research.items, "recheck": recheck.items,
            "edition": editions.items, "checkin": checkins.items}


def empty(items, context):
    return not items and not any((context or {}).get(key) for key in ("memory_changes", "review_results"))


def view(e, spec):
    p = e["payload"]
    out = {"id": e["id"], "type": spec["type"],
           "items": [{f: v for f, v in i.items() if f != "seen"} for i in p["items"]],  # seen: maintenance bookkeeping
           "schema": {name: SCHEMAS[name] for name in TYPE_SCHEMAS[spec["type"]]}, "budget": p["budget"]}
    return {**out, "context": p["context"]} if p.get("context") else out


def take(queue, n):
    """The first n items whose excerpts fit EXCERPT_TOTAL chars (at least one)."""
    items, chars = [], 0
    for i in queue:
        chars += len(i.get("excerpt", ""))
        if items and (len(items) >= n or chars > EXCERPT_TOTAL):
            break
        items.append(i)
    return items


def batches(k, job, now):
    """(base key, this period's packets of a drain job)."""
    spec = JOBS[job]
    period = int(now // spec["period"])
    return f"{job}:{period}", [p for p in k.store.query("packet", since=period * spec["period"])
                               if p["natural_key"].split(":")[:2] == [job, str(period)]]


def plan(k, job, now):
    """(issued packet or None, key, batch size, items, context) of the job's next packet."""
    spec = JOBS[job]
    if not spec.get("drain"):
        key = f"{job}:{int(now // spec['period'])}"
        issued = k.store.query("packet", state="issued", natural_key=key, limit=1)
        if issued:
            return issued[0], key, None, None, None
        n = spec["items"]
        return None, key, n, *BUILDERS[job](k, n, now, frozenset())
    key, batch = batches(k, job, now)
    issued = next((p for p in batch if p["state"] == "issued"), None)
    if issued:
        return issued, key, None, None, None
    offered = frozenset(ref for p in batch if p["state"] == "submitted" for ref in (
        p["payload"]["handled"] if p["payload"].get("released") else [i["ref"] for i in p["payload"]["items"]]))
    n = spec["items"]
    queue, context = BUILDERS[job](k, n, now, offered)
    items = take(queue, n)
    return None, f"{key}:{len(batch)}" if batch else key, n, items, {**context, "remaining": len(queue) - len(items)}


def pending(k, job, now):
    """True when a drain job has work left this period and no batch is out."""
    issued, _, _, items, context = plan(k, job, now)
    return not issued and not empty(items, context)


def stalls(k, job, now):
    """This period's batches in a row, latest first, that handled no item."""
    _, batch = batches(k, job, now)
    n = 0
    for p in sorted(batch, key=lambda p: p["payload"]["issued_at"], reverse=True):
        if p["payload"].get("handled"):
            break
        n += 1
    return n


def clip(job, payload):
    """What a packet of `job` keeps once it can no longer be answered (submitted, or expired): refs, hashes and settings,
    never the notice, signal, conversation or title text it carried. {} for a job whose packet holds none."""
    if job in ("recheck", "edition"):
        return {"items": recheck.clipped(payload)}
    if job == "checkin":
        return {"context": checkins.clipped(payload), "items": checkins.clipped_items(payload)}
    if job == "patrol":  # the TOOLS.md text it carried goes; the rows, `fence_refuses` and the error stay for Health
        return {"items": lookback.clipped(payload["items"]), **({"context": routes.clipped(payload["context"])} if payload.get("context") else {})}
    if job == "ponder":  # the day's rows and hints carry titles
        context = payload.get("context") or {}
        return {"context": {n: v for n, v in context.items() if n not in ("day", "hints")}} if {"day", "hints"} & set(context) else {}
    if job == "nightly":  # a proposal keeps no reply text
        return {"items": [{k: v for k, v in i.items() if k != "turn"} for i in payload["items"]]}
    return {}


def clip_expired(k, since, now):
    """Tick step: clip the packets that expired or were submitted since `since` (a day back: the mark of the last full
    tick is not trusted, a failed step or another process may have moved it). A clipped packet is skipped."""
    n = 0
    for e in k.store.query("packet", state=("expired", "submitted"), since=since):
        kept = clip(e["payload"].get("job"), e["payload"])
        if any(e["payload"].get(name) != value for name, value in kept.items()):
            patch(k.store, e["id"], reason="packet:clip", payload=kept, now=now)
            n += 1
    return n


def close(k, packet_id, outcome, now):
    """The run of a drain batch closed. ok/degraded consumes the batch: its handled (created or declined) proposals
    count as made and, on the last batch, its memory changes as reported, and each intake signal it left unanswered
    counts one attempt (D49: a failed run, an abandoned one or a packet no run took costs none). failed/abandoned
    releases its unanswered refs. A batch still issued expires."""
    e = k.store.get(packet_id)
    p, done = e["payload"], outcome in ("ok", "degraded")
    context = p.get("context") or {}  # a packet issued by 0.4.0 may have none
    if done and p.get("job") == "intake":
        with k.store.atomic():  # once per packet: two runs can share one issued packet
            p = k.store.get(packet_id)["payload"]
            if not p.get("attempted"):
                k.store.attempt([s["id"] for i in p["items"] if i["kind"] == "intake" and i["ref"] not in p["handled"]
                                 and (s := one(k.store, "signal", i["ref"])) and s["state"] == "new"], now)
                patch(k.store, packet_id, reason="attempted", payload={"attempted": True}, now=now)
    if done and (e["state"] == "submitted" or not p["items"]):
        for i in p["items"]:  # an unanswered proposal comes back next period
            if i["kind"] == "signal" and i["ref"] in p["handled"]:
                patch(k.store, one(k.store, "signal", i["ref"])["id"], reason="nightly:proposed",
                      payload=lambda s: {"proposed_at": s["payload"].get("proposed_at") or now}, now=now)
        if not context.get("remaining"):
            upkeep.reported(k, context.get("memory_changes"))
            review.reported(k, context.get("review_results"))
    elif e["state"] == "submitted":
        patch(k.store, packet_id, expect=("submitted",), reason=f"run:{outcome}", payload={"released": True}, now=now)
    patch(k.store, packet_id, "expired", expect=("issued",), reason=f"run:{outcome}", now=now)


def seen_hash(item):
    """Patrol duplicate prefilter: sha256 of the observed item's [source_id, upstream_id, url, title, ts], 24 chars."""
    fields = [item.get(f) for f in ("source_id", "upstream_id", "url", "title", "ts")]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]


def remember_seen(k, hashes, now):
    """Record handled patrol observations: prune entries older than 7 days and keep the newest 2000."""
    with k.store.atomic():
        seen = {h: at for h, at in k.store.meta(PATROL_SEEN, {}).items() if at >= now - SEEN_TTL}
        seen.update({h: now for h in hashes})
        if len(seen) > SEEN_MAX:
            seen = dict(sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))[:SEEN_MAX])
        k.store.set_meta(PATROL_SEEN, seen)


def trip(k, job, why, now):
    """Cost breaker: `job` gets no new packet until the next local day. Only packet jobs: reminders, code notices and
    delivery of what is already scheduled run without one. Health reports it (circuit_breaker)."""
    if job in NEVER_TRIPPED:
        return
    with k.store.atomic():
        end = tomorrow(now, k.tz())  # an ended entry stays: runs.breaker counts only failures after it
        k.store.set_meta(CIRCUIT, {**(k.store.meta(CIRCUIT) or {}),
                                   job: {"until": end.timestamp(), "local": end.isoformat(), "why": why}})


def count_packet(k, job, now):
    with k.store.atomic():
        counts = k.store.meta(COUNTS) or {}
        first, day = local_day(now - 6 * D, k.tz()), local_day(now, k.tz())
        mine = {d: n for d, n in counts.get(job, {}).items() if d >= first}
        mine[day] = mine.get(day, 0) + 1
        k.store.set_meta(COUNTS, {**counts, job: mine})
        if mine[day] >= PACKET_CAPS.get(job, float("inf")):
            trip(k, job, "daily_cap", now)


def shadow_tick(k, now):
    """Tick step: note since when shadow mode is on; once it is off, drop the patrol's seen marks of the items it
    withheld, so they can be raised again (through the normal gates and caps)."""
    try:
        on = preferences(k.home)["shadow"]
    except ValueError:  # invalid preferences: nothing changed that code can trust
        return 0
    state = k.store.meta("shadow")
    if on == bool(state):
        return 0
    if on:
        k.store.set_meta("shadow", {"since": now, "withheld": 0})
        return 0
    freed = 0
    with k.store.atomic():
        seen = k.store.meta(PATROL_SEEN, {})
        for d in k.store.query("decision", since=max(state["since"], now - SEEN_TTL)):
            if d["payload"]["reason"] != "shadow":
                continue
            origin = (k.store.get(d["payload"]["subject"]) or {}).get("payload", {}).get("origin") or {}
            packet = k.store.get(origin.get("packet_id")) or {"payload": {}}
            item = next((i for i in packet["payload"].get("observed", ()) if i["ref"] == origin.get("item_ref")), None)
            freed += bool(item) and seen.pop(seen_hash(item), None) is not None
        k.store.set_meta(PATROL_SEEN, seen)
        k.store.set_meta("shadow", None)
    return freed


WRITES = {"patrol", "checkin", "ponder", "feed"}  # the packet jobs whose answers carry text for the user


def build(k, job, now):
    if job not in JOBS:
        raise ValueError(f"job must be one of {', '.join(JOBS)}")
    spec, store = JOBS[job], k.store
    issued, key, n, items, context = plan(k, job, now)
    if issued:
        return view(issued, spec)
    budget = {"items": n, "excerpt_chars": EXCERPT_TOTAL,
              "read_chars": READ_MAX, "read_total_per_item": READ_TOTAL, "lease_until": now + spec["lease"]}
    if (empty(items, context) and job != "patrol") or paused(((store.meta(CIRCUIT) or {}).get(job) or {}).get("until", 0), now):
        return {"id": None, "type": spec["type"], "items": [], "schema": {}, "budget": budget}
    at = datetime.fromtimestamp(now, k.tz())  # every packet says what time it is; a job's own `now` (check-in) wins
    context = {"now": at.isoformat(timespec="minutes"), "tz": getattr(k.tz(), "key", None) or at.tzname(), **context}
    if job in WRITES and (like := style.hint(k, now)):  # after the empty check: a hint alone never wakes a job
        context = {**context, "write_like": like}
    if job == "intake" and (full := upkeep.full(k, now)):  # the allowance is spent by a write (upkeep.record), not here
        context = {**context, "memory_full": full}
    size = len(json.dumps({"items": items, "context": context}, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":")).encode())  # payload size metric, items+context only
    created = False
    with store.atomic():
        e = store.create("packet", key, {"job": job, "type": spec["type"], "items": items, "context": context,
                                         "size": size, "items_count": len(items),
                                         "budget": budget, "observed": [], "reads": {}, "handled": [], "issued_at": now},
                         deadline=now + spec["lease"], now=now, dedupe=(frozenset({"issued"}), None))
        if not e["existing"]:
            created = True
            assignments.offered(k, items, now)
            count_packet(k, job, now)
            detectors.offered(k, items, now)
            meetings.offered(k, items, now)
    if created and job == "recheck":
        recheck.stamp(k, items, e["id"], now)
    if created and job == "edition":
        editions.stamp(k, items, now)
    if created and job == "checkin":
        checkins.offered(k, items, now)
    if created and job == "research":
        research.issued(k, [i["ref"] for i in items if i.get("kind") == "research"], now)
    return view(e, spec)


def packet_of(k, packet_id):
    e = k.store.get(packet_id) if packet_id else None
    if not e or e["kind"] != "packet":
        raise KeyError(f"unknown packet {packet_id!r}")
    return e


def read(k, packet_id, ref, offset=0, now=None):
    """At most 12k redacted chars per call and 24k per item per packet of one item's original text."""
    packet = packet_of(k, packet_id)
    item = next((i for i in packet["payload"]["items"] if i["ref"] == ref), None)
    if item is None or not item.get("pointer"):
        if ref in {n["ref"] for n in (packet["payload"].get("context") or {}).get("notified", ())}:
            raise KeyError(f"{ref!r} is a context.notified event: its text is in context.notified; name it only in `about`")
        # not an error: only intake and nightly review items keep original text; everything else is already in Script Output
        return {"ref": ref, "available": False, "reason": (
            "this item is complete in Script Output; decide from it" if item else
            "no original text: packet items and context keys are complete in Script Output, and sources are read with your own "
            "tools; only intake and nightly review items have original text")}
    allowed = min(READ_MAX, READ_TOTAL - packet["payload"]["reads"].get(ref, 0))
    if allowed <= 0:
        return {"ref": ref, "available": False, "reason": "read budget for this item is spent; dispose it from its excerpt"}
    page = k.adapter.sessions.read(item["pointer"], offset, allowed, **({"turn": True} if item["kind"] == "review" else {}))
    used = len(page.get("text") or "")
    patch(k.store, packet["id"], reason="read", now=now,
          payload=lambda e: {"reads": {**e["payload"]["reads"], ref: e["payload"]["reads"].get(ref, 0) + used}})
    return {**page, "ref": ref}


def observe(k, packet_id, source_id, items, limitation_code=None, error=None, now=None, measure=None):
    """Record a source check and its items (upstream IDs from the model) under packet refs o1, o2, …. A `check:<name>` source
    carries no items but a `measure` (kernel.checks)."""
    packet = packet_of(k, packet_id)
    if packet["payload"]["type"] != "patrol":
        raise ValueError("observe belongs to a patrol packet")
    if not isinstance(items, list) or len(items) > OBSERVE_MAX:
        raise ValueError(f"items must be a list of at most {OBSERVE_MAX}")
    source_id = sources.check_id(source_id)
    clean = []
    for raw in items:
        # redacted at rest, not only at the model exit; seen_hash and notice keys use these stored values
        title = redact(str((raw or {}).get("title") or "")).strip()[:300]
        if not title:
            raise ValueError("every item needs a title")
        ts = raw.get("ts")
        clean.append({"kind": "observed", "source_id": source_id, "title": title,
                      "upstream_id": redact(str(raw["upstream_id"]))[:500] if raw.get("upstream_id") else None,
                      "url": redact(str(raw["url"]))[:1000] if raw.get("url") else None,
                      "ts": float(ts) if type(ts) in (int, float) else None})
    on = switches(k)
    extras = capture_extras(k, capture_fields(on), items, clean, now, on)  # validated before anything is written
    reading = checks.reading(k, source_id, measure, items, error)
    state = sources.record(k.store, source_id, limitation_code=limitation_code, error=error,
                           route_fp=routes.fingerprints(k, [source_id]).get(source_id), now=now)
    if reading:
        checks.record(k, reading, now)
    try:
        table, broken = rules.load(k.home), None
    except ValueError as exc:  # Health reports it too; items are judged as if there were no rules
        table, broken = rules.EMPTY, str(exc)
    out = []
    with k.store.atomic():
        observed = list(k.store.get(packet["id"])["payload"]["observed"])
        seen, told = k.store.meta(PATROL_SEEN, {}), notifier.events(k.store, now)  # nothing here drafts a notice
        for item, extra in zip(clean, extras):
            item["ref"] = f"o{len(observed) + 1}"
            key, _ = notice_key(item["upstream_id"], [item["url"]] if item["url"] else [], item["title"], item["ts"] or now)
            known = notifier.known(k.store, key, now, told)
            annotation = assignments.annotate(k, item, table, observed)
            # duplicate: seen within 7 days, no live event to name with `about`, and no rule dispatch/forward
            at = seen.get(seen_hash(item))
            duplicate = (at is not None and at >= now - SEEN_TTL and not known
                         and annotation.get("do") not in ("dispatch", "forward"))
            # skipped before its time was near: offered once more inside DUE_LEAD (the submit re-stamps the hash)
            # shortcut: a ts at local midnight is a dated task, not a timed one, and never comes back; upgrade when sources mark date-only
            if (duplicate and item["ts"] and 0 < item["ts"] - now <= DUE_LEAD and at < item["ts"] - DUE_LEAD
                    and item["ts"] != local_midnight(item["ts"], k.tz())):
                duplicate, item["due_soon"] = False, True
            if duplicate:
                item["duplicate"] = True
                journal.record(k, packet["id"], item["ref"], item, "duplicate", now=now)
            hint = extra.pop("subscription", None)  # acted on below, never kept in the packet
            item.update(extra)
            observed.append(item)
            if "event" in item:
                meetings.observed(k, item, now)
            if "dated" in item:
                dated.observed(k, item, now)
            if hint and sources.is_mail(source_id):
                suggestions.from_mail(k, hint, item["ts"], now)
            if "reply" in item and "reply_debt" in on:
                replies.observed(k, item, now)
            if not duplicate:
                out.append({"ref": item["ref"], "notified": known and {"ref": known["id"], "state": known["state"]},
                            **annotation, **({"due_soon": True} if item.get("due_soon") else {})})
        patch(k.store, packet["id"], reason="observe", payload={"observed": observed}, now=now)
    return {"source": {"id": source_id, "state": state["state"], "gap": state["payload"].get("gap")}, "items": out,
            **({"rules_error": broken} if broken else {}),
            **({"measure": "ignored: only a context.checks_due source (check:<name>) takes a measure"}
               if measure is not None and not source_id.startswith(sources.CHECK) else {})}


# -- submit ------------------------------------------------------------------------------------------
def origin_of(item):
    return {"packet_id": item["packet_id"], "item_ref": item["ref"]} if item.get("packet_id") else None


def clip_outcome(value, limit=RESULT_TEXT):
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, dict):
        return {key: clip_outcome(v, limit) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clip_outcome(v, limit) for v in value]
    return value


def feed_result(k, item, r, now):
    """Every answered interest counts as checked; an article becomes a FeedItem, and its one optional notice
    goes through the Notifier with the article as evidence."""
    article, notice = r.get("article"), r.get("notice")
    if not article:
        if notice:
            raise ValueError("a notice needs the article it comes from")
        patch(k.store, item["ref"], reason="feed:checked", payload={"checked_at": now}, now=now)
        return {"result": "no_article"}
    title, body = str(article.get("title") or "").strip()[:200], str(article.get("body") or "").strip()
    refs = sorted({str(s)[:1000] for s in article.get("source_refs") or [] if s})
    if not title or not body or not refs:
        raise ValueError("article needs title, body and source_refs")
    if notice and notice.get("source_ref") not in refs:
        raise ValueError("notice.source_ref must be one of article.source_refs")
    if notice and (notice.get("priority") or "ordinary") not in FEED_PRIORITIES:
        raise ValueError(f"notice.priority must be one of {', '.join(FEED_PRIORITIES)}")
    if notice and notice.get("topic") in notifier.RESERVED_TOPICS:
        raise ValueError(f"topic {notice['topic']!r} is reserved for Muse's own questions and follow-ups")
    patch(k.store, item["ref"], reason="feed:checked", payload={"checked_at": now}, now=now)
    key = hashlib.sha256(json.dumps(refs, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()[:24]
    e = k.store.create("feed", key, {"title": title, "interest_id": item["ref"], "sources": refs, "created": now}, now=now)
    path = records.feed_path(e) if e["existing"] else records.write_feed(k, e, {"title": title, "body": body, "source_refs": refs})
    out = {"result": "existing" if e["existing"] else "recorded", "feed": e["id"], "path": path}
    if notice:
        # patrol may have notified about the same page already: any source of the article counts
        known = next(filter(None, (notifier.known(k.store, keys.notice_key(s)[0], now) for s in refs)), None)
        n = known and {**known, "existing": True} or notifier.draft(
            k, text=notice.get("text"), priority=notice.get("priority") or "ordinary", title=title,
            upstream_id=notice["source_ref"], sources=refs, topic=str(notice.get("topic") or "").strip()[:100],
            evidence=[e["id"]], interest_id=item["ref"], origin=origin_of(item), now=now)
        out["notice"] = {"result": "existing" if n["existing"] else "drafted", "id": n["id"], "state": n["state"]}
    return out


def observed_result(k, item, r, now):
    """A rule routes the item: code holds the patrol to it, and a thread with a live assignment goes to its executor
    instead of the user. Everything else is the Notifier's."""
    verdict, rule = r.get("verdict"), item.get("rule") or {}
    options, recommendation = notifier.check_ask(r.get("options"), r.get("recommendation"))
    contract = candidates.contract(r)
    if contract and verdict not in ("send", "supersede"):
        raise ValueError(f"{', '.join(f for f in candidates.FIELDS if r.get(f) is not None)} apply only to send or supersede")
    if r.get("prepared") is not None and verdict != "send":
        raise ValueError("prepared applies only to send")
    if r.get("start") is not None and (verdict != "send" or rule.get("do") == "ask"):
        raise ValueError("start applies only to send, not to a question")
    send = r["prepared"].get("send") if isinstance(r.get("prepared"), dict) else None
    if send is not None and (verdict != "send" or rule.get("do") == "ask" or r["prepared"].get("kind") != "draft" or r.get("start") is not None):
        raise ValueError("prepared.send applies only to send of a draft (prepared.kind=draft), without start and not to a question")
    if verdict in ASSIGNED and (options is not None or recommendation is not None):
        raise ValueError("options and recommendation apply only to a question (do=ask)")
    if verdict == "dispatch":
        return assignments.dispatch(k, item, r, now)
    if verdict == "forwarded":
        return assignments.forward(k, item, now)
    if verdict in ("send", "supersede"):
        if rule.get("do") == "ignore":
            raise ValueError(f"rule {rule.get('name')!r} ignores this item; skip it")
        if rule.get("do") == "forward":
            raise ValueError("an executor has this thread; pass it on and answer `forwarded`, or skip")
    return notifier.decide(k, item, verdict, text=r.get("text"), priority=r.get("priority"), topic=r.get("topic"), about=r.get("about"),
                           kind="ask" if rule.get("do") == "ask" else "tell", origin=origin_of(item),
                           options=options, recommendation=recommendation, contract=contract, prepared=r.get("prepared"),
                           start=r.get("start"), send=send, now=now)


def due_notice_result(k, i, r, now):
    if r.get("prepared") is not None:
        raise ValueError("prepared applies only to send of an observed item")
    if r.get("start") is not None:
        raise ValueError("start applies only to send of an observed item")
    return notifier.decide(k, i, r.get("verdict"), text=r.get("text"), priority=r.get("priority"),
                           options=r.get("options"), recommendation=r.get("recommendation"), now=now)


def intake_result(k, item, r, now):
    e = intake.dispose(k, item["ref"], r.get("disposition"), r.get("facts"), r.get("goal_hint"), now,
                       commitment=r.get("commitment"), allowed=item.get("allowed_commitments"),
                       annual_date=r.get("annual_date"), project=r.get("project"), subscription=r.get("subscription"), claim=r.get("claim"),
                       open_loop=r.get("open_loop"), allowed_loops=item.get("allowed_loops"))
    refused = {"claim": "refused", "claim_reason": e["claim_refused"]} if "claim_refused" in e else {}
    if "loop_refused" in e:
        refused.update(open_loop="refused", open_loop_reason=e["loop_refused"])
    refused.update({f.removeprefix("note_"): v for f, v in e.items() if f.startswith("note_")})
    return {"state": e["state"], **refused}


HANDLERS = {
    "intake": intake_result,
    "observed": observed_result,
    "notice": due_notice_result,
    "lookback": lambda k, i, r, now: lookback.submit(k, i, r, origin_of(i), now),
    "detector": lambda k, i, r, now: detectors.submit(k, i, r, origin_of(i), now),
    "meeting": lambda k, i, r, now: meetings.submit(k, i, r, origin_of(i), now),
    "goal": lambda k, i, r, now: goals.assess(k, i["ref"], r.get("assessment"), r.get("progress_note"), r.get("evidence"), r.get("text"), now),
    "assignment": lambda k, i, r, now: assignments.report(k, i["ref"], r.get("state"), conclusion=r.get("conclusion"), evidence=r.get("evidence"),
                                                          question=r.get("question"), expected_end=r.get("expected_end"),
                                                          options=r.get("options"), recommendation=r.get("recommendation"), now=now),
    "signal": lambda k, i, r, now: {"result": "declined"} if r.get("decline") and not r.get("create") else goals.create(k, title=(r.get("create") or {}).get("title"),
                                                criteria=(r.get("create") or {}).get("criteria"), signal_ref=i["ref"], now=now),
    "review": lambda k, i, r, now: review.record(k, i["ref"], r.get("verdict"), r.get("reason"), now, i.get("rules", ())),
    "opportunity": lambda k, i, r, now: opportunities.decide(k, i, r, origin=origin_of(i), now=now),
    "interest": feed_result,
    "research": research.record,
    "recheck": recheck.apply,
    "maintenance": lambda k, i, r, now: maintenance.record(k, i, {**r, "origin": origin_of(i)}, now),
    "edition": editions.editor_result,
    "checkin": lambda k, i, r, now: checkins.submit(k, i, r, now),
    "reminder": commitments.prepared,
}
REF_FIELDS = ("ref", "candidate_ref", "goal_id", "interest_ref", "assignment_ref", "notice_ref", "slot_ref")


def submit(k, packet_id, results, now):
    """Apply results item by item (idempotent); unhandled items stay in their queues (an attempt is counted when the run closes)."""
    packet = packet_of(k, packet_id)
    if not isinstance(results, list) or len(results) > 100:
        raise ValueError("results must be a list of at most 100")
    p = packet["payload"]
    commitment_ids = [c["id"] for c in (p.get("context") or {}).get("open_commitments", ())]
    loop_ids = [c["id"] for c in (p.get("context") or {}).get("open_loops", ()) if "id" in c]
    items = {i["ref"]: {**i, "packet_id": packet["id"],
                        **({"allowed_commitments": commitment_ids, "allowed_loops": loop_ids} if i["kind"] == "intake" else {})}
             for i in [*p["items"], *k.store.get(packet["id"])["payload"]["observed"]]}
    out, handled, sends, notices, seen, outcomes, logs = [], [], 0, 0, [], {}, []
    for r in results:
        r = r if isinstance(r, dict) else {}
        ref = next((r[f] for f in REF_FIELDS if r.get(f)), None) or (r.get("create") or r.get("decline") or {}).get("signal_ref")
        try:
            item = items.get(ref)
            if item is None:
                raise KeyError(f"{ref!r} is not in this packet")
            if r.get("about") and r["about"] not in {e["ref"] for key in ("notified", "notices") for e in (p.get("context") or {}).get(key, ())}:
                raise KeyError(f"about {r['about']!r} is not a context.notified or context.notices ref of this packet")
            why = r.get("why")
            if why is not None:
                if not isinstance(why, str) or len(why) > journal.WHY_MAX:
                    raise ValueError(f"why must be a string of at most {journal.WHY_MAX} characters")
                if r.get("verdict") != "skip":
                    raise ValueError("why applies only to verdict skip")
                if item["kind"] not in ("observed", "notice", "lookback"):
                    raise ValueError(f"why applies only to observed or notice items (and lookback ones); this is a {item['kind']} item")
            if item["kind"] == "observed" and r.get("verdict") in ("send", "supersede"):
                sends += 1
                if sends > p["budget"]["items"]:
                    raise ValueError(f"at most {p['budget']['items']} notices per packet")
            if item["kind"] == "interest" and r.get("notice"):
                notices += 1
                if notices > FEED_NOTICES:
                    raise ValueError(f"at most {FEED_NOTICES} notice per feed packet")
            outcome = HANDLERS[item["kind"]](k, item, r, now)
            out.append({"ref": ref, **outcome})
            if isinstance(ref, str) and ref:
                outcomes[ref] = clip_outcome({key: value for key, value in outcome.items() if key != "ref"})
            handled.append(ref)
            if item["kind"] == "observed" and p.get("type") == "patrol":
                seen.append(seen_hash(item))
            if p.get("type") == "patrol" and item["kind"] in ("observed", "notice"):
                log_topic = (str(r.get("topic")).strip() if item["kind"] == "observed" and r.get("verdict") in ("send", "supersede")
                             and r.get("topic") is not None else None)
                logs.append((ref, item, r.get("verdict"), r.get("why"), log_topic))
        except (ValueError, KeyError, PermissionError) as exc:
            error = str(exc.args[0] if exc.args else exc)
            out.append({"ref": ref, "error": error})
            if isinstance(ref, str) and ref and ref in items:
                outcomes[ref] = clip_outcome({"error": error})

    def done(e):
        total = sorted(set(e["payload"]["handled"]) | set(handled))
        payload = {"handled": total, "submitted_at": e["payload"].get("submitted_at", now)}
        if outcomes:
            payload["results"] = {**(e["payload"].get("results") or {}), **outcomes}
        return {**payload, **clip(e["payload"].get("job"), e["payload"])}
    with k.store.atomic():
        if not patch(k.store, packet["id"], "submitted", expect=("issued",), reason="submit", payload=done, now=now):
            patch(k.store, packet["id"], reason="submit", payload=done, now=now)  # a late or repeated submit on an expired/submitted packet
        for ref, item, verdict, why, topic in logs:
            journal.record(k, packet["id"], ref, item, verdict, why=why, topic=topic, now=now)
    if seen:
        remember_seen(k, seen, now)
    return out
