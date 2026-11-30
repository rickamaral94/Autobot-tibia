import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autobot.config.loader import load_bundle  # noqa: E402
from autobot.sim.harness import DEFAULT_PROFILE, SimHarness  # noqa: E402
from autobot.sim.scenario import default_scenario  # noqa: E402

_BASE = load_bundle(DEFAULT_PROFILE)


def make_harness(profile_mut=None, scenario_mut=None, seed=1, observe=False, start=True):
    bundle = copy.deepcopy(_BASE)
    if profile_mut:
        profile_mut(bundle.profile, bundle.server)
    sc = default_scenario()
    if scenario_mut:
        scenario_mut(sc)
    h = SimHarness(bundle=bundle, scenario=sc, seed=seed, observe=observe)
    if start:
        h.start()
    return h


def run_until_state(h, state, max_s=300):
    h.run(max_s, until=lambda x: x.ctrl.state.value == state)
    return h.ctrl.state.value == state


@pytest.fixture
def harness():
    return make_harness
