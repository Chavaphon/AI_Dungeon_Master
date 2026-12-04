"""Plain-English messages for a failed turn (WBS 13.8).

When a turn fails (CLAUDE.md section 7.1), `play` used to show only the request
to rephrase. Now it says why, in plain words, and what to try instead:

    Giant rat 1 is already knocked out. You could attack: giant rat 2.
    You're out of spell charges for Cure Wounds. Fire Bolt is a spell you can always cast.
    The Dungeon Master didn't understand that. Try one action, like "look around".

The message is read from the turn's audit record, like the result lines
(item 42): the last attempt's validation entry (its `rejection_code` and
`valid_options`, or a parse failure) and the call it rejected, with names from
a copy of the state. Every rejection code of CLAUDE.md section 6.3 has its own
message; each `turn_failure` kind has one for anything else. Messages use the
beginner vocabulary (`adm/play/vocabulary.py`) and display names, never ids,
in both modes. They are display only: never logged and never sent to the model.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from adm.engine.state import GameState
from adm.play.commands import combatant_labels
from adm.play.hints import hints
from adm.play.vocabulary import QUEST_WORDS, TERMS

NOT_USED = "Your turn is not used up."
SPELLS = {"spell_fire_bolt": "Fire Bolt", "spell_cure_wounds": "Cure Wounds"}
SKILLS = "strength (lifting, forcing), perception (noticing) and stealth (sneaking)"
KNOCKED_OUT = TERMS["unconscious"]
CHARGES = f"{TERMS['spell slot']}s"


@dataclass(frozen=True)
class Failure:
    """What a message is built from: the last attempt's validation entry, the
    call it rejected (None for a parse failure) and a copy of the state."""

    entry: dict[str, Any]
    call: dict[str, Any] | None
    state: GameState

    @property
    def args(self) -> dict[str, Any]:
        arguments = (self.call or {}).get("arguments")
        return arguments if isinstance(arguments, dict) else {}

    @property
    def options(self) -> dict[str, list[Any]]:
        return self.entry.get("valid_options") or {}

    @property
    def pc_id(self) -> str:
        return next(c for c, x in self.state.combatants.items() if x.is_player_character)

    def name(self, entity_id: Any) -> str | None:
        """An entity's display name, as the player knows it, or None."""
        if not isinstance(entity_id, str):
            return None
        state = self.state
        if entity_id in state.combatants:
            return combatant_labels(state)[entity_id]
        for table in (state.item_definitions, state.npc_relationships, state.quests):
            if entity_id in table:
                return table[entity_id].display_name
        return SPELLS.get(entity_id)

    def names(self, ids: Sequence[Any]) -> list[str]:
        return [n for n in (self.name(i) for i in ids) if n is not None]

    def option_names(self, arg: str) -> list[str]:
        return self.names(self.options.get(arg, []))

    def arg_name(self, arg: str, default: str) -> str:
        return self.name(self.args.get(arg)) or default


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _listed(names: list[str]) -> str:
    return ", ".join(names)


def _try(f: Failure) -> str:
    """One thing the validator would accept now, from the beginner hints."""
    found = hints(f.state)
    return f'Try something like "{found[0].text}".' if found else ""


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


# --- one message per rejection code (CLAUDE.md section 6.3) -----------------


def _schema(f: Failure) -> str:
    return _join(
        "That didn't turn into an action the game knows.",
        "Try describing one simple action.",
        _try(f),
    )


def _unknown_entity(f: Failure) -> str:
    choices = [n for arg in f.options for n in f.option_names(arg)]
    if not choices:
        return _join("The game couldn't find who or what you meant.", _try(f))
    return f"The game couldn't find who or what you meant. You could name: {_listed(choices)}."


def _not_your_turn(f: Failure) -> str:
    active = f.state.active_combatant_id
    if active == f.pc_id:
        pc = f.state.combatants[f.pc_id].display_name
        return f"You can only act as yourself, {pc}. Say what {pc} does."
    who = f.name(active) or "someone else"
    return f"It is {who}'s turn, not yours. Your turn comes next in the turn order."


def _actor_unconscious(f: Failure) -> str:
    actor = next(iter(f.args.values()), None)
    if actor == f.pc_id:
        return f"You are {KNOCKED_OUT} and cannot act. Cure Wounds can bring you back."
    who = f.name(actor) or "They"
    return f"{_cap(who)} is {KNOCKED_OUT} and cannot act. Say what you do instead."


def _target_unconscious(f: Failure) -> str:
    target = _cap(f.arg_name("target_id", "That one"))
    others = f.option_names("target_id")
    if not others:
        return f"{target} is already {KNOCKED_OUT}, and no one else is left to attack."
    return f"{target} is already {KNOCKED_OUT}. You could attack: {_listed(others)}."


def _weapons(f: Failure) -> str:
    held = f.option_names("weapon_id")
    if held:
        return f"You could attack with: {_listed(held)}."
    return "You carry no weapon. Try Fire Bolt if you can cast it, or dodge."


def _weapon_not_held(f: Failure) -> str:
    weapon = f.arg_name("weapon_id", "that weapon")
    return f"You don't carry a {weapon}. {_weapons(f)}"


def _not_a_weapon(f: Failure) -> str:
    item = _cap(f.arg_name("weapon_id", "That"))
    return f"{item} is not a weapon. {_weapons(f)}"


