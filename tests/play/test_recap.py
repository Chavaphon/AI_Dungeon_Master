"""The end-of-scenario recap (WBS 13.10, #260): the outcome, quests finished or
failed, items gained and lost, turns played and the seed, read from the audit
records and the final state; and when the scenario counts as over.

The recorded sessions are condition D runs of every scenario's script whose
fake model proposes each input's expected call, so their state diffs are the
engine's own.

Run: pytest tests/play/test_recap.py -v
"""

import io
import json
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from adm.engine.audit import read_log
from adm.engine.scenario import Scenario, initial_state, load_scenario
from adm.engine.state import GameState, state_hash
from adm.orchestration.client import Message, ModelReply, Phase, load_model_config
from adm.orchestration.prompt import load_templates
from adm.orchestration.session import Session, new_run_log
from adm.play.recap import (
    OUTCOME_LINES,
    Next,
    Outcome,
    changes,
    choices,
    ending,
    next_menu,
    recap,
)
from adm.play.vocabulary import JARGON

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = sorted((ROOT / "scenarios").glob("*.json"))
SEED = 12345
REPLAY = "Seed 12345. To play this game again: python -m adm.cli play --seed 12345"


class OracleClient:
    """Proposes `reply`, the current input's expected call, on every toolcall
    attempt, and narrates and summarises with fixed text."""

    reply = json.dumps({"tool": None})

    def chat(self, messages: Sequence[Message], *, phase: Phase, seed: int) -> ModelReply:
        text = self.reply if phase == "toolcall" else "The story goes on."
        return ModelReply(text, 3000, 40, 0, 0, "stop", 0)


@cache
def _recorded(path: Path, runs: Path) -> tuple[Scenario, list[dict[str, Any]], GameState, list]:
    """A recorded session of `path`'s whole script: its records, its final
    state, and the outcome after each input."""
    scenario = load_scenario(path)
    client = OracleClient()
    log = new_run_log(runs, "D", scenario.scenario_id, SEED)
    session = Session.start(client, load_model_config(), load_templates(), scenario, log, seed=SEED)
    outcomes = []
    for index, scripted in enumerate(scenario.scripted_inputs):
        client.reply = json.dumps(scripted.expected_call or {"tool": None})
        session.play(scripted.text, input_index=index, scripted=scripted)
        outcomes.append(ending(scenario, session.state, session.encounters_started))
    return scenario, read_log(log.path), session.state, outcomes


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("runs")


def _pc(state: GameState) -> str:
    return next(c for c, v in state.combatants.items() if v.is_player_character)


@pytest.mark.parametrize("path", SCENARIOS, ids=[p.stem for p in SCENARIOS])
def test_item_and_quest_changes_match_the_logged_state_diffs(path: Path, runs: Path) -> None:
    """The acceptance of #260. Adding up the log's state diffs gives exactly
    the change from the starting state to the final state: the player's items,
    and the quests that ended completed or failed."""
    scenario, records, final, _ = _recorded(path, runs)
    start = initial_state(scenario, SEED)
    pc = _pc(final)
    found = changes(records, pc)

    before, after = start.inventory.get(pc, {}), final.inventory.get(pc, {})
    expected = {i: after.get(i, 0) - before.get(i, 0) for i in sorted({*before, *after})}
    assert found.items == {i: n for i, n in expected.items() if n}
    ended = {q: v.state for q, v in sorted(final.quests.items())}
    assert found.quests == {q: s for q, s in ended.items() if s in ("completed", "failed")}
    assert found.turns_played + found.turns_failed == len(records)
    assert found.turns_failed == sum(1 for r in records if r["turn_failure"] is not None)


def test_the_recorded_sessions_change_items_and_quests(runs: Path) -> None:
    """The check above is not empty: the scripts gain and lose items and finish quests."""
    found = [
        changes(rec, _pc(final)) for _, rec, final, _ in (_recorded(p, runs) for p in SCENARIOS)
    ]
    assert any(n > 0 for f in found for n in f.items.values()), "an item gained"
    assert any(n < 0 for f in found for n in f.items.values()), "an item lost"
    assert any(s == "completed" for f in found for s in f.quests.values())


