"""Claims: what is known about the user and their world, one current value per (subject, predicate).

`user_stated` claims quote the user's own private messages (intake, or nightly maintenance with the same check);
maintenance may also add `source_read` (from a Feed article) and `model_inferred` ones, which rank lower, expire,
and never replace what the user stated: they are kept beside it with `conflicts_with`. A newer value of the same or
higher rank supersedes the older one, which stays as history. Health, financial and similar topics are never
stored (by a word list), and a claim naming a person on a Sensitive page is not offered to a job run.
shortcut: (subject, predicate) is matched on normalized words only and found by a scan; index or map synonyms when
claims pile up or two spellings of one predicate both stay current.
"""
import functools
import logging
import re

from ..content_io import Files
from . import commitments, people, routes
from .common import D, clip, one, patch
from .store import keys

log = logging.getLogger(__name__)

SUBJECT_MAX, VALUE_MAX, CHANGED, MIN_VALUE = 120, 500, 5, 3
LIMITS = {"subject": SUBJECT_MAX, "predicate": SUBJECT_MAX, "value": VALUE_MAX}
ARTICLES = ("the",)  # shorter ones are already under three letters
TRUST = {"model_inferred": 1, "source_read": 2, "user_stated": 3}
CONFIDENCE = {"model_inferred": 0.4, "source_read": 0.7, "user_stated": 1.0}
STALE_AFTER = {"model_inferred": 14 * D, "source_read": 90 * D}  # what the user stated does not go stale
# Doubt means "do not store": health, money, beliefs, politics, sexuality, origin, legal status, identity documents and
# secrets. Matched on people.fold(text), so the non-English terms are folded the same way (accents and marks dropped).
# Covered: English (the widest list), Chinese, Arabic, and the core terms (health, money, religion, politics, documents, passwords) of
# Spanish, French, German, Portuguese, Italian, Turkish, Russian and Hindi, plus a structural bank-account number shape.
# shortcut: a word list misses paraphrases, look-alike letters and every other language (it fails open there), and refuses some
# ordinary facts; widen or narrow it when one slips. The README and help say it plainly.
SENSITIVE = re.compile(
    r"\[redacted|sexual|(?:\d ?){13}|\b(?:"  # card and account numbers (an IBAN is checked in sensitive())
    r"health|medic|meds\b|diagnos|illness|ill\b|sick\b|sickness|sickle cell|disease|disorder|syndrome|infection|allerg|asthma|"
    r"diabet|cancer|tumou?r|leuka?emia|an(?:a)?emia|chemo|radiotherap|insulin|antidepress|depress|anxi|therap|psych|mental|"
    r"suicid|self harm|adhd|autis|asperger|dyslexi|epilep|seizure|bipolar|schizo|ptsd|ocd\b|dementia|alzheimer|parkinson|"
    r"migraine|arthritis|lupus|crohn|sclerosis|c(?:o)?eliac|eczema|psoriasis|gout\b|glaucoma|hearing loss|flu\b|"
    r"stroke\b|heart attack|hypertension|cholesterol|obes|anorexi|bulimi|insomnia|hepatitis|"
    r"tubercul|covid|herpes|thyroid|kidney|dialysis|transplant|surger|hospital(?:s\b|i[sz]|\b)|clinic|doctor|prescri|"
    r"pills?\b|inhaler|pregnan|miscarr|abortion|ivf\b|fertilit|contracept|menopaus|disab|wheelchair|deaf|blind\b|"
    r"hiv\b|aids\b|blood|alcoholi|addict|rehab|recovering|sober|aa\b|"
    r"salar|incomes?\b|wages?\b|earn(?:s|ed|ing|ings)?\b|(?:net|gross|my) pay|pay ?(?:check|cheque|slip|roll|day)|broke\b|"
    r"unemploy|laid off|debt|loan|mortgage|overdraft|bank|credit|account number|iban|invest(?:s|ed|ing|ments?|ors?)?\b|"
    r"savings|net worth|bonus|my rent|crypto|bitcoin|tax(?:es|ed|ation)?\b|financ|insurance|pension|"
    r"religio|church|mosque|synagogue|temple|muslim|islam|christian|catholic|protestant|orthodox|jew(?:s|ish)?\b|judaism|"
    r"hindu|buddhis|sikh|jain\b|mormon|taois|shinto|baha|jehovah|evangelical|hijab|atheis|agnostic|pray|worship|ramadan|baptis|bible|quran|koran|halal|kosher|"
    r"politic|vot(?:e|es|ed|er|ers|ing)\b|election|trade union|union member|republican|democrat|liberal|conservative|"
    r"socialis|communis|libertarian|anarchis|nationalis|(?:left|right) ?(?:wing|ist)\b|maga\b|brexit|bjp\b|"
    r"labou?r party|tory|tories|green party|party member|activis|protest|"
    r"gay\b|lesbian|queer|transgender|trans (?:wo)?man|non ?binary|lgbt|gender|"
    r"ethnic|(?<!\ba )(?<!\bthe )race\b(?! (?:car|track))|racial|(?:black|white) (?:man|woman|people)|"
    r"(?:i'm|i am|he is|she is|they are) (?:black|white)\b|arabs?\b|kurd|palestin|israeli|syrian|iraqi|egyptian|sudanese|"
    r"lebanese|jordanian|saudi|yemeni|libyan|moroccan|algerian|tunisian|iranian|turkish|afghan|pakistani|indian|chinese|"
    r"african|american|british|french|german|russian|ukrainian|mexican|japanese|korean|vietnamese|filipino|thai\b|brazilian|"
    r"canadian|australian|spanish|italian|dutch|swedish|greek|nigerian|ethiopian|somali|kenyan|nationality|"
    r"criminal|felon|arrest|convict|prison|jail|probation|parole|lawsuit|in court|court (?:case|date|hearing)|visas?\b|"
    r"immigra|undocumented|asylum|refugee|deport|citizen|green card|(?:residence|work) permit|"
    r"biometric|passport|birth certificate|residence card|national id|identity (?:card|document|number)|id (?:card|number)|ssn\b|social security|"
    r"driver'?s? licen[sc]e|driving licen[sc]e|licen[sc]e number|password|passcode|passphrase|"
    r"pin(?:s|code| code| number)?\b|token is|(?:api|access|auth) (?:key|token)|(?:secret|private) key|one time code|cvv)|"
    + people.fold(
        "健康|血糖|血压|血壓|医|醫|病|药|藥|抑郁|憂鬱|焦虑|焦慮|怀孕|懷孕|残疾|殘疾|手术|手術|癌|糖尿|过敏|過敏|自闭|自閉|癫痫|癲癇|流产|流產|"
        "化疗|化療|胰岛素|胰島素|艾滋|愛滋|工资|工資|薪|收入|债|債|贷|貸|银行|銀行|存款|投资|投資|税|稅|宗教|信仰|信佛|佛教|基督|"
        "天主|穆斯林|伊斯兰|伊斯蘭|回教|道教|无神论|無神論|祈祷|祈禱|礼拜|禮拜|清真|政治|投票|党员|黨員|共产党|共產黨|民主党|"
        "共和党|性取向|同性|双性恋|雙性戀|跨性别|跨性別|种族|種族|民族|国籍|國籍|移民|难民|難民|签证|簽證|犯罪|前科|坐牢|监狱|"
        "監獄|护照|護照|身份证|身分證|驾照|駕照|社保|密码|密碼|口令|"
        # other languages, word starts (a stem: "enferm" is enfermo, enfermedad) and whole words (so "saludos", "Maastricht", "Steuerung" pass)
        "(?<!\\w)(?:enferm|embaraz|impuest|hipotec|prestam|contrasen|medecin|maladi|hopita|enceint|salair|gesundheit|krank|schwanger|schuld|kirche|"
        "moschee|reisepass|saude|doenc|gravid|salari|emprestim|imposto|igrej|mesquit|malatti|ospedal|incint|stipendi|debit|chiesa|moschea|passaport|"
        "saglik|hastal|hastane|hamile|kilise|mot de passe|"
        "здоров|болезн|врач|больниц|беремен|зарплат|кредит|налог|парол|религ|церков|мечет|политик|паспорт|диагноз|банк|"
        "स्वास्थ्य|बीमारी|डॉक्टर|अस्पताल|वेतन|कर्ज|बैंक|पासवर्ड|धर्म|राजनीति|पासपोर्ट)|"
        "(?<!\\w)(?:salud|medicos?|sueldo|deudas?|bancos?|iglesias?|mezquitas?|pasaportes?|nomina|sante|dettes?|banques?|impots?|eglise|mosquee|passeports?|"
        "arzt|aerztin|gehalt|steuer|steuern|passwort|ausweis|senhas?|mutuo|banca|maas|borc|kredi|banka|vergi|sifre|pasaport|долг|долги|долга|долгу|долгом|долге)(?!\\w)|"
        "صحة|صحت|صحي(?!ح)|مرض|مريض|أمراض|دواء|أدوية|أدوي|علاج|طبيب|دكتور|مستشفى|عيادة|حامل|إجهاض|سكري|اكتئاب|قلق|توحد|صرع|"
        "سرطان|ربو|حساسية|عملية جراحية|إعاقة|أنسولين|كيماوي|ضغط الدم|إيدز|نفسي|"
        "راتب|رواتب|مرتب|الدخل|دخلي|دخل شهري|قرض|قروض|بنك|مصرف|ضريب|ضرائب|استثمار|مدخرات|تأمين|تقاعد|"
        r"(?<!\w)(?:[وبلف]|ال|وال|بال)?(?:دين(?:ي|ك|ه)?|ديون\w*|سني)(?!\w)|"
        "مسلم|مسيحي|مسجد|كنيسة|يهودي|إسلام|صلاة|يصلي|أصوم|رمضان|ملحد|هندوسي|بوذي|شيعي|"
        "سياس|انتخاب|حزب|أصوت|مثلي|جنسية|فلسطيني|عرق|أصلي من|لاجئ|مهاجر|قومية|"
        "سوري|عراقي|مصري|سوداني|لبناني|أردني|سعودي|يمني|ليبي|مغربي|جزائري|تونسي|إيراني|تركي|كردي|"
        "سجن|حبس|محكوم|جريمة|تأشيرة|إقامة|إقامت|جواز|الهوية|هويتي|كلمة السر|كلمة المرور|رمز سري|الرقم السري"))