def _spell_not_supported(f: Failure) -> str:
    return "There are only two spells in this game: Fire Bolt and Cure Wounds."


def _not_a_caster(f: Failure) -> str:
    caster = f.args.get("caster_id")
    if caster == f.pc_id:
        return "You cannot cast spells. Try attacking with a weapon, or dodging."
    who = _cap(f.name(caster) or "They")
    return f"{who} cannot cast spells. Say what you do instead."


def _no_spell_slot(f: Failure) -> str:
    return (
        f"You're out of {CHARGES} for Cure Wounds, and they do not come back. "
        f"Fire Bolt is {TERMS['cantrip']}."
    )


def _skill_not_supported(f: Failure) -> str:
    return f"The game only checks three skills: {SKILLS}. Try describing it as one of those."


def _dc_out_of_range(f: Failure) -> str:
    return "The Dungeon Master set an impossible difficulty for that. Try it again in other words."


def _item_not_defined(f: Failure) -> str:
    return "That item isn't part of this adventure. Type /inventory to see what you carry."


def _negative_quantity(f: Failure) -> str:
    item = f.arg_name("item_id", "that")
    owner = f.args.get("actor_id")
    whose = "You don't" if owner == f.pc_id else f"{_cap(f.name(owner) or 'They')} doesn't"
    held = f.options.get("delta", [])
    if not held:
        return f"{whose} have any {item}. Type /inventory to see what you carry."
    return f"{whose} have that many: only {-held[0]} {item}."


def _step_too_large(f: Failure) -> str:
    npc = _cap(f.arg_name("npc_id", "They"))
    if f.args.get("direction") == "up":
        return f"{npc} already thinks as well of you as anyone can."
    return f"{npc} already thinks as badly of you as anyone can."


def _missing_justification(f: Failure) -> str:
    npc = f.arg_name("npc_id", "them")
    return f"The Dungeon Master needs a reason for how {npc} feels. Say a little more."


def _unknown_quest(f: Failure) -> str:
    return "There is no quest like that. Type /quests to see yours."


def _illegal_quest_transition(f: Failure) -> str:
    quest_id = f.args.get("quest_id")
    quest = f.state.quests.get(quest_id) if isinstance(quest_id, str) else None
    if quest is None:
        return "That can't happen to the quest now. Type /quests to see yours."
    return (
        f"{quest.display_name} is {QUEST_WORDS[quest.state]}, so that can't happen now. "
        "Type /quests to see your quests."
    )


def _encounter_over(f: Failure) -> str:
    return _join("There is no fight going on, so there is nothing to attack.", _try(f))


CODE_MESSAGES: dict[str, Callable[[Failure], str]] = {
    "SCHEMA_VIOLATION": _schema,
    "UNKNOWN_ENTITY": _unknown_entity,
    "NOT_YOUR_TURN": _not_your_turn,
    "ACTOR_UNCONSCIOUS": _actor_unconscious,
    "TARGET_UNCONSCIOUS": _target_unconscious,
    "WEAPON_NOT_IN_INVENTORY": _weapon_not_held,
    "NOT_A_WEAPON": _not_a_weapon,
    "SPELL_NOT_SUPPORTED": _spell_not_supported,
    "NOT_A_CASTER": _not_a_caster,
    "NO_SPELL_SLOT": _no_spell_slot,
    "SKILL_NOT_SUPPORTED": _skill_not_supported,
    "DC_OUT_OF_RANGE": _dc_out_of_range,
    "ITEM_NOT_DEFINED": _item_not_defined,
    "NEGATIVE_QUANTITY": _negative_quantity,
    "RELATIONSHIP_STEP_TOO_LARGE": _step_too_large,
    "MISSING_JUSTIFICATION": _missing_justification,
    "UNKNOWN_QUEST": _unknown_quest,
    "ILLEGAL_QUEST_TRANSITION": _illegal_quest_transition,
    "ENCOUNTER_OVER": _encounter_over,
}


# --- one per turn_failure kind, for anything without a code message ---------


def _unparseable(f: Failure) -> str:
    found = hints(f.state)
    example = found[0].text if found else "look around"
    return (
        f'The Dungeon Master didn\'t understand that. Try describing one action, like "{example}".'
    )


def _unknown_kind(f: Failure) -> str:
    return _join(
        "The game couldn't find who or what you meant.", "Type /status to see who is here."
    )


def _precondition(f: Failure) -> str:
    return _join("That can't be done right now.", _try(f))


KIND_MESSAGES: dict[str, Callable[[Failure], str]] = {
    "unparseable": _unparseable,
    "schema": _schema,
    "unknown_entity": _unknown_kind,
    "precondition": _precondition,
}


def failure_message(record: dict[str, Any], state: GameState) -> str | None:
    """The plain-English message for a failed turn's audit record, read with
    names from `state` (a copy), or None if the turn did not fail."""
    kind = record.get("turn_failure")
    if kind is None:
        return None
    validation = record.get("validation") or []
    proposed = record.get("proposed_calls") or []
    entry = validation[-1] if validation else {}
    call = proposed[-1] if proposed and isinstance(proposed[-1], dict) else None
    failure = Failure(entry, call, state)
    show = CODE_MESSAGES.get(entry.get("rejection_code", "")) or KIND_MESSAGES[kind]
    return _join(show(failure), NOT_USED)
