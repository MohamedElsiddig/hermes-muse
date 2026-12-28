"""Kernel acceptance part: 1.0.42 setup lock-in fixes (platform list, ponder route, no-Bot-Chat probe and setup, ask_to_act gating, platform reply line,
structural delivery header, mail kinds). Synthetic data."""
import sqlite3
from contextlib import closing

from kernel._common import *  # noqa: E402,F401,F403


def part_v0142(base):
    from hermes_muse import entry, install
    from hermes_muse.host import probe
    from hermes_muse.host.sessions import PRIVATE_USER, PRIVATE_USER_ARGS, classify
    from hermes_muse.kernel import companion, sources

    # F1: bundled plugin platforms with a reliable 1:1 signal are user sources; a group row of one is not; the rest stay unclassified
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE sessions (id, source, chat_type)")
        db.executemany("INSERT INTO sessions VALUES (?,?,?)", [("a", "google_chat", "dm"), ("b", "google_chat", "group"),
                                                              ("c", "line", "room"), ("d", "simplex", "dm"), ("e", "irc", "dm")])
        private = {r[0] for r in db.execute(f"SELECT s.id FROM sessions s WHERE {PRIVATE_USER}", PRIVATE_USER_ARGS)}
    check("1.0.42 sources: google_chat and simplex are user sources; teams, line, irc, ntfy, buzz, raft and a2a are not; a space or room row is no private chat",
          all(classify(s) == "user" for s in ("google_chat", "simplex"))
          and all(classify(s) == "unclassified" for s in ("teams", "line", "irc", "ntfy", "buzz", "raft", "a2a")) and private == {"a", "d"}, private)

    # F2: ponder takes the profile route; muse-deliver's route change moves only the jobs still on its old route
    check("1.0.42 ponder: both ponder jobs use the profile route, not a fixed Bot Chat", install.JOBS["ponder-1"][2] is True and install.JOBS["ponder-2"][2] is True, None)
    host = FakeHost(lambda: T0)
    jobs = {"deliver": {"id": "d", "deliver": "bot-chat"}, "proactive-watch": {"id": "p", "deliver": "bot-chat"},
            "ponder-1": {"id": "p1", "deliver": "bot-chat"}, "ponder-2": {"id": "p2", "deliver": "slack:C1"},
            "weekly-governance-review": {"id": "w", "deliver": "bot-chat"}, "nightly-review": {"id": "n", "deliver": "local"}}
    by_id, broken = {j["id"]: j for j in jobs.values()}, {"d"}

    def set_route(job_id, target):
        if job_id in broken:
            return False
        by_id[job_id]["deliver"] = target
        return True
    host.cron.job, host.cron.set_route = jobs.get, set_route
    k = Kernel(make_home(base / "route", {"deliver": "telegram:1"}), adapter=host, clock=lambda: T0)
    entry.deliver(k, T0)
    stranded = {i: j["deliver"] for i, j in by_id.items()}
    check("1.0.42 ponder: a failed move of muse-deliver moves nobody and a missing old route cannot crash the run",
          stranded["d"] == "bot-chat" and stranded["p"] == stranded["p1"] == "bot-chat" and k.store.meta("route_set") == "bot-chat", stranded)
    broken.clear(); broken.add("p")  # muse-deliver moves now; patrol's move fails once
    entry.deliver(k, T0)
    check("1.0.42 ponder: muse-deliver moves and the others follow; the failed one and the marker stay for a retry",
          by_id["d"]["deliver"] == "telegram:1" and by_id["p1"]["deliver"] == by_id["w"]["deliver"] == "telegram:1" and by_id["p"]["deliver"] == "bot-chat"
          and k.store.meta("route_set") == "bot-chat", {i: j["deliver"] for i, j in by_id.items()})
    broken.clear()
    entry.deliver(k, T0)  # muse-deliver is already on the wanted route: the next run retries the stranded job
    check("1.0.42 ponder: the next deliver run retries the stranded job; a route the user set and a local job stay; the marker clears",
          by_id["p"]["deliver"] == "telegram:1" and by_id["p2"]["deliver"] == "slack:C1" and by_id["n"]["deliver"] == "local"
          and k.store.meta("route_set") is None, {i: j["deliver"] for i, j in by_id.items()})

    # F3: no Bot Chat while notices go to Bot Chat is degraded with the fix; a Bot Chat or another route is fine
    def target(chats, route, fail=False):
        host = SimpleNamespace(fault_count=0, cwd=lambda: "/tmp", cron=SimpleNamespace(job=lambda key: {"deliver": route}))

        def bot_chats():
            host.fault_count += fail  # what @tolerant does on a host read error: a fault, and the default []
            return chats
        host.sessions = SimpleNamespace(bot_chats=bot_chats)
        return probe.delivery_target(host)
    none, have, other = target([], "bot-chat"), target([{"id": "b", "cwd": ""}], "bot-chat"), target([], "telegram:1")
    check("1.0.42 probe: bot-chat route with no Bot Chat is degraded and names deliver; with a Bot Chat or another route it is ok",
          none["status"] == "degraded" and "deliver" in none["fix"] and have["status"] == "ok" and other["status"] == "ok", [none, have, other])
    broken = target([], "bot-chat", fail=True)
    check("1.0.42 probe: a failed host read is not reported as a missing Bot Chat", broken["status"] == "ok" and "no Bot Chat yet" not in broken["detail"]
          and "could not be read" in broken["detail"], broken)

    # F4: the setup line offers Here only where a Bot Chat exists, This chat only with a platform DM
    tz = SimpleNamespace(tz=lambda: __import__("zoneinfo").ZoneInfo("UTC"))
    prefs = {"start_hour": 9, "end_hour": 22}
    cli, desk, chat = (companion._setup_text(tz, prefs, t, b) for t, b in ((None, False), (None, True), ("telegram:1", False)))
    check("1.0.42 setup: a CLI-only profile is not asked where notices go; Here needs a Bot Chat; This chat needs a platform DM",
          "Here" not in cli and "5 Notices" not in cli and "4 questions" in cli and "This chat" not in cli and "Here -> deliver=bot-chat" in desk and "This chat" not in desk
          and "This chat -> deliver=telegram:1" in chat and "Here" not in chat, [cli[-200:], desk[-200:]])

    # F13: lines name ask_to_act only when the tool is registered
    now = T0
    rows = [SimpleNamespace()]  # unused
    d = {"id": "annual_date:x", "payload": {"kind": "birthday", "month": datetime.fromtimestamp(now, UTC).month,
                                             "day": datetime.fromtimestamp(now, UTC).day, "label": "Sam"}}
    with_tap, without = hooks.annual_date_line([d], now, UTC), hooks.annual_date_line([d], now, UTC, tap=False)
    registered = hooks.Hooks.tap(SimpleNamespace(k=SimpleNamespace(adapter=SimpleNamespace(tool_info=SimpleNamespace(toolset=lambda n: "hq" if n == "ask_to_act" else None)))))
    absent = hooks.Hooks.tap(SimpleNamespace(k=SimpleNamespace(adapter=SimpleNamespace(tool_info=SimpleNamespace(toolset=lambda n: None)))))
    unknown = hooks.Hooks.tap(SimpleNamespace(k=SimpleNamespace(adapter=SimpleNamespace())))
    check("1.0.42 hooks: the annual-date line names ask_to_act only with the tool; the tool check fails closed",
          with_tap and "ask_to_act" in with_tap and without and "ask_to_act" not in without and "plain-text question" in without
          and registered is True and absent is False and unknown is False, [without, registered, absent, unknown])
    k = Kernel(make_home(base / "hint"), adapter=FakeHost(lambda: T0), clock=lambda: T0)
    row = k.store.get(__import__("hermes_muse.kernel.commitments", fromlist=["add"]).add(k, "chat:x", what="Pay rent", due_at=T0 - H, timed=True, now=T0)["id"])
    plain = hooks.commitments_line([row], T0, k.tz(), tap=False)
    check("1.0.42 hooks: the commitments line without the tool has no ask_to_act and still has the clarify choices and the plain-text fallback",
          plain and "ask_to_act" not in plain and '"Not now","Done"' in plain and "ask one plain-text question" in plain, plain)

    # F16: a platform route shows a plain reply hint, the Bot Chat line stays as it was
    notice = [{"payload": {"text": "Rent is due.", "choices": ["Done", "Snooze 1 hour", "Drop"]}}]
    check("1.0.42 choices: Bot Chat ends Choices: A · B · C, a platform route ends Reply: A · B · C",
          notifier.message(notice).endswith("Choices: Done \u00b7 Snooze 1 hour \u00b7 Drop")
          and notifier.message(notice, media_ok=True).endswith("Reply: Done \u00b7 Snooze 1 hour \u00b7 Drop"), None)

    # F17: a reworded Hermes header still names a muse-deliver turn; another job's header and plain words do not
    def kind(content, display_kind="internal_notification"):
        return companion._delivery({"role": "user", "content": content, "display_kind": display_kind})
    check("1.0.42 delivery header: the exact header, a reworded one that names muse-deliver, but not another job, a bare user row or a typed header",
          kind('[Cronjob "muse-deliver" output \u2014 scheduled job]\n\nhi') and kind('[Scheduled job muse-deliver output]\n\nhi')
          and not kind('[Cronjob "muse-health" output]\n\nhi') and not kind("muse-deliver was fine today")
          and not kind("[Scheduled job muse-deliver output]", None), None)

    # F21: a mail kind Muse has no name for still counts when it ends in "mail"; the interval follows
    check("1.0.42 sources: protonmail, tutanota and zimbra are mail (30 minutes); an unknown kind is not",
          all(sources.is_mail(f"{s}:me") for s in ("protonmail", "tutanota", "zimbra", "gmail")) and not any(sources.is_mail(f"{s}:me") for s in ("voicemail", "blackmail", "airmail", "rss"))
          and sources.interval("protonmail:me") == 1800 and sources.interval("rss:feed") == 6 * H, None)

    # F14: the static prompt keeps every rule, smaller
    text = (ROOT / "prompts" / "system.md").read_text(encoding="utf-8")
    check("1.0.42 prompt: system.md keeps the tap rule and the [SILENT] rule within 5000 bytes, with the HQ detail left to the skill",
          len(text.encode()) <= 5000 and "[Hermes HQ ask <id>: N]" in text and "never say it was dropped" in text, len(text.encode()))
    return k
