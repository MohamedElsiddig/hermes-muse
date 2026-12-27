"""Kernel acceptance part: 1.0.26 (style matching: the user's length and script from their own captured messages, fed to the model as one
sentence; nothing stored). Synthetic messages; every time is relative to the pinned test clock T0."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0126(base):
    from hermes_muse.kernel import companion, style

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    n = [0]

    def world(texts, prefs=None):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host.rows = []
        k = Kernel(make_home(base / f"w{n[0]}", prefs), adapter=host, clock=lambda: clock[0])
        for i, text in enumerate(texts):
            host.add("chat", "user", text, T0 - (i + 1) * H)
        k.store.set_meta("intake_since", T0 - 40 * D)
        intake.capture(k, T0)
        return k

    short = ["see you at five", "call me later today", "ok sounds good thanks"] * 4
    arabic = ["مرحبا كيف حالك اليوم", "ذكرني بالاجتماع غدا صباحا", "شكرا جزيلا لك"] * 4
    mixed = [*["مرحبا كيف حالك اليوم يا صديقي"] * 6, *["hello how are you doing today my friend"] * 6]
    long_en = [" ".join(["word"] * 50)] * 12

    k = world(short)
    like = style.hint(k, T0)
    check("1.0.26 style: a short writer in Latin script gets a length hint and no language claim",
          like and "keep it short (they write ~4 words)" in like and "reply in" not in like, like)
    k = world(arabic)
    like = style.hint(k, T0)
    check("1.0.26 style: mostly Arabic script gets reply-in-Arabic and a short hint, in one short sentence",
          like and "reply in Arabic script (they write mostly in Arabic)" in like and "keep it short" in like and len(like) < 160, like)
    k = world(mixed)
    like = style.hint(k, T0)
    check("1.0.26 style: two scripts each over a fifth claim no language", like is None or "reply in" not in like, like)
    k = world(long_en)
    like = style.hint(k, T0)
    check("1.0.26 style: long writers hear that fuller answers are fine; Latin claims no language",
          like and "fuller answers are fine (they write ~50 words)" in like and "reply in" not in like, like)
    k = world([" ".join(["word"] * 20)] * 12)
    check("1.0.26 style: a middling length in Latin script says nothing", style.hint(k, T0) is None, style.hint(k, T0))

    # -- only the user's own words; CJK length ------------------------------------------------------------------------
    email = "\n".join(["Dear team, please find the quarterly numbers attached and review them before the meeting on Monday morning."] * 8)
    pasted = [f"{a}\n---------- Forwarded message ---------\nFrom: Bob\nSent: Monday\n{email}" for a in arabic[:2]]
    k = world([*arabic[:10], *pasted])
    like = style.hint(k, T0)
    check("1.0.26 own words: a forwarded English email after the user's Arabic line changes neither the script nor the length",
          like and "reply in Arabic script" in like and "keep it short (they write ~4 words)" in like, like)
    noisy = ["مرحبا كيف حالك\nhttps://example.com/a/very/long/path/that/goes/on [REDACTED] [REDACTED]\n    def f(x): return x;\n```\nlong english code block here more words\n```"] * 12
    k = world(noisy)
    like = style.hint(k, T0)
    check("1.0.26 own words: links, redaction marks, indented lines and code fences are not the user's words",
          like and "reply in Arabic script" in like and "~3 words" in like, like)
    k = world(["see you at five", "call me later", "ok thanks a lot"] * 3 + ["我们明天下午三点见面好吗"] * 3)
    check("1.0.26 CJK: a fifth of the messages in CJK means no length claim (and Latin claims no language)", style.hint(k, T0) is None, style.hint(k, T0))
    k = world(["我们明天下午三点见面好吗"] * 12)
    like = style.hint(k, T0)
    check("1.0.26 CJK: mostly CJK names the script and judges no length", like and "Chinese, Japanese or Korean" in like and "words" not in like, like)

    # -- packets carry it; thin data changes nothing -------------------------------------------------------------------
    k = world(arabic)
    ctx = k.build_packet("patrol")["context"]
    check("1.0.26 packet: a patrol packet carries context.write_like; an intake packet does not",
          ctx.get("write_like") == style.hint(k, T0) and "write_like" not in k.build_packet("intake").get("context", {}), ctx.get("write_like"))
    check("1.0.26 packet: write_like is limited to the jobs that write for the user",
          packets.WRITES == {"patrol", "checkin", "ponder", "feed"}, sorted(packets.WRITES))
    k = world(arabic[:9])
    check("1.0.26 regression: nine messages give no hint and the patrol context has no write_like field",
          style.hint(k, T0) is None and "write_like" not in k.build_packet("patrol")["context"], None)
    k = world([])
    check("1.0.26 regression: no messages give no hint, no field and no chat line",
          style.hint(k, T0) is None and "write_like" not in k.build_packet("patrol")["context"]
          and not any(l.startswith("[Muse style]") for l in companion.lines(k, "hello there", [], T0, [])), None)

    # -- the chat line -------------------------------------------------------------------------------------------------
    k = world(arabic)
    out = companion.lines(k, "hello there", [], T0, [])
    check("1.0.26 chat: the user's turn gets one [Muse style] line within the budget; a blank message and a full budget get none",
          [l for l in out if l.startswith("[Muse style]")] == [f"[Muse style] {style.hint(k, T0)}"]
          and not companion.lines(k, "  ", [], T0, []) and not companion.lines(k, "hi", [], T0, ["x" * companion.BUDGET]), out)
    k = world(arabic, {"proactive": False})
    check("1.0.26 chat: the style line does not depend on `proactive` (it is not proactive output)",
          any(l.startswith("[Muse style]") for l in companion.lines(k, "hello there", [], T0, [])), None)

    # -- forget and reset ----------------------------------------------------------------------------------------------
    k = world(arabic)
    sigs = k.store.query("signal")
    records.forget(k, sigs[0], now=T0)
    records.forget(k, sigs[1], now=T0)
    check("1.0.26 forget: a forgotten message leaves the statistics at once (ten left still count)",
          style.hint(k, T0) is not None, None)
    records.forget(k, sigs[2], now=T0)
    check("1.0.26 forget: with nine left there is no hint", style.hint(k, T0) is None, None)
    k = world(arabic)
    records.reset_learning(k)
    check("1.0.26 reset_learning: stops counting what was said before it", style.hint(k, T0 + 1) is None, None)
    check("1.0.26 privacy: nothing is stored in meta and the hint holds no message text",
          k.store.meta("style") is None and all(w not in (style.hint(world(arabic), T0) or "") for w in ("مرحبا", "شكرا")), None)
    return k
