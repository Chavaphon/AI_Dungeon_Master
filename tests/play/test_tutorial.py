"""The tutorial (WBS 13.9, #259): `tut01_first_steps` is a valid scenario that
exercises inventory, quest and relationship changes, is in no experiment
manifest and is listed first in the picker; its tips live outside the scenario,
follow the player's progress, match the scripted inputs and use no jargon.

Run: pytest tests/play/test_tutorial.py -v
"""

import json
from pathlib import Path

import pytest

from adm.engine.replay import replay_script
from adm.engine.scenario import initial_state, load_scenario
from adm.engine.state import GameState
from adm.play import picker
from adm.play.tutorial import TITLE, TRY, TUT01, TUTORIALS, Progress, tip
from adm.play.vocabulary import JARGON

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "scenarios" / "tut01_first_steps.json"
TUT = load_scenario(PATH)
S01 = load_scenario(ROOT / "scenarios" / "s01_cellar.json")
# A seed at which every scripted input is accepted and the rat is knocked out
# by the scripted attack and Fire Bolt, so the scripted session meets every step.
SEED = 4


def _steps_text() -> list[str]:
    steps = [*TUT01.steps, TUT01.fight]
    return [s.why for s in steps] + [t for s in steps for t in s.tries] + [TUT01.finished]


def _tip(state: GameState, played: int, started: int) -> str | None:
    return tip(TUT.scenario_id, Progress(state, played, started))


def _heading(text: str | None) -> str:
    assert text is not None
    return text.splitlines()[0]


def test_the_tutorial_is_a_valid_scenario_with_the_tut_prefix() -> None:
    assert TUT.scenario_id == "tut01_first_steps" == PATH.stem
    assert TUT.scenario_id in TUTORIALS


def test_the_tutorial_is_in_no_experiment_manifest() -> None:
    for path in (ROOT / "experiments").glob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert TUT.scenario_id not in text, path.name


def test_the_tips_are_not_in_the_scenario() -> None:
    raw = json.loads(PATH.read_text(encoding="utf-8"))
    assert TRY not in json.dumps(raw)


@pytest.mark.parametrize("seed", [1, 2, 3, 2001])
def test_the_tutorial_changes_inventory_a_quest_and_a_relationship(seed: int) -> None:
    """CLAUDE.md section 12: at least two of the three; the tutorial has all three."""
    final = replay_script(TUT, seed)[-1].state
    assert final["inventory"]["pc_wren"].get("item_lantern") == 1
    assert final["quests"]["quest_rat_in_the_storeroom"]["state"] == "completed"
    assert final["npc_relationships"]["npc_tamsin"]["stance"] == "allied"


def test_the_player_starts_hurt_so_cure_wounds_heals() -> None:
    wren = initial_state(TUT, SEED).combatants["pc_wren"]
    assert 0 < wren.current_hp < wren.max_hp and wren.spell_slots_1


def test_the_picker_lists_the_tutorial_first_and_marked_start_here() -> None:
    rows = picker.choices()
    assert rows[0].scenario_id == TUT.scenario_id and rows[0].tutorial


def test_every_tip_is_a_scripted_input() -> None:
    """The phrases the tips suggest are ones the scripted replay plays."""
    scripted = {i.text for i in TUT.scripted_inputs}
    tries = {t for s in [*TUT01.steps, TUT01.fight] for t in s.tries}
    assert tries <= scripted


def test_the_tips_use_no_jargon() -> None:
    for text in _steps_text():
        assert not JARGON.findall(text), text


def test_the_tips_follow_a_scripted_session_step_by_step() -> None:
    """Before each scripted input, the tip for the state on screen."""
    state = initial_state(TUT, SEED)
    played = started = 0
    headings = [_heading(_tip(state, played, started))]
    for turn in replay_script(TUT, SEED):
        assert turn.validation["ok"], turn.player_input
        state = GameState.from_dict(turn.state)
        played += 1
        started += any(s["step"] == "encounter_start" for s in turn.engine_steps)
        text = _tip(state, played, started)
        headings.append(text.splitlines()[0] if text else "")
    n = len(TUT01.steps)
    step = [f"{TITLE}, step {k} of {n}" for k in range(1, n + 1)]
    fight = f"{TITLE}: the fight"
    assert headings[:5] == [*step[:4], fight]
    assert headings[headings.index(step[4]) :] == [*step[4:], *[headings[-1]] * 2]
    assert headings[-1].startswith(f"{TITLE}: You have finished")


def test_a_failed_turn_shows_the_same_tip_again() -> None:
    state = initial_state(TUT, SEED)
    first = _tip(state, 1, 0)
    assert first == _tip(state, 1, 0)
    assert _heading(first) == f"{TITLE}, step 2 of {len(TUT01.steps)}"


def test_the_fight_tip_shows_whenever_a_fight_is_on() -> None:
    fighting = next(
        GameState.from_dict(t.state)
        for t in replay_script(TUT, SEED)
        if t.state["encounter_active"]
    )
    for played in (0, 3, 9):
        text = _tip(fighting, played, 1)
        assert _heading(text) == f"{TITLE}: the fight"
        assert "Keep playing" in text


def test_a_knocked_out_player_gets_no_tip() -> None:
    state = initial_state(TUT, SEED)
    wren = state.combatants["pc_wren"]
    state.combatants["pc_wren"] = wren.model_copy(update={"current_hp": 0, "status": "unconscious"})
    assert _tip(state, 4, 1) is None


def test_other_scenarios_have_no_tips() -> None:
    assert tip(S01.scenario_id, Progress(initial_state(S01, SEED), 0, 0)) is None
