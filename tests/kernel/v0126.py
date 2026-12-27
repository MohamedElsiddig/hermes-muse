"""Kernel acceptance part: 1.0.26 (style matching: the user's length and script from their own captured messages, fed to the model as one
sentence; nothing stored). Synthetic messages; every time is relative to the pinned test clock T0."""
from kernel._common import *  # noqa: E402,F401,F403


def part_v0126(base):
    from hermes_muse.kernel import companion, style

    clock = [T0]
    host = FakeHost(lambda: clock[0])
    n = [0]

    def world(texts):
        n[0] += 1
        clock[0] = T0
        (base / f"w{n[0]}").mkdir()
        host.rows = []
        k = Kernel(make_home(base / f"w{n[0]}"), adapter=host, clock=lambda: clock[0])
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
