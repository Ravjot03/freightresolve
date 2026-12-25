"""PRD 17.1, guarded send: every scenario, real process deaths."""

import pytest

from eval.crashtest import SCENARIOS, run_matrix


@pytest.mark.parametrize("scenario", [s.id for s in SCENARIOS])
def test_guarded_send(scenario, tmp_path):
    [result] = run_matrix(tmp_path, only={scenario})
    assert result["passed"], result


def test_the_harness_can_see_a_double_send(tmp_path):
    """If the unguarded baseline passed too, the matrix would prove nothing."""
    [result] = run_matrix(tmp_path, only={"F02"}, repeats=1, guarded=False)
    assert result["outcomes"] == {"TWICE": 1}
