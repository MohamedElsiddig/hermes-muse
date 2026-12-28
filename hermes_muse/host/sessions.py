"""Hermes conversations: private user-surface turns, bounded redacted reads, cron session -> owned job."""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import HOST_ERROR, Part, tolerant

# Allowlist, fail closed: an unlisted source is never user authority; probe `signal_purity` reports it.
USER_SOURCES = frozenset({
    "cli", "tui", "gui", "desktop", "ios", "acp", "photon",
    "telegram", "discord", "whatsapp", "whatsapp_cloud", "slack", "signal", "mattermost", "matrix",
    "email", "sms", "dingtalk", "feishu", "wecom", "weixin", "bluebubbles", "qqbot", "yuanbao",
    # bundled plugin platforms whose adapter keys a 1:1 chat `dm` and everything else group (checked in Hermes source);
    # not listed: irc (a nick is no identity), ntfy (a shared topic), buzz, raft and a2a (bridges), and teams and line, whose
    # adapters turn an unknown conversation or source type into `dm`, so a group could pass as private (not fail-closed)
    "google_chat", "simplex",
})
MACHINE_SOURCES = frozenset({
    "cron", "oneshot", "kanban", "subagent", "delegate", "tool", "batch", "api", "api_server",
    "webhook", "msgraph_webhook", "wecom_callback", "relay", "bot_room", "bot_peer_dm",
})
# A thread is never proof of a private chat: a platform's direct chats are `dm`, with or without a thread id.
GROUP_CHATS = ("group", "supergroup", "channel", "guild", "room", "thread")
# Hermes' canonical main conversation: this exact title is its identity, and it is born hidden from the sidebar.
BOT_CHAT = "Bot Chat"
HIDDEN_KINDS = ("hidden", "process_complete", "async_delegation_complete")
# Producer prefixes of injected user-role turns that Hermes stored before it stamped them with a machinery display kind.
BACKGROUND = ('[Cronjob "', "[ASYNC DELEGATION ", "[IMPORTANT:", "[Hermes Muse ", "[Cron delivery: ")
# How Hermes heads a delivery it mirrors into a platform chat (a job with attach_to_session), as a plain user-role row.
MIRROR = "[Cron delivery: muse-deliver]"
# hermes-hq-push: a tap on an ask_to_act card comes back as the user's own message, its first line this marker and then the
# question and the bot's own `then`; a typed answer ("other") keeps the user's words, so only a numbered tap is skipped
TAP = re.compile(r"^\s*\[Hermes HQ ask a-[0-9a-f]{8}: [1-3]( send)?\]")
# The sections Hermes appends to a user message with @ references (agent/context_references.py), up to the message's end.
APPENDED = re.compile(r"(?:\A|\n\n)(?:--- Context Warnings ---(?:\n- [^\n]*)+(?:\n\n--- Attached Context ---\n\n.+)?"
                      r"|--- Attached Context ---\n\n.+)\Z", re.S)
# A refused `other` caller; Health's main_session finds it among the main session's tool results.
UNRECOGNIZED = "Muse could not confirm this turn as the user's own private conversation"
LIVE_ROW = "(m.active = 1 OR m.compacted = 1) AND m.content IS NOT NULL AND m.content != ''"
LIVE_TURN = f"COALESCE(m.display_kind,'') NOT IN ({','.join('?' * len(HIDDEN_KINDS))}) AND {LIVE_ROW}"
COLUMNS = {
    "sessions": {"id", "source", "chat_type", "chat_id", "origin_json", "title", "cwd", "started_at", "last_activity_at",
                 "archived"},
    "session_admissions": {"target_session_id", "principal_id", "request_id"},
    "messages": {"id", "session_id", "role", "content", "timestamp", "tool_name",
                 "display_kind", "active", "compacted", "message_uid"},
}
EXCERPT = 8000
READ_MAX = 12000
SECRETS = [
    # a labelled value only when it looks like one (6+ chars with a digit): not prose ("page token: when") or code
    (re.compile(r"(?i)((?:password|passwd|pwd|passcode|secret|token|api[_-]?key|密码|口令|passwort|kennwort|mot de passe|contrase[ñn]a|clave|senha|palavra-passe|пароль|parola|[şs]ifre|كلمة المرور|كلمة السر|رمز سري|パスワード|비밀번호|密碼)[\"']?\s*[:：=]\s*[\"']?)"
                r"(?=[^\s\"'<>,;()]*\d)[^\s\"'<>,;()]{6,}"), r"\1[REDACTED]"),
    (re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"), "[REDACTED]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"), "[REDACTED]"),
    # language-neutral: provider token shapes, and any `label: value` where the value is a run of 24+ letters of both cases and at least two digits (no slash: paths and branch names stay)
    # (no English label needed); prose, URLs and plain words do not look like that
    (re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}|\bwhsec_[A-Za-z0-9]{16,}|\bshp(?:at|ss|ca|pa)_[a-f0-9]{32}|\bxapp-[A-Za-z0-9-]{10,}"
                r"|\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}|\bdop_v1_[a-f0-9]{40,}|\bglsa_[A-Za-z0-9_]{20,}"), "[REDACTED]"),
    (re.compile(r"(?<![\w/.])(\w{1,30}\s?[:：=]\s?[\"']?)(?=(?:[A-Za-z_+=-]*\d){2})(?=[A-Za-z0-9_+=-]*[a-z])(?=[A-Za-z0-9_+=-]*[A-Z])[A-Za-z0-9][A-Za-z0-9_+=-]{23,}(?![\w/.-])"), r"\1[REDACTED]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[REDACTED]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED]"),
    # password/passphrase values without digits, 8+ chars; not code (a call or index follows), a placeholder ($ { < %),
    # a snake_case or CamelCase identifier, nor an already redacted value (shortcut: `correct_horse_battery` is skipped too)
    (re.compile(r"((?<!\w)(?i:password|passphrase|passwort|kennwort|mot de passe|contrase[ñn]a|senha|пароль|كلمة المرور|كلمة السر|パスワード|비밀번호|密碼|密码)[\"']?\s*[:：=]\s*[\"']?)(?![$\{<%])(?!\[REDACTED)(?![^\s]*[(\[])(?!(?:[a-z]+(?:_[a-z]+)+|(?:[A-Z][a-z]+){2,})(?![^\s\"'<>,;()]))[^\s\"'<>,;()]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(Bearer\s+)(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{16,}"), r"\1[REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), "[REDACTED]"),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{35}"), "[REDACTED]"),
    (re.compile(r"\bya29\.[A-Za-z0-9_-]{20,}"), "[REDACTED]"),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"), "[REDACTED]"),
    (re.compile(r"\b(?:hf|npm)_[A-Za-z0-9]{30,}"), "[REDACTED]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[REDACTED PRIVATE KEY]"),
    (re.compile(r"(://[^/\s:@]+:)[^@\s/]+@"), r"\1[REDACTED]@"),
]


