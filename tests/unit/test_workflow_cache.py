"""Lock the redeem-state cache contract in the daily workflow.

A fixed restore key exact-hits the first cache entry ever saved under it,
shadowing every newer per-run save reached through ``restore-keys`` — the
remembered redeem outcomes then never advance. The restore key must stay
unique per run with a branch-scoped prefix fallback so the newest save
wins, and the explicit save step must stay the only saver.
"""

from pathlib import Path

WORKFLOW = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "daily-check-in.yml"
)

UNIQUE_KEY = "key: redeem-state-v1-${{ github.ref_name }}-${{ github.run_id }}"
BRANCH_PREFIX = "redeem-state-v1-${{ github.ref_name }}-"


def _lines() -> list[str]:
    return [line.strip() for line in WORKFLOW.read_text(encoding="utf-8").splitlines()]


class TestRedeemStateCache:
    def test_restore_never_exact_hits_a_stale_entry(self):
        lines = _lines()
        # Restore and save share the per-run unique key template.
        assert lines.count(UNIQUE_KEY) == 2
        # Prefix fallback is branch-scoped and requires the trailing
        # separator, so a legacy fixed entry (redeem-state-v1-<branch>)
        # can never match it either.
        assert BRANCH_PREFIX in lines
        assert "key: redeem-state-v1-${{ github.ref_name }}" not in lines
        assert "redeem-state-v1-" not in lines

    def test_explicit_save_step_is_the_only_saver(self):
        lines = _lines()
        # Version is Dependabot's business; the split restore/save
        # shape is the contract.
        assert any(line.startswith("uses: actions/cache/restore@") for line in lines)
        assert any(line.startswith("uses: actions/cache/save@") for line in lines)
        # The combined action would also save post-job under the same
        # per-run key, racing the explicit save step.
        assert not any(line.startswith("uses: actions/cache@") for line in lines)
