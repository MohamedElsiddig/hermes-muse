"""Natural keys derived by code. Notifier (WP4) and the v1 migration must share these."""
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

# A source is `<kind>:<account>` (mail:work). 0.3.x per-resource check ids (source-<hex>, migrated as history)
# and their `source:` copies are not sources: they are never due and never counted.
SOURCE_ID = re.compile(r"(?=.{3,64}\Z)(?!source:)[a-z0-9][a-z0-9_.@-]*:[a-z0-9_.:@-]+")
REFS = (re.compile(r"^gmail:(?:message|thread):([\w-]+)$", re.I), re.compile(r"^mail:<?([^<>\s]+)>?$", re.I))


def upstream(value):
    """Normalized upstream item ID (message-id, provider ID, URL) or None."""
    value = str(value or "").strip()
    if not value:
        return None
    for pattern in REFS:
        match = pattern.match(value)
        if match:
            return match.group(1).lower()
    if re.match(r"^https?://", value, re.I):
        parts = urlsplit(value)
        query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")])
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), query, ""))
    return value.strip("<>").lower()


def notice_key(item_id=None, sources=(), title="", ts=None):
    """(notice key, strong). Strong keys are upstream IDs and dedupe against 7-day sent history;
    weak keys (title + day) only dedupe unsent candidates.

    The key holds the upstream ID without a source prefix: 0.3.x notices never recorded a source_id,
    and v2 notices must still match migrated history for the same item.
    """
    found = upstream(item_id) if item_id else None
    for ref in sources or ():
        if found:
            break
        if any(p.match(str(ref).strip()) for p in REFS) or re.match(r"^https?://", str(ref).strip(), re.I):
            found = upstream(ref)
    if found:
        return "src:" + found, True
    words = re.sub(r"[\W_]+", " ", str(title).lower()).split()
    day = datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if ts is not None else ""
    return "weak:" + hashlib.sha256(f"{' '.join(words)}|{day}".encode()).hexdigest()[:24], False


def signal_key(session_id, turn_id):
    return turn_id if str(turn_id).startswith(f"{session_id}:") else f"{session_id}:{turn_id}"


def title_key(title):
    """Interest/idea natural key: the casefolded, whitespace-normalized title."""
    return hashlib.sha256(" ".join(str(title).casefold().split()).encode()).hexdigest()[:16]


def assignment_key(slug, n):
    """The n-th assignment of a goal; a retry is a new n, never the old one revived."""
    return f"goal:{slug}:a:{n}"


def assignment_notice_key(key, event, version):
    """A notice about one state change of an assignment: `version` is the entity's version after that change."""
    return f"{key}:{event}:{version}"


def brief_notice_key(local_day):
    """Daily brief notice key: one per local day (YYYY-MM-DD), whatever its state."""
    return f"brief:{local_day}"


def briefing_notice_key(local_day, slot, outcome=""):
    """One Briefing slot's notice (`slot` morning, midday or evening); Brief me now is day `now` and the requested epoch as its slot; `outcome` names its failure note."""
    if slot == "morning" and not outcome:
        return brief_notice_key(local_day)  # the morning Briefing is the daily brief it replaced: same key, so nothing is sent twice across the upgrade
    return f"briefing:{local_day}:{slot}" + (f":{outcome}" if outcome else "")


def briefing_day(natural_key):
    """The local day a daily brief or Briefing notice key is for, else None (Brief me now is for the moment, not a day)."""
    head, _, rest = natural_key.partition(":")
    return rest if head == "brief" else rest.split(":", 1)[0] if head == "briefing" and not rest.startswith("now:") else None


def edition_key(local_day, name, zone):
    return f"edition:{local_day}:{name}:{zone}"


def lookback_key(session_id, last_message_id):
    return "lookback:" + hashlib.sha256(f"{session_id}|{last_message_id}".encode()).hexdigest()[:24]


def detector_key(kind, target):
    return f"detector:{kind}:" + hashlib.sha256(" ".join(str(target).split()).encode()).hexdigest()[:24]


def meeting_key(source_id, event_id):
    """One meeting row per source and stable event id (no revision): a reschedule patches the row."""
    return "meeting:" + hashlib.sha256(f"{source_id}|{event_id}".encode()).hexdigest()[:24]