def classify(source):
    """user | machine | unclassified for a session source or platform; only `user` is signal and authority."""
    source = str(source or "").lower()
    return "user" if source in USER_SOURCES else "machine" if source in MACHINE_SOURCES else "unclassified"


def surface():
    """The client or platform Hermes names for the running turn: `session_surface()` resolves a LOCAL turn to its
    launch policy's client (cli/tui/desktop/acp; cron for a scheduled run) and a chat turn to its platform. The
    in-process TUI binds no platform, only the session source."""
    from gateway.session_context import get_session_env
    from hermes_cli.plugin_session import session_surface
    return session_surface() or get_session_env("HERMES_SESSION_SOURCE", "")


def local_surfaces():
    """Hermes' LOCAL creation labels (those a peer refresh stores as `local`) and the client each one is."""
    try:
        from gateway.session_policy import STORED_AS_LOCAL, SURFACES
    except ImportError:  # older Hermes has no LOCAL provenance
        return {}
    get = getattr(SURFACES, "get", None)
    if not callable(get):
        return {}
    return {label: mapped for label in sorted(STORED_AS_LOCAL)
            if isinstance(label, str) and label and isinstance(mapped := get(label), str) and mapped}


def machinery(display_kind, content) -> bool:
    """A user-role turn Hermes injected (cron output, a finished background process, a delegation result, a plugin's
    card), not words the user wrote: Hermes stamps its row with a machinery display kind; rows from before that stamp keep the
    producer's prefix."""
    from gateway.response_filters import is_machinery_display_kind
    return display_kind == "plugin_card" or is_machinery_display_kind(display_kind) or (
        not display_kind and str(content or "").lstrip().startswith(BACKGROUND))


def turn_message(history):
    """The running turn's user message as Hermes hands it to an LLM hook (the last user entry), else None."""
    return next((m for m in reversed(history or ()) if isinstance(m, dict) and m.get("role") == "user"), None)


def caller(platform="", task_id="", parent_session_id="", conversation_history=None,
           stored_source=None, stored_transport=None, latest_turn=None, **_):
    """Who runs the current hook or tool call: user | cron | child | automation | group | other.

    Each fact comes from the host and is judged on its own:
    - automation: a delegated child (`child`), a cron run (`cron`), or a turn Hermes injected into a user conversation
      (`automation`: its user message carries a machinery display kind, see `machinery`). The turn's message is the
      one an LLM hook receives in `conversation_history`; a tool call reads the session's latest user row
      (`latest_turn()`), which Hermes persists before the turn's first model call;
    - group: the turn's chat type;
    - the user's private conversation: `stored_source()`, the resolved private producer and Hermes' final
      classification of the row (e.g. `oneshot` for `hermes -q` although the env says cli), and the turn's surface
      (the host's `platform` kwarg, else `surface()`) must both be user surfaces. The row decides; the surface, which a
      child process may simply inherit, can only narrow it. A transport name such as `local` is never a surface.
    Without a row only the host's own `platform` kwarg of this call counts (hooks get it; tool calls never run before
    Hermes writes the row); an env value alone is not evidence. Otherwise: missing, refused.
    Only `user` carries authority or gets injections.
    """
    from agent.delegation_context import is_delegated_child_context
    from gateway.session_context import get_session_env
    if parent_session_id or is_delegated_child_context():
        return "child"
    stored = str((stored_source() if stored_source else "") or "").lower()
    named = str(platform or surface()).lower()
    transport = str((stored_transport() if stored_transport else "") or "").lower()
    if (get_session_env("HERMES_CRON_SESSION", "") == "1" or "cron" in (named, stored, transport)
            or str(task_id or "").startswith("cron:")):
        return "cron"
    if get_session_env("HERMES_SESSION_CHAT_TYPE", "").lower() in GROUP_CHATS:
        return "group"
    if not (classify(stored) == "user" and classify(named or stored) == "user"
            or not stored and classify(platform) == "user"):
        return "other"
    message = turn_message(conversation_history) or (latest_turn() if stored and latest_turn else None)
    return "automation" if message and machinery(message.get("display_kind"), message.get("content")) else "user"


def command_caller(platform="", source=None, session_id="", session_key="",
                   stored_source=None, stored_transport=None, **_):
    """user | group | cron | other for a `/muse` slash-command call: the same private-user rules as caller(),
    judged from the host's source object and named platform, never from command arguments. Shared/group chats
    (including `shared_session` and non-`dm` chat types), bots, malformed sources and cron runs are refused; a
    stored session row must resolve to a private user producer; without a row only an explicit non-`local` user
    platform counts (never env alone). Missing or unknown fails closed as `other`. Deliberate divergence from
    caller(): a stored private user row allows the literal transport `local` for local gateway sessions."""
    from gateway.session_context import get_session_env
    if source is not None and not (hasattr(source, "chat_type") and hasattr(source, "platform")):
        return "other"
    source_chat = str(getattr(source, "chat_type", "") or "").lower()
    if (getattr(source, "shared_session", False)
            or source_chat not in ("", "dm")
            or get_session_env("HERMES_SESSION_CHAT_TYPE", "").lower() in GROUP_CHATS):
        return "group"
    if getattr(source, "is_bot", False):
        return "other"
    source_platform = ""
    if source is not None:
        raw = getattr(source, "platform", "")
        source_platform = str(getattr(raw, "value", raw) or "").lower()
    explicit = str(platform or source_platform).lower()
    named = explicit or str(surface()).lower()
    stored = str((stored_source() if stored_source else "") or "").lower()
    transport = str((stored_transport() if stored_transport else "") or "").lower()
    if get_session_env("HERMES_CRON_SESSION", "") in ("1", "cron") or "cron" in (named, stored, transport):
        return "cron"
    if stored:
        if classify(stored) != "user":
            return "other"
        if named and named != "local" and classify(named) != "user":
            return "other"
        return "user" if named == "local" or classify(named or stored) == "user" else "other"
    return "user" if explicit and explicit != "local" and classify(explicit) == "user" else "other"