IBAN_LENGTH = dict(pair.split(":") for pair in (
    "AD:24 AE:23 AL:28 AT:20 AZ:28 BA:20 BE:16 BG:22 BH:22 BR:29 BY:28 CH:21 CR:22 CY:28 CZ:24 DE:22 DK:18 DO:28 EE:20 EG:29 ES:24 FI:18 FO:18 FR:27 "
    "GB:22 GE:22 GI:23 GL:18 GR:27 GT:28 HR:21 HU:28 IE:22 IL:23 IQ:23 IS:26 IT:27 JO:30 KW:30 KZ:20 LB:28 LC:32 LI:21 LT:20 LU:20 LV:21 MC:27 MD:24 "
    "ME:22 MK:19 MR:27 MT:31 MU:30 NL:18 NO:15 PK:24 PL:28 PS:29 PT:25 QA:29 RO:24 RS:22 SA:24 SC:31 SE:24 SI:19 SK:24 SM:27 ST:25 SV:28 TL:23 TN:24 "
    "TR:26 UA:29 VA:22 VG:24 XK:20").split())
IBAN = re.compile(r"(?<![a-z0-9])([a-z]{2})(\d{2})((?: ?[a-z0-9]{1,4}){2,9})(?![a-z0-9])")


def iban(folded):
    """Whether the folded text holds a real IBAN: a known country prefix, that country's exact length and a valid mod-97 check (no hex hash passes)."""
    for m in IBAN.finditer(folded):
        number = (m[1] + m[2] + m[3]).replace(" ", "")
        if len(number) == int(IBAN_LENGTH.get(m[1].upper(), 0)):
            moved = number[4:] + number[:4]
            if int("".join(str(int(c, 36)) for c in moved)) % 97 == 1:
                return True
    return False


