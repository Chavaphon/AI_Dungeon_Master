"""Plain-English messages for a failed turn (WBS 13.8, #258): every rejection
code of CLAUDE.md section 6.3 and every `turn_failure` kind has a message,
each real rejection reads as plain words with display names, never ids, and
says what to try; the guide's examples are messages the game shows.

Every code is reached through the real validator, on `s01_cellar`.

Run: pytest tests/play/test_failures.py -v
"""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import pytest

from adm.engine.replay import replay_script
from adm.engine.scenario import initial_state, load_scenario
from adm.engine.state import GameState
from adm.engine.validator import Rejection, RejectionCode, validate
from adm.orchestration.loop import TurnFailure, turn_failure_kind
from adm.play.failures import CODE_MESSAGES, KIND_MESSAGES, NOT_USED, failure_message
from adm.play.guide import guide_text
from adm.play.vocabulary import JARGON

ROOT = Path(__file__).resolve().parents[2]
S01 = load_scenario(ROOT / "scenarios" / "s01_cellar.json")
SEED = 12345
PC = "pc_lyra"
# An id as the engine writes it (docs/identifiers.md): never shown to a player.
RAW_ID = re.compile(r"\b(?:pc|npc|item|quest|spell)_[a-z0-9_]+\b")
Edit = Callable[[GameState], None]


def _exploring() -> GameState:
    return initial_state(S01, SEED)


def _fighting() -> GameState:
    """The first scripted state of `s01_cellar` with a fight on and Lyra to act."""
    for turn in replay_script(S01, SEED):
        state = GameState.from_dict(turn.state)
        if state.encounter_active and state.active_combatant_id == PC:
            return state
    raise AssertionError("no fight on the player's turn")


def _set(cid: str, **update: Any) -> Edit:
    def edit(state: GameState) -> None:
        state.combatants[cid] = state.combatants[cid].model_copy(update=update)

    return edit


def _ko(cid: str) -> Edit:
    return _set(cid, current_hp=0, status="unconscious")


def _stance(stance: str) -> Edit:
    def edit(state: GameState) -> None:
        npc = state.npc_relationships["npc_keeper"]
        state.npc_relationships["npc_keeper"] = npc.model_copy(update={"stance": stance})

    return edit


def _attack(target: str = "npc_rat_01", weapon: str = "item_short_sword") -> dict[str, Any]:
    args = {"attacker_id": PC, "target_id": target, "weapon_id": weapon}
    return {"tool": "attack", "arguments": args}


def _cast(spell: str, target: str = PC, caster: str = PC) -> dict[str, Any]:
    args = {"caster_id": caster, "spell_id": spell, "target_id": target}
    return {"tool": "cast_spell", "arguments": args}


def _check(skill: str = "perception", dc: int = 12, actor: str = PC) -> dict[str, Any]:
    return {"tool": "skill_check", "arguments": {"actor_id": actor, "skill": skill, "dc": dc}}


def _inventory(item: str, delta: int) -> dict[str, Any]:
    args = {"actor_id": PC, "item_id": item, "delta": delta}
    return {"tool": "modify_inventory", "arguments": args}


def _relation(direction: str, justification: str = "Lyra kept her word.") -> dict[str, Any]:
    args = {"npc_id": "npc_keeper", "direction": direction, "justification": justification}
    return {"tool": "update_npc_relationship", "arguments": args}


def _quest(quest: str, transition: str) -> dict[str, Any]:
    return {"tool": "update_quest", "arguments": {"quest_id": quest, "transition": transition}}


# code -> (fight on?, edits, call, words the message must have)
CASES: dict[str, tuple[bool, tuple[Edit, ...], dict[str, Any], tuple[str, ...]]] = {
    "SCHEMA_VIOLATION": (False, (), {"tool": "jump", "arguments": {}}, ("Try",)),
    "UNKNOWN_ENTITY": (True, (), _attack("npc_rat_09"), ("You could name: giant rat 1",)),
    "NOT_YOUR_TURN": (
        True,
        (),
        {"tool": "dodge", "arguments": {"actor_id": "npc_rat_01"}},
        ("Lyra",),
    ),
    "ACTOR_UNCONSCIOUS": (
        False,
        (_ko("npc_rat_01"),),
        _check(actor="npc_rat_01"),
        ("Giant rat 1 is knocked out",),
    ),
    "TARGET_UNCONSCIOUS": (
        True,
        (_ko("npc_rat_01"),),
        _attack(),
        ("Giant rat 1 is already knocked out. You could attack: giant rat 2.",),
    ),
    "WEAPON_NOT_IN_INVENTORY": (
        True,
        (),
        _attack(weapon="item_rat_bite"),
        ("You don't carry a bite", "short sword"),
    ),
    "NOT_A_WEAPON": (
        True,
        (),
        _attack(weapon="item_torch"),
        ("Torch is not a weapon", "short sword"),
    ),
    "SPELL_NOT_SUPPORTED": (
        True,
        (),
        _cast("spell_magic_missile", "npc_rat_01"),
        ("Fire Bolt and Cure Wounds",),
    ),
    "NOT_A_CASTER": (
        False,
        (),
        _cast("spell_cure_wounds", "npc_rat_01", "npc_rat_01"),
        ("Giant rat 1 cannot cast",),
    ),
    "NO_SPELL_SLOT": (
        False,
        (_set(PC, spell_slots_1=0),),
        _cast("spell_cure_wounds"),
        ("out of spell charges for Cure Wounds",),
    ),
    "SKILL_NOT_SUPPORTED": (
        False,
        (),
        _check(skill="acrobatics"),
        ("strength", "perception", "stealth"),
    ),
    "DC_OUT_OF_RANGE": (False, (), _check(dc=40), ("difficulty",)),
    "ITEM_NOT_DEFINED": (False, (), _inventory("item_lantern", 1), ("/inventory",)),
    "NEGATIVE_QUANTITY": (False, (), _inventory("item_torch", -5), ("only 2 torch",)),
    "RELATIONSHIP_STEP_TOO_LARGE": (
        False,
        (_stance("hostile"),),
        _relation("down"),
        ("The Keeper already thinks as badly",),
    ),
    "MISSING_JUSTIFICATION": (False, (), _relation("up", "ok"), ("the Keeper",)),
    "UNKNOWN_QUEST": (False, (), _quest("quest_nope", "start"), ("/quests",)),
    "ILLEGAL_QUEST_TRANSITION": (
        False,
        (),
        _quest("quest_missing_ledger", "complete"),
        ("The Missing Ledger is not started",),
    ),
    "ENCOUNTER_OVER": (False, (), _attack(), ("no fight going on",)),
}