def job_of_task(task_id):
    """The cron job id in a hook's task_id (`cron:<job_id>:<execution_id>`), else None."""
    parts = str(task_id or "").split(":", 2)
    return parts[1] if len(parts) == 3 and parts[0] == "cron" else None


def run_of(task_id, job_id) -> bool:
    """True when a hook's task_id belongs to a run of cron job `job_id` (Hermes: `cron:<job_id>:<execution_id>`)."""
    return bool(job_id) and str(task_id or "").startswith(f"cron:{job_id}:")


def failed_result(text: str) -> bool:
    """A native tool result whose JSON root reports failure (never words quoted in its body)."""
    try:
        value = json.loads(text or "null")
    except (ValueError, TypeError, RecursionError):
        return False
    return isinstance(value, dict) and (
        value.get("ok") is False or value.get("success") is False or value.get("isError") is True
        or bool(value.get("error")) or value.get("status") in ("error", "failed"))


def memory_result(text: str, tool: str = "memory") -> dict | None:
    """A native memory or skill write that did not save, as {state, reason[, pending_id, command, usage]}; None for
    anything else. state staged: Hermes' write approval holds it, `command` is the slash command that reviews it.
    state failed: reason is capacity (the store's char limit), invalid (the call's own arguments or a text that
    matched nothing), disabled (config) or other. Hermes' failure class is not in the result, so this reads its shape."""
    try:
        value = json.loads(text or "null")
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(value, dict):
        return None
    if value.get("staged") or value.get("proposal_staged"):
        command = {"memory": "/memory", "skill_manage": "/skills"}.get(tool)
        return {"state": "staged", "reason": "approval", "pending_id": value.get("pending_id"), "command": command}
    if not failed_result(text):
        return None
    error = str(value.get("error") or "").casefold()
    if "usage" in value and any(word in error for word in ("limit", "exceed", "would put", "compaction")):
        reason = "capacity"
    elif "disabled" in error:
        reason = "disabled"
    elif any(word in error for word in ("required", "needs ", "invalid", "no entry matched", "no exact match", "cannot be empty", "target")):
        reason = "invalid"
    else:
        reason = "other"
    return {"state": "failed", "reason": reason, **({"usage": value["usage"]} if isinstance(value.get("usage"), str) else {})}


# Hermes' image forms (read-only checked): stored `@image:<path>`, flattened `[screenshot…]`, TUI `[Image attached…]`, the text-mode
# note, and content parts of these types; plus the default captions Hermes adds when the user typed none.
IMAGE_LINE = re.compile(r"^\s*(?:@image:\S.*|\[screenshot(?: [^\]]*)?\]|\[Image attached(?: at)?:[^\]]*\]|"
                        r"\[The user (?:sent|attached) an image\b[^\]]*\])\s*$", re.I)
IMAGE_PARTS = ("image", "image_url", "input_image")
DEFAULT_CAPTIONS = ("What do you see in this image?", "What's in this attachment?")
# shortcut: a text-mode note's description lines are not stripped; they never reach a stored row, the only place own words are checked


def attachments(content):
    """(text, image) of a str or part-list message: the user's typed text without image lines and a bare default caption,
    and whether an image line or part was there. Pure; never raises."""
    try:
        image, lines = False, []
        for part in content if isinstance(content, list) else [content]:
            if isinstance(part, dict):
                if part.get("type") in IMAGE_PARTS:
                    image = True
                elif isinstance(part.get("text"), str):
                    lines += part["text"].splitlines()
            elif isinstance(part, str):
                lines += part.splitlines()
        kept = [line for line in lines if not IMAGE_LINE.match(line)]
        image = image or len(kept) < len(lines)
        text = "\n".join(kept).strip()
        return ("" if image and text in DEFAULT_CAPTIONS else text), image
    except Exception:  # noqa: BLE001 - an odd shape is just "no image"
        return "", False


def typed(text: str) -> str:
    """A user message without the warnings and attachments Hermes appended to it; the user's own @ references stay.
    Text the user typed in exactly that layout cannot be told apart and is dropped too."""
    return APPENDED.sub("", text)