def meeting_notice_key(entity_id, outcome):
    """The notice of a meeting (`prep` or `capture`); the entity id already reads `meeting:<hex>`."""
    return f"{entity_id}:{outcome}"


def dated_key(source_id, upstream_id, type_):
    """One dated row per source, upstream item and type: a later mail about the same booking patches `at`."""
    return "dated:" + hashlib.sha256(f"{source_id}|{upstream_id}|{type_}".encode()).hexdigest()[:24]


def dated_notice_key(entity_id, lead):
    """The reminder of a dated row at one lead; the entity id already reads `dated:<hex>`."""
    return f"{entity_id}:{lead}"


def touch_notice_key(page_hash, local_day):
    return f"touch:{page_hash}:{local_day}"


def promise_id(text):
    """The id of one of the assistant's own promises: a digest of its normalized sentence (a promise is meta, not an entity)."""
    return hashlib.sha256(" ".join(str(text).lower().split()).encode()).hexdigest()[:16]


def promise_notice_key(promise, due_at):
    """The "Want me to do it now?" notice of a promise at its due time."""
    return f"promise:{promise}:{int(due_at)}"


def learned_notice_key(month):
    return f"learned:{month}"


def win_notice_key(ref, iso_week):
    return f"win:{ref}:{iso_week}"


def decision_notice_key(entry_hash, local_day):
    return f"decision:{entry_hash}:{local_day}"


def reply_key(source_id, thread):
    return "reply:" + hashlib.sha256(f"{source_id}|{thread}".encode()).hexdigest()[:24]


def runway_notice_key(entity_id, due_at, lead):
    """The runway reminder of a dated commitment `lead` days before due_at (a new due time is a new key)."""
    return f"{commitment_notice_key(entity_id, due_at)}:runway{lead}"


def detector_notice_key(entity_id, fire_key):
    """The notice of one fire; the entity id already reads `detector:<hex>`."""
    return f"{entity_id}:{fire_key}"


def ingest_dropped_notice_key(entity_id, fire_keys):
    """The one notice about pushed events of a route that were dropped unreviewed."""
    return f"dropped:{entity_id}:" + hashlib.sha256(repr(sorted(fire_keys)).encode()).hexdigest()[:24]


def health_notice_key(items):
    """The follow-up notice of a set of open health items (`[id, first_seen]` pairs): one per incident set."""
    return "health:" + hashlib.sha256(repr(sorted(map(tuple, items))).encode()).hexdigest()[:24]


def candidate_key(packet_id, ref):
    """Candidate journal row key: one row per packet item, so a repeated submit is the same row."""
    return f"cand:{packet_id}:{ref}"


def decision_key(stage, subject, reason, local_day):
    """One row per stage, subject, reason and local day, however often the same decision repeats."""
    return f"dec:{stage}:" + hashlib.sha256(f"{stage}|{subject}|{reason}|{local_day}".encode()).hexdigest()[:24]


def card_id(notice_id):
    """A notice id as a Hermes card id ([A-Za-z0-9_-]{1,64}): `notice:<hex>` -> `notice-<hex>`."""
    return notice_id.replace(":", "-", 1)


def notice_of_card(card):
    """The reverse of card_id, for the card's action routes (K13-T22)."""
    return card.replace("-", ":", 1)


def commitment_key(signal_ref, what):
    """Commitment natural key: one commitment per signal and normalized statement."""
    return "commit:" + hashlib.sha256(f"{signal_ref}|{' '.join(str(what).casefold().split())}".encode()).hexdigest()[:24]


def loop_key(signal_ref, what):
    """Open loop natural key: one per signal and normalized statement."""
    return "loop:" + hashlib.sha256(f"{signal_ref}|{' '.join(str(what).casefold().split())}".encode()).hexdigest()[:24]


def loop_notice_key(entity_id, check_at):
    """The reminder notice key of an open loop at one check time; a snooze or new due time is a new key."""
    return f"loop:{entity_id}:{float(check_at)}"


def claim_key(subject, predicate, value):
    """Claim natural key: one claim per normalized subject, predicate and value."""
    norm = [" ".join(str(v).replace("\0", " ").casefold().split()) for v in (subject, predicate, value)]
    return "claim:" + hashlib.sha256("\0".join(norm).encode()).hexdigest()[:24]


