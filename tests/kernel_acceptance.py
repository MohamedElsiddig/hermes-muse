"""WP4 acceptance: kernel business on synthetic homes (design 2.1, 2.4, 2.5, 2.7, 2.9; 7.3 A3, A5, A10).

Part 1 drives the kernel through a recording fake host (no Hermes needed); `run_deliver` stands in for one
muse-deliver run. Part 2, when Hermes is importable, runs Intake and Notifier through the real HostAdapter on a
temporary Hermes home; it creates jobs in that home only and never runs them. No real user data, no live channel.
The parts live in tests/kernel/*.py (shared helpers in tests/kernel/_common.py); this file is the runner and keeps the names other tests import.
Usage: PYTHONPATH=<hermes-agent> <hermes venv python> tests/kernel_acceptance.py [part ...]   (no argument: every part, then A3/A10 and native)
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("HERMES_MUSE_TEST_FAST_DB", "1")  # Store synchronous=OFF for tests only; set it to 0 to run with production durability
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel._common import *  # noqa: E402,F401,F403  (re-exported: other acceptance scripts import these names from here)
from kernel.store import part_growth, part_speed, part_store_concurrency  # noqa: E402
from kernel.sources import part_source_backoff, part_source_coverage  # noqa: E402
from kernel.intake import part_drain, part_feed, part_findings, part_intake, part_intake_drain, part_journal, part_proposal_turn, part_proposals, part_reviews, part_upkeep, part_upkeep_areas, part_views  # noqa: E402
from kernel.notices import part_candidates, part_cooldowns, part_f4, part_k5, part_notifier, part_pacing, part_quieting, part_retry, part_t17, part_why, part_why_not  # noqa: E402
from kernel.goals import part_assignments, part_followups, part_goals, part_opportunities, part_patrol_trim, part_research, part_research_job, part_review  # noqa: E402
from kernel.ponder import part_ponder, part_ponder_times  # noqa: E402
from kernel.commitments import part_annual_dates, part_brief, part_commitment, part_loops, part_preferences, part_suggestions, part_timed_reminders, part_v097_minutes  # noqa: E402
from kernel.people_claims import part_claims, part_claims_review, part_guard_people, part_people, part_people_private, part_provenance, part_provenance_review, part_w1_review, part_w2_together  # noqa: E402
from kernel.delivery import part_artifacts, part_cards, part_cards_gates, part_editions, part_editions_off, part_editor, part_funnel, part_funnel_review, part_lookback, part_ops, part_recheck, part_ui, part_usage  # noqa: E402
from kernel.detectors import part_detectors, part_ingest  # noqa: E402
from kernel.fence import part_fence, part_fence_switch, part_v09_fence_hq  # noqa: E402
from kernel.checkins import part_checkins, part_companion, part_deck, part_privacy, part_v081_prepare, part_v08_reminders_data, part_v092_prep, part_v093_timed, part_v09_interactive  # noqa: E402
from kernel.v07 import part_v07_button_entries, part_v07_buttons, part_v07_drafts, part_v07_meetings, part_v07_replies, part_v07_runway, part_v07_scaffold, part_v07_together  # noqa: E402
from kernel.v098_scaffold import part_v098_scaffold  # noqa: E402
from kernel.v098_followups import part_v098_followups  # noqa: E402
from kernel.v098_refs import part_v098_forgets, part_v098_reads, part_v098_refs  # noqa: E402
from kernel.dated import part_v098_dated  # noqa: E402
from kernel.why_plain import part_why_plain  # noqa: E402
from kernel.touch_reviews import part_v098_reviews, part_v098_touch  # noqa: E402
from kernel.spaced import part_v098_spaced  # noqa: E402
from kernel.v099_briefing import part_v099_briefing  # noqa: E402
from kernel.v099_guard import part_calendar_guard  # noqa: E402
from kernel.checks import part_checks  # noqa: E402
from kernel.due_soon import part_due_soon  # noqa: E402
from kernel.weekly_plan import part_v099_weekly  # noqa: E402
from kernel.subscriptions_fixes import part_subscription_fixes  # noqa: E402
from kernel.subscriptions import part_subscription_discovery, part_subscription_discovery_e2e, part_subscription_pickup, part_subscriptions, part_subscriptions_more  # noqa: E402
from kernel.calendar import part_calendar  # noqa: E402
from kernel.final import a3_a10, part_native  # noqa: E402

PARTS = (
    ("store_concurrency", part_store_concurrency), ("source_coverage", part_source_coverage), ("source_backoff", part_source_backoff), ("intake",
    part_intake), ("notifier", part_notifier), ("goals", part_goals), ("research", part_research), ("research_job", part_research_job), ("drain",
    part_drain), ("intake_drain", part_intake_drain), ("reviews", part_reviews), ("proposals", part_proposals), ("proposal_turn", part_proposal_turn), ("feed", part_feed), ("upkeep",
    part_upkeep), ("assignments", part_assignments), ("review", part_review), ("findings", part_findings), ("followups", part_followups), ("ponder",
    part_ponder), ("ponder_times", part_ponder_times), ("patrol_trim", part_patrol_trim), ("retry", part_retry), ("why", part_why), ("f4", part_f4),
    ("views", part_views), ("journal", part_journal), ("suggestions", part_suggestions), ("commitment", part_commitment), ("why_not", part_why_not),
    ("annual_date", part_annual_dates), ("k5", part_k5), ("brief", part_brief), ("preferences", part_preferences), ("quieting", part_quieting),
    ("opportunities", part_opportunities), ("t17", part_t17), ("candidates", part_candidates), ("pacing", part_pacing), ("people", part_people),
    ("people_private", part_people_private), ("claims", part_claims), ("claims_review", part_claims_review), ("provenance", part_provenance),
    ("provenance_review", part_provenance_review), ("cooldowns", part_cooldowns), ("recheck", part_recheck), ("usage", part_usage), ("artifacts",
    part_artifacts), ("w1_review", part_w1_review), ("editions", part_editions), ("editions_off", part_editions_off), ("editor", part_editor),
    ("lookback", part_lookback), ("ui", part_ui), ("cards", part_cards), ("cards_gates", part_cards_gates), ("funnel", part_funnel), ("funnel_review",
    part_funnel_review), ("guard_people", part_guard_people), ("w2_together", part_w2_together), ("upkeep_areas", part_upkeep_areas), ("detectors",
    part_detectors), ("ingest", part_ingest), ("fence", part_fence), ("fence_switch", part_fence_switch), ("loops", part_loops), ("checkins",
    part_checkins), ("deck", part_deck), ("companion", part_companion), ("timed_reminders", part_timed_reminders), ("ops", part_ops), ("speed",
    part_speed), ("growth", part_growth), ("privacy", part_privacy), ("v07_scaffold", part_v07_scaffold), ("v07_runway", part_v07_runway),
    ("v07_meetings", part_v07_meetings), ("v07_replies", part_v07_replies), ("v07_drafts", part_v07_drafts), ("v07_buttons", part_v07_buttons),
    ("v07_button_entries", part_v07_button_entries), ("v07_together", part_v07_together), ("v08_reminders_data", part_v08_reminders_data),
    ("v081_prepare", part_v081_prepare), ("v09_interactive", part_v09_interactive), ("v092_prep", part_v092_prep), ("v093_timed", part_v093_timed),
    ("v09_fence_hq", part_v09_fence_hq), ("v097_minutes", part_v097_minutes), ("v098_scaffold", part_v098_scaffold), ("v098_followups", part_v098_followups), ("v098_refs", part_v098_refs), ("v098_forgets", part_v098_forgets), ("v098_reads", part_v098_reads), ("v098_dated", part_v098_dated), ("why_plain", part_why_plain), ("v098_touch", part_v098_touch), ("v098_reviews", part_v098_reviews), ("v098_spaced", part_v098_spaced), ("v099_briefing", part_v099_briefing), ("v099_weekly", part_v099_weekly), ("subscriptions", part_subscriptions), ("subscription_pickup", part_subscription_pickup), ("subscriptions_more", part_subscriptions_more), ("subscription_fixes", part_subscription_fixes), ("subscription_discovery", part_subscription_discovery), ("subscription_discovery_e2e", part_subscription_discovery_e2e), ("calendar_guard", part_calendar_guard), ("calendar", part_calendar), ("checks", part_checks), ("due_soon", part_due_soon)
)


from kernel.discovery_review import part_subscription_discovery_review  # noqa: E402
PARTS = (*PARTS, ("subscription_discovery_review", part_subscription_discovery_review))
from kernel.routes import part_routes  # noqa: E402
PARTS = (*PARTS, ("routes", part_routes))
from kernel.v0115 import part_v0115  # noqa: E402
PARTS = (*PARTS, ("v0115", part_v0115))
from kernel.v0116 import part_v0116  # noqa: E402
PARTS = (*PARTS, ("v0116", part_v0116))
from kernel.v0117 import part_v0117  # noqa: E402
PARTS = (*PARTS, ("v0117", part_v0117))
from kernel.v0118 import part_v0118  # noqa: E402
PARTS = (*PARTS, ("v0118", part_v0118))
from kernel.v0119 import part_v0119  # noqa: E402
PARTS = (*PARTS, ("v0119", part_v0119))
from kernel.v0120 import part_v0120  # noqa: E402
PARTS = (*PARTS, ("v0120", part_v0120))
from kernel.v0121 import part_v0121  # noqa: E402
PARTS = (*PARTS, ("v0121", part_v0121))
from kernel.v0122 import part_v0122  # noqa: E402
PARTS = (*PARTS, ("v0122", part_v0122))
from kernel.v0123 import part_v0123  # noqa: E402
PARTS = (*PARTS, ("v0123", part_v0123))
from kernel.v0124 import part_v0124  # noqa: E402
PARTS = (*PARTS, ("v0124", part_v0124))
from kernel.v0125 import part_v0125  # noqa: E402
PARTS = (*PARTS, ("v0125", part_v0125))
from kernel.v0126 import part_v0126  # noqa: E402
PARTS = (*PARTS, ("v0126", part_v0126))
from kernel.v0127 import part_v0127  # noqa: E402
PARTS = (*PARTS, ("v0127", part_v0127))
from kernel.v0128 import part_v0128  # noqa: E402
PARTS = (*PARTS, ("v0128", part_v0128))
from kernel.v0129 import part_v0129  # noqa: E402
PARTS = (*PARTS, ("v0129", part_v0129))
from kernel.v0133 import part_v0133_chat, part_v0133_screenshot  # noqa: E402
PARTS = (*PARTS, ("v0133_chat", part_v0133_chat), ("v0133_screenshot", part_v0133_screenshot))
from kernel.v0136 import part_v0136_ratings  # noqa: E402
PARTS = (*PARTS, ("v0136_ratings", part_v0136_ratings))
from kernel.v0137 import part_v0137_taps  # noqa: E402
PARTS = (*PARTS, ("v0137_taps", part_v0137_taps))
from kernel.v0144_fixes import part_v0144_fixes  # noqa: E402
PARTS = (*PARTS, ("v0144_fixes", part_v0144_fixes))
from kernel.v0138 import part_v0138_taps  # noqa: E402
PARTS = (*PARTS, ("v0138_taps", part_v0138_taps))
from kernel.v0139 import part_v0139_commitments_line  # noqa: E402
PARTS = (*PARTS, ("v0139_commitments_line", part_v0139_commitments_line))
from kernel.appended_sections import part_appended_sections  # noqa: E402
PARTS = (*PARTS, ("appended_sections", part_appended_sections))
from kernel.v0141 import part_v0141_buttons, part_v0141_promises, part_v0141_recap  # noqa: E402
PARTS = (*PARTS, ("v0141_buttons", part_v0141_buttons), ("v0141_promises", part_v0141_promises), ("v0141_recap", part_v0141_recap))
from kernel.v0141_native import part_v0141_native, part_v0141_native_race  # noqa: E402
PARTS = (*PARTS, ("v0141_native", part_v0141_native), ("v0141_native_race", part_v0141_native_race))

from kernel.v0141_subs import part_v0141_logos, part_v0141_price  # noqa: E402
PARTS = (*PARTS, ("v0141_logos", part_v0141_logos), ("v0141_price", part_v0141_price))
from kernel.v0141_meetings import part_v0141_meetings  # noqa: E402
PARTS = (*PARTS, ("v0141_meetings", part_v0141_meetings))
from kernel.v0142 import part_v0142  # noqa: E402
PARTS = (*PARTS, ("v0142", part_v0142))
from kernel.v0142_locale import part_v0142_locale  # noqa: E402
PARTS = (*PARTS, ("v0142_locale", part_v0142_locale))
from kernel.reliability import part_reliability  # noqa: E402
PARTS = (*PARTS, ("reliability", part_reliability))
from kernel.intake import part_requeue  # noqa: E402
PARTS = (*PARTS, ("requeue", part_requeue))
from kernel.reliability import part_reliability_review  # noqa: E402
PARTS = (*PARTS, ("reliability_review", part_reliability_review))


def main(only=()):
    unknown = [n for n in only if n not in dict(PARTS)]
    if unknown:
        print(f"unknown part {unknown}; choose from: {', '.join(n for n, _ in PARTS)}")
        return 2
    with tempfile.TemporaryDirectory(prefix="muse-kernel-") as temporary:
        base = Path(temporary).resolve()
        kernels = []
        for name, part in PARTS:
            if only and name not in only:
                continue
            (base / name).mkdir()
            result = part(base / name)
            kernels.append(result[0] if isinstance(result, tuple) else result)
        if not only:
            a3_a10(kernels)
            part_native(base)
    print(f"RESULT {'FAIL ' + ','.join(FAILED) if FAILED else 'PASS'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