def redact(text: str) -> str:
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def clean(value):
    """The one gate for what Muse hands the model (tool results, Script Output): every string redacted."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def excerpt(text: str) -> str:
    if len(text) <= EXCERPT:
        return text
    half = EXCERPT // 2
    return f"{text[:half]}\n…[{len(text) - EXCERPT} chars omitted; read(ref, offset) for more]…\n{text[-half:]}"


def as_text(content) -> str:
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)


OUTCOME_SCAN, OUTCOME_REFS, OUTCOME_REF_MAX, OUTCOME_TOOL_MAX = EXCERPT, 5, 200, 100
OUTCOME_URL = re.compile(r"https?://[^\s\"'`<>]+")
OUTCOME_POSIX = re.compile(r"(?<![\w./~:-])(?:~/|\.{1,2}/|/)[A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)*")
OUTCOME_RELATIVE = re.compile(r"(?<![\w./~:-])(?:[A-Za-z0-9_.@+-]+/)+[A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)*")
OUTCOME_WINDOWS = re.compile(r"(?<![\w])[A-Za-z]:[\\/][^\s\"'`<>]+")
OUTCOME_QUOTED = re.compile(r"([\"'`])([^\s\"'`]{3,200})\1")
OUTCOME_HEX = re.compile(r"\b(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{7,})\b")


def outcome_scan(text: str) -> str:
    """At most 8k head and tail of a tool result for identifier extraction; never used for `ok`."""
    return text[:OUTCOME_SCAN] + "\n" + text[-OUTCOME_SCAN:] if len(text) > 2 * OUTCOME_SCAN else text


def outcome_clip(text: str, limit: int) -> str:
    return redact(text)[:limit]


def outcome_refs(text: str) -> list[str]:
    """Up to 5 unique identifiers from a bounded head/tail scan: URLs (query/fragment stripped), paths and quoted
    or hex ids; each clipped to 200 characters and redacted. Never output text."""
    current, hits = outcome_scan(text), []
    for kind, pattern in (("url", OUTCOME_URL), ("posix", OUTCOME_POSIX), ("relative", OUTCOME_RELATIVE),
                          ("windows", OUTCOME_WINDOWS), ("quoted", OUTCOME_QUOTED), ("hex", OUTCOME_HEX)):
        spans = []
        for match in pattern.finditer(current):
            start, end = match.span()
            value = match.group(2) if kind == "quoted" else match.group(0)
            if kind == "quoted" and not re.search(r"[0-9:/@-]", value):
                continue
            if kind in ("url", "posix", "relative", "windows"):
                value = value.rstrip(".,;:!?)]}")
            if kind == "url":
                value = value.split("?", 1)[0].split("#", 1)[0]
                if len(value) <= len("https://"):
                    continue
            spans.append((start, end))
            hits.append((start, value))
        if spans:
            chars = list(current)
            for start, end in spans:
                chars[start:end] = " " * (end - start)
            current = "".join(chars)
    refs = []
    for _, value in sorted(hits):
        ref = outcome_clip(value, OUTCOME_REF_MAX)
        if ref and ref not in refs:
            refs.append(ref)
            if len(refs) >= OUTCOME_REFS:
                break
    return refs


def outcome_row(row) -> dict:
    """One tool-result message as {at, tool, ok, refs}: identifiers only, redacted and clipped, never raw output."""
    text = as_text(row["content"])
    return {"at": row["timestamp"], "tool": outcome_clip(str(row["tool_name"] or ""), OUTCOME_TOOL_MAX),
            "ok": not failed_result(text), "refs": outcome_refs(text)}


@contextmanager
def reader(path: Path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


PRIVATE_USER = (f"s.source IN ({','.join('?' * len(USER_SOURCES))}) "
                f"AND LOWER(COALESCE(s.chat_type,'')) NOT IN ({','.join('?' * len(GROUP_CHATS))})")
PRIVATE_USER_ARGS = (*sorted(USER_SOURCES), *GROUP_CHATS)


def local_surface(raw, session_id, route, chat_id, user_id, surfaces):
    """Project only a matching native immutable creation receipt, never its config/prompt.
    `surfaces` is `local_surfaces()`.

    commit_local_session reserves sessions.source without created_source. A later
    placeholder writer can stamp `unknown`; the native receipt still proves who
    created this exact root/private route. An absent receipt permits the older
    created_source path; a present malformed or machine receipt fails closed.
    """
    if raw is None:
        return ""
    try:
        receipt = json.loads(raw)
        policy, entry = receipt["policy"], receipt["entry"]
        origin = entry["origin"]
        source = policy["source"]
        platform = surfaces.get(source)
        if (not platform or not route or not user_id or chat_id != session_id
                or receipt["session_id"] != session_id or receipt["route"] != route
                or receipt["principal_id"] != user_id
                or entry["session_id"] != session_id or entry["session_key"] != route
                or entry["platform"] != "local" or origin["platform"] != "local"
                or origin["chat_id"] != chat_id or origin["user_id"] != user_id
                or policy["platform"] != platform
                or json.loads(policy["request_json"])["source"] != source):
            return "other"
        return source
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return "other"


def private_user(db):
    """Shared authority/intake/read predicate; native provenance, never a caller override.

    Older schemas have no LOCAL provenance and retain their legacy source rules.
    Machine creation labels cannot gain authority through a later surface flip.
    Hidden rows are room plumbing or sessions put out of use; the canonical Bot Chat is hidden and is the user's.
    The leading s.source IN is what lets the query use sessions(source): the resolved source sits inside a CASE.
    """
    columns = {r[1] for r in db.execute("PRAGMA table_info(sessions)")}
    source, guards, native = "s.source", [], "''"
    surfaces = local_surfaces()
    labels = ",".join(f"'{s}'" for s in surfaces) or "''"
    # Hermes stores created_source as the mapped surface (`gui` -> `desktop`); legacy/synthetic rows keep the label.
    created_labels = ",".join(f"'{s}'" for s in sorted(set(surfaces) | set(surfaces.values()))) or "''"
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "state_meta" in tables and {"session_key", "chat_id", "user_id"} <= columns:
        try:
            from persistence.sqlite.conversation._store.local import POLICY_PREFIX
        except ImportError:  # Hermes before be3d6affc84
            from hermes_state_local import POLICY_PREFIX
        db.create_function("muse_local_surface", 5, lambda *row: local_surface(*row, surfaces=surfaces), deterministic=True)
        native = ("(SELECT muse_local_surface(value,s.id,s.session_key,s.chat_id,s.user_id) "
                  f"FROM state_meta WHERE key = '{POLICY_PREFIX}' || s.id)")
    if "created_source" in columns:
        source = f"CASE WHEN s.source = 'local' AND s.created_source IN ({created_labels}) THEN s.created_source ELSE s.source END"
        guards.append("(s.created_source IS NULL OR s.created_source = '' OR s.created_source IN ("
                      + ",".join("?" * len(USER_SOURCES))
                      + f") OR (s.created_source = 'unknown' AND {native} IN ({labels})))")
    source = (f"CASE WHEN s.source IN ('local',{labels}) THEN "
              f"COALESCE(NULLIF({native},''),({source})) ELSE s.source END")
    if "origin_json" in columns:  # shared by several people (a `dm` to Hermes) is a group chat; unreadable counts as shared
        guards.append("CASE WHEN COALESCE(s.origin_json,'') = '' THEN 1 WHEN json_valid(s.origin_json) "
                      "THEN COALESCE(json_extract(s.origin_json,'$.shared_session'),0) = 0 ELSE 0 END")
    if "hidden" in columns:
        guards.append(f"(COALESCE(s.hidden,0) = 0 OR s.title = '{BOT_CHAT}')")
    predicate = f"s.source IN ('local',{','.join('?' * len(USER_SOURCES))}) AND " + PRIVATE_USER.replace("s.source", f"({source})")
    args = (*sorted(USER_SOURCES), *PRIVATE_USER_ARGS)
    if guards:
        predicate += " AND " + " AND ".join(guards)
    if "created_source" in columns:
        args += tuple(sorted(USER_SOURCES))
    return source, predicate, args


def turns_query(db, since, roles, limit):
    """(sql, args) of `user_turns`; the native contract asserts its query plan."""
    source, private, args = private_user(db)
    return (f"SELECT m.id, m.session_id, m.role, m.content, m.timestamp, m.tool_name, m.message_uid, m.display_kind, "
            f"({source}) AS source "
            "FROM messages m JOIN sessions s ON s.id = m.session_id "
            f"WHERE m.timestamp > ? AND m.role IN ({','.join('?' * len(roles))}) AND {private} AND {LIVE_TURN} "
            "ORDER BY m.timestamp, m.id LIMIT ?",
            (since, *roles, *args, *HIDDEN_KINDS, limit))


def outcomes_query(db, since, limit):
    """(sql, args) of `recent_outcomes` private-user branch; the native contract asserts its columns and plan."""
    _, private, args = private_user(db)
    return ("SELECT m.id, m.content, m.timestamp, m.tool_name, m.session_id FROM messages m "
            "JOIN sessions s ON s.id = m.session_id "
            f"WHERE m.timestamp > ? AND m.role = 'tool' AND {private} AND {LIVE_TURN} "
            "ORDER BY m.timestamp DESC, m.id DESC LIMIT ?",
            (since, *args, *HIDDEN_KINDS, limit))


def shared(origin_json):
    """Whether a session's stored origin marks it shared by several people; unreadable counts as shared."""
    try:
        return bool(origin_json) and bool(json.loads(origin_json).get("shared_session"))
    except (ValueError, TypeError, AttributeError):
        return True