def sensitive(text):
    folded = people.fold(text)
    return bool(SENSITIVE.search(folded)) or iban(folded)


def short(value):
    """A value under MIN_VALUE characters is found inside almost any text, so it proves nothing about its source."""
    return len(people.fold(value).strip()) < MIN_VALUE


def validated(claim):
    """subject, predicate and value: required, bounded, redacted."""
    return {f: commitments.text(claim.get(f), f"claim.{f}", limit, required=True) for f, limit in LIMITS.items()}


def _slot(subject, predicate):
    return tuple(" ".join(str(v).casefold().split()) for v in (subject, predicate))


def _rank(e):
    return TRUST[e["payload"]["source_type"]], e["payload"]["stated_at"]


def _actives(store, subject, predicate):
    """The active claims of (subject, predicate), the one that counts first."""
    want = _slot(subject, predicate)
    return sorted((e for e in store.query("claim", state="active")
                   if _slot(e["payload"]["subject"], e["payload"]["predicate"]) == want), key=_rank, reverse=True)


def current(store, subject, predicate):
    """The active claim of (subject, predicate) that counts, or None."""
    return next(iter(_actives(store, subject, predicate)), None)


def assert_(k, claim, source_ref, stated_at, now, source_type="user_stated"):
    """Record what `source_ref` states or suggests. None when it may not be kept: a sensitive topic, a forgotten
    claim, or a guess about something ranked higher already. The same value again is the same claim (revived if it had
    been replaced); another value replaces the current one unless that one ranks higher (then both stay, the new one
    flagged `conflicts_with`) or was stated later. A forgotten claim comes back only when the user states it after it
    was forgotten."""
    said_how = claim.get("quote") or ""  # the user's sentence tells the topic even when the value does not
    claim = validated(claim)
    if any(sensitive(v) for v in (*claim.values(), said_how)):
        return None
    store, key, user = k.store, keys.claim_key(**claim), source_type == "user_stated"
    with store.atomic():
        gone = one(store, "tombstone", key)
        if gone and (not user or stated_at <= gone["payload"]["at"]):
            return None
        if not user and source_ref in forgotten_sources(store):  # it was forgotten, so it is not guessed again
            return None
        e = one(store, "claim", key)
        if one(store, "signal", source_ref) and any(
                x["id"] != (e or {}).get("id") and source_ref in x["payload"]["source_refs"] for x in store.query("claim", state="active")):
            return None  # one claim per message
        refs = e["payload"]["source_refs"] if e else []
        was = e["payload"]["source_type"] if e else source_type
        upgrade = TRUST[source_type] > TRUST[was]
        if not user and e:
            if TRUST[was] > TRUST[source_type]:
                return None
            if source_ref in refs and not upgrade:  # the same evidence again is no news and brings nothing back
                return None if e["state"] == "retracted" else e
        if upgrade and user:
            refs = []  # now the user's own: forgetting what it was guessed from must not take it along
        typed = {"source_type": source_type, "confidence": CONFIDENCE[source_type],
                 **({} if user else {"stale_after": now + STALE_AFTER[source_type]})}
        said = {"source_refs": refs if source_ref in refs else [*refs, source_ref],
                "stated_at": max(stated_at, e["payload"]["stated_at"] if e and not upgrade else stated_at)}
        if e and e["payload"].get("stale_after") and user:
            typed["stale_after"] = None
        others = [x for x in _actives(store, claim["subject"], claim["predicate"]) if not e or x["id"] != e["id"]]
        holder = others[0] if others else None
        above = bool(holder) and TRUST[holder["payload"]["source_type"]] > TRUST[source_type]
        newest = (above or not holder or TRUST[holder["payload"]["source_type"]] < TRUST[source_type]
                  or said["stated_at"] >= holder["payload"]["stated_at"])
        if e and e["state"] == "retracted":  # forgotten or expired, and said anew since
            e = patch(store, e["id"], "active", reason="claim:anew", now=now,
                      payload={**claim, **typed, **said, "forgotten": False, "superseded_by": None, "supersedes": None})
        elif e and not upgrade and (e["state"] == "active" or not newest):
            if all(e["payload"].get(f) == v for f, v in {**said, **typed}.items()):
                return e  # said again, nothing new to record
            return patch(store, e["id"], reason="claim:restated", payload={**said, **typed}, now=now)
        if not e:
            e = store.create("claim", key, {**claim, **said, **typed, "learned_at": now}, now=now)
        if not newest:  # an older message handled late is history from the start
            return patch(store, e["id"], None if e["state"] == "superseded" else "superseded", reason="claim:older", now=now,
                         payload={**typed, **said, "superseded_by": holder["id"]})
        lower = [x for x in others if TRUST[x["payload"]["source_type"]] <= TRUST[source_type]]
        e = patch(store, e["id"], "active", reason="claim:stated", now=now,
                  payload={**typed, **said, "superseded_by": None,
                           **({"conflicts_with": holder["id"]} if above else
                              {"conflicts_with": None} if e["payload"].get("conflicts_with") else {}),
                           **({"supersedes": lower[0]["id"]} if lower else {})})
        for x in lower:
            patch(store, x["id"], "superseded", reason="claim:replaced", payload={"superseded_by": e["id"]}, now=now)
    return e


