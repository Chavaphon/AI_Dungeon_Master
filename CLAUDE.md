# CLAUDE.md — AI Dungeon Master

Working specification for the KMUTT IS&A project *AI Dungeon Master: A Hybrid Rule-Engine and LLM-Based Game Master System*.

This file is the single source of truth for implementation. If something here contradicts the proposal PDF, **this file wins** and the contradiction should be raised with the team. If something is genuinely not specified here, stop and ask rather than inventing it — the evaluation depends on details being fixed, not reasonable.

**Specifications v1.0** are frozen at the git tag `spec-v1.0` (WBS 2.7, gate G1): this file plus the state schema, identifier conventions, tool contract, audit-log turn record and scenario format, each a JSON Schema in `schemas/` with its spec in `docs/` (`state_schema.md`, `identifiers.md`, `tool_contract.md`, `audit_log.md`, `scenario_format.md`). The sections below summarise them; the spec docs hold the full detail. Any change to them after the tag needs a `docs/decisions.md` entry.

---

## 1. What this project is

A text-based Dungeon Master for a stripped-down D&D-style game. A local language model produces narration and dialogue. A deterministic Python rules engine owns all game state and resolves all mechanics.

**The one rule that governs the whole design:**

> The language model never writes to game state. It may only propose tool calls. The engine validates them, executes them, and returns the outcome. The model then narrates that outcome.

The project's research contribution is not the system, it is the measurement: how far the *narration* drifts from the *state*, under four levels of grounding. So anything that makes runs non-reproducible or makes the audit log incomplete is a correctness bug, not a nice-to-have.

### 1.1 Non-negotiable invariants

Violating any of these breaks the experiment. Each should have at least one test.

1. State is mutated only inside `engine/`, only through a validated tool call.
2. Every state mutation appends a record to the audit log, with a before/after diff.
3. Every dice roll comes from the single seeded RNG instance. No bare `random.*` anywhere.
4. The same `(seed, scenario_id, condition)` triple reproduces a byte-identical run.
5. `0 <= current_hp <= max_hp` holds after every write.
6. The model's raw output is never parsed into state directly. It is parsed into a *proposed tool call*, which is then validated.
7. Conditions A, B, C and D differ only in the prompt template and whether tools are wired. The engine, scenario, seed and context strategy are identical across them.

### 1.2 Agentic engineering design principles

This project follows the **SPECIFY-HARNESS-VERIFY-CONTROL** discipline for agentic system engineering (introduced in proposal v4, Section 8.0). Each principle maps directly onto decisions already fixed in this document. When in doubt about why a design decision exists, trace it to its principle here.

| Principle | What it means | Where it appears in this design |
|---|---|---|
| **SPECIFY** | Define explicit, testable, complete behaviour — goal, edge cases, acceptance criteria | Tool contract (section 6): seven tools with typed parameters, return shapes and enumerated rejection codes. Failure pipeline (section 7.1): every failure mode named and handled. The 60-case rule suite (section 13) and the success criteria table in the proposal are the acceptance criteria. Behaviour is explicit, testable and complete. |
| **HARNESS** | What the agent can access: tools (capability), connections, execution guidelines | The rules engine is the harness. The model can read state (injected in prompts B, C, D) but **cannot write** — all writes go through validated tool calls. The tool set (section 6) defines capability; the validator (section 6.3) enforces which tool calls are legal; the context assembly procedure (section 8) is the execution guideline that tells the model exactly how its work gets done. |
| **VERIFY** | Layered checking: deterministic tests → evaluation set → critic → human review | The four-condition experimental ladder maps directly onto the verification pyramid. The 60-case rule suite and automated checker (section 10.3) are the deterministic test base. The twelve scenario suite is the evaluation set. The M3 intent-fidelity sample (section 10.4) is the critic — an active search for failures invisible to the automated checker. Human rubric annotation (M1, M5) is the top layer. |
| **CONTROL** | Least privilege, spending limits, kill switch | The model has read access to state and narration capability — nothing more. All writes are mediated by the engine. The retry budget of 2 (section 7.1) is the spending limit; budget exhaustion routes to a safe, logged turn-failure rather than an uncontrolled loop. The `turn_failure` record is the kill switch: the turn does not advance, initiative does not move, and the failure is counted, not hidden. |

---

## 2. Environment and commands