def activity_query(db, since, limit=5000):
    """(sql, args) of `conversation_activity`, newest first; the native contract asserts its columns and plan.
    shortcut: a busier window than `limit` messages loses its oldest; page it if a profile gets there."""
    _, private, args = private_user(db)
    # Hidden-kind rows come back too, so that the replies to them can be told apart.
    return ("SELECT m.id, m.session_id, m.role, m.content, m.timestamp, m.display_kind FROM messages m "
            "JOIN sessions s ON s.id = m.session_id "
            f"WHERE m.timestamp > ? AND m.role IN ('user','assistant') AND {private} AND {LIVE_ROW} "
            "ORDER BY m.timestamp DESC, m.id DESC LIMIT ?",
            (since, *args, limit))


class Turns(list):
    """user_turns' result; `skipped` counts the rows that could not be parsed (per call, never shared)."""
    skipped = 0


class Sessions(Part):
    @property
    def path(self):
        return self.home / "state.db"

    @tolerant(list)
    def user_turns(self, since, roles=("user",), limit=500):
        """Turns after `since` in private user-surface sessions, oldest first, redacted, excerpted above 8k. A user
        turn holds only what the user wrote (`typed`); one with nothing left is skipped like an empty row.

        Natural key is `ref` = `<session>:<message>`; `chars` is the full redacted length for `read`.
        """
        if not self.path.exists():
            return []
        with reader(self.path) as db:
            rows = db.execute(*turns_query(db, since, roles, limit)).fetchall()
        turns, seen = Turns(), set()
        for row in rows:
            try:
                text = as_text(row["content"])
                if row["message_uid"] in seen or text.strip() == "[SILENT]":
                    continue  # compression copies share the original's uid
                if row["role"] == "user":
                    if machinery(row["display_kind"], text) or TAP.match(text):
                        continue  # not the user's words to capture (a tap's body is the bot's own question)
                    text = typed(text)
                    if not text.strip():
                        continue
                if row["message_uid"]:
                    seen.add(row["message_uid"])
                clean = redact(text)
                turns.append({"ref": f"{row['session_id']}:{row['id']}", "session_id": row["session_id"],
                              "role": row["role"], "at": row["timestamp"], "source": row["source"],
                              "tool_name": row["tool_name"], "chars": len(clean),
                              "attachment": len(clean) > EXCERPT, "text": excerpt(clean)})
            except Exception as exc:
                turns.skipped += 1
                self.adapter.fault("sessions.user_turns.row", exc)
        return turns

    @tolerant(lambda: None)
    def transcript_tail(self, session_id, since, limit=5):
        """The last `limit` (at most 5) user and assistant messages after `since` in private user sessions (one session
        when `session_id` is given), oldest first, redacted and clipped to 500 chars; None when the host is unreadable."""
        limit = max(0, min(int(limit), 5))
        if not limit or not self.path.exists():
            return []
        out = []
        with reader(self.path) as db:
            _, private, args = private_user(db)
            rows = db.execute(
                "SELECT m.id, m.session_id, m.role, m.content, m.timestamp, u.display_kind AS asked_kind, u.content AS asked "
                "FROM messages m JOIN sessions s ON s.id = m.session_id "
                "LEFT JOIN messages u ON u.id = (SELECT p.id FROM messages p WHERE p.session_id = m.session_id "
                f"AND p.role = 'user' AND (p.timestamp, p.id) <= (m.timestamp, m.id) AND {LIVE_ROW.replace('m.', 'p.')} "
                "ORDER BY p.timestamp DESC, p.id DESC LIMIT 1) "
                f"WHERE m.timestamp > ? AND m.role IN ('user','assistant') AND {private} AND {LIVE_TURN} "
                + ("AND m.session_id = ? " if session_id else "") + "ORDER BY m.timestamp DESC, m.id DESC",
                (since, *args, *HIDDEN_KINDS, *((str(session_id),) if session_id else ())))
            for row in rows:
                text = as_text(row["content"] or "")
                if (not text.strip() or text.strip() == "[SILENT]" or row["asked_kind"] in HIDDEN_KINDS
                        or machinery(row["asked_kind"], as_text(row["asked"] or ""))):
                    continue  # an injected prompt, or a reply to one
                out.append({"ref": f"{row['session_id']}:{row['id']}", "role": row["role"], "at": row["timestamp"],
                            "text": redact(text)[:500]})
                if len(out) == limit:
                    break
        return out[::-1]

    @tolerant(lambda: None)
    def conversation_activity(self, since):
        """Per private user session with a message after `since`: `{session_id, last_at, last_message_id, last_role,
        last_user_message_id, last_user_at}`, ids and times only. A turn Hermes injected and the replies to it are not
        activity. None when the host is unreadable."""
        if not self.path.exists():
            return []
        with reader(self.path) as db:
            rows = db.execute(*activity_query(db, since)).fetchall()
        out, injected = {}, set()
        for row in reversed(rows):
            session, text = row["session_id"], as_text(row["content"]).strip()
            hidden = row["display_kind"] in HIDDEN_KINDS
            if row["role"] == "user":
                (injected.add if hidden or machinery(row["display_kind"], text) else injected.discard)(session)
            if hidden or session in injected or not text or text == "[SILENT]":
                continue
            a = out.setdefault(session, {"session_id": session, "last_user_message_id": None, "last_user_at": None})
            a.update(last_at=row["timestamp"], last_message_id=row["id"], last_role=row["role"])
            if row["role"] == "user":
                a.update(last_user_message_id=row["id"], last_user_at=row["timestamp"])
        return list(out.values())

    @tolerant(list)
    def recent_outcomes(self, since, limit=40):
        """Tool-result rows after `since` from private user sessions and Muse-owned cron sessions, newest first
        (timestamp desc, id desc), each `{at, tool, ok, refs}`, at most `limit`: identifiers only, redacted and
        clipped, never raw output. Tolerant: [] on a host failure. Cron rows are resolved on the same connection
        from cron sessions started after `since`, so a long run started earlier is not included."""
        limit = max(0, int(limit))
        if not limit or not self.path.exists():
            return []
        with reader(self.path) as db:
            rows = [dict(r) for r in db.execute(*outcomes_query(db, since, limit))]
            owned = set(self.adapter.cron.owned_jobs())
            runs = []
            if owned:
                found = cron_admissions(db, [dict(r) for r in db.execute(
                    "SELECT id, source, title, started_at FROM sessions "
                    "WHERE started_at > ? AND (source = 'cron' OR id LIKE 'cron\\_%' ESCAPE '\\')", (since,))])
                if found:
                    jobs, executions = self.adapter.cron.jobs(), self.adapter.cron.executions(since - 86400)
                    runs = [row["id"] for row in found if match_job(row, jobs, executions) in owned]
            if runs:
                ids = sorted(set(runs))
                rows += [dict(r) for r in db.execute(
                    "SELECT m.id, m.content, m.timestamp, m.tool_name, m.session_id FROM messages m "
                    f"WHERE m.session_id IN ({','.join('?' * len(ids))}) AND m.role = 'tool' "
                    "AND m.timestamp > ? AND m.content IS NOT NULL AND m.content != '' "
                    "ORDER BY m.timestamp DESC, m.id DESC LIMIT ?", (*ids, since, limit))]
        out = []
        for row in sorted(rows, key=lambda r: (r["timestamp"], r["id"]), reverse=True)[:limit]:
            try:
                out.append(outcome_row(row))
            except Exception as exc:
                self.adapter.fault("sessions.recent_outcomes.row", exc)
        return out

    @tolerant(lambda: {"available": False})
    def read(self, ref, offset=0, length=READ_MAX, *, turn=False, turns=1):
        """At most 12k redacted chars of a private message, or its whole user/assistant turn for review (`turns` > 1
        also takes the next turns of the same chat, for a proposal whose work later turns may have finished)."""
        session_id, _, message_id = str(ref).rpartition(":")
        if not self.path.exists():
            return {"ref": ref, "available": False}
        with reader(self.path) as db:
            _, private, args = private_user(db)
            row = db.execute(
                f"SELECT m.content, m.role, m.timestamp, m.id FROM messages m JOIN sessions s ON s.id = m.session_id "
                f"WHERE m.session_id = ? AND m.id = ? AND {private}",
                (session_id, message_id, *args)).fetchone()
            if not row or (turn and row["role"] != "user"):
                return {"ref": ref, "available": False}
            text = as_text(row["content"])
            if row["role"] == "user":
                text = typed(text)  # what `user_turns` hands out, so a `chars` total matches
            if turn:
                parts = []
                messages = db.execute(
                    f"SELECT m.role, m.content, m.display_kind FROM messages m WHERE m.session_id = ? "
                    f"AND (m.timestamp, m.id) >= (?, ?) AND m.role IN ('user','assistant') "
                    f"AND {LIVE_ROW} ORDER BY m.timestamp, m.id",
                    (session_id, row["timestamp"], row["id"]))
                injected = False  # replies to an injected turn belong to it, not to the user's
                users = 0
                for message in messages:
                    body = as_text(message["content"])
                    hidden = message["display_kind"] in HIDDEN_KINDS
                    if message["role"] == "user":
                        injected = hidden or machinery(message["display_kind"], body)
                        body = typed(body)
                    if hidden or injected or body.strip() == "[SILENT]":
                        continue
                    users += message["role"] == "user"
                    if parts and message["role"] == "user" and users > max(1, int(turns)):
                        break
                    parts.append(f"{message['role']}: {body}")
                text = "\n\n".join(parts)
        text = redact(text)
        offset, length = max(0, int(offset)), max(0, min(int(length), READ_MAX))
        part = text[offset:offset + length]
        return {"ref": ref, "available": True, "offset": offset, "total": len(text),
                "text": part, "more": offset + len(part) < len(text)}

    def private_chat(self, platform, chat_id):
        """Whether `platform`'s chat `chat_id` has stored sessions and every one is a direct, unshared chat. Raises
        when unreadable."""
        if not self.path.exists():
            return False
        with reader(self.path) as db:
            rows = db.execute("SELECT chat_type, origin_json FROM sessions WHERE source = ? AND chat_id = ?",
                              (str(platform).lower(), str(chat_id))).fetchall()
        return bool(rows) and all(str(r["chat_type"] or "").lower() in ("dm", "private") and not shared(r["origin_json"])
                                  for r in rows)

    @tolerant(str)
    def source_of(self, session_id):
        """`sessions.source` of one session, '' when unknown."""
        if not session_id or not self.path.exists():
            return ""
        with reader(self.path) as db:
            row = db.execute("SELECT source FROM sessions WHERE id = ?", (str(session_id),)).fetchone()
        return (row["source"] or "") if row else ""

    @tolerant(lambda: None)
    def dm_target(self, session_id):
        """`platform:chat_id` of a messaging platform's private, unshared direct chat this session is, else None (Bot Chat,
        CLI, groups and threads included). The value is derived here from the stored row: a model never builds it."""
        if not session_id or not self.path.exists():
            return None
        with reader(self.path) as db:
            row = db.execute("SELECT source, chat_type, chat_id, origin_json FROM sessions WHERE id = ?", (str(session_id),)).fetchone()
        platform, chat_id = str((row or {})["source"] or "").lower() if row else "", str(row["chat_id"] or "") if row else ""
        if (not row or not chat_id or platform in ("local", "cli", "tui") or classify(platform) != "user"
                or str(row["chat_type"] or "").lower() not in ("dm", "private") or shared(row["origin_json"])
                or not self.private_chat(platform, chat_id)):
            return None
        return f"{platform}:{chat_id}"

    @tolerant(str)
    def user_source_of(self, session_id):
        """Resolved private producer; present but excluded rows return `other`.

        Do not return empty for an excluded row: caller's pre-row hook fallback
        must never override stored child/group/machine provenance.
        """
        if not session_id or not self.path.exists():
            return ""
        with reader(self.path) as db:
            source, private, args = private_user(db)
            row = db.execute(f"SELECT CASE WHEN {private} THEN ({source}) ELSE 'other' END AS source "
                             "FROM sessions s WHERE s.id = ?", (*args, str(session_id))).fetchone()
        return row["source"] if row else ""

    def latest_turn(self, session_id):
        """{id, display_kind, content} of the session's latest live user row, else None. Raises when unreadable: the
        caller fails closed."""
        if not session_id or not self.path.exists():
            return None
        with reader(self.path) as db:
            row = db.execute("SELECT id, display_kind, content FROM messages WHERE session_id = ? AND role = 'user' "
                             "AND active = 1 ORDER BY id DESC LIMIT 1", (str(session_id),)).fetchone()
        return dict(row) if row else None

    @tolerant(lambda: {"status": HOST_ERROR})
    def live_turn(self, session_id):
        """{ref, text, image, machinery} of the latest live user row (ref as intake's signal id; `text` is what the user typed,
        without image lines, `image` whether the row carries one), None when there is none, and {status: host_error} when
        unreadable: a write that needs the row must tell the two apart."""
        row = self.latest_turn(session_id)
        if not row:
            return None
        text, image = attachments(row["content"] or "")
        return {"ref": f"{session_id}:{row['id']}", "text": text, "image": image,
                "machinery": machinery(row["display_kind"], row["content"])}

    @tolerant(lambda: None)
    def recent_image(self, session_id, since, turns=6):
        """{ref, at} of the newest image-bearing live user row among the session's last `turns` user rows and newer than
        `since`, else None (also when unreadable: it only decides whether to offer)."""
        if not session_id or not self.path.exists():
            return None
        with reader(self.path) as db:
            rows = db.execute("SELECT id, display_kind, content, timestamp FROM messages WHERE session_id = ? AND role = 'user' "
                              "AND active = 1 ORDER BY id DESC LIMIT ?", (str(session_id), turns)).fetchall()
        for row in rows:
            if row["timestamp"] > since and not machinery(row["display_kind"], row["content"]) and attachments(row["content"] or "")[1]:
                return {"ref": f"{session_id}:{row['id']}", "at": row["timestamp"]}
        return None

    @tolerant(lambda: None)
    def job_of(self, session_id):
        """Owned cron job id that ran this session, else None."""
        with reader(self.path) as db:
            row = db.execute("SELECT id, source, title, started_at FROM sessions WHERE id = ?", (session_id,)).fetchone()
            row = cron_admissions(db, [dict(row)])[0] if row else None
        if not row:
            return None
        cron = self.adapter.cron
        return match_job(row, cron.jobs(), cron.executions(row["started_at"] - 86400))

    @tolerant(list)
    def cron_sessions(self, since):
        """Cron-run sessions started after `since`, each with its owned `job_id` or None."""
        if not self.path.exists():
            return []
        with reader(self.path) as db:
            rows = [dict(r) for r in db.execute(
                "SELECT id, source, title, started_at FROM sessions "
                "WHERE started_at > ? AND (source = 'cron' OR id LIKE 'cron\\_%' ESCAPE '\\')", (since,))]
            rows = cron_admissions(db, rows)
        jobs, executions = self.adapter.cron.jobs(), self.adapter.cron.executions(since - 86400)
        for row in rows:
            row["job_id"] = match_job(row, jobs, executions)
            if "cron_requests" in row:  # admitted: the run is named, never a time window
                row["execution_id"] = execution_of(row, row["job_id"])
        return rows

    @tolerant(list)
    def tool_results(self, since, oversized=20000, tools=("muse_manage", "muse_job")):
        """Per owned-cron session after `since`: results of Muse's own `tools`, failures, results over `oversized`
        chars, and results still matching a credential pattern (what Muse handed the model unredacted). Other
        tools' output belongs to the host and the user's tools, not to a Muse read path."""
        runs = [s for s in self.cron_sessions(since) if s["job_id"]]
        out = []
        if not runs:
            return out
        with reader(self.path) as db:
            for run in runs:
                stats = {"session_id": run["id"], "job_id": run["job_id"], "tools": 0, "failed": 0, "oversized": 0, "secrets": 0}
                for (content,) in db.execute(
                        f"SELECT content FROM messages WHERE session_id = ? AND role = 'tool' AND tool_name IN "
                        f"({','.join('?' * len(tools))})", (run["id"], *tools)):
                    text = as_text(content or "")
                    stats["tools"] += 1
                    stats["failed"] += failed_result(text)
                    stats["oversized"] += len(text) > oversized
                    stats["secrets"] += redact(text) != text
                out.append(stats)
        return out

    @tolerant(Counter)
    def sources(self, since):
        """Session count per producer source with activity after `since`; unresolved LOCAL stays visible."""
        if not self.path.exists():
            return Counter()
        with reader(self.path) as db:
            source, _, _ = private_user(db)
            return Counter({r[0]: r[1] for r in db.execute(
                f"SELECT ({source}), COUNT(*) FROM sessions s "
                f"WHERE COALESCE(last_activity_at, started_at) > ? GROUP BY ({source})",
                (since,))})

    @tolerant(list)
    def bot_chats(self):
        """The profile's Bot Chat rows (delivery targets), newest first and one per gateway route key: id, host cwd,
        session_key ('' when unknown) and `superseded`, 1 when a newer conversation took that route."""
        if not self.path.exists():
            return []
        with reader(self.path) as db:
            columns = {c[1] for c in db.execute("PRAGMA table_info(sessions)")}
            route, newer = "''", "0"
            if "session_key" in columns:
                route = "session_key"
                newer = ("EXISTS(SELECT 1 FROM sessions n WHERE n.session_key = s.session_key AND s.session_key != '' "
                         "AND n.started_at > s.started_at)")
            rows, seen = [], set()
            for r in db.execute(f"SELECT id, cwd, {route} AS session_key, {newer} AS superseded FROM sessions s "
                                "WHERE title = ? AND COALESCE(archived, 0) = 0 ORDER BY started_at DESC", (BOT_CHAT,)):
                if r["session_key"] not in seen:
                    rows.append(dict(r))
                    seen |= {r["session_key"]} - {"", None}
            return rows

    @tolerant(list)
    def main_sessions(self, since, tools=("muse_manage", "muse_job")):
        """Bot Chats with user turns after `since`, as {id, source (`other` when excluded), turns: [timestamp],
        refused: Muse tool calls since then refused as an unrecognized caller (`UNRECOGNIZED`)}.

        Read past `private_user` and the caller, so Health can see either lose the main session. A title held by a
        machine conversation (Hermes moves those aside) is not the main session.
        """
        if not self.path.exists():
            return []
        chats, refused = {}, Counter()
        with reader(self.path) as db:
            for row in db.execute(
                    "SELECT s.id, s.source, m.content, m.display_kind, m.timestamp FROM sessions s JOIN messages m ON m.session_id = s.id "
                    f"WHERE s.title = ? AND COALESCE(s.archived, 0) = 0 AND m.role = 'user' AND m.timestamp > ? AND {LIVE_TURN}",
                    (BOT_CHAT, since, *HIDDEN_KINDS)):
                if (classify(row["source"]) != "machine" and not machinery(row["display_kind"], row["content"])
                        and typed(str(row["content"])).strip()):  # `user_turns` skips a turn with nothing typed
                    chats.setdefault(row["id"], []).append(row["timestamp"])
            for sid in chats:
                for (content,) in db.execute(
                        f"SELECT content FROM messages WHERE session_id = ? AND role = 'tool' AND timestamp > ? AND tool_name IN "
                        f"({','.join('?' * len(tools))})", (sid, since, *tools)):
                    refused[sid] += UNRECOGNIZED in as_text(content or "")
        return [{"id": sid, "source": self.user_source_of(sid), "turns": turns, "refused": refused[sid]}
                for sid, turns in chats.items()]

    def schema_gaps(self):
        """Columns this adapter reads that the native state.db lacks (none before the first session)."""
        if not self.path.exists():
            return []
        with reader(self.path) as db:
            return [f"state.db {table}.{column}" for table, columns in COLUMNS.items()
                    if table != "session_admissions" or db.execute("SELECT 1 FROM sqlite_master WHERE name='session_admissions'").fetchone()
                    for column in sorted(columns - {c[1] for c in db.execute(f"PRAGMA table_info({table})")})]