def commitment_notice_key(entity_id, due_at):
    """The reminder notice key of a commitment at one due time; a new due time is a new key."""
    return f"commitment:{entity_id}:{float(due_at)}"


def annual_date_key(label, month, day, kind):
    """Annual date natural key: the normalized label (casefold, collapsed whitespace), month, day and kind."""
    norm = " ".join(str(label).casefold().split())
    return "annual:" + hashlib.sha256(f"{norm}|{int(month)}|{int(day)}|{kind}".encode()).hexdigest()[:24]


def annual_date_notice_key(entity_id, occurrence_year, lead):
    """The lead notice of an annual date: one key per date, occurrence year and lead."""
    return f"annual_date:{entity_id}:{int(occurrence_year)}:{int(lead)}"


def subscription_key(name, currency, interval_count, interval_unit):
    """Subscription natural key: the name (casefold, letters and digits only), currency and interval."""
    norm = "".join(c for c in str(name).casefold() if c.isalnum())
    return "sub:" + hashlib.sha256(f"{norm}|{currency}|{int(interval_count)} {interval_unit}".encode()).hexdigest()[:24]


def subscription_suggestion_key(name):
    """The one suggestion found in mail for a service name, ever: the name casefolded to letters and digits, as subscription_key does."""
    norm = "".join(c for c in str(name).casefold() if c.isalnum())
    return "suggest:subscription:" + hashlib.sha256(f"email:{norm}".encode()).hexdigest()[:24]


def subscription_head_key(name):
    """The tombstone key of a forgotten service's first word (not its name), so a related name ("Netflix Premium") is not asked about
    either. None when the name has no word of 3 or more letters."""
    words = [w for w in re.findall(r"[^\W_]+", str(name).casefold()) if w not in ("the", "a", "an", "my", "your")]
    return "suggest-head:" + hashlib.sha256(words[0].encode()).hexdigest()[:24] if words and len(words[0]) >= 3 else None


def price_notice_key(entity_id, amount_minor, currency):
    """The one question about a mail's price for one subscription: one per subscription and amount, ever."""
    return f"price:{entity_id}:{currency}:{int(amount_minor)}"


def subscription_notice_key(entity_id, day, lead):
    """The reminder of one subscription renewal (its local date, ISO) at one lead in days."""
    return f"subscription:{entity_id}:{day}:{int(lead)}"


def opportunity_key(trigger, subject):
    """Workflow opportunity natural key: permanent per trigger and normalized subject (casefold, collapsed spaces)."""
    norm = " ".join(str(subject).casefold().split())
    return "opp:" + hashlib.sha256(f"{trigger}|{norm}".encode()).hexdigest()[:24]


def suggestion_key(kind, subject):
    """Suggestion natural key: one per signal (commitment), per normalized project name (casefold, collapsed spaces) or per routine
    pattern (`routines.pattern`, the `subject` as given)."""
    if kind not in ("commitment", "project", "subscription", "routine"):
        raise ValueError(f"unknown suggestion kind {kind!r}")
    value = str(subject) if kind != "project" else " ".join(str(subject).casefold().split())
    return f"suggest:{kind}:" + hashlib.sha256(value.encode()).hexdigest()[:24]


def suggestion_notice_key(entity_id):
    """The one notice key of a suggestion."""
    return f"suggestion:{entity_id}"


def goal_maintenance_notice_key(slug, event, at, attempt=1):
    """A question nightly maintenance asks about a goal: one per stretch of activity (maint-complete) or deadline; a
    new attempt, after one never reached the user, takes a suffix."""
    return f"goal:{slug}:{event}:{int(at)}" + (f":{attempt}" if attempt > 1 else "")


def page_key(rel):
    """Tombstone key of a forgotten person or group page: a hash, so the name is not kept."""
    return "page:" + hashlib.sha256(str(rel).casefold().encode()).hexdigest()[:24]


def research_notice_key(slug, due_at):
    """The notice of one goal's research brief for one due time; a new due time is a new key."""
    return f"research:{slug}:{int(due_at)}"