def test_a_first_inventory_counts_as_items_gained() -> None:
    records = [
        {
            "turn_failure": None,
            "state_diff": [{"path": "inventory.pc_a", "from": None, "to": {"item_key": 1}}],
        },
        {
            "turn_failure": "schema",
            "state_diff": [{"path": "inventory.pc_a.item_key", "from": 1, "to": 0}],
        },
        {
            "turn_failure": None,
            "state_diff": [{"path": "inventory.npc_b.item_key", "from": 1, "to": 0}],
        },
    ]
    found = changes(records, "pc_a")
    assert found.items == {}, "gained then lost; another inventory is not the player's"
    assert (found.turns_played, found.turns_failed) == (2, 1)


# --- when the scenario is over --------------------------------------------------------


def _first(outcomes: list, wanted: Outcome) -> int:
    return next(i for i, o in enumerate(outcomes) if o is wanted)


def test_winning_the_last_fight_is_a_victory(runs: Path) -> None:
    _, _, _, outcomes = _recorded(ROOT / "scenarios" / "s01_cellar.json", runs)
    at = _first(outcomes, Outcome.VICTORY)
    assert at == 6 and outcomes[:at] == [None] * at
    assert set(outcomes[at:]) == {Outcome.VICTORY}, "it stays won if the player keeps playing"


def test_winning_a_fight_that_is_not_the_last_is_not_the_end(runs: Path) -> None:
    scenario, _, _, outcomes = _recorded(ROOT / "scenarios" / "s08_old_mine.json", runs)
    assert len(scenario.encounters) == 2
    won = _first(outcomes, Outcome.VICTORY)
    assert won >= scenario.encounters[1].before_input, "only after the second fight"


def test_being_knocked_out_is_a_defeat(runs: Path) -> None:
    _, _, _, outcomes = _recorded(ROOT / "scenarios" / "s02_toll_bridge.json", runs)
    assert _first(outcomes, Outcome.DEFEAT) == 14


def test_keep_playing_is_offered_only_after_a_victory() -> None:
    assert choices(Outcome.VICTORY) == [Next.KEEP, Next.AGAIN, Next.CHOOSE, Next.QUIT]
    assert choices(Outcome.DEFEAT) == choices(Outcome.EARLY) == [Next.AGAIN, Next.CHOOSE, Next.QUIT]
    assert "1. Keep playing" in next_menu(choices(Outcome.VICTORY)).plain


# --- the panel ------------------------------------------------------------------------


def _text(records: list, state: GameState, outcome: Outcome) -> str:
    console = Console(file=io.StringIO(), width=200, record=True)
    console.print(recap(records, state, outcome, REPLAY))
    return console.export_text()


def test_the_s01_recap(runs: Path) -> None:
    _, records, final, _ = _recorded(ROOT / "scenarios" / "s01_cellar.json", runs)
    text = _text(records, final, Outcome.VICTORY)
    found = changes(records, "pc_lyra")
    assert OUTCOME_LINES[Outcome.VICTORY] in text
    assert f"Turns played: {found.turns_played}" in text
    assert REPLAY in text
    for item_id, n in found.items.items():
        name = final.item_definitions[item_id].display_name
        assert name in text.split("Items gained:" if n > 0 else "Items lost:")[1].splitlines()[0]
    for quest_id, s in found.quests.items():
        assert f"Quest {s}: {final.quests[quest_id].display_name}" in text


def test_a_recap_with_nothing_changed() -> None:
    state = initial_state(load_scenario(ROOT / "scenarios" / "s01_cellar.json"), SEED)
    text = _text([], state, Outcome.EARLY)
    assert "Ended early." in text and "No quest finished or failed." in text
    assert "Items gained: none" in text and "Items lost: none" in text
    assert "Turns played: 0" in text


@pytest.mark.parametrize("path", SCENARIOS, ids=[p.stem for p in SCENARIOS])
def test_every_recap_renders_in_plain_words_and_only_reads(path: Path, runs: Path) -> None:
    _, records, final, outcomes = _recorded(path, runs)
    before = state_hash(final)
    text = _text(records, final, outcomes[-1] or Outcome.EARLY)
    assert JARGON.search(text.replace(REPLAY, "")) is None
    assert state_hash(final) == before