def cron_admissions(db, rows):
    """Annotate scheduler-owned LOCAL runs from the host's durable admission ledger.

    Older Hermes has no ledger: retain its id/title/window fallback. Never read
    admission payloads or treat a non-scheduler principal as provenance.
    """
    if not rows or not db.execute("SELECT 1 FROM sqlite_master WHERE name='session_admissions'").fetchone():
        return rows
    for row in rows:
        if row["source"] == "cron":
            admissions = list(db.execute(
                "SELECT principal_id, request_id FROM session_admissions WHERE target_session_id=?",
                (row["id"],)))
            if admissions:
                row["cron_requests"] = [r[1] for r in admissions if r[0] == "cron-owner"]
    return rows


def execution_of(session, job_id):
    """The one execution an admitted session's requests name for `job_id`, else None."""
    ids = {r[len(f"cron:{job_id}:"):] for r in session["cron_requests"] if job_id and isinstance(r, str)
           and r.startswith(f"cron:{job_id}:")}
    ids = {i for i in ids if i and ":" not in i}
    return ids.pop() if len(ids) == 1 else None


def match_job(session, jobs, executions):
    """Scheduler admission first; legacy id/title/window only without that provenance."""
    if session["source"] == "cron" and "cron_requests" in session:
        hits = set()
        for request in session["cron_requests"]:
            named = {jid for jid in jobs if isinstance(request, str) and request.startswith(f"cron:{jid}:")
                     and request[len(f"cron:{jid}:"):]
                     and ":" not in request[len(f"cron:{jid}:"):]}
            if len(named) != 1:
                return None  # authoritative but malformed/unowned; never guess from the title
            hits.update(named)
        return hits.pop() if len(hits) == 1 else None
    sid = session["id"]
    for jid in jobs:
        if sid.startswith(f"cron_{jid}_"):
            return jid
    if session["source"] != "cron":
        return None
    title = session.get("title") or ""
    named = {jid for jid, job in jobs.items()
             if title and (title == job.get("name") or title.startswith(f"{job.get('name')} · "))}
    if title and not named:
        return None
    hits = {e["job_id"] for e in executions
            if (not title or e["job_id"] in named) and e["start"] - 5 <= session["started_at"] <= e["end"] + 5}
    return hits.pop() if len(hits) == 1 else None