def forgotten_sources(store):
    """The ids of the messages and articles that forgotten claims were taken from (ids only, no text)."""
    return {ref for t in store.query("tombstone") if t["payload"].get("kind") == "claim" for ref in t["payload"].get("source_refs") or ()}


def expire(k, now):
    """Tick step: retract the inferred and source-read claims past their `stale_after`."""
    gone = 0
    for e in k.store.query("claim", state="active"):
        if (e["payload"].get("stale_after") or now + 1) <= now:
            gone += bool(patch(k.store, e["id"], "retracted", expect=("active",), reason="claim:stale", now=now))
    return gone


def _names(names, payload):
    """True when the claim names one of the folded `names`, or its subject or value holds the first telling word of
    one (not an article or a word under three letters)."""
    firsts = {next((w for w in (part.strip(",.:;()") for part in n.split()) if len(w) >= 3 and w not in ARTICLES), "")
              for n in names} - {""}
    return (people.search(names, people.fold(" ".join(str(payload.get(f) or "") for f in LIMITS)))
            or any(people.search(firsts, people.fold(payload.get(f))) for f in ("subject", "value")))


def loop_view(p):
    """An open loop's words as a claim, so the same names and the same `private` flag hide it."""
    return {"payload": {"subject": " ".join(str(p.get(f) or "") for f in ("what", "quote", "counterparty")),
                        "private": p.get("private")}}