def _record(state: GameState, call: dict[str, Any]) -> dict[str, Any]:
    """A failed turn's record as the loop writes it, for one rejected attempt."""
    rejection = validate(state, call)
    assert isinstance(rejection, Rejection), rejection
    entry = rejection.to_dict()
    return {
        "turn_failure": turn_failure_kind(entry),
        "proposed_calls": [call],
        "validation": [entry],
    }


def _case(code: str) -> tuple[dict[str, Any], GameState]:
    fighting, edits, call, _ = CASES[code]
    state = _fighting() if fighting else _exploring()
    for edit in edits:
        edit(state)
    return _record(state, call), state


def test_every_rejection_code_and_failure_kind_has_a_message() -> None:
    codes = set(get_args(RejectionCode))
    assert len(codes) == 19
    assert set(CODE_MESSAGES) == codes == set(CASES)
    assert set(KIND_MESSAGES) == set(get_args(TurnFailure))


@pytest.mark.parametrize("code", sorted(CASES))
def test_a_real_rejection_reads_as_plain_words(code: str) -> None:
    record, state = _case(code)
    assert record["validation"][-1]["rejection_code"] == code
    message = failure_message(record, state)
    assert message is not None and message.endswith(NOT_USED)
    for words in CASES[code][3]:
        assert words in message, message
    assert not RAW_ID.findall(message), message
    assert not JARGON.findall(message), message


def test_an_unparseable_reply_suggests_one_action() -> None:
    record = {
        "turn_failure": "unparseable",
        "proposed_calls": [None],
        "validation": [{"ok": False, "failure": "unparseable", "message": "no JSON"}],
    }
    message = failure_message(record, _exploring())
    assert message == (
        "The Dungeon Master didn't understand that. "
        'Try describing one action, like "look around". ' + NOT_USED
    )


@pytest.mark.parametrize("kind", sorted(get_args(TurnFailure)))
def test_each_kind_has_a_message_without_a_code(kind: str) -> None:
    """A kind's own message, when the last entry has no code it knows."""
    record = {"turn_failure": kind, "proposed_calls": [None], "validation": [{"ok": False}]}
    message = failure_message(record, _exploring())
    assert message and message.endswith(NOT_USED)
    assert not RAW_ID.findall(message) and not JARGON.findall(message)


def test_a_turn_that_did_not_fail_has_no_message() -> None:
    assert (
        failure_message({"turn_failure": None, "validation": [{"ok": True}]}, _exploring()) is None
    )


def test_the_message_follows_the_last_attempt() -> None:
    """With retries, the message is about the attempt the turn ended on."""
    state = _fighting()
    _ko("npc_rat_01")(state)
    first, last = _record(state, _attack("npc_rat_09")), _record(state, _attack())
    record = {
        "turn_failure": last["turn_failure"],
        "proposed_calls": first["proposed_calls"] + last["proposed_calls"],
        "validation": first["validation"] + last["validation"],
    }
    assert "already knocked out" in (failure_message(record, state) or "")


def test_the_message_does_not_change_the_state() -> None:
    record, state = _case("TARGET_UNCONSCIOUS")
    before = state.model_dump()
    failure_message(record, state)
    assert state.model_dump() == before


def test_the_guides_examples_are_messages_the_game_shows() -> None:
    target, state = _case("TARGET_UNCONSCIOUS")
    unparseable = {
        "turn_failure": "unparseable",
        "proposed_calls": [None],
        "validation": [{"ok": False, "failure": "unparseable", "message": "no JSON"}],
    }
    text = guide_text()
    assert f"> {failure_message(target, state)}" in text
    assert f"> {failure_message(unparseable, _exploring())}" in text
