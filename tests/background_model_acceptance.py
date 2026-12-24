"""v0.9.8 acceptance: the background model preference (decision D45, kernel/bgmodel.py).

Part 1 drives the tick step through a recording fake cron (no Hermes needed); the final part, when Hermes is importable,
runs `host.cron.set_model` against a temporary Hermes home. No real user data, no live channel.
Usage: PYTHONPATH=<hermes-agent> <hermes venv python> tests/background_model_acceptance.py
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hermes_muse import surface  # noqa: E402
from hermes_muse.content_io import DomainError  # noqa: E402
from hermes_muse.health import invariants  # noqa: E402
from hermes_muse.host.cron import PREFIX  # noqa: E402
from hermes_muse.kernel import Kernel, bgmodel, common, preferences, runs  # noqa: E402

T0, H, D = 1_800_000_000.0, 3600, 86400
FAILED = []


def check(name, ok, detail=""):
    print(f"{name} {'PASS' if ok else 'FAIL'} {json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str)}")
    if not ok:
        FAILED.append(name)


class FakeCron:
    """The slice of host.cron the step uses; keeps jobs by cron key like Hermes keeps model/provider per job."""

    def __init__(self, keys):
        self.jobs = {k: {"id": f"job-{k}", "script": f"{PREFIX}{k}.py", "model": None, "provider": None} for k in keys}
        self.calls, self.fail, self.unreadable = [], False, False

    def table(self):  # host.cron.jobs(): by id; {} is what a failed read gives
        return {} if self.unreadable else {j["id"]: dict(j) for j in self.jobs.values()}

    def set_model(self, job_id, model, provider):
        self.calls.append((job_id, model, provider))
        if self.fail:
            return False
        next(j for j in self.jobs.values() if j["id"] == job_id).update(model=model, provider=provider)
        return True

    def model(self, key):
        return [self.jobs[key]["model"], self.jobs[key]["provider"]]


ALL = list(bgmodel.ROUTINE) + ["nightly-review", "project-research", "ponder-1", "ponder-2", "weekly-governance-review", "deliver"]
QUALITY = ["nightly-review", "project-research", "ponder-1", "ponder-2", "weekly-governance-review", "deliver"]


def world(base, name, prefs=None, write=True):
    home = base / name / "profile"
    (home / "muse").mkdir(parents=True)
    if write:
        (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text(
            "<!-- hermes-muse " + json.dumps({"start_hour": 9, "end_hour": 22, **(prefs or {})}) + " -->\n# Preferences\n", encoding="utf-8")
    cron = FakeCron(ALL)
    clock = [T0]
    k = Kernel(home, adapter=SimpleNamespace(cron=SimpleNamespace(jobs=cron.table, set_model=lambda *a: cron.set_model(*a))), clock=lambda: clock[0])
    return k, cron, clock


def setp(k, **changes):
    preferences.update(k.home, changes, expected_revision=preferences.snapshot(k.home)["revision"])


def meta(k):
    return k.store.meta(bgmodel.META)


def validation(base):
    ok = dict(common.DEFAULT_PREFERENCES)
    check("default is null for both, so nothing changes", ok["background_model"] is None and ok["background_provider"] is None)

    def good(**c):
        try:
            common.check_preferences({**ok, **c})
            return True
        except ValueError:
            return False

    def named(**c):
        try:
            common.check_preferences({**ok, **c})
        except ValueError as exc:
            return str(exc)
        return ""

    check("validation accepts a plain model id, with or without a provider",
          good(background_model="vendor/small-model:v1") and good(background_model="m", background_provider="openrouter") and good())
    for label, c in (("empty", {"background_model": ""}), ("spaces", {"background_model": "two words"}), ("tab", {"background_model": "a\tb"}),
                     ("control", {"background_model": "a\x00b"}), ("newline", {"background_model": "a\nb"}), ("too long", {"background_model": "x" * 201}),
                     ("not a string", {"background_model": 5}), ("provider spaces", {"background_model": "m", "background_provider": "a b"}),
                     ("provider without model", {"background_provider": "openrouter"})):
        check(f"validation refuses {label} and names the field", not good(**c) and list(c)[-1] in named(**c), named(**c))
    check("200 characters is the largest accepted", good(background_model="x" * 200))
    k, _, _ = world(base, "v")
    snap = preferences.snapshot(k.home)
    try:
        setp(k, background_model="bad value")
        refused = ""
    except (DomainError, ValueError) as exc:
        refused = str(exc)
    check("the preference writer refuses a bad value and keeps the file", "background_model" in refused
          and preferences.snapshot(k.home)["values"]["background_model"] is None and preferences.snapshot(k.home)["revision"] == snap["revision"], refused)
    check("Dashboard and chat can both edit it", {"background_model", "background_provider"} <= set(surface.PREFERENCES_UI)
          and "background_model" in surface.MAIN["preferences"][2]["properties"])
    try:
        surface.check_preferences_changes({"background_model": "vendor/small", "background_provider": None})
        passed = True
    except DomainError:
        passed = False
    check("PUT /preferences accepts a model and a null provider", passed)
    text = surface.MAIN["preferences"][2]["properties"]["background_model"]["description"]
    check("the description is plain language and says what stays on the main model",
          "routine background checks" in text and "same model as your chat" in text and "Health warns if these checks start failing" in text and "re-checking and grouping notices" in text
          and "nightly review, research and weekly summaries always use your main model" in text, text)
    template = (ROOT / "templates" / "PROACTIVE_PREFERENCES.md").read_text(encoding="utf-8")
    header = common.header(template)
    check("the template lists both keys as null with the same wording", header["background_model"] is None and header["background_provider"] is None
          and "routine background checks" in template and "Health warns if these checks start failing" in template)


def applying(base):
    k, cron, clock = world(base, "apply", {"background_model": "vendor/small", "background_provider": "openrouter"})
    report = bgmodel.tick(k, T0)
    check("applying pins the routine jobs and only them",
          report == {"applied": 6} and all(cron.model(key) == ["vendor/small", "openrouter"] for key in bgmodel.ROUTINE)
          and all(cron.model(key) == [None, None] for key in QUALITY), {key: cron.model(key) for key in ALL})
    check("the routine tuple is patrol, intake, checkin, recheck, edition and feed",
          sorted(bgmodel.ROUTINE.values()) == ["checkin", "edition", "feed", "intake", "patrol", "recheck"], bgmodel.ROUTINE)
    check("the pins are recorded in meta", sorted(meta(k)["set"]) == sorted(f"job-{x}" for x in bgmodel.ROUTINE) and meta(k)["hand"] == [] and meta(k)["failed"] == [], meta(k))
    cron.calls.clear()
    bgmodel.tick(k, T0 + 60)
    check("a second tick makes no host call", cron.calls == [], cron.calls)
    setp(k, background_model="vendor/other", background_provider=None)
    bgmodel.tick(k, T0 + 120)
    check("changing the model moves the jobs Muse set", all(cron.model(key) == ["vendor/other", None] for key in bgmodel.ROUTINE)
          and all(cron.model(key) == [None, None] for key in QUALITY), cron.model("proactive-watch"))
    setp(k, background_model=None)
    bgmodel.tick(k, T0 + 180)
    check("clearing restores the jobs Muse set and removes the record",
          all(cron.model(key) == [None, None] for key in ALL) and meta(k) is None, [cron.model(key) for key in ALL])
    # the full tick wires the step in
    check("Kernel.tick runs the step", '"background_model"' in (ROOT / "hermes_muse" / "kernel" / "core.py").read_text())


def hand_set(base):
    k, cron, clock = world(base, "hand", {"background_model": "vendor/small"})
    cron.jobs["proactive-watch"].update(model="user/own-model", provider="own")
    cron.jobs["feed-pulse"].update(model="vendor/small")  # equal to the wanted one: nothing to do
    bgmodel.tick(k, T0)
    check("a model set by hand is left alone and reported",
          cron.model("proactive-watch") == ["user/own-model", "own"] and meta(k)["hand"] == ["job-proactive-watch"]
          and all(c[0] != "job-proactive-watch" for c in cron.calls), [cron.calls, meta(k)])
    check("the other routine jobs are still set, and a job already on the wanted model is not called",
          cron.model("memory-upkeep") == ["vendor/small", None] and "job-feed-pulse" not in [c[0] for c in cron.calls], cron.calls)
    setp(k, background_model="vendor/new")
    bgmodel.tick(k, T0 + 60)
    check("later changes still skip the hand-set job", cron.model("proactive-watch") == ["user/own-model", "own"]
          and cron.model("memory-upkeep") == ["vendor/new", None] and cron.model("feed-pulse") == ["vendor/small", None], [cron.model(x) for x in ("proactive-watch", "memory-upkeep", "feed-pulse")])
    setp(k, background_model=None)
    bgmodel.tick(k, T0 + 120)
    check("clearing restores only Muse's jobs; the hand-set ones stay, the record is gone",
          cron.model("proactive-watch") == ["user/own-model", "own"] and cron.model("feed-pulse") == ["vendor/small", None]
          and cron.model("memory-upkeep") == [None, None] and meta(k) is None, [cron.model(x) for x in bgmodel.ROUTINE])
    # the user changes a job Muse set: it becomes theirs
    k, cron, clock = world(base, "taken", {"background_model": "vendor/small"})
    bgmodel.tick(k, T0)
    cron.jobs["daily-checkin"].update(model="user/later")
    bgmodel.tick(k, T0 + 60)
    setp(k, background_model=None)
    bgmodel.tick(k, T0 + 120)
    check("a job the user re-pinned after Muse is never restored over them",
          cron.model("daily-checkin") == ["user/later", None] and cron.model("memory-upkeep") == [None, None], cron.model("daily-checkin"))
    # the user clears a pin Muse set while the preference still wants it: theirs from then on
    k, cron, clock = world(base, "cleared", {"background_model": "vendor/small"})
    bgmodel.tick(k, T0)
    cron.jobs["memory-upkeep"].update(model=None, provider=None)
    cron.calls.clear()
    bgmodel.tick(k, T0 + 60)
    bgmodel.tick(k, T0 + 120)
    check("a pin the user cleared is not set again, and is recorded and shown in Health",
          cron.model("memory-upkeep") == [None, None] and cron.calls == [] and meta(k)["cleared"] == ["job-memory-upkeep"]
          and "job-memory-upkeep" not in meta(k)["set"] and "set back to the main model by hand" in invariants.background_model(k.store, T0 + H)[0]["detail"], meta(k))
    setp(k, background_provider="openrouter")
    bgmodel.tick(k, T0 + 180)
    check("another model choice resets the opt-out", cron.model("memory-upkeep") == ["vendor/small", "openrouter"] and meta(k)["cleared"] == [], meta(k))
    cron.jobs["memory-upkeep"].update(model=None, provider=None)
    bgmodel.tick(k, T0 + 240)
    setp(k, background_model=None, background_provider=None)
    bgmodel.tick(k, T0 + 300)
    setp(k, background_model="vendor/small")
    bgmodel.tick(k, T0 + 360)
    check("clearing the preference and setting it again resets the opt-out too", cron.model("memory-upkeep") == ["vendor/small", None], cron.model("memory-upkeep"))
    cron.jobs["memory-upkeep"].update(model="user/own")
    bgmodel.tick(k, T0 + 420)
    cron.jobs["memory-upkeep"].update(model=None)
    bgmodel.tick(k, T0 + 480)
    check("a hand pin then unpin of a job Muse no longer holds is just unset: Muse sets it again", cron.model("memory-upkeep") == ["vendor/small", None] and meta(k)["cleared"] == [], meta(k))


def failures(base):
    k, cron, clock = world(base, "fail", {"background_model": "vendor/small"})
    cron.fail = True
    report = bgmodel.tick(k, T0)
    m = meta(k)
    check("a host failure applies nothing, records no pin and names the jobs",
          report == {"applied": 0} and m["set"] == {} and sorted(m["failed"]) == sorted(bgmodel.ROUTINE), m)
    health = invariants.background_model(k.store, T0 + H)[0]
    check("Health reports it low, with a plain fix", health["level"] == "low" and "could not be set" in health["detail"]
          and "Clear the background model in Settings" in health["fix"], health)
    cron.fail = False
    bgmodel.tick(k, T0 + 2 * H)
    check("the next tick retries and recovers, meta consistent", meta(k)["failed"] == [] and len(meta(k)["set"]) == 6
          and invariants.background_model(k.store, T0 + 3 * H)[0]["level"] == "ok", meta(k))
    # one job fails, the rest are fine: the pins recorded are exactly those the host accepted
    k, cron, clock = world(base, "partial", {"background_model": "vendor/small"})
    real = cron.set_model
    cron.set_model = lambda job_id, model, provider: False if job_id == "job-feed-pulse" else real(job_id, model, provider)
    bgmodel.tick(k, T0)
    check("only accepted jobs are recorded as set", "job-feed-pulse" not in meta(k)["set"] and len(meta(k)["set"]) == 5
          and meta(k)["failed"] == ["feed-pulse"] and cron.model("feed-pulse") == [None, None], meta(k))
    # invalid preferences: nothing happens
    k, cron, clock = world(base, "invalid", {"background_model": "has space"})
    check("invalid metadata leaves every job alone", bgmodel.tick(k, T0) == {"applied": 0} and cron.calls == [] and meta(k) is None)


def health(base):
    k, cron, clock = world(base, "health", {"background_model": "vendor/small"})
    check("no item while the setting is off", invariants.background_model(k.store, T0) == [])
    bgmodel.tick(k, T0)

    def finish(job, state, at, n):
        for i in range(n):
            e = runs.start(k, job, job_id=f"j-{job}", execution_id=f"{job}-{at}-{i}-{state}", now=at)
            common.patch(k.store, e["id"], state, expect=("running",), reason="test", now=at + 5)

    finish("patrol", "ok", T0 - 3 * D, 6)
    finish("patrol", "ok", T0 + H, 1)
    finish("patrol", "failed", T0 + H, 1)
    now = T0 + 2 * H
    item = invariants.background_model(k.store, now)[0]
    check("a few runs after the change is not yet a problem", item["level"] == "ok", item)
    finish("feed", "failed", T0 + H, 2)
    finish("nightly", "failed", T0 + H, 5)  # a quality job does not count
    item = invariants.background_model(k.store, now)[0]
    check("routine runs mostly failing after, but not before, is low with the plain fix",
          item["level"] == "low" and "3/" in item["value"] + item["detail"] and "Clear the background model in Settings" in item["fix"], item)
    check("the item is in the Health list", invariants.background_model in invariants.STORE_CHECKS)
    k2, cron2, _ = world(base, "health2", {"background_model": "vendor/small"})
    bgmodel.tick(k2, T0)
    for i in range(6):
        for state in ("failed", "ok"):
            e = runs.start(k2, "patrol", job_id="j", execution_id=f"b{i}{state}", now=T0 - 2 * D + i)
            common.patch(k2.store, e["id"], state, expect=("running",), reason="test", now=T0 - 2 * D + i + 5)
    for i in range(4):
        e = runs.start(k2, "intake", job_id="j", execution_id=f"a{i}", now=T0 + H + i)
        common.patch(k2.store, e["id"], "failed" if i < 2 else "ok", expect=("running",), reason="test", now=T0 + H + i + 5)
    check("a job that already failed half the time before is not blamed on the model",
          invariants.background_model(k2.store, T0 + 2 * H)[0]["level"] == "ok")
    k3, cron3, _ = world(base, "health3", {"background_model": "vendor/small"})
    cron3.jobs["feed-pulse"].update(model="user/own")
    bgmodel.tick(k3, T0)
    item = invariants.background_model(k3.store, T0 + H)[0]
    check("a hand-set model is reported as information only", item["level"] == "ok" and "set by hand" in item["detail"], item)


def old_file(base):
    k, cron, clock = world(base, "old")  # a file with no background keys
    snap = preferences.snapshot(k.home)
    check("an old preferences file validates and reads null", snap["valid"] and common.preferences(k.home)["background_model"] is None)
    check("with no keys nothing is called, written or reported", bgmodel.tick(k, T0) == {"applied": 0} and cron.calls == [] and meta(k) is None
          and invariants.background_model(k.store, T0) == [])
    k, cron, clock = world(base, "absent", write=False)  # no preferences file at all
    check("a missing preferences file behaves the same", bgmodel.tick(k, T0) == {"applied": 0} and cron.calls == [])
    check("surface and interface list it", "background_model" in (ROOT / "skills/companion/references/interface.md").read_text(encoding="utf-8"))


def review_fixes(base):
    # 1: the pin Muse last set is for another model than the one wanted now: the unset job gets the new one
    k, cron, clock = world(base, "stale", {"background_model": "vendor/small"})
    bgmodel.tick(k, T0)
    cron.jobs["memory-upkeep"].update(model=None)
    setp(k, background_model="vendor/new")
    bgmodel.tick(k, T0 + 60)
    check("an unset job whose last pin was another model is not read as cleared", cron.model("memory-upkeep") == ["vendor/new", None]
          and meta(k)["cleared"] == [], meta(k))
    # 2: an unreadable host changes nothing and Health says so; absent jobs are not an error
    k, cron, clock = world(base, "read", {"background_model": "vendor/small"})
    cron.jobs["feed-pulse"].update(model="user/own")
    bgmodel.tick(k, T0)
    before = meta(k)
    cron.unreadable = True
    cron.calls.clear()
    bgmodel.tick(k, T0 + 60)
    after = meta(k)
    check("a failed job read changes no job, keeps hand and set, and records failed read",
          cron.calls == [] and after["hand"] == before["hand"] == ["job-feed-pulse"] and after["set"] == before["set"] and after["failed"] == ["read"], after)
    item = invariants.background_model(k.store, T0 + H)[0]
    check("Health shows the read failure as low", item["level"] == "low" and "could not be read" in item["detail"] and "set on read" not in item["detail"], item)
    cron.unreadable = False
    bgmodel.tick(k, T0 + 120)
    check("the next readable tick clears it", meta(k)["failed"] == [] and meta(k)["hand"] == ["job-feed-pulse"], meta(k))
    k, cron, clock = world(base, "read-first", {"background_model": "vendor/small"})
    cron.unreadable = True
    bgmodel.tick(k, T0)
    check("a first tick on an unreadable host records only the failure", cron.calls == [] and meta(k)["failed"] == ["read"] and meta(k)["set"] == {}, meta(k))
    # 3: a pin whose job is gone is dropped
    k, cron, clock = world(base, "gone", {"background_model": "vendor/small"})
    bgmodel.tick(k, T0)
    del cron.jobs["daily-checkin"]
    bgmodel.tick(k, T0 + 60)
    check("a deleted job leaves the set record", "job-daily-checkin" not in meta(k)["set"] and len(meta(k)["set"]) == 5, meta(k))
    # 4: no "None:" when the model is null (releasing failed with the preference off)
    k, cron, clock = world(base, "nonemodel", {"background_model": "vendor/small"})
    bgmodel.tick(k, T0)
    setp(k, background_model=None)
    cron.fail = True  # releasing the jobs fails: the record stays, with no model in it
    bgmodel.tick(k, T0 + 60)
    detail = invariants.background_model(k.store, T0 + H)[0]["detail"]
    check("Health detail never prints None", "None" not in detail and detail.startswith("background model:"), detail)


def native(base):
    try:
        import cron.jobs  # noqa: F401
    except ImportError:
        print("NATIVE SKIP hermes-agent not importable (set PYTHONPATH to hermes-agent)")
        return
    home = base / "native" / "profile"
    (home / "workspace").mkdir(parents=True)
    (home / "config.yaml").write_text("timezone: UTC\nplugins:\n  enabled: [hermes-muse]\n")
    os.environ.pop("HERMES_IGNORE_USER_CONFIG", None)
    os.environ["HERMES_HOME"] = str(home)
    from hermes_muse.host import HostAdapter, profile_scope
    host = HostAdapter(home)
    entry = base / "native" / "entry.py"
    entry.write_text("print('{}')\n")
    job = host.cron.ensure("proactive-watch", schedule="every 30m", entry=entry, prompt="Patrol.")
    check("NATIVE set_model pins an owned job", host.cron.set_model(job["id"], "vendor/small", "openrouter") is True
          and (host.cron.jobs()[job["id"]].get("model"), host.cron.jobs()[job["id"]].get("provider")) == ("vendor/small", "openrouter"), host.cron.jobs()[job["id"]])
    refreshed = host.cron.ensure("proactive-watch", schedule="every 30m", entry=entry, prompt="Patrol v2.")
    check("NATIVE a refresh (install or upgrade) keeps the pinned model", refreshed["id"] == job["id"] and refreshed.get("model") == "vendor/small"
          and refreshed.get("provider") == "openrouter" and refreshed["prompt"] == "Patrol v2.", refreshed)
    check("NATIVE None, None releases the job to the main model", host.cron.set_model(job["id"], None, None) is True
          and not host.cron.jobs()[job["id"]].get("model") and not host.cron.jobs()[job["id"]].get("provider"))
    from cron.jobs import create_job, get_job, remove_job
    with profile_scope(home):
        user_job = create_job(prompt="User job", schedule="0 12 * * *", name="user-keep", deliver="local")
    check("NATIVE a job Muse does not own is refused and untouched", host.cron.set_model(user_job["id"], "vendor/small", None) is False
          and not get_job(user_job["id"]).get("model") and host.cron.set_model("no-such-job", "m", None) is False)
    with profile_scope(home):
        remove_job(user_job["id"])
    kernel = Kernel(home)
    (home / "muse").mkdir(exist_ok=True)
    (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {"background_model": "vendor/small"} -->\n', encoding="utf-8")
    bgmodel.tick(kernel, T0)
    check("NATIVE the tick step pins the real job and records it", host.cron.job("proactive-watch")["model"] == "vendor/small"
          and meta(kernel)["set"] == {job["id"]: ["vendor/small", None]}, meta(kernel))
    (home / "muse" / "PROACTIVE_PREFERENCES.md").write_text('<!-- hermes-muse {} -->\n', encoding="utf-8")
    bgmodel.tick(kernel, T0 + 60)
    check("NATIVE clearing releases it", not host.cron.job("proactive-watch").get("model") and meta(kernel) is None)


def main():
    with tempfile.TemporaryDirectory(prefix="muse-bgmodel-") as temporary:
        base = Path(temporary).resolve()
        for part in (validation, applying, hand_set, failures, health, review_fixes, old_file, native):
            part(base)
    print(f"RESULT {'FAIL ' + ','.join(FAILED) if FAILED else 'PASS'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