def hide_page(k, rel):
    """Before a Sensitive page is forgotten: the claims and open loops naming it stay private once nothing else says so.
    shortcut: one made after the page is gone is not covered; keep name hashes if that is not enough."""
    page = people.page_of(Files(k.home), "person", rel)
    if not page["sensitive"]:
        return
    with k.store.atomic():
        for e in k.store.query("claim"):
            if _names(page["names"], e["payload"]):
                patch(k.store, e["id"], reason="claim:private", payload={"private": True})
        for e in k.store.query("open_loop"):
            if _names(page["names"], loop_view(e["payload"])["payload"]):
                patch(k.store, e["id"], reason="loop:private", payload={"private": True})


def offerable(k):
    """A test for "may a job run see this claim": none that names a person on a Sensitive page, and none at all while
    the pages cannot be listed (None, not False: unknown). The pages are read when the first claim is judged."""
    @functools.cache
    def secret():
        try:
            return people.hidden(people.pages(k))
        except (OSError, ValueError) as exc:
            log.warning("Muse offers no claims: %s", exc)

    def ok(e):
        if e["payload"].get("private"):
            return False
        names = secret()
        return None if names is None else not _names(names, e["payload"])

    return ok


NOTICE_IDS = ("kind", "priority", "requested_priority", "type", "generation", "goal_id", "interest_id", "assignment_id",
              "next_eligible", "verified_at", "generated_at", "dispatched_at", "sent_at", "delivery_key")
NOTICE_WORDS = ("title", "text", "message", "topic", "claim", "rationale", "novelty_basis", "decision_needed",
                "urgent_reason", "recommendation", "options", "sources", "upstream_id", "card")


def veil(k):
    """A view of an entity for a job run: a notice that is private, names a Sensitive page or carries a claim a job may
    not see keeps only ids, enums and times. Anything else is returned as it is."""
    ok = offerable(k)

    @functools.cache
    def secret():
        return {people.fold(e["payload"]["value"]) for e in k.store.query("claim") if e["payload"].get("value") and not ok(e)}

    def view(e):
        if e["kind"] == "open_loop":
            return e if ok(loop_view(e["payload"])) else {**e, "natural_key": "", "payload": {"hidden": True}}
        if e["kind"] == "commitment" and e["payload"].get("prepare"):  # the instruction is the user's; a job run gets it only in its item
            return {**e, "payload": {**e["payload"], "prepare": None}}
        if e["kind"] != "notice":
            return e
        p = e["payload"]
        said = " ".join(str(p.get(f) or "") for f in NOTICE_WORDS)
        reminds = (k.store.get(x.removeprefix("open_loop:")) for x in p.get("evidence") or () if str(x).startswith("open_loop:"))
        if (not p.get("private") and not any(x and x["payload"].get("private") for x in reminds)
                and ok({"payload": {"subject": said}}) and not people.search(secret(), people.fold(said))):
            card = p.get("card") or {}
            if "draft" in card:  # a draft's recipients and body are for the user alone (F14)
                return {**e, "payload": {**p, "card": {**card, "draft": {f: card["draft"][f] for f in ("channel", "hash") if f in card["draft"]}}}}
            return e
        return {**e, "natural_key": "", "payload": {**{f: p[f] for f in NOTICE_IDS if f in p}, "hidden": True}}
    return view


