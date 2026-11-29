"""The end-of-scenario recap (WBS 13.10).

When the scenario ends, or the player leaves with `/quit`, end of input or
Ctrl+C, `play` shows how it went: the outcome, the quests finished or failed,
the items gained and lost, the turns played and the seed with the command that
replays the game. Then it offers what to do next.

The recap is read from the session's audit records and its final state, never
from the model: item and quest changes are added up from every record's
`state_diff`, so they are what the log says happened. It makes no model call
and writes nothing to the log (CLAUDE.md section 15, item 81).

The scenario ends when its last encounter is won (a victory), or when the
player is knocked out (a defeat). A scenario can carry on after its last fight,
so a victory also offers to keep playing; quitting later still counts as a
victory. Leaving at any other point is "ended early".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from rich.panel import Panel
from rich.text import Text

from adm.engine.scenario import Scenario
from adm.engine.state import GameState

TITLE = "How it went"


class Outcome(StrEnum):
    VICTORY = "victory"
    DEFEAT = "defeat"
    EARLY = "ended early"


OUTCOME_LINES = {
    Outcome.VICTORY: "Victory! Every enemy is knocked out.",
    Outcome.DEFEAT: "Defeat. You were knocked out.",
    Outcome.EARLY: "Ended early.",
}


class Next(StrEnum):
    """What the player can do after the recap, in menu order."""

    KEEP = "Keep playing"
    AGAIN = "Play again (new seed)"
    CHOOSE = "Choose another scenario"
    QUIT = "Quit"


NEXT_TITLE = "What next?"
CHOOSE_NEXT = "Choose by number"
INVALID = "Type a number from the list."


def ending(scenario: Scenario, state: GameState, encounters_started: int) -> Outcome | None:
    """The outcome if the scenario is over: the player is knocked out, or its
    last encounter has started and been won. None while it goes on."""
    if state.encounter_active:
        return None
    if state.encounter_outcome == "defeat":
        return Outcome.DEFEAT
    last = encounters_started == len(scenario.encounters) > 0
    if last and state.encounter_outcome == "victory":
        return Outcome.VICTORY
    return None


def choices(outcome: Outcome) -> list[Next]:
    """The offers after `outcome`: keep playing only after a victory."""
    offers = list(Next)
    return offers if outcome is Outcome.VICTORY else [n for n in offers if n is not Next.KEEP]


@dataclass(frozen=True)
class Changes:
    """What the log says changed for the player over the session."""

    items: dict[str, int]  # item_id -> net change, never 0
    quests: dict[str, str]  # quest_id -> its last state reached, "completed" or "failed"
    turns_played: int
    turns_failed: int


def changes(records: Sequence[dict[str, Any]], pc_id: str) -> Changes:
    """Add up every record's `state_diff`: the player's item changes, the
    quests finished or failed, and the turns played and failed."""
    items: Counter[str] = Counter()
    quests: dict[str, str] = {}
    own = f"inventory.{pc_id}"
    for record in records:
        for change in record["state_diff"]:
            path, before, after = change["path"], change["from"], change["to"]
            if path == own:
                # A first inventory: from nothing to {item: quantity}.
                for item_id, quantity in (after or {}).items():
                    items[item_id] += quantity
            elif path.startswith(own + "."):
                items[path.removeprefix(own + ".")] += after - (before or 0)
            elif path.startswith("quests.") and path.endswith(".state"):
                quest_id = path.split(".")[1]
                if after in ("completed", "failed"):
                    quests[quest_id] = after
    played = sum(1 for r in records if r["turn_failure"] is None)
    return Changes(
        items={item_id: n for item_id, n in sorted(items.items()) if n},
        quests=dict(sorted(quests.items())),
        turns_played=played,
        turns_failed=len(records) - played,
    )


def recap(
    records: Sequence[dict[str, Any]],
    state: GameState,
    outcome: Outcome,
    replay: str,
) -> Panel:
    """The recap panel. `state` is the session's final state and is only read;
    `replay` is the seed line with its replay command."""
    pc = next(c for c in state.combatants.values() if c.is_player_character)
    found = changes(records, pc.combatant_id)
    lines = [OUTCOME_LINES[outcome], ""]

    finished = _names(found.quests, "completed", state)
    failed = _names(found.quests, "failed", state)
    if finished or failed:
        lines += [f"Quest completed: {name}" for name in finished]
        lines += [f"Quest failed: {name}" for name in failed]
    else:
        lines.append("No quest finished or failed.")

    gained = [_item(state, i, n) for i, n in found.items.items() if n > 0]
    lost = [_item(state, i, -n) for i, n in found.items.items() if n < 0]
    lines.append("Items gained: " + (", ".join(gained) or "none"))
    lines.append("Items lost: " + (", ".join(lost) or "none"))

    rephrased = f" ({found.turns_failed} asked to rephrase)" if found.turns_failed else ""
    lines += ["", f"Turns played: {found.turns_played}{rephrased}", replay]
    return Panel(Text("\n".join(lines)), title=TITLE, title_align="left", expand=False)


def next_menu(offers: Sequence[Next]) -> Text:
    """The numbered offers, from 1."""
    lines = [NEXT_TITLE] + [f"  {n}. {offer}" for n, offer in enumerate(offers, start=1)]
    return Text("\n".join(lines))


def _names(quests: dict[str, str], state_word: str, state: GameState) -> list[str]:
    return [state.quests[q].display_name for q, s in quests.items() if s == state_word]


def _item(state: GameState, item_id: str, count: int) -> str:
    name = state.item_definitions[item_id].display_name
    return name if count == 1 else f"{name} x{count}"
