"""The tutorial's step-by-step tips (WBS 13.9).

`scenarios/tut01_first_steps.json` is a short first game: look around, pick up
the lantern, talk to Tamsin (which starts a quest), fight one weak rat, heal
with Cure Wounds, finish the quest and thank Tamsin. Its tips ("Try typing: I
pick up the lantern") live here, on the CLI side, never in the scenario file
or its schema.

A tip is chosen by progress, read from a copy of the state, not by input
count (docs/decisions.md, WBS 13.9): while a fight is on, the fight tip; once
the player character is knocked out, none (the recap takes over); otherwise
the first step whose goal the state does not show yet. So a failed turn
shows the same tip again, and a fight that is long or short never puts the
tips out of step. Looking around changes nothing in the state, so its goal is
one played turn.

Tips are display only: they read the state, are never logged or sent to the
model, and use the beginner vocabulary in both modes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from adm.engine.state import GameState

TITLE = "Tutorial"
TRY = "Try typing:"


@dataclass(frozen=True)
class Progress:
    """What a tip is chosen from: a copy of the state, the turns played
    (failed turns left out) and the encounters started so far."""

    state: GameState
    turns_played: int
    encounters_started: int


@dataclass(frozen=True)
class Step:
    """One tip: why, what to type, and the goal that marks it done."""

    why: str
    tries: tuple[str, ...]
    done: Callable[[Progress], bool]


@dataclass(frozen=True)
class Tutorial:
    pc_id: str
    steps: tuple[Step, ...]
    # Shown while a fight is on, in place of the steps.
    fight: Step
    finished: str


def _carries(p: Progress, pc: str, item: str) -> bool:
    return p.state.inventory.get(pc, {}).get(item, 0) >= 1


PC = "pc_wren"
QUEST = "quest_rat_in_the_storeroom"
TAMSIN = "npc_tamsin"
SLOTS_AT_START = 2

TUT01 = Tutorial(
    pc_id=PC,
    steps=(
        Step(
            "Type what Wren does in plain English and press Enter. "
            "Looking around is always a good start.",
            ("I look around the storeroom",),
            lambda p: p.turns_played >= 1,
        ),
        Step(
            "You can pick things up. Type /inventory afterwards to see what you carry.",
            ("I pick up the lantern",),
            lambda p: _carries(p, PC, "item_lantern"),
        ),
        Step(
            "Talk to people as you would to anyone. Tamsin may have a job for you: "
            "type /quests afterwards to see it.",
            ("I ask Tamsin what is wrong",),
            lambda p: p.state.quests[QUEST].state != "not_started",
        ),
        Step(
            "Something is scratching behind the flour sacks. Have a look.",
            ("I search behind the flour sacks",),
            lambda p: p.encounters_started >= 1,
        ),
        Step(
            "Cure Wounds heals you. It uses one spell charge, and charges do not come "
            "back, so it is worth saving for when you are hurt.",
            ("I cast Cure Wounds on myself",),
            lambda p: (p.state.combatants[PC].spell_slots_1 or 0) < SLOTS_AT_START,
        ),
        Step(
            "Tell Tamsin the job is done to finish your quest.",
            ("I tell Tamsin the rat is gone",),
            lambda p: p.state.quests[QUEST].state in ("completed", "failed"),
        ),
        Step(
            "People remember how you treat them. Thank Tamsin before you go.",
            ("I thank Tamsin for her kindness",),
            lambda p: p.state.npc_relationships[TAMSIN].stance == "allied",
        ),
    ),
    fight=Step(
        "A fight! Everyone takes turns. On your turn, attack, cast a spell or dodge. "
        "Fire Bolt is a spell you can always cast. When the rat is knocked out, a "
        "summary appears: choose 1, Keep playing, to finish the tutorial.",
        ("I attack the rat with my dagger", "I cast Fire Bolt at the rat"),
        lambda p: not p.state.encounter_active,
    ),
    finished=(
        "You have finished the tutorial! Type /quit to end it, then choose another "
        "scenario for a real adventure. The Cellar Rats is a good next step."
    ),
)

TUTORIALS: dict[str, Tutorial] = {"tut01_first_steps": TUT01}


def tip(scenario_id: str, progress: Progress) -> str | None:
    """The tip to show before the next input, or None: no tutorial for this
    scenario, or the player character is knocked out."""
    tutorial = TUTORIALS.get(scenario_id)
    if tutorial is None:
        return None
    state = progress.state
    if state.combatants[tutorial.pc_id].status == "unconscious":
        return None
    if state.encounter_active:
        return _show(tutorial, tutorial.fight)
    for step in tutorial.steps:
        if not step.done(progress):
            return _show(tutorial, step)
    return f"{TITLE}: {tutorial.finished}"


def _show(tutorial: Tutorial, step: Step) -> str:
    if step is tutorial.fight:
        heading = f"{TITLE}: the fight"
    else:
        heading = f"{TITLE}, step {tutorial.steps.index(step) + 1} of {len(tutorial.steps)}"
    tries = " or ".join(f'"{t}"' for t in step.tries)
    return "\n".join([heading, step.why, f"{TRY} {tries}"])