def changed_since(k, since):
    """Claims created, replaced, revived or retracted after `since`, newest first, for the recheck delta."""
    ok = offerable(k)
    rows = [e for e in k.store.query("claim", since=since)
            if e["state_since"] > since and not e["payload"].get("forgotten") and ok(e)]
    return [{"ref": e["id"], "state": e["state"], "subject": e["payload"]["subject"],
             "predicate": e["payload"]["predicate"], "value": clip(e["payload"]["value"], 200),
             "source_type": e["payload"]["source_type"],
             **({"conflicts_with": e["payload"]["conflicts_with"]} if e["payload"].get("conflicts_with") else {})}
            for e in rows[:CHANGED]]


def forget(k, e, now):
    """Scrub the claim and tombstone its key: only a statement made after this brings it back."""
    refs = e["payload"]["source_refs"]
    gone = k.store.create("tombstone", e["natural_key"], {"kind": "claim", "at": now, "source_refs": refs}, now=now)
    patch(k.store, gone["id"], reason="forget", now=now,
          payload={"at": now, "source_refs": sorted({*(gone["payload"].get("source_refs") or ()), *refs})})
    if e["payload"]["source_type"] == "user_stated":  # the guesses kept beside it contradicted what is now forgotten
        for x in k.store.query("claim", state="active"):
            if x["payload"].get("conflicts_with") == e["id"]:
                patch(k.store, x["id"], "retracted", expect=("active",), reason="claim:conflict_gone", now=now)
    patch(k.store, e["id"], None if e["state"] == "retracted" else "retracted", reason="forget", now=now,
          payload={"subject": "", "predicate": "", "value": "", "source_refs": [], "forgotten": True})


def forget_source(k, source_ref, now):
    """Forget every claim taken from this message or article; returns their ids."""
    found = [e for e in k.store.query("claim") if source_ref in e["payload"]["source_refs"]]
    for e in found:
        forget(k, e, now)
    return [e["id"] for e in found]


def scrub_packets(k, claim_ids=(), signal_ref=None, said_at=None):
    """Remove the copies stored packets hold of forgotten claims, and of the forgotten signal's own text. A patrol's
    recent messages carry only their time, which is the signal's `created`."""
    for packet in k.store.query("packet"):
        items, context = [], packet["payload"].get("context") or {}
        recent = context.get("recent_user_messages") or []
        gone = {said_at, routes.stamp(k, said_at, "seconds")}  # a message is told by its time: the epoch of older packets, local ISO of newer ones
        kept = [m for m in recent if m["at"] not in gone]
        for i in packet["payload"]["items"]:
            if i.get("kind") in ("intake", "signal") and i["ref"] == signal_ref:  # a nightly proposal is a signal item
                i = {**i, "excerpt": "", **({"turn": ""} if "turn" in i else {})}
            elif "delta" in i:
                delta = dict(i["delta"])
                for name, gone in (("claims_changed", set(claim_ids)), ("new_signals", {signal_ref}),
                                   ("transcript_tail", {signal_ref})):
                    if name in delta:
                        delta[name] = [x for x in delta[name] if x["ref"] not in gone]
                i = {**i, "delta": delta}
            items.append(i)
        changed = {"items": items} if items != packet["payload"]["items"] else {}
        if kept != recent:
            changed["context"] = {**context, "recent_user_messages": kept}
        tail = [m for m in context.get("tail") or [] if m["ref"] != signal_ref]  # a prepared reminder's last messages
        if tail != (context.get("tail") or []):
            changed["context"] = {**changed.get("context", context), "tail": tail}
        if changed:
            patch(k.store, packet["id"], reason="forget", payload=changed)