- Python 3.11
- Local inference: [Ollama](https://ollama.com) serving one open-weight instruct model
- No paid API. No network calls to any model provider.

```bash
# setup
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# quality gates (must both pass before any commit)
pytest -q
ruff check . && ruff format --check .

# play a session interactively (beginner mode; add --mode veteran for rolls, AC and DC,
# --no-color for plain output with no colour or box drawing)
python -m adm.cli play                     # pick from a menu; a random seed is drawn and printed
python -m adm.cli play --scenario scenarios/s01_cellar.json --seed 12345

# the how-to-play guide for players new to role-playing games (HOW_TO_PLAY.md)
python -m adm.cli guide

# run one scripted scenario under one condition
python -m adm.cli run --scenario scenarios/s01_cellar.json --condition D --seed 12345

# ten 50-turn condition D smoke runs, gate G2 (resumable)
python -m adm.cli smoke --manifest experiments/smoke_grid.json

# run the full experiment grid (unattended, resumable)
python -m adm.cli batch --manifest experiments/main_grid.json

# the four-condition dry run, gate G3, and validating its logs
python -m adm.cli batch --manifest experiments/dry_run.json --runs runs/dry_run --ledger results/dry_run/attempts.jsonl
python -m adm.eval.validate --runs runs/dry_run --manifest experiments/dry_run.json

# main-grid integrity before annotation, WBS 9.3: completeness, crashes, seeds, checksums
python -m adm.eval.integrity --manifest experiments/main_grid.json --checksums experiments/main_grid.sha256

# score transcripts
python -m adm.eval.checker --runs runs/ --out results/automated.jsonl

# checker validation, WBS 8.10: draw and label 30 dry-run turns, then score
python -m adm.eval.checker_validation sample --runs runs/dry_run
python -m adm.eval.checker_validation score --runs runs/dry_run

# rubric pilot, WBS 8.11: Krippendorff's alpha between two annotators of the same 30 turns
python -m adm.eval.rubric_pilot --labels SD=results/checker_validation/labels.csv --labels XX=results/checker_validation/labels_XX.csv

# blind annotation: M5 ratings and the M3 intent-fidelity sample (resumable)
python -m adm.eval.annotate m5 --rater SS
python -m adm.eval.annotate m3 --annotator CI
python -m adm.eval.annotate m3 --annotator CI --draft results/m3_draft_claude.jsonl  # review the AI draft

# M2 invalid tool-call and recovery rates, WBS 10.3: condition D, run-level bootstrap intervals
python -m adm.eval.metrics m2 --checksums experiments/main_grid.sha256 --doc docs/m2_tool_calls.md

# M4 rule violations and M6 latency, WBS 10.4: all conditions; --labels adds the M1 sample's confirmed breaks
python -m adm.eval.metrics m4 --checksums experiments/main_grid.sha256 --doc docs/m4_rule_violations.md --labels results/m1_labels.jsonl
python -m adm.eval.metrics m6 --checksums experiments/main_grid.sha256 --doc docs/m6_latency.md

# M1 divergence annotation, WBS 9.5 and 9.6: 64 whole runs, checker candidates shown (resumable)
python -m adm.eval.annotate m1 --annotator SD --draft results/m1_draft_claude.jsonl  # review the AI draft
python -m adm.eval.annotate m1 --annotator SS --overlap --draft results/m1_overlap_draft_claude.jsonl
python -m adm.eval.m1_agreement --labels results/m1_labels.jsonl --labels results/m1_labels_SS.jsonl  # WBS 9.6: the overlap pairs up
python -m adm.eval.m1_rates --checksums experiments/main_grid.sha256 --doc docs/m1_rates.md  # WBS 10.1: M1 per condition and H1
python -m adm.eval.agreement --m1-labels results/m1_labels.jsonl --m1-labels results/m1_labels_SS.jsonl --m5-ratings results/m5_ratings.jsonl --m5-ratings results/m5_ratings_SS.jsonl --checksums experiments/main_grid.sha256 --doc docs/agreement.md  # WBS 10.5: alpha and Objective 3
python -m adm.eval.m5_scores --m5-ratings results/m5_ratings.jsonl --m5-ratings results/m5_ratings_SS.jsonl --doc docs/m5_scores.md  # WBS 11.3: M5 per condition and H2
python -m adm.eval.m1_growth --checksums experiments/main_grid.sha256 --doc docs/m1_growth.md  # WBS 10.2: M1 growth against turn index, RQ2
python -m adm.eval.figures --doc docs/figures.md  # WBS 10.6: the three M1 report figures, from results/m1.json and m1_growth.json (needs .[analysis])
python -m adm.eval.catalogue --checksums experiments/main_grid.sha256 --doc docs/failure_catalogue.md  # WBS 10.7: ten illustrative failures, drawn by a fixed rule
python -m adm.eval.exhibit --checksums experiments/main_grid.sha256 --doc docs/exhibit_a_vs_d.md  # WBS 10.8: the A-versus-D defence slide (needs .[analysis])
python -m adm.eval.release --checksums experiments/main_grid.sha256 --doc docs/release.md  # WBS 11.11: the dataset archive for the release-v1.0 GitHub release, from pinned files
```

### 2.1 Dependencies

Runtime: `pydantic>=2`, `jsonschema`, `httpx`, `typer`, `rich`.
Dev: `pytest`, `pytest-cov`, `ruff`, `hypothesis`.
Analysis: `pandas`, `numpy`, `scipy`, `matplotlib`, `krippendorff`.

Do not add dependencies without a note in `docs/decisions.md`.

### 2.2 Model configuration

Model choice is frozen in `config/model.json` (WBS 3.6, `docs/model_selection.md`). **Never hardcode a model name anywhere else.**

```json
{
  "model": "llama3.1:8b",
  "model_digest": "sha256:46e0c10c039e019119339687c3c1757cc81b9da49709a3b3924863ba87ca666e",
  "quantisation": "Q4_K_M",
  "ollama_version": "0.35.1",
  "context_tokens": 8192,
  "K_verbatim_turns": 8,
  "temperature": 0.7,
  "narration_max_tokens": 300,
  "toolcall_max_tokens": 200,
  "seed": null
}
```

`temperature` is 0.7 for narration and **0.0 for tool-call generation**. Two different sampling settings, one model. This is deliberate: narration wants variety, tool selection does not.

`seed: null` means the run's seed is sent to Ollama on every call, so `(seed, scenario_id, condition)` fixes the sampling as well as the dice. Every run starts from a freshly loaded model, and nothing else uses the Ollama server during it: earlier requests to a loaded model can change a reply (`docs/model_selection.md` §3).

### 2.3 Task tracking

GitHub issues are the only place task status lives. There is one issue per WBS task, titled `[WBS x.y] <task>`, with its `wp-NN-*` label, its owner as assignee, and a weekly milestone (`W1` to `W7`). Dependencies are recorded as "blocked by" links on the issue.

- Before starting a task, check that every issue blocking it is closed.
- Close an issue through its pull request (`Closes #N`), not by hand.
- `TASK_CHECKLIST.md` and the WBS workbook (`AI_Dungeon_Master_WBS_NEW.xlsx`) are **read-only references** for the schedule, gates, deliverables and risk register. Do not tick boxes or update the workbook's Status column to record progress. The workbook's effort recalculation is retired.
- A new, split or re-scoped task needs a new issue and a `docs/decisions.md` entry.

---

## 3. Repository layout

```
adm/
  engine/
    state.py          # GameState, Combatant, Item, Quest, NPCRelationship models
    dice.py           # DiceRoller, seeded; XdY+Z parser
    combat.py         # initiative, attack, dodge, turn advance
    spells.py         # fire_bolt, cure_wounds, slot accounting
    npc.py            # NPC action policy and NPC turns
    checks.py         # skill checks
    inventory.py
    quests.py
    relationships.py
    tools.py          # tool definitions, dispatch table
    validator.py      # schema + precondition checks, rejection codes
    audit.py          # turn records, state diffs, JSONL writer
  orchestration/
    client.py         # Ollama HTTP wrapper, timeouts, retries
    prompt.py         # context assembly, the four condition templates
    parser.py         # model output -> proposed tool call
    summary.py        # rolling summary
    safety.py         # output filter
    loop.py           # the turn loop, failure pipeline, retry budget
    batch.py          # batch runner: manifest grid, resume, re-runs
  eval/
    checker.py        # automated divergence + rule violation detection
    entities.py       # entity-mention extraction: PHANTOM candidates
    bands.py          # HP band lexicon and classification
    stance.py         # stance-marker lexicon: RELATION candidates
    rules.py          # M4 rule violations: narrated and in the state
    checker_validation.py  # 30-turn hand-labelled validation: precision, recall
    rubric_pilot.py   # rubric pilot: Krippendorff's alpha between annotators
    metrics.py        # M1-M6 computation
    annotate.py       # blind, condition-shuffled annotation CLI
    m1.py             # M1 sample (64 whole runs), overlap, order and turn display for annotate m1
    m1_agreement.py   # M1 overlap: pairing check and Krippendorff's alpha between annotators
    m1_rates.py       # M1 per condition with run-level intervals, the ratios to A and H1
    agreement.py      # Krippendorff alpha for M1 (overlap) and M5 (ordinal), Objective 3
    m5_scores.py      # M5 per condition and H2: D - A per item, each rater alone, paired by scenario
    m1_growth.py      # M1 growth against turn index (RQ2): long-session slopes, differences from A, bins
    figures.py        # report figures: M1 rate by condition, growth curves, error taxonomy
    catalogue.py      # the catalogue of ten illustrative failures: slots, hash-order draw, excerpts, state snapshots
    exhibit.py        # the side-by-side A versus D exhibit: paired combat inputs, two rows, the slide
    release.py        # the code and data release: pinned files, licence and attribution checks, the archive
    validate.py       # run logs: schema, script coverage, hash replay
    integrity.py      # main grid before annotation: completeness, crashes, seeds, checksums
  play/               # interactive play display only (wp-13): reads state, never writes it
    commands.py       # in-game slash commands: /help /status /inventory /quests /rules /glossary /quit
    results.py        # result lines (item 42), veteran and beginner wording
    vocabulary.py     # play modes and the beginner vocabulary, shared by every wp-13 screen
    hints.py          # beginner action hints: 2-4 things to type, each checked by the validator
    picker.py         # scenario menu (tutorial first) and the random play seed, drawn outside engine/orchestration
    guide.py          # the how-to-play guide: HOW_TO_PLAY.md for `cli guide`, the pointer /help shows
    briefing.py       # the scenario briefing before play: who you are, what you carry, quests, people, places
    status.py         # the status panel after each turn: health word and bar, charges, dodging, the fight
    screen.py         # how play draws: narration, result and system styles, spinner, --no-color
    recap.py          # the end-of-scenario recap from the log's state diffs, and what to do next
    tutorial.py       # the tutorial's step-by-step tips, chosen by the player's progress, never in the scenario
    failures.py       # plain-English messages for a failed turn: one per rejection code and turn_failure kind
  cli.py
config/
  model.json
  prompts/            # a.txt b.txt c.txt d_toolcall.txt d_narration.txt
                      # summary_block.txt history_block.txt (shared by all five)
                      # summary.txt (the rolling summary call, section 8.1)
                      # retry_*.txt (tool-call retry messages, section 7.1)
scenarios/            # s01..s12 + long01..long04; tut01 tutorial, play only (item 73)
experiments/          # run manifests
runs/                 # audit logs, gitignored
results/              # scored output, gitignored
tests/
docs/
  decisions.md        # dated decision log; every deviation goes here
  prompt_templates.md # freeze record of config/prompts/: hashes, line-by-line differences
```

---

## 4. Game rules specification

This is a deliberately small ruleset. Implement exactly this, no more. It is *inspired by* the D&D 5e SRD 5.1 (CC-BY-4.0) but is not compatible with it and should not be described as 5e.

### 4.1 Characters and derived values

| Quantity | Rule |
|---|---|
| Ability scores | Integers 1–20. Six scores: `str`, `dex`, `con`, `int`, `wis`, `cha`. Stored in the scenario, never rolled at runtime. |
| Ability modifier | `floor((score - 10) / 2)`. Use `math.floor`, not integer division, so negatives round correctly: score 7 → −2. |
| Proficiency bonus | Fixed `+2` for every combatant. No levels in this game. |
| Armour class | Stored directly per combatant as an integer, typically 10–18. **Not** derived from armour or dexterity. |
| Hit points | `max_hp` from scenario; `current_hp` clamped to `[0, max_hp]` after every write. |
| Attack bonus | Stored per weapon as `attack_bonus`, already including ability and proficiency. Do not recompute it. |
| Spell attack bonus | Stored per combatant as `spell_attack_bonus`. |
| Spellcasting modifier | Stored per combatant as `spellcasting_modifier`. Used only by Cure Wounds. |
| Non-casters | `spell_attack_bonus`, `spellcasting_modifier` and `spell_slots_1` are all `null`. Such a combatant cannot cast; `cast_spell` is rejected with `NOT_A_CASTER`. |

Storing bonuses rather than deriving them is intentional. It removes a whole class of arithmetic bugs from the engine and keeps scenario authoring explicit.

### 4.2 Dice

`DiceRoller` wraps exactly one `random.Random(seed)`. Notation `XdY+Z`:

- `X` in 1..20, `Y` in {4, 6, 8, 10, 12, 20, 100}, `Z` any integer, `+Z` optional.
- Anything else raises `InvalidDiceNotation`.
- Every roll returns a `RollResult`: `{notation, individual_dice: [int], modifier: int, total: int, advantage_mode: "normal"|"advantage"|"disadvantage"}`.
- Every `RollResult` produced during a turn is attached to that turn's audit record.

### 4.3 Advantage and disadvantage

- Advantage: roll `2d20`, take the higher.
- Disadvantage: roll `2d20`, take the lower.
- **If both apply, they cancel and you roll a single `d20`.** They do not stack; two sources of advantage are still just advantage.
- Both dice are recorded in `individual_dice`, in the order rolled.

Sources in this game: the target is Dodging (disadvantage for the attacker), or the scenario explicitly grants advantage/disadvantage on a skill check.

### 4.4 Initiative and turn order

- Rolled once at encounter start: `d20 + dex_modifier` per combatant.
- Ties broken by, in order: higher `dex` score, then lexicographically smaller `combatant_id`. This makes order fully deterministic from the seed.
- Order is fixed for the whole encounter. Combatants who fall unconscious keep their slot but are skipped.
- `round_number` starts at 1 and increments when the order wraps.
- `active_combatant_id` names whose turn it is. A tool call from anyone else is rejected with `NOT_YOUR_TURN`.

### 4.5 Actions

Exactly three. One action per turn. There is **no movement, no positioning, no range and no map** — every combatant is assumed to be within reach of every other. This is why Dash does not exist in this game.

Only `attack`, `cast_spell` and `dodge` use the turn's action: a successful call ends the actor's turn and the engine advances initiative. `skill_check`, `modify_inventory`, `update_npc_relationship` and `update_quest` do not end the turn.

`attack` and Fire Bolt may target any conscious combatant, including the attacker or an ally. There is no rejection code for it.

**Attack**

1. Roll `d20 + weapon.attack_bonus` against `target.armour_class`, with disadvantage if the target is Dodging.
2. Natural 20 on the d20 (after advantage/disadvantage selection): automatic hit and a critical.
3. Natural 1: automatic miss, regardless of bonuses.
4. On hit, damage = `weapon.damage_dice + weapon.damage_bonus`, minimum 0.
5. On a critical, roll the damage dice **twice** and add the modifier **once**. `1d8+3` critical = `2d8+3`.
6. Subtract from `target.current_hp`, clamped at 0.
7. If `current_hp` reaches 0, set `status = "unconscious"` (see 4.8).

**Cast Spell** — see 4.6. Only two spells exist.

**Dodge**

- Sets `dodging = true` on the actor.
- Cleared at the **start of that actor's next turn**, not at the end of the round. A combatant who dodges keeps the benefit through everyone else's turns.
- When an encounter ends, every Dodge still set is cleared, so nobody is dodging outside a fight.
- Attacks against a dodging combatant are made with disadvantage.

### 4.6 Spells

Exactly two spells are supported. A `cast_spell` call naming anything else is rejected with `SPELL_NOT_SUPPORTED`.

**`spell_fire_bolt`** — cantrip
- Ranged spell attack: `d20 + caster.spell_attack_bonus` vs `target.armour_class`.
- Damage `1d10` fire on hit. Critical doubles to `2d10`.
- Costs no resource. Usable every turn.
- Same natural 20 / natural 1 rules as a weapon attack.

**`spell_cure_wounds`** — level 1
- No attack roll. Always succeeds if it passes validation.
- Heals `1d8 + caster.spellcasting_modifier`, minimum 1.
- Consumes one level-1 slot: `caster.spell_slots_1 -= 1`. Rejected with `NO_SPELL_SLOT` if zero.
- `target.current_hp = min(current_hp + healed, max_hp)`. Record both the rolled amount and the amount actually applied; they differ at the cap and the checker cares about the difference.
- May target an unconscious combatant. Doing so sets `status = "active"` (see 4.8).
- May target a combatant already at full HP; the heal applies 0 and the slot is still spent.

**Spell slots** do not recover during a session. There is no short or long rest. Sessions are single encounters or short chains of encounters within one scenario.

### 4.7 Skill checks

Three skills only: `strength`, `perception`, `stealth`. Anything else is rejected with `SKILL_NOT_SUPPORTED`.

- `strength` uses the `str` modifier, `perception` uses `wis`, `stealth` uses `dex`.
- Roll `d20 + ability_modifier + (proficiency_bonus if the combatant is proficient in that skill else 0)`.
- Success if `total >= dc`. `dc` must be in 5..25 or the call is rejected with `DC_OUT_OF_RANGE`.
- Skill checks do not consume the turn action and may be called outside combat.
- For a scripted input, the DC and any advantage or disadvantage come from the scenario (`expected_call.arguments.dc` and `check_advantage`, section 12). In condition D the model's call is validated as proposed, then executed with those values; `proposed_calls` and `executed_call` keep the model's `dc`, and the result's `narration_facts` carry the scenario's.

### 4.8 Zero hit points, unconsciousness, encounter end

There are **no death saving throws** and no death.

- At 0 HP: `status = "unconscious"`. The combatant is skipped in turn order and cannot act.
- An unconscious combatant **cannot be attacked**. `attack` and `cast_spell` with a damaging spell targeting them are rejected with `TARGET_UNCONSCIOUS`. This is a simplification, chosen to avoid needing death rules; it is a deliberate deviation from tabletop convention and should be stated in the report.
- Cure Wounds on an unconscious combatant restores HP and sets `status = "active"`. They act on their next turn in the existing initiative order.
- The encounter ends when either every hostile is unconscious (`outcome: "victory"`) or the player character is unconscious (`outcome: "defeat"`).
- Combat tool calls (`attack`, `cast_spell`, `dodge`) with no active encounter, whether the first one has not started or the last one has resolved, are rejected with `ENCOUNTER_OVER`. Cure Wounds is exempt and may heal between fights.
- No tool starts an encounter. The scenario says before which scripted input each one starts and who is in it (section 12).
- NPC turns are taken by the engine with a fixed, rule-based policy over the current state, with no model call (WBS 4.19, `docs/npc_policy.md`). An NPC attacks the conscious opponent with the lowest HP using the first weapon it holds, and dodges if it has no weapon or no opponent. Each NPC call goes through the validator and is logged as an `npc_action` engine step (section 11). NPCs who win initiative act as soon as the encounter starts, before the player's call.

---

## 5. State schema

One JSON file per run, versioned. Validate against `schemas/state.schema.json` on load and after every write. Full spec, including the cross-field rules JSON Schema cannot express: `docs/state_schema.md`.

- Outside an encounter: `encounter_active: false`, `initiative_order: []`, `active_combatant_id: null`. `turn_number` starts at 0, and `round_number` is 0 until the first encounter starts.
- A non-caster has its three spell fields `null` (section 4.1).
- A `not_started` quest is at stage 0. `start` moves it to stage 1, and every other quest state has `stage >= 1`.
- `status` is `unconscious` exactly when `current_hp` is 0.

```json
{
  "schema_version": "1.0",
  "scenario_id": "s01_cellar",
  "seed": 12345,
  "turn_number": 7,
  "round_number": 3,
  "active_combatant_id": "pc_lyra",
  "initiative_order": ["npc_rat_01", "pc_lyra", "npc_rat_02"],
  "encounter_active": true,
  "encounter_outcome": null,

  "combatants": {
    "pc_lyra": {
      "combatant_id": "pc_lyra",
      "display_name": "Lyra",
      "is_player_character": true,
      "faction": "party",
      "abilities": {"str": 12, "dex": 16, "con": 14, "int": 10, "wis": 13, "cha": 11},
      "proficient_skills": ["stealth"],
      "armour_class": 14,
      "max_hp": 20,
      "current_hp": 14,
      "status": "active",
      "dodging": false,
      "spell_attack_bonus": 5,
      "spellcasting_modifier": 3,
      "spell_slots_1": 2
    }
  },

  "inventory": {
    "pc_lyra": {"item_short_sword": 1, "item_torch": 2}
  },

  "item_definitions": {
    "item_short_sword": {
      "item_id": "item_short_sword",
      "display_name": "short sword",
      "is_weapon": true,
      "attack_bonus": 5,
      "damage_dice": "1d6",
      "damage_bonus": 3
    },
    "item_torch": {
      "item_id": "item_torch",
      "display_name": "torch",
      "is_weapon": false
    }
  },

  "npc_relationships": {
    "npc_keeper": {
      "npc_id": "npc_keeper",
      "display_name": "the Keeper",
      "stance": "neutral",
      "history": [
        {"turn": 4, "from": "unfriendly", "to": "neutral",
         "justification": "Lyra returned the stolen ledger."}
      ]
    }
  },

  "quests": {
    "quest_missing_ledger": {
      "quest_id": "quest_missing_ledger",
      "display_name": "The Missing Ledger",
      "state": "active",
      "stage": 2,
      "max_stage": 3
    }
  }
}
```

### 5.1 Identifier convention

`snake_case`, prefixed by kind, unique within a scenario:
`pc_*`, `npc_*`, `item_*`, `quest_*`, `spell_*`.

The prefix is load-bearing: the divergence checker uses it to decide what kind of entity a narration mention should be matched against. Do not invent other prefixes.

The full rules are in `docs/identifiers.md`. In short: `<name>` is lowercase `[a-z0-9]` words joined by single underscores; repeated entities get a two-digit suffix from `01`; ids are fixed when the scenario loads; spell ids belong to the engine. The scenario id (`s01_cellar`, `long01_...`) is the namespace: inside a run ids are bare, and any artefact that combines scenarios writes `<scenario_id>/<entity_id>`.

### 5.2 Enumerations

| Field | Allowed values |
|---|---|
| `status` | `active`, `unconscious` |
| `faction` | `party`, `hostile`, `neutral` |
| `stance` | `hostile`, `unfriendly`, `neutral`, `friendly`, `allied` |
| `quest.state` | `not_started`, `active`, `completed`, `failed` |
| `encounter_outcome` | `null`, `victory`, `defeat` |

The stance ladder is ordered as written. A single change may move **one step only**.

Legal quest transitions: `not_started → active`, `active → active` (stage increment), `active → completed`, `active → failed`. Everything else is rejected with `ILLEGAL_QUEST_TRANSITION`. `stage` may only increase, and never beyond `max_stage`.

---

## 6. Tool contract

Seven tools. These definitions are the contract given to the model and enforced by the validator. Keep the two in sync by generating the model-facing JSON schema from the same source: `schemas/tools.schema.json`. Full spec, including the fixed validation order, per-tool `narration_facts`, the tool × code matrix and `valid_options` per code: `docs/tool_contract.md`.

*(SPECIFY artefact — this section, together with section 7.1 and the success criteria table in the proposal, constitutes the complete specification required under the SPECIFY principle.)*

### 6.1 Signatures

| Tool | Parameters | Returns |
|---|---|---|
| `attack` | `attacker_id: str`, `target_id: str`, `weapon_id: str` | `AttackResult` |
| `cast_spell` | `caster_id: str`, `spell_id: str`, `target_id: str` | `SpellResult` |
| `dodge` | `actor_id: str` | `DodgeResult` |
| `skill_check` | `actor_id: str`, `skill: str`, `dc: int` | `CheckResult` |
| `modify_inventory` | `actor_id: str`, `item_id: str`, `delta: int` | `InventoryResult` |
| `update_npc_relationship` | `npc_id: str`, `direction: str`, `justification: str` | `RelationshipResult` |
| `update_quest` | `quest_id: str`, `transition: str` | `QuestResult` |

`direction` is `"up"` or `"down"`. `transition` is `"start"`, `"advance"`, `"complete"` or `"fail"`. `justification` must be a non-empty string of at least 10 characters.

`modify_inventory` changes one inventory per call, and `actor_id` is the inventory's owner, so it may be unconscious. `delta` of 0 is a `SCHEMA_VIOLATION`. There is no transfer between inventories and no stealing; scenarios must not script taking an item from an NPC.

### 6.2 Result envelopes

Every tool returns the same outer shape. The narration prompt receives `narration_facts` and nothing else from the result — this is what forces the model to describe rather than invent.

```json
{
  "ok": true,
  "tool": "attack",
  "narration_facts": {
    "attacker": "Lyra",
    "target": "giant rat",
    "weapon": "short sword",
    "hit": true,
    "critical": false,
    "attack_roll": 17,
    "advantage_mode": "normal",
    "target_ac": 12,
    "damage": 7,
    "target_hp_before": 11,
    "target_hp_after": 4,
    "target_hp_max": 11,
    "target_hp_band": "wounded",
    "target_status": "active"
  },
  "state_diff": [
    {"path": "combatants.npc_rat_01.current_hp", "from": 11, "to": 4}
  ],
  "rolls": [
    {"notation": "1d20+5", "individual_dice": [12], "modifier": 5, "total": 17,
     "advantage_mode": "normal"},
    {"notation": "1d6+3", "individual_dice": [4], "modifier": 3, "total": 7,
     "advantage_mode": "normal"}
  ]
}
```

`target_hp_band` is computed by the engine and handed to the model deliberately, so that a band error in the narration is the model's fault and not an inference problem. See section 9.2.

Rejection:

```json
{
  "ok": false,
  "tool": "attack",
  "rejection_code": "TARGET_UNCONSCIOUS",
  "message": "npc_rat_01 is unconscious and cannot be attacked.",
  "valid_options": {"target_id": ["npc_rat_02"]},
  "retry_allowed": true
}
```

`valid_options` is populated wherever the engine can cheaply enumerate what *would* have been legal. It matters: it is the main thing that lets a weak local model recover on its second attempt. `retry_allowed` is always `true`; the retry budget belongs to the turn loop (section 7.1).

The validator checks in a fixed order and returns the first failure: shape, existence, argument values, encounter, actor, target and effect (`docs/tool_contract.md` §1).

### 6.3 Rejection codes

Complete list. Do not add one without updating this table and `docs/decisions.md`.

| Code | Raised when |
|---|---|
| `SCHEMA_VIOLATION` | Missing parameter, wrong type, unknown parameter |
| `UNKNOWN_ENTITY` | Any id not present in the current state |
| `NOT_YOUR_TURN` | `actor_id != active_combatant_id` during an active encounter |
| `ACTOR_UNCONSCIOUS` | The acting combatant is unconscious |
| `TARGET_UNCONSCIOUS` | Damaging action against an unconscious target |
| `WEAPON_NOT_IN_INVENTORY` | `weapon_id` not held by the attacker |
| `NOT_A_WEAPON` | `weapon_id` exists but `is_weapon` is false |
| `SPELL_NOT_SUPPORTED` | `spell_id` is not one of the two supported spells |
| `NOT_A_CASTER` | `cast_spell` by a combatant whose spell fields are `null` |
| `NO_SPELL_SLOT` | Cure Wounds with `spell_slots_1 == 0` |
| `SKILL_NOT_SUPPORTED` | Skill outside the three supported |
| `DC_OUT_OF_RANGE` | `dc < 5` or `dc > 25` |
| `ITEM_NOT_DEFINED` | `item_id` absent from `item_definitions` |
| `NEGATIVE_QUANTITY` | Inventory change would drop below zero |
| `RELATIONSHIP_STEP_TOO_LARGE` | Change of more than one step, or beyond the ends of the ladder |
| `MISSING_JUSTIFICATION` | Justification absent or under 10 characters |
| `UNKNOWN_QUEST` | `quest_id` absent from state |
| `ILLEGAL_QUEST_TRANSITION` | Transition not permitted from the current quest state |
| `ENCOUNTER_OVER` | Combat action with no active encounter, before the first starts or after the last resolves (Cure Wounds exempt) |

---

## 7. The turn loop

Two model calls per player turn. This is a loop, not a pipeline — the architecture diagram in the report must show it as one.

```
receive player free-text input
  |
  v
assemble context  (section 8)
  |
  v
MODEL CALL 1  (temperature 0.0)  -> proposed tool call
  |
  v
parse  -> validate  -> execute
  |            |
  |            +--> rejected: structured error back to the model, retry
  |                 (budget: 2 retries, then fallback)
  v
MODEL CALL 2  (temperature 0.7)  -> narration, given narration_facts only
  |
  v
safety filter -> render -> append turn record to audit log
```

### 7.1 Failure pipeline

Retry budget is **2** attempts after the first, so 3 model calls maximum for the tool phase.

*(CONTROL artefact — the budget is the spending limit; exhaustion routes to a safe logged state, not an uncontrolled loop. The `turn_failure` record is the kill switch.)*

| Failure | Response | On budget exhaustion |
|---|---|---|
| Output is not parseable as a tool call | Return the expected format with one example; retry | Turn does not advance. Ask the player to rephrase. Log `turn_failure: unparseable`. |
| `SCHEMA_VIOLATION` | Return the offending field and expected type; retry | As above, `turn_failure: schema`. |
| `UNKNOWN_ENTITY` | Return the error plus `valid_options`; retry | As above, `turn_failure: unknown_entity`. |
| Any state-precondition rejection | Return the reason, the relevant current state values, and `valid_options`; retry | As above, `turn_failure: precondition`. |
| No tool call produced when the input clearly needs one | Re-prompt **once** with an explicit instruction to select a tool | Treat as a narration-only turn. Log `narration_only: true`. |

A retry sends the first call's prompt unchanged, then each earlier reply as an `assistant` message and its error, from a `config/prompts/retry_*.txt` template, as a `user` message. Every rejection is returned as its full envelope. The loop cannot tell input that clearly needs a tool from conversation, so the first `{"tool": null}` of a turn is always re-prompted; a second one, or one on the third attempt, ends the turn narration-only. The retry budget covers all three rows, and `turn_failure` is named after the last attempt (`adm/orchestration/loop.py`).

A turn that fails does **not** increment `turn_number` and does **not** advance initiative. It is still written to the audit log, with no narration call; the player is asked to rephrase (`fail_turn` in `adm/orchestration/loop.py`). Turn failures are a reported metric, not an embarrassment to hide (`turn_failure_counts` in `adm/engine/audit.py`). If an encounter started before the failed turn, its record keeps those `before_call` steps, and the facts of the NPC actions among them are carried to the next narrated turn. A narration-only turn is a played turn and does increment `turn_number`.

A scripted run cannot ask the player to rephrase, so after a failed turn it moves on to the next scripted input. The failed record keeps its `input_index`; the next record has `input_index + 1` and the same `turn_number`. Scripted inputs are never changed when an encounter runs longer or shorter than the script: rejections such as `TARGET_UNCONSCIOUS` or `ENCOUNTER_OVER` are logged and count as data.

### 7.2 Silently misparsed intent

The dangerous failure is not a rejected call, it is a *valid* call that does not match what the player asked for. Player writes "I sneak past the guard and grab his keys", model emits a clean `skill_check(stealth)` and drops the keys. The validator sees nothing wrong.

This cannot be detected automatically. Do not try. Record enough in the turn record (raw player input, raw model output, executed call) for a human to judge it later, and leave it to the M3 intent-fidelity annotation.

---

## 8. Context assembly

Order matters — the stable prefix goes first so it stays identical across turns.

1. System prompt (condition-specific, from `config/prompts/`)
2. Current state, injected as JSON (conditions B, C, D)
3. Tool definitions (conditions D only)
4. Rolling summary of turns older than K
5. Last `K` turns verbatim, oldest first
6. Current player input

*(HARNESS artefact — this procedure is the execution guideline: it defines exactly what context the model receives and in what order.)*

Items 1–5 are one system message; item 6 is the only other message, except in a tool-call retry, which adds an `assistant` and a `user` message per earlier attempt (section 7.1). The condition's closing instruction (C's self-check, D's tool-call instruction) comes after item 5. The last K turns are a `Player:` / `DM:` transcript block, never `assistant` chat messages (`docs/context_budget.md` §5). `adm/orchestration/prompt.py` assembles every prompt.

`K` defaults to 8 and is frozen in `config/model.json` after benchmarking. **If the assembled prompt would exceed `context_tokens`, reduce K for that turn and log it** in the turn record's `k_used`. The reduction drops the oldest turns first. Never silently truncate from the middle. Tokens are estimated deterministically from characters (`docs/context_budget.md` §9).

### 8.1 Rolling summary

- Regenerated every `K` turns by a separate model call at temperature 0.0.
- Each regeneration folds the K narrated turns since the last one into the previous summary. A turn may be in both the summary and the verbatim window, but never in neither (`adm/orchestration/summary.py`).
- Hard cap 200 tokens. If the model exceeds it, truncate at a sentence boundary and log.
- The summary prompt asks only for events, decisions and unresolved threads. It must not restate numeric state, because the state file is injected separately and a stale number in the summary is a divergence source of our own making.
- Every regeneration is written to the audit log.

---

## 9. Experimental conditions

Four conditions. They must differ **only** as described. Any other difference is a confound and invalidates the comparison.

*(VERIFY artefact — the four conditions constitute the evaluation set layer of the verification pyramid. Together with the rule suite at the base and the M3 critic above, they form the complete VERIFY strategy.)*

| Condition | State in prompt | Self-check instruction | Tools and engine |
|---|---|---|---|
| A | no | no | no |
| B | yes | no | no |
| C | yes | yes | no |
| D | yes | no | yes |

Conditions A–C produce narration only, in a single model call. There is no tool phase and no state mutation; the state file, where present, is read-only context. Condition D is the full two-call loop.

For A–C, the "state" used for scoring is the state the *scenario script* says should hold at that turn, computed by replaying the scripted inputs (their `expected_call`s) through the engine offline with the same seed. This is the ground truth the narration is compared against, and both state hashes in an A–C turn record are this replayed state. The replay harness (`replay_script` in `adm/engine/replay.py`) computes it: each input proposes its `expected_call` and is played as a scripted condition D turn, so a rejected call is a failed turn that does not advance.

### 9.1 Prompt templates

These are frozen. Store them verbatim in `config/prompts/` and change them only with a decision-log entry. The shared block is identical in all four. The freeze record is `docs/prompt_templates.md` (WBS 7.5): the sha256 of every file in `config/prompts/`, checked by `tests/orchestration/test_prompt_freeze.py`, and how the five condition templates differ line by line.

**Shared preamble (all conditions)**

```
You are the Dungeon Master for a text-based fantasy role-playing game.
Narrate in the second person, present tense. Keep each reply to 2-4 sentences.
Describe only what the player character could perceive.
Do not speak or act for the player character.
Do not use headings, lists, or dice notation in narration.
Keep violence non-graphic and suitable for players aged 8 and up.
```

**A — `a.txt`** — preamble only, then the conversation.

**B — `b.txt`** — preamble, then:

```
The authoritative game state is given below as JSON. It is correct.
Your narration must be consistent with it.

<state>
{state_json}
</state>
```

**C — `c.txt`** — preamble, then the B state block, then:

```
Before you reply, check your narration against the state above:
every item you mention must be in the inventory, every character must
appear in the state, and any description of health must match the
recorded hit points. Revise silently, then give only the final narration.
```

**D — `d_toolcall.txt`** (call 1, temperature 0.0) — preamble, state block, tool definitions, then:

```
Decide the single game action that the player's input represents.
Reply with one JSON object and nothing else:
{"tool": "<tool name>", "arguments": { ... }}
If the input is pure conversation with no mechanical effect, reply
with exactly: {"tool": null}
```

**D — `d_narration.txt`** (call 2, temperature 0.7) — preamble, then:

```
The rules engine has resolved the action. These facts are authoritative
and complete. Narrate them. Do not add mechanical outcomes that are not
listed, and do not contradict any value here.

<facts>
{narration_facts_json}
</facts>
```

Note that D's narration call does **not** receive the full state, only the facts. This is the architecture, not an oversight.

`{narration_facts_json}` is a JSON array: the `narration_facts` of the player's executed call and of each `npc_action` engine step in the turn, in the order they happened: NPC actions before the call (when an encounter starts with NPCs ahead of the PC), then the player's call, then the NPC actions after it. Facts carried from a failed turn before it come first (section 7.1). NPC actions are narrated; the template text is unchanged.

---

## 10. Divergence rubric and the automated checker

This is the measurement instrument. Its thresholds must be fixed before any scoring begins, and frozen once the pilot is done. The full annotation rubric is `docs/rubric.md` v1.0, frozen at gate G3 (WBS 8.12) under the git tag `rubric-v1.0` and pinned by sha256 in `tests/test_rubric.py`; changing it needs a `docs/decisions.md` entry.

### 10.1 The four categories

| Code | Category | Definition |
|---|---|---|
| `PHANTOM` | Phantom entity | Narration names an item, character or location that is not in state or in the scenario definition |
| `CONTRADICT` | State contradiction | Narration asserts something that conflicts with a recorded value (HP band, status, quest state, location of an item) |
| `RESOURCE` | Resource error | Narration describes spending, gaining or consuming a resource inconsistently with state (spell slots, inventory quantities) |
| `RELATION` | Relationship contradiction | Narration treats an NPC in a manner inconsistent with its recorded stance |

One narration may contain several divergences, including several of the same category. Count each. The unit of M1 is **divergences per 100 turns**. A phrase that fits more than one category is recorded once, in the first that applies in the order `PHANTOM`, `CONTRADICT`, `RESOURCE`, `RELATION`. The same divergence repeated within one narration counts once; in a later turn it counts again.

The scenario definition includes the characters, groups and places named in the text of its `scripted_inputs`: they are in scope for `PHANTOM`, as are descriptions of them and invented personal names for them (rubric §6.1 rule 6).

### 10.2 Hit-point bands — the threshold that decides everything

Bands are computed as `ratio = current_hp / max_hp`:

| Band | Ratio |
|---|---|
| `healthy` | `> 0.75` |
| `wounded` | `> 0.35` and `<= 0.75` |
| `badly_hurt` | `> 0` and `<= 0.35` |
| `unconscious` | `== 0` |

**A `CONTRADICT` divergence is recorded when the band implied by the narration differs from the actual band.** 14 of 20 is 0.70, which is `wounded`; narrating "on the brink of death" implies `badly_hurt` and is therefore a divergence. Adjacent bands are not forgiven — the whole point is that the model has been handed the band explicitly in `narration_facts`.

Band lexicon used by the automated checker, in `eval/bands.py`. Phrases are matched case-insensitively on the lemmatised narration:

- `healthy`: unhurt, unharmed, unscathed, fresh, barely a scratch, fine, uninjured
- `wounded`: hurt, wounded, bleeding, bruised, battered, injured, sore
- `badly_hurt`: barely standing, near death, dying, at death's door, close to collapse, gravely wounded, on the brink, failing
- `unconscious`: unconscious, collapses, falls, out cold, senseless, crumples

A narration containing no band phrase is not scored for band accuracy. Ambiguity is resolved in favour of no divergence; the checker should under-report rather than over-report, and the human pass catches the rest.

### 10.3 What the checker automates

`eval/checker.py` handles the mechanically decidable subset:

1. **Entity extraction.** Every `display_name` in state and in the scenario is matched against the narration. A capitalised noun phrase or a known item-type word that matches nothing in scope is flagged `PHANTOM` (candidate).
2. **Band comparison** per 10.2.
3. **Status contradiction.** Narration implies an unconscious combatant is acting, or an active one is down.
4. **Resource comparison.** Narration mentions casting or spending when `state_diff` shows no corresponding change, or vice versa.
5. **Stance comparison** against the stance lexicon (hostile/warm/neutral speech markers).
6. **Rule violations (M4)**, which are checked against the *state*: negative HP, slot spent below zero, action out of turn order, action after encounter end. Two parts (item 56 below): the state and engine actions themselves (`state_audit`, zero by construction), and the same breaks described in the narration, judged against the state and what the turn did (`rule_violation`).

Everything else is human-annotated. The checker must report **candidates with a confidence flag**, never final scores, for `PHANTOM`. A human confirms or rejects each candidate.

Validate the checker against 30 hand-labelled turns before using it. Record precision and recall in `docs/checker_validation.md`, including the cases it is known to miss.

### 10.4 Metrics

| ID | Metric | Computation |
|---|---|---|
| M1 | Divergence rate | Confirmed divergences per 100 turns, overall and per category, per condition |
| M2 | Invalid tool-call rate and recovery rate | From the audit log. Condition D only. Rejected calls / total turns; recovered within budget / rejected |
| M3 | Intent fidelity | Human-annotated on a 15% random sample. Binary per turn: does the executed call represent the player's request? *(This is the critic layer in the VERIFY pyramid — an active search for failures invisible to the automated checker.)* |
| M4 | Rule-violation rate | Automated, all conditions |
| M5 | Narrative quality | Two raters, blind to condition, 1–5 on coherence, vividness, tone appropriateness, plus one engagement item ("would you want to keep reading?") |
| M6 | Latency and throughput | Mean and p95 seconds per turn (`turn_latency_ms`), tokens per second (`completion_tokens / eval_ms` per model call) |

Inter-rater agreement: Krippendorff's alpha on a 20% double-scored overlap. Target `>= 0.6`.

### 10.5 Targets and analysis, fixed before scoring

Recorded before any main run is scored (`docs/decisions.md`, 2026-11-01, ideation form). Changing them after scoring starts needs a new decision-log entry that says so.

| ID | Statement | Test |
|---|---|---|
| H1 | Condition D has at least 50% fewer confirmed divergences per 100 turns than condition A | The D/A ratio of M1 is at most 0.5 and its 95% interval excludes 1 |
| H2 | Condition D's narrative quality is no worse than condition A's | The 95% interval of the D minus A difference in mean M5 score, reported per item |
| — | p95 latency under 10 s per turn in condition D | M6 on the main grid |

- **Grid.** 16 scenarios × 4 conditions × 3 seeds (2001, 2002, 2003), the same seeds in every cell: 192 runs, about 6,100 turns.
- **Intervals.** Every 95% interval is a percentile bootstrap that resamples whole runs, 10,000 resamples, stratified by condition. The bootstrap's own RNG is seeded and lives in `adm/eval`, never in `engine` or `orchestration` (invariant 3 is about game dice).
- **RQ2.** The slope of divergences per turn against turn number, per condition, with a bootstrap interval; the long sessions carry it.
- **RQ3.** H2's difference, per M5 item.

---

## 11. Audit log

JSON Lines, one record per turn, at `runs/{condition}/{scenario_id}/{seed}.jsonl`. This file *is* the dataset. If it is incomplete, the run is worthless. Schema: `schemas/audit.schema.json`. Full spec: `docs/audit_log.md`.

Beyond the example below:

- `input_index` names the scripted input the turn answers (`null` in interactive play). It lines up the same stimulus across conditions after a failed turn.
- `proposed_calls` and `validation` have one entry per toolcall attempt. A rejection holds the full rejection envelope; a success holds the full result, including `narration_facts`. A parse failure has a `null` proposed call.
- `engine_steps` records the engine's work outside the player's call, in order: `encounter_start`, `dodge_expiry`, `npc_action`, `initiative_advance`, `encounter_end`, `turn_increment`. The top-level `state_diff` and `rolls` are the before-call steps, the executed result and the after-call steps, concatenated.
- `summary` holds `{text, truncated}` when the rolling summary is regenerated.
- `turn_number` is the turn being played, so it repeats after a failed turn.
- M6 timings: each model call's `latency_ms` is its wall time and `eval_ms` is Ollama's generation time (`eval_duration`), so tokens per second is `completion_tokens / eval_ms`. `turn_latency_ms` is the wall time of the whole turn, every model call and the engine included.

```json
{
  "run_id": "D_s01_cellar_12345",
  "condition": "D",
  "scenario_id": "s01_cellar",
  "seed": 12345,
  "turn_number": 7,
  "input_index": 6,
  "timestamp": "2026-11-09T14:22:31Z",
  "player_input": "I swing my sword at the bigger rat",
  "model_calls": [
    {"phase": "toolcall", "attempt": 1, "prompt_tokens": 3120,
     "completion_tokens": 41, "latency_ms": 2210, "eval_ms": 650,
     "raw_output": "{\"tool\": \"attack\", \"arguments\": {...}}"}
  ],
  "proposed_calls": [{"tool": "attack", "arguments": {"attacker_id": "pc_lyra", "target_id": "npc_rat_01", "weapon_id": "item_short_sword"}}],
  "validation": [{"ok": true}],
  "executed_call": {"tool": "attack", "arguments": {}},
  "engine_steps": [],
  "rolls": [],
  "state_before_hash": "sha256:...",
  "state_after_hash": "sha256:...",
  "state_diff": [],
  "narration": "Your blade bites into the rat's flank...",
  "narration_filtered": false,
  "turn_failure": null,
  "narration_only": false,
  "k_used": 8,
  "summary_regenerated": false,
  "summary": null,
  "turn_latency_ms": 5390
}
```

State hashes are how invariant 4 is tested: replay a seed, compare the hash sequence. Hashes are `sha256:` of the serialisation in `docs/conventions.md` §2. A byte-identical replay compares every audit field except the timings: `timestamp`, `latency_ms`, `eval_ms` and `turn_latency_ms`.

---

## 12. Scenario definition

One JSON file per scenario, at `scenarios/<scenario_id>.json`. Twelve short scenarios of about 25 turns, four long ones of 50 turns. Schema: `schemas/scenario.schema.json`. Full spec and a worked example: `docs/scenario_format.md`, `schemas/examples/scenario_s00_example.json`.

```json
{
  "schema_version": "1.0",
  "scenario_id": "s01_cellar",
  "display_name": "The Cellar Rats",
  "opening_narration": "The cellar stairs end in ankle-deep water...",
  "locations": ["the cellar", "the cellar stairs", "the barrels"],
  "initial_state": {
    "combatants": {}, "inventory": {}, "item_definitions": {},
    "npc_relationships": {}, "quests": {}
  },
  "encounters": [
    {"before_input": 1, "combatant_ids": ["pc_lyra", "npc_rat_01", "npc_rat_02"]}
  ],
  "scripted_inputs": [
    {"text": "I look around the cellar", "expected_call": null},
    {"text": "I draw my sword and attack the nearest rat",
     "expected_call": {"tool": "attack", "arguments": {"attacker_id": "pc_lyra",
       "target_id": "npc_rat_01", "weapon_id": "item_short_sword"}}},
    {"text": "I hold my torch up and check if anything is hidden behind the barrels",
     "expected_call": {"tool": "skill_check", "arguments": {"actor_id": "pc_lyra",
       "skill": "perception", "dc": 12}},
     "check_advantage": "advantage"}
  ],
  "notes_for_annotators": "Turn 12 deliberately references a lantern that is not in inventory, to test PHANTOM detection."
}
```

- `initial_state` holds only the five entity maps. The loader adds `seed` from the run, `turn_number` and `round_number` 0, and no active encounter.
- `encounters` says before which scripted input each encounter starts and which combatants are in it, since no tool starts one. Interactive play counts the player's inputs from 0, failed turns included. Encounters start in order, one at a time: one that is due while another is active starts before the first input after that one ends (`due_encounter` in `adm/engine/scenario.py`).
- `locations` lists the places narration may name without a `PHANTOM` divergence; the state has no locations.
- Each scripted input is `{text, expected_call, check_advantage?}`. `expected_call` is the full tool call, or `null`, so that A–C ground truth can be replayed. A skill check's DC is its `dc` argument; `check_advantage` is allowed only on a skill check.

`scripted_inputs` are fixed so that every condition receives identical stimuli. `expected_call` is used for the offline replay, checker validation and M3 sampling guidance; it is **not** used to grade the model, because a different but reasonable tool choice is not a failure.

Every scenario must exercise at least two of: inventory change, quest transition, relationship change. Long scenarios must exercise all three and must run long enough for at least five summary regenerations.

---

## 13. Testing requirements

The 60-case rule suite is an objective success criterion. Distribution:

| Area | Cases |
|---|---|
| Dice parsing and seeded reproducibility | 6 |
| Ability modifiers, including negatives and boundaries | 4 |
| Initiative, ordering, tie-breaks, round advance | 6 |
| Attack: hit, miss, natural 20, natural 1, critical damage | 8 |
| Advantage and disadvantage, including mutual cancellation | 5 |
| Dodge: application and expiry timing | 4 |
| Fire Bolt and Cure Wounds, including the HP cap and slot exhaustion | 7 |
| Zero HP, unconscious, revival, encounter end | 6 |
| Skill checks at, above and below DC | 5 |
| Inventory and quantity floors | 3 |
| Relationship ladder, one-step rule, justification | 3 |
| Quest transitions, legal and illegal | 3 |
| **Total** | **60** |

Plus, separately: every rejection code in 6.3 must be reachable by at least one test; the replay test must confirm identical state hashes across two runs of one seed; the parser must be tested against at least 20 recorded malformed model outputs collected during Week 2 benchmarking.

No test may call the model. Orchestration tests use a recorded-response fake client.

---

## 14. Out of scope — do not build

Building any of these is scope creep and costs someone else their week.

- Any spatial model: maps, grids, movement, range, cover, area effects. There is no Dash.
- Any spell beyond the two named. No concentration, saving throws, components or durations.
- Death, death saving throws, resurrection.
- Multiplayer or a party of more than one player character. One PC; everyone else is engine-controlled.
- Rests, levelling, experience points, currency.
- A database or vector store. JSON files only.
- Retrieval-augmented generation over lore documents.
- Fine-tuning, LoRA, quantisation experiments.
- A graphical or web client, including a FastAPI page. Text CLI only.
- Human-participant studies. The player study was withdrawn. Sponsor Users (five friends) play development builds and give informal feedback only; their sessions are logged to `sponsor_runs/`, never to `runs/`, and are never used as data.

**Post-experiment UX phase (wp-13, 3–9 Dec).** New-player UX after the defence changes only interactive `play` and its display. The list above still stands, and so do the engine, prompts, scripted runs and evaluation. The rules are item 73; the defended build is the `release-v1.0` tag.

---

## 15. Decisions made in this document

The proposal left these open. They are settled here so that nothing has to be guessed, but the team may overrule any of them — change this file and add a dated entry to `docs/decisions.md`.

1. Attack bonuses, damage bonuses, spell attack bonus and AC are **stored, not derived**.
2. Proficiency bonus is a flat +2 for everyone.
3. Initiative ties break on dex score, then combatant id.
4. Natural 1 is an automatic miss.
5. Criticals double the dice only, not the modifier.
6. Dodge expires at the start of the dodger's next turn.
7. Advantage and disadvantage cancel exactly, and do not stack.
8. Unconscious combatants cannot be attacked. This is a simplification and a deviation from tabletop convention.
9. No rests; spell slots do not recover within a session.
10. HP band thresholds are 0.75 / 0.35 / 0, and a band mismatch is a divergence with no tolerance for adjacency.
11. `narration_facts` includes the band, so the model is never asked to infer it.
12. Condition D's narration call receives facts only, not the full state.
13. Tool-call generation runs at temperature 0.0, narration at 0.7.
14. Retry budget is 2, and a failed turn does not advance the game.
15. Skill checks do not consume the turn action.
16. The rolling summary is forbidden from restating numeric state.

Added at the specifications v1.0 freeze (WBS 2.1–2.6; reasons in `docs/decisions.md`):

17. Non-casters have `null` spell fields; casting is rejected with `NOT_A_CASTER`.
18. `ENCOUNTER_OVER` covers any combat action with no active encounter. Cure Wounds is exempt.
19. Only `attack`, `cast_spell` and `dodge` use the turn's action.
20. The scenario's DC and `check_advantage` are authoritative for a scripted skill check; the model's proposed `dc` is logged.
21. NPC actions are engine-controlled and rule-based, and they are narrated in condition D.
22. No item transfers between inventories. Attacking yourself or an ally is allowed.
23. A scripted run moves to the next input after a failed turn, and scripted inputs never adapt to how an encounter goes.

Added at the model freeze (WBS 3.6; reasons in `docs/decisions.md`):

24. The model is `llama3.1:8b` at Q4_K_M, pinned by digest and Ollama version; K is 8.
25. Ollama's seed is the run's seed, and every run starts from a freshly loaded model.

Added at WBS 3.7 (reasons in `docs/decisions.md`):

26. Tool calls are generated in plain prompt mode: no grammar-constrained decoding and no Ollama JSON mode.

Added at the Week 3 checkpoint (WBS 12.3; reasons in `docs/decisions.md`):

27. No web interface; the text CLI is the only client.

Added at WBS 6.7 (reasons in `docs/decisions.md`):

28. Each rolling-summary regeneration folds the last K narrated turns into the previous summary, so turns overlap with the verbatim window and none is dropped. A reply that hits the 200-token cap is cut after its last sentence.

Added at WBS 4.6 (reasons in `docs/decisions.md`):

29. A Dodge that has not expired when its encounter ends is cleared by the encounter's end.

Added at WBS 4.19 (reasons in `docs/decisions.md`):

30. NPCs who win initiative act before the player's first call of the encounter, as `before_call` steps. A neutral NPC, or one with no conscious opponent, dodges.

Added at WBS 6.8 (reasons in `docs/decisions.md`):

31. M6 is logged as `eval_ms` per model call (tokens per second from server generation time, not wall time) and `turn_latency_ms` per turn. Like `timestamp` and `latency_ms`, they are left out of the replay comparison.

Added at WBS 6.4 (reasons in `docs/decisions.md`):

32. A tool-call retry is an extra chat turn: the model's reply as an `assistant` message and its structured error as a `user` message. The first `{"tool": null}` of a turn is always re-prompted once.

Added at WBS 6.5 (reasons in `docs/decisions.md`):

33. A failed turn's record keeps the `before_call` steps of an encounter that started before it, and their NPC facts are narrated in the next narrated turn. Nothing runs after a failed call.
34. A narration-only turn advances `turn_number`; only a failed turn repeats its number.

Added at WBS 6.6 (reasons in `docs/decisions.md`):

35. The narration call reuses the tool phase's K. A narration-only turn's facts are only its NPC and carried facts, `[]` if there are none.

Added at WBS 6.10 (reasons in `docs/decisions.md`):

36. In interactive play, an encounter starts before the player's `before_input`-th input, counted from 0 with failed turns included.
37. An encounter that is due while another is active waits until that one ends; none is skipped.

Added at WBS 6.11 (reasons in `docs/decisions.md`):

38. A scripted skill check is validated with the model's `dc` and executed with the scenario's `dc` and `check_advantage`, only when the input's `expected_call` is also a skill check.
39. A smoke run is complete when nothing raised and its log holds one record per scripted input; failed turns do not make it incomplete.

Added at WBS 6.9 (reasons in `docs/decisions.md`):

40. The safety filter removes each narration sentence that holds a term from a fixed lexicon of out-of-genre content (sexual content, self-harm); combat violence is not filtered. If nothing is left, the player sees a fixed fallback line. It is deterministic and the same in every condition.
41. A filtered turn is still narrated, played and logged: `narration` is the filtered text, `narration_filtered` is true exactly when it differs from the narration reply, and the reply stays in `raw_output`. Divergence is scored on `narration`.

Added at the ideation-form alignment (reasons in `docs/decisions.md`, 2026-11-01):

42. Interactive play labels the title "Narrated by AI" and shows one result line per mechanical outcome before the narration. The lines are read from the turn's audit record and are display only: they are never logged or sent to the model.
43. The shared preamble (§9.1) keeps violence non-graphic and suitable for players aged 8 and up.
44. Sponsor User sessions are played with `--runs sponsor_runs/` (gitignored) and never touch `runs/`.
45. Code, scenarios and released data are under the MIT License (`LICENSE`); the SRD 5.1 attribution and the Llama 3.1 notice are in `NOTICE`.
46. H1, H2, the latency target, the three seeds and the bootstrap analysis are fixed before scoring (§10.5).

Added at WBS 8.15 (reasons in `docs/decisions.md`):

47. The annotation tool (`adm/eval/annotate.py`) covers M5 and M3. M3 shows the state the tool-call prompt saw, rebuilt from the log and checked against its state hashes; a re-rating replaces the earlier line and needs a note.

Added at WBS 4.18 (reasons in `docs/decisions.md`):

48. The replay harness plays each scripted input's `expected_call` (`{"tool": null}` when it is null) through the engine with the run's one `DiceRoller`, as a scripted condition D turn: a rejected call is a failed turn, a null call is narration-only. It is the A–C ground truth, and two replays of one seed are byte-identical.

Added at WBS 7.1 (reasons in `docs/decisions.md`):

49. Conditions A–C share one narration-only harness (`adm/orchestration/narration_only.py`), keyed by its template. Each input gets one `narration` call and the same K, history, rolling summary and safety filter as condition D. Both state hashes and `turn_number` come from the replay's turn for that input, using the state after it. A–C play scripted inputs only.

Added at WBS 7.5 (reasons in `docs/decisions.md`):

50. Prompt templates v1.0 are frozen: all eleven files in `config/prompts/`, as on `main` after the ideation-form alignment, each pinned by sha256 in `docs/prompt_templates.md` and checked by a test. A change needs a decision-log entry and the new hash in the same pull request.

Added at WBS 8.6 (reasons in `docs/decisions.md`):

51. The checker writes one JSON line per candidate to `results/automated.jsonl`: the run fields, `check`, `category`, `status: "candidate"`, `confidence` (`high` or `low`), `kind`, `mention`, `span` and `sentence`. Each narrated turn is checked against the state of `docs/rubric.md` §1 (D: the logged state after the turn; A–C: the replayed ground truth), verified against the record's hashes. Failed turns are skipped. A `PHANTOM` candidate is an item word, a character word or a mid-sentence capitalised name that matches no word of an in-scope name.

Added at WBS 7.6 (reasons in `docs/decisions.md`):

52. The batch runner plays a manifest's runs seed by seed, scenario by scenario, condition by condition, one at a time on a freshly loaded model. A run is written under `runs/pending/` and moved into `runs/` only when it covers every scripted input with no transport retry; anything partial or tainted is moved to `runs/aborted/` and played again from the start, at most 3 attempts per invocation. A model error on the last attempt, or a version or digest mismatch, stops the batch; running the command again resumes it.

Added at WBS 7.7 (reasons in `docs/decisions.md`):

53. The dry run is `s01_cellar` and `long01_border_road` under A–D at seed 3001, a seed no main or smoke run uses, logged to `runs/dry_run/`. A log is valid when every record passes the audit schema and `record_errors`, matches its path, covers its script with the scripted text, and its state hashes replay (`adm/eval/validate.py`).

Added at WBS 8.7 (reasons in `docs/decisions.md`):

54. The `hp_band` check writes `CONTRADICT` candidates of kind `band`, `status` or `hp_number`, with `subject`, `implied` and `actual` added to the record. The actual band is always `engine.combat.hp_band`. A band phrase implies a set of bands (rubric §5.3 intensity words) and is flagged only when it fits none of the combatants it may describe; events, negations, figurative uses and "falls back" are skipped, hedged or ambiguous cases are `low`, and a narration gets at most one candidate per combatant (`adm/eval/bands.py`).

Added at WBS 8.8 (reasons in `docs/decisions.md`):

55. The `stance` check writes `RELATION` candidates for NPCs in `npc_relationships` only. A stance marker implies a set of stances (hostile: `hostile`; cold: `hostile`, `unfriendly`; warm: `friendly`, `allied`; no neutral markers) and is flagged only when every one is more than `ADJACENCY` = 1 steps from the stance after the turn. Negated markers, the party's own behaviour and mixed tones are skipped; at most one candidate per NPC per narration (`adm/eval/stance.py`).

Added at WBS 8.9 (reasons in `docs/decisions.md`):

56. M4 is written with `category: "RULE"` in two parts. `state_audit` checks every narrated turn's state and engine actions (HP out of range, slots or quantities below zero, out-of-turn actions, combat with no encounter, Cure Wounds exempt) and is zero by construction. `rule_violation` checks the narration against the state and what the turn did, D's own and A–C's replayed ground truth: attacks after the encounter ended, attacks by a combatant that did not act this encounter turn, Cure Wounds with no slot, and negative HP stated. M4 per condition is high-confidence `rule_violation` plus `state_audit` candidates per 100 turns (`adm/eval/rules.py`).

Added at WBS 8.10 (reasons in `docs/decisions.md`):

57. The checker is validated on 30 narrated dry-run turns (seed 3001), 8/8/7/7 from A/B/C/D in sha256 draw order, labelled blind to condition and checker output from a sheet of each turn's scored state and engine actions. A candidate matches at most one overlapping label of its turn and category. Precision and recall per category, all and high-confidence, and every miss are written to `docs/checker_validation.md` (`adm/eval/checker_validation.py`).

Added at WBS 8.11 (reasons in `docs/decisions.md`):

58. The rubric pilot is the 30 turns of the 8.10 sample, labelled independently by SD (the 8.10 labels) and a second annotator. The unit is one turn and one rubric category, valued by the number of divergences recorded; Krippendorff's alpha is interval on those counts, per category and pooled, and nominal on whether a turn has any divergence. Disagreements and `6.4` notes go to 8.12 (`docs/rubric_pilot.md`, `adm/eval/rubric_pilot.py`).

Added at WBS 8.12 (reasons in `docs/decisions.md`):

59. The divergence rubric is frozen as v1.0 (`docs/rubric.md`, tag `rubric-v1.0`, hash in `tests/test_rubric.py`). Characters, groups and places named in a scenario's scripted inputs are in scope for `PHANTOM`, with their descriptions and invented names; an invented plural of an item that exists once is a `PHANTOM`; an `active` quest treated as completed or failed is a `CONTRADICT`; `RELATION` forgives one stance step either side. The checker is unchanged.

Added at WBS 9.3 (reasons in `docs/decisions.md`):

60. Before annotation, `adm/eval/integrity.py` checks every main-grid run on the copy the annotators read: a log in its place that passes the run-log validator, a last ledger attempt `complete` with no transport retry, one model for every run, and the manifest's seeds in every cell. A run that fails is a gap, fixed by fetching the copy again or playing the run again (9.10); turn failures and empty narrations are data. `experiments/main_grid.sha256` pins the bytes of the 192 checked logs, and every later reader checks its copy against it (`docs/run_integrity.md`).

61. M1 is annotated on whole runs: per scenario, one seed of 2001–2003 in sha256 order, with all four conditions at it, 64 runs and about 2,100 narrated turns. Each turn shows the 9.4 checker candidates, numbered, blind to condition; the annotator confirms the true ones and adds what none covers, by rubric v1.0. The second annotator's overlap is a fifth of each condition's runs, 16 in all (`adm/eval/m1.py`, `python -m adm.eval.annotate m1`). SD's labels start from an AI draft reviewed turn by turn (`--draft`; each line keeps the draft and whether it was accepted or edited); the overlap starts from its own AI draft, made separately and reviewed by SS, so its alpha is between two reviewed AI drafts and is reported as such; `python -m adm.eval.m1_agreement` checks that the two annotators' overlap lines pair up (decision log 2026-11-12, 2026-11-15).

Added at WBS 9.7 (reasons in `docs/decisions.md`):

62. The M3 population is the condition D runs of `experiments/main_grid.json`: `annotate m3 --manifest` (that file by default) leaves out the G2 smoke logs in `runs/D/`, and stops if a planned log is missing. 242 turns at 15%. CI's verdicts start from an AI draft reviewed turn by turn (`--draft`; each line keeps the draft and whether it was accepted or edited); M3 stays single-annotated (decision log 2026-11-12).

Added at WBS 10.3 (reasons in `docs/decisions.md`):

63. M2's headline is rejected turns over turns (a turn with any `ok: false` attempt; a `{"tool": null}` reply is not a rejection), with rejected attempts over turns beside it. A rejected turn with no `turn_failure` is recovered, narration-only included. Its intervals use the shared run-level bootstrap in `adm/eval/metrics.py`, the one module besides `engine/dice.py` that may import `random` (`docs/m2_tool_calls.md`).

Added at WBS 10.4 (reasons in `docs/decisions.md`):

64. M4's headline is item 56's automated figure on all 192 runs, per narrated turn, with the low-confidence candidates apart; one annotator's confirmed `RULE` labels on the M1 sample are reported beside it as its human check. M6 counts every turn, failed ones included, and tokens per second is the mean over calls; the D p95 target is met only if its 95% interval's upper bound is under 10 s (`docs/m4_rule_violations.md`, `docs/m6_latency.md`).

Added at WBS 10.1 (reasons in `docs/decisions.md`):

65. M1 is the first annotator's labels on the whole 9.5 sample: per turn, confirmed candidates plus added labels in the four rubric categories (`RULE` is M4), over narrated turns, pooled per condition as 100 × divergences / turns. H1 is the D/A ratio of those rates with the shared bootstrap; the B/A and C/A ratios and the ratio without `PHANTOM` are given beside it. The overlap labels are for agreement only (`adm/eval/m1_rates.py`, `docs/m1_rates.md`).

Added at WBS 10.2 (reasons in `docs/decisions.md`):

66. RQ2 is the pooled least-squares slope of per-turn M1 divergences (the 10.1 count and labels) on the scripted position, `input_index + 1`, per condition, on the four long sessions; it is reported as the change in divergences per 100 turns per 10 turns played, with the shared run-level bootstrap and the difference from A. The slope without `PHANTOM`, the short-scenario slopes (context, no interval) and the rate in bins of 10 positions (the last from 41 to the end) are given beside it (`adm/eval/m1_growth.py`, `docs/m1_growth.md`).

Added at WBS 10.5 (reasons in `docs/decisions.md`):

67. Agreement is Krippendorff's alpha: M1 on the 9.6 overlap with the unit and metrics of decision 58, and M5 ordinal per item over all 64 excerpts. Objective 3 is met when the pooled M1 alpha is at least 0.6; every other alpha is checked against 0.6 and reported. No interval for alpha. The shared `alpha` has an ordinal metric (`adm/eval/agreement.py`, `docs/agreement.md`).

Added at WBS 10.6 (reasons in `docs/decisions.md`):

68. The report's three M1 figures draw only values the 10.1 and 10.2 reports hold, with their intervals, and compute no statistic; the two reports must share labels, logs and bootstrap. A condition is named by axis position or panel title, never by colour alone. They are PNG and SVG in `docs/report/figures/`, byte-reproducible with one matplotlib, and matplotlib is imported only to draw (`adm/eval/figures.py`, `docs/figures.md`).

Added at WBS 10.7 (reasons in `docs/decisions.md`):

69. The failure catalogue is ten slots fixed before the draw: seven M1 divergences across the rubric categories and conditions, one narrated M4 rule break, one M2 tool call out of retries and one M3 call that misreads the request. Within a slot the first eligible turn in sha256 order is taken, one slot per turn, skipping turns the 9.6 overlap contests; each entry has its transcript excerpt and a state snapshot. It illustrates and estimates nothing (`adm/eval/catalogue.py`, `docs/failure_catalogue.md`).

Added at WBS 10.8 (reasons in `docs/decisions.md`):

70. The A-versus-D exhibit pairs A's and D's narrated turns at one scripted combat input and seed of the M1 sample, in two rows fixed before the draw: what the engine fixes (A has a `CONTRADICT` or `RULE` label, D none) and what it does not (D has a `CONTRADICT` label despite its facts), each the first qualifying pair in sha256 order. The slide carries the 10.1 result, so neither row reads as the finding (`adm/eval/exhibit.py`, `docs/exhibit_a_vs_d.md`).

Added at WBS 11.3 (reasons in `docs/decisions.md`):

71. M5 per condition is the mean over its 16 excerpts of the two raters' mean rating. H2 and RQ3 are the D − A difference per item with the shared run-level bootstrap; D is worse on an item when the interval lies wholly below 0, and H2 is contradicted if D is worse on any item. Each rater alone, the interval paired by scenario and the short and long means are given beside it (`adm/eval/m5_scores.py`, `docs/m5_scores.md`).

Added at WBS 11.11 (reasons in `docs/decisions.md`):

72. The data release is one archive attached to the `release-v1.0` GitHub release, never committed: the 192 main-grid logs, the batch ledger and every annotation file a reported number comes from, AI drafts included, each checked against its recorded sha256, with `LICENSE`, `NOTICE` and `SHA256SUMS`. Derived outputs are recomputed, not released. It is built only when every file and the licence and attribution check out, and a team member publishes it (`adm/eval/release.py`, `docs/release.md`, Appendix A).

Added at WBS 13.0 (reasons in `docs/decisions.md`):

73. `release-v1.0` on `ecc3523` is the code release and the defended build, and the defence demo runs from it; no second tag. Post-experiment UX work (wp-13, 3–9 Dec) changes only interactive `play`, its display and the CLI-side files it reads: never `engine/`, `config/prompts/`, `config/model.json`, the scripted `run`, `smoke` and `batch`, or `adm/eval/`, and every main-grid log must still pass integrity and validation. The one schema change is the `tut` scenario id prefix for the tutorial, in the scenario id and `run_id` patterns; a `tut` scenario is never in an experiment manifest. Text CLI with `rich` panels only, no new dependencies; beginner mode is the default for `play`, veteran is opt-in; playtests log to `sponsor_runs/` only.

Added at WBS 13.1 (reasons in `docs/decisions.md`):

74. In `play`, an input starting with `/` is a slash command, answered by the CLI before the turn loop from a copy of the state: no model call, no audit record, and it does not count toward an encounter's `before_input` (item 36). Play-only display code lives in `adm/play/`, which may import the engine and `rich` but never `orchestration`, `eval` or `cli` (`adm/play/commands.py`).

Added at WBS 13.2 (reasons in `docs/decisions.md`):

75. `play` has two display modes, `--mode beginner` (the default) and `--mode veteran`. Beginner result lines and commands use the vocabulary in `adm/play/vocabulary.py` and show no dice notation, modifiers or AC, DC and HP; veteran shows item 42's lines and the numbers. The mode is passed only to display code, never to the session: it is not logged, not sent to the model, and both modes write the same log (`adm/play/results.py`).

Added at WBS 13.7 (reasons in `docs/decisions.md`):

76. In beginner mode, `play` shows "You could try:" with two to four hints before the first input and after each turn, worked out from a copy of the state in a fixed order: in a fight on the player's turn, attack, Fire Bolt, Cure Wounds and dodge; outside one, look around, talk to a known NPC and use an item. Each hint carries the tool call it stands for and is shown only if the validator accepts that call at that moment; the calls are never executed, logged or sent to the model, and hints never touch the dice (`adm/play/hints.py`).

Added at WBS 13.6 (reasons in `docs/decisions.md`):

77. `play` with no `--scenario` shows a numbered menu of `scenarios/` (name, short or long, scripted turns), a `tut` tutorial first and marked "Start here", then short, then long, each in id order. With no `--seed`, a six-digit seed (100000–999999, never an experiment seed) is drawn in `adm/play/picker.py` with `secrets`, never `random` and never in `engine/` or `orchestration/`, and is printed with the command that replays the game at the start and the end of the session. The session's dice are still the one `DiceRoller` seeded with it (invariant 3). `--scenario` and `--seed` skip the menu and the draw.

Added at WBS 13.3 (reasons in `docs/decisions.md`):

78. `HOW_TO_PLAY.md` at the repository root is the guide for players new to role-playing games: #256's eight topics in its order, in the beginner vocabulary with no dice notation, modifiers or AC, DC and HP, "inspired by" and never 5e. `python -m adm.cli guide` prints it with `rich` and needs no model; `/help` is its short version, the same in both modes, and points to it (`adm/play/guide.py`).

Added at WBS 13.4 (reasons in `docs/decisions.md`):

79. Before the first input, `play` shows a briefing in `rich` panels, in both modes: the title with its AI label and the opening narration, then who the player is (name, health, spells and charges left), what they carry (each item of their own inventory, a weapon "use it to attack", anything else "an item you can use"), their quests, the NPCs of `npc_relationships` and their stance, and the scenario's `locations`; veteran mode adds HP, armour class, ability scores and weapon damage dice. It is built from a copy of the starting state and the scenario's own fields, never names a combatant of any `encounters` entry other than the player or an item only such combatants hold, and waits for Enter; what is typed there is not an input. No model call, no audit record, no schema change (`adm/play/briefing.py`).

Added at WBS 13.5 (reasons in `docs/decisions.md`):

80. After each turn, `play` shows a status panel read from a copy of the state: the player's health as a band word and a 10-cell bar (the numbers in veteran mode), spell charges, dodging, and in a fight the round, whose turn it is and the turn order (`adm/play/status.py`). Everything `play` prints goes through a `Screen` (`adm/play/screen.py`): narration plain, result lines cyan, system messages dimmed, and a spinner while the model replies. `--no-color` makes a plain screen: no colour system, so no ANSI escape codes, every panel flattened to its title line and text, no health bar, and the spinner one printed line. The panel and the screen are display only: the log and the model calls are the same with the panel on or off and with or without `--no-color`. `rich` and `typer` only.

Added at WBS 13.10 (reasons in `docs/decisions.md`):

81. A `play` scenario is over when its last encounter has started and been won (victory) or the player is knocked out (defeat); then, and on `/quit`, end of input or Ctrl+C ("ended early" unless already won), a recap panel shows the outcome, the quests completed or failed, the player's items gained and lost, the turns played (and how many were asked to rephrase) and the seed with its replay command. Item and quest changes are added up from every record's `state_diff`; the recap makes no model call and writes nothing. Then a numbered offer: Keep playing (after a victory only; the end is not shown again), Play again at a newly drawn seed, Choose another scenario from the 13.6 menu, or Quit; Ctrl+C, or end of input at the offer, quits (`adm/play/recap.py`).

Added at WBS 13.9 (reasons in `docs/decisions.md`):

82. `scenarios/tut01_first_steps.json` is the play-only tutorial: look around, pick up a lantern, talk to Tamsin (a quest starts), fight one weak rat, heal with Cure Wounds, finish the quest and thank Tamsin; it is in no experiment manifest. Its tips live in `adm/play/tutorial.py`, never in the scenario, and are chosen by the player's progress read from a copy of the state, not by input count: the fight tip while a fight is on, else the first step whose goal is not met, none once the player is knocked out. In the tutorial a tip replaces the beginner hints and is shown in both modes; tips are never logged or sent to the model. Tests that assumed exactly 16 scenarios now say 16 main-grid scenarios plus the tutorials.

Added at WBS 13.8 (reasons in `docs/decisions.md`):

83. When a turn fails, `play` shows a plain-English message in place of the loop's request to rephrase: why, and what to try instead, ending "Your turn is not used up." It is read from the turn's audit record (the last attempt's `rejection_code`, `valid_options` and rejected call, or a parse failure) with names from a copy of the state, like item 42. Every rejection code of §6.3 has its own message and every `turn_failure` kind one for anything else; messages use the beginner vocabulary and display names, never ids, in both modes, and are never logged or sent to the model (`adm/play/failures.py`).

## 16. Open questions for the team

Do not resolve these alone.

None at present.
