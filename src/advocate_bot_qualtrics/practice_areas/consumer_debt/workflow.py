"""A page-oriented adapter for the implemented affirmative-defense scripts.

Each request replays a valid answer path into a fresh session. Edits reconcile
previous answers against the new path, retaining only applicable choices.
This adapter never submits chat messages as answers; it reviews all 21 defenses.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from advocate_bot_qualtrics.core.schemas import CurrentNode, NodeExplanation
from .defense_pilot import compile_pilot
from .script_formatting import ScriptFormatter, SOURCE_FORMATTING, normalized
from advocate_bot_qualtrics.core.tree_definition import TreeDefinition
from advocate_bot_qualtrics.practice_areas.consumer_debt.affirmative_defenses import calendar_cutoff, run_script_action, script_condition, script_fact, sync_checkbox_parents, sync_combined_checkbox_choices
from advocate_bot_qualtrics.practice_areas.consumer_debt.rendering import script_text
from advocate_bot_qualtrics.practice_areas.consumer_debt.session import apply_interactive_branch, init_session
from advocate_bot_qualtrics.practice_areas.consumer_debt.base_tree import BASE_TREE_DEFINITION as BASE_TREE
from advocate_bot_qualtrics.practice_areas.consumer_debt.sol_dependency_map import SolDependencyPlan, load_dependency_map, plan_checkbox_review

DEFENSE = "statute_of_limitations"
SUMMARY = "guided_sol_summary"
AMBIGUITY_SUMMARY = "guided_ambiguity_summary"
LACHES_SUMMARY = "guided_laches_summary"
COMPLETE = "guided_sol_complete"
PRELIMINARY_SUMMARY = "guided_preliminary_summary"
SOL_INTRO = "guided_sol_intro"
LACHES_INTRO = "guided_laches_intro"
DEBUG_FRAUD_JUMP = "debug_jump_to_fraud"
DEFENSES = {
    DEFENSE: {"label": "Statute of Limitations", "number": 1, "summary": SUMMARY, "intro": SOL_INTRO},
    "ambiguity": {"label": "Ambiguity", "number": 2, "summary": AMBIGUITY_SUMMARY},
}
for _number, _key, _label in [
    (3, "standing_privity", "Standing and Privity"),
    (4, "failure_to_state_cause", "Failure to State a Cause of Action"),
    (5, "mistake", "Mistake"), (6, "identity_theft", "Identity Theft"),
    (7, "wrong_party", "Wrong Party"), (8, "laches", "Laches"),
    (9, "fraud", "Fraud Misrepresentation and Concealment"),
    (10, "failure_to_mitigate", "Failure to Mitigate"), (11, "common_counts", "Common Counts Only"),
    (12, "unconscionable_contract", "Unconscionable Contract"), (13, "rescission", "Rescission"),
    (14, "lack_of_consideration", "Lack of Consideration"), (15, "accord_satisfaction", "Accord and Satisfaction"),
    (16, "excuse_breach", "Excuse or Breach of Contract"), (17, "capacity", "Capacity"),
    (18, "waiver", "Waiver"), (19, "oral_modification", "Oral Modification"),
    (20, "tender_payment", "Tender of Payment"),
    (21, "language_1632", "Violation of Civil Code Section 1632 Regarding Language"),
]:
    DEFENSES[_key] = {"label": _label, "number": _number, "summary": "guided_" + _key + "_summary",
                      "intro": "guided_" + _key + "_intro"}
SUMMARIES = {spec["summary"] for spec in DEFENSES.values()}
INTRO_DEFENSES = {spec["intro"]: key for key, spec in DEFENSES.items() if "intro" in spec}
SUMMARY_DEFENSES = {spec["summary"]: key for key, spec in DEFENSES.items()}
CONTINUE_PAGES = {*SUMMARIES, PRELIMINARY_SUMMARY, *INTRO_DEFENSES, "guided_welcome"}
with Path(__file__).with_name("defense_content.yaml").open(encoding="utf-8") as _content_file:
    CONTENT = yaml.safe_load(_content_file)
with Path(__file__).with_name("screen_layout.yaml").open(encoding="utf-8") as _layout_file:
    SCREEN_LAYOUT = yaml.safe_load(_layout_file)
if SCREEN_LAYOUT["source"] != CONTENT["source"] or CONTENT["source"] != SOURCE_FORMATTING["source"]:
    raise ValueError("Screen layout, wording, and formatting must use the same approved source.")
if SCREEN_LAYOUT.get("sol_source") != CONTENT["sol_source"] or CONTENT["sol_source"] != SOURCE_FORMATTING["sol_source"]:
    raise ValueError("SOL layout, wording, and formatting must use the same SOL source.")
if not SCREEN_LAYOUT.get("revision_source") == CONTENT["revision_source"] == SOURCE_FORMATTING["revision_source"]:
    raise ValueError("Defenses 1–5 must use the same revised source.")
for _source_key in ("shared_source", "identity_source", "wrong_party_source"):
    if not SCREEN_LAYOUT.get(_source_key) == CONTENT[_source_key] == SOURCE_FORMATTING[_source_key]:
        raise ValueError(f"Layout, wording, and formatting disagree on {_source_key}.")
(PILOT_NODES, PILOT_HEADINGS, PILOT_FORM, PILOT_INFORMATION_SCREENS,
 PILOT_BUTTONS, PILOT_PRELIMINARY_RETURNS) = compile_pilot()
for _form_box in PILOT_FORM.values():
    CONTENT["main_checkbox_names"][_form_box["defense_id"]] = _form_box["label"]
ACTION_SCREENS = set(SCREEN_LAYOUT["information_screens"]) | PILOT_INFORMATION_SCREENS
PARENT_SCREENS = SCREEN_LAYOUT["parent_screens"]
EXTRA_SCREENS = SCREEN_LAYOUT["extra_screens"]
CONTINUE_PAGES.update(ACTION_SCREENS | PARENT_SCREENS.keys() | EXTRA_SCREENS.keys())
with Path(__file__).with_name("intake_fields.yaml").open(encoding="utf-8") as _preliminary_file:
    PRELIMINARY = yaml.safe_load(_preliminary_file)
PRELIMINARY_FIELDS = PRELIMINARY["fields"]
_preliminary_pages = {spec["field"]: node_id for node_id, spec in PRELIMINARY_FIELDS.items()}
PILOT_FIELD_RETURNS = {node_id: (_preliminary_pages[field], retry)
                       for node_id, (field, retry) in PILOT_PRELIMINARY_RETURNS.items()}
with Path(__file__).with_name("interface_behavior.yaml").open(encoding="utf-8") as _interface_file:
    INTERFACE = yaml.safe_load(_interface_file)
YES_NO = [
    {"value": "yes", "label": "Yes"},
    {"value": "no", "label": "No"},
    {"value": "unknown", "label": "I’m not sure"},
]
BOX_LABELS = {
    "main": ("Statute of Limitations", "Main checkbox"),
    **{box: (label, "Nested checkbox") for box, label in CONTENT["summary_labels"][DEFENSE].items()},
}
AMBIGUITY_BOX_LABELS = {"main": ("Ambiguity", "Main checkbox")}


def _prototype_tree() -> TreeDefinition:
    """Validate source-specific patches against the shared base tree."""
    data = BASE_TREE.model_dump()
    data["version"] = "2026-12-14"
    data["nodes"].extend(CONTENT.get("additional_nodes", []))
    for node in data["nodes"]:
        patch = CONTENT["nodes"].get(node["id"], {})
        for field, value in patch.items():
            if field == "explanation":
                node["explanation"]["text"] = value
            elif field == "routes":
                for branch in node["branches"]:
                    branch["target"] = value.get(branch["id"], branch["target"])
            else:
                node[field] = value
    by_id = {node["id"]: node for node in data["nodes"]}
    by_id.update(PILOT_NODES)
    data["nodes"] = list(by_id.values())
    return TreeDefinition.model_validate(data)


TREE = _prototype_tree()
# The shared review code expects the legacy overlay's plain explanation text.
CONTENT["nodes"].update({
    node_id: {**node, "explanation": node["explanation"]["text"]} if "explanation" in node else node
    for node_id, node in PILOT_NODES.items()
})
PRESENTATION = CONTENT["presentation"]
FEEDBACK_BOX_LABELS = {key: {"main": spec["label"]} for key, spec in DEFENSES.items()}
SOL_FIELD_RETURNS = {
    "sol_creditor_type_resolve": ("guided_creditor_type", "sol_creditor_type"),
    "sol_oral_gate_resolve": ("guided_oral", "sol_oral_gate"),
}


def _is_clarification(node_id: str) -> bool:
    node = TREE.node_map.get(node_id)
    return node_id in SOL_FIELD_RETURNS or bool(
        node and node.discussion_topic in {spec["label"] for spec in DEFENSES.values()}
        and node.discussion_mode == "questions")


def _screen_header(node_id: str, session) -> str | None:
    if heading := PILOT_HEADINGS.get(node_id):
        text = next((variant["text"] for variant in heading["variants"]
                     if _condition(session, variant["fact_key"]) == variant["equals"]), heading["text"])
        return script_text(text, session)
    spec = SCREEN_LAYOUT["headers"].get(node_id)
    if spec is None:
        return None
    reference = next((variant["footnote"] for variant in spec.get("variants", [])
                      if _condition(session, variant["fact_key"]) == variant["equals"]), spec["footnote"])
    return script_text(SOURCE_FORMATTING["screen_headers"][reference], session)


for _node in TREE.nodes:
    for _box in _node.selection_checkboxes:
        if _box.defense_id in FEEDBACK_BOX_LABELS:
            FEEDBACK_BOX_LABELS[_box.defense_id].setdefault(_box.checkbox_id, _box.label)
for _defense, _labels in CONTENT["summary_labels"].items():
    FEEDBACK_BOX_LABELS[_defense].update(_labels)


def _condition(session, key):
    if key.startswith("selection:"):
        choices = session.checkbox_selections.get(key.split(":", 1)[1], {})
        return "yes" if any(v == "include" for v in choices.values()) else "no"
    return script_condition(session, key)


def render_node(node_id, facts, session):
    """Render approved script wording for pages and clarification context alike."""
    definition = TREE.node(node_id)
    defense = next(key for key, spec in DEFENSES.items() if spec["label"] == definition.discussion_topic)

    def wording(node):
        text = _node_wording(node.id, session)
        restatements = [v.text for v in node.fact_restatements
                        if _condition(session, v.fact_key) == v.equals]
        return script_text("\n\n".join(part for part in [*restatements, text] if part), session)

    intro = TREE.node(defense + "_intro")
    approved = script_text(intro.explanation.text, session)
    question = wording(definition)
    if node_id == defense + "_confirm":
        selected = any(v == "include" for v in session.checkbox_selections.get(defense, {}).values())
        question = CONTENT["confirmation"]["selected" if selected else "empty"]
    if definition.explanation and definition.explanation.show_with_question:
        question = approved + ("\n\n" + question if question else "")
    context = [approved]
    for visited in dict.fromkeys(session.script_visited):
        node = TREE.node(visited)
        if node.discussion_topic == definition.discussion_topic:
            context.append(wording(node))
    for node in TREE.nodes:
        if node.discussion_topic != definition.discussion_topic:
            continue
        answer = session.defense_answers.get(node.id)
        branch = next((b for b in node.branches if b.id == answer), None)
        if branch and node.kind in {"choice", "input"}:
            context.append(wording(node) + "\nRecorded answer: " + branch.label)
    context.append(question)
    return definition.to_current_node().model_copy(update={
        "question": f"### {definition.title}\n\n{question}",
        "explanation": NodeExplanation(text="\n\n".join(dict.fromkeys(part for part in context if part)))})


def _node_wording(node_id: str, session) -> str:
    node = TREE.node(node_id)
    text = next((v.text for v in node.question_variants
                 if _condition(session, v.fact_key) == v.equals), node.question)
    if node_id in CONTENT.get("parent_group_screens", {}):
        group = CONTENT["parent_group_screens"][node_id]
        choices = session.checkbox_selections.get("failure_to_state_cause", {})
        if not any(value == "include" for key, value in choices.items()
                   if key.startswith(group + "_") and key != group + "_parent"):
            text = CONTENT["confirmation"]["empty"]
    restatements = [item["text"] for item in CONTENT.get("date_restatements", {}).get(node_id, [])
                    if script_fact(session, "complaint:" + item["tag"]) == "yes"]
    if restatements:
        paragraphs = text.split("\n\n")
        position = CONTENT.get("date_restatement_positions", {}).get(node_id, len(paragraphs) - 1)
        paragraphs[position:position] = restatements
        text = "\n\n".join(paragraphs)
    return script_text(text, session)


def _response_prefix(node_id: str, session) -> tuple[str, str]:
    text = _node_wording(node_id, session)
    separator = PRESENTATION["prefix_separators"].get(node_id)
    if separator and separator in text:
        before, after = text.split(separator, 1)
        return before + ".", separator[2:] + after
    return "", text


class TimingBasis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["comparison", "estimate"]
    filing_date: date | None
    payment_date: date | None = None


class GuidedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    node_id: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=300)
    automatic: bool = False
    timing_basis: TimingBasis | None = None

    @field_validator("node_id")
    @classmethod
    def migrate_identity_help_id(cls, node_id: str) -> str:
        if node_id == "identity_theft_decision_nov14_unknown_help":
            return "identity_theft_decision_unknown_help"
        return node_id


class SavedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: GuidedAnswer
    payment_date: date | None = None
    filing_date: date | None = None


class GuidedRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    previous_history: list[GuidedAnswer] = Field(max_length=400)
    saved_answers: list[SavedAnswer] = Field(default_factory=list, max_length=400)
    changed_field: str | None = None
    plan: SolDependencyPlan | None = None


class GuidedRequest(BaseModel):
    debug_section: str | None = Field(default=None, min_length=1, max_length=100)
    model_config = ConfigDict(extra="forbid")
    history: list[GuidedAnswer] = Field(default_factory=list, max_length=400)
    revision: GuidedRevision | None = None


class GuidedEditRequest(GuidedRequest):
    edit_index: int = Field(ge=0, lt=400)
    value: str = Field(min_length=1, max_length=300)


class GuidedAdvanceRequest(GuidedRequest):
    value: str = Field(min_length=1, max_length=300)


class ClickthroughReview:
    def __init__(self, defaults: dict[str, Any] | None = None, *, debug_section: str | None = None):
        if debug_section is not None and debug_section not in {*DEFENSES, "preliminary"}:
            raise ValueError("Choose an implemented defense or preliminary fields.")
        self.debug_section = debug_section
        # Validate imported facts using the fact-only intake contract.
        init_session(defaults or {})
        self.defaults = defaults or {}
        self.session = init_session()
        self.current = "guided_welcome"
        self.history: list[GuidedAnswer] = []
        self.notices: list[str] = []
        self.answer_response: list[str] = []
        self.response_origin: str | None = None
        self.moved_preamble: str | None = None
        self.checkbox_context: dict[str, list[str]] = {}
        self.finish_reasons: dict[str, str] = {}
        self.revision: GuidedRevision | None = None
        self.pending_preliminary_route: str | None = None
        self.calculations: dict[str, str] = {}
        self.at_common_counts_handoff = False

    def replay(self, history: list[GuidedAnswer]) -> ClickthroughReview:
        for answer in history:
            if self._replay_debug_fraud_jump(answer):
                continue
            self._restore_separate_intro(answer)
            self._restore_legacy_defense_page(answer)
            if answer.node_id != self.current and not self._legacy_intro(answer):
                raise ValueError("These answers no longer match the current path. Return to the previous page.")
            self._apply_answer(answer)
            self.history.append(answer)
        return self

    def _replay_debug_fraud_jump(self, answer: GuidedAnswer) -> bool:
        if answer.node_id != DEBUG_FRAUD_JUMP:
            return False
        identity_choice = self.session.checkbox_selections.get("identity_theft", {}).get("main")
        if (self.debug_section is None or not answer.automatic or answer.value != "continue"
                or identity_choice not in {"include", "exclude"}
                or any(item.node_id == DEBUG_FRAUD_JUMP for item in self.history)):
            raise ValueError("This debug jump needs a recorded Identity Theft choice.")
        self.notices = []
        self.answer_response = []
        self._start_defense("fraud")
        self.history.append(answer)
        return True

    def _restore_separate_intro(self, answer: GuidedAnswer) -> None:
        # Replay paths saved before the separate Laches introduction.
        if self.current == LACHES_INTRO and answer.node_id == TREE.node("laches_intro").next:
            self._apply_answer(GuidedAnswer(node_id=LACHES_INTRO, value="continue", automatic=True))

    def _restore_legacy_defense_page(self, answer: GuidedAnswer) -> None:
        """Replay an explicitly recorded page from the previous December 14 scripts."""
        if answer.node_id == self.current:
            return
        facts = self.session.defense_answers
        if (answer.node_id == DEFENSES["identity_theft"]["summary"] and answer.value == "continue"
                and self.current == "identity_theft_decision"
                and facts.get("identity_stolen_card") == "no"
                and _condition(self.session, "rule:identity") != "yes"):
            # A previously completed section can still replay its recorded summary.
            self.current = answer.node_id
            return
        if self.current in {"guided_identity_theft_summary", "identity_theft_decision"}:
            if (answer.node_id == "identity_negative_choice" and facts.get("identity_stolen_card") == "no"
                    and "identity_theft_decision" not in facts):
                self.current = "identity_negative_choice"
            elif self.current == "guided_identity_theft_summary" and facts.get("identity_theft_decision") == "no":
                recognized = script_fact(self.session, "field:RECOGNIZE")
                previous_page = {"yes": "identity_recognized_choice", "no": "identity_account_choice",
                                 "unknown": "identity_recognize_resolve"}[recognized]
                if answer.node_id == previous_page:
                    self.current = previous_page
        elif self.current == "fraud_linked_decision" and answer.node_id == "fraud_decision":
            self.current = "fraud_decision"
        elif (self.current == "fraud_hidden_facts" and answer.node_id == "fraud_decision"
              and _condition(self.session, "rule:identity") == "yes"):
            self.current = "fraud_decision"
        elif self.current == "fraud_decision":
            if answer.node_id == "fraud_finish" and facts.get("fraud_hidden_facts") == "no":
                self.current = "fraud_finish"
            elif (answer.node_id == "fraud_hidden_facts" and "fraud_hidden_facts" not in facts
                  and facts.get("identity_stolen_card") == "no"):
                self._drain("fraud_creditor_type")
        elif (self.current == "lack_of_consideration_decision" and answer.node_id == "consideration_used_card"
              and facts.get("identity_stolen_card") == "no"):
            self.current = "consideration_used_card"

    def _legacy_intro(self, answer: GuidedAnswer) -> bool:
        if answer.node_id == "cause_common_transition":
            return self.at_common_counts_handoff and answer.value == "continue"
        defense = INTRO_DEFENSES.get(answer.node_id)
        return (defense in PRESENTATION["explanation_on_question"] and answer.value == "continue"
                and self.current == TREE.node(defense + "_intro").next)

    def _start_defense(self, defense: str) -> None:
        if defense in PRESENTATION["explanation_on_question"] or "intro" not in DEFENSES[defense]:
            self._drain(defense + "_intro")
        else:
            self.current = DEFENSES[defense]["intro"]

    def _apply_answer(self, answer: GuidedAnswer) -> None:
        if self._legacy_intro(answer):
            # Older saved paths included an extra introduction page. Its Continue
            # remains a harmless navigation record, not a new checkbox answer.
            self.at_common_counts_handoff = False
            return
        self.at_common_counts_handoff = False
        self.response_origin = self.current if self.current not in {*CONTINUE_PAGES, COMPLETE} else None
        self.answer_response = []
        self.moved_preamble = None
        self._apply_answer_value(answer)
        if self.response_origin is not None or self._checkbox_context_demo():
            self._finish_answer_response(answer.value)

    def _apply_answer_value(self, answer: GuidedAnswer) -> None:
        if answer.timing_basis is None:
            if answer.value in {"reuse_comparison", "reuse_estimate"}:
                raise ValueError("A retained timing result needs its original context.")
            self._answer(answer.value)
            return
        # Reusing a screening result must not record agreement with a new date.
        if self.current != "sol_payment_estimate_agree" or not answer.automatic:
            raise ValueError("This timing result cannot be reused on this page.")
        basis = answer.timing_basis
        if basis.kind == "estimate" and answer.value == "reuse_estimate":
            if basis.filing_date != self.session.filing_date:
                raise ValueError("The payment estimate needs review against the new filing date.")
            self.notices = []
            self._drain("sol_payment_age")
            return
        if basis.kind != "comparison" or answer.value != "reuse_comparison":
            raise ValueError("Invalid retained timing result.")
        before = _timing_result(basis.payment_date, basis.filing_date)
        after = _timing_result(_payment_date(self), self.session.filing_date)
        if before is None or after is None or before != after:
            raise ValueError("The updated dates need a new timing review.")
        self.notices = ["The updated dates give the same one-year screening result. Your previous checkbox choices can be retained."]
        self._drain("sol_original_preserve" if after else "sol_finish")

    def _checkbox_context_demo(self) -> bool:
        definition = TREE.node_map.get(self.current)
        return bool(definition and any(box.defense_id in PRESENTATION["checkbox_context_defenses"]
                                       for box in definition.selection_checkboxes))

    def _finish_answer_response(self, value: str) -> None:
        if self.response_origin == "language_primary" and value != "unknown" and self.current not in ACTION_SCREENS:
            self.answer_response = [script_text("You said that your primary language is [LANGUAGE].", self.session)]
            return
        if _is_clarification(self.current):
            # The shared unresolved-answer instruction belongs on its own screen.
            if self.response_origin != "fraud_hidden_facts":
                self.answer_response = []
            return
        if self.current in ACTION_SCREENS or self.current in PARENT_SCREENS or self.current in EXTRA_SCREENS:
            # The footnote opens a new screen; its text is never draft feedback
            # on the answer that led to it.
            self.answer_response = []
            self.notices = []
            return
        if self._checkbox_context_demo():
            # Keep checkbox guidance here; acknowledgments of the preceding
            # answer remain inline on the screening question that produced them.
            context = list(dict.fromkeys(self.notices))
            if context:
                self.checkbox_context[self.current] = context
            self.notices = list(self.checkbox_context.get(self.current, []))
            return
        rule = PRESENTATION["answer_rules"].get(self.response_origin, {}).get(value)
        if rule:
            node_id, part = rule["node"], rule["part"]
            text = _node_wording(node_id, self.session)
            if part == "preamble":
                text = text.rsplit("\n\n", 1)[0]
            elif part == "prefix":
                text = _response_prefix(node_id, self.session)[0]
            self.answer_response.insert(0, text)
        definition = TREE.node_map.get(self.current)
        if definition:
            oral_answer = self.current == "sol_checkbox_second" and self.response_origin == "guided_oral"
            if (definition.selection_checkboxes and (oral_answer or self.current not in
                    {*PRESENTATION["context_preambles"], *PRESENTATION["response_only_preambles"]})):
                text = _node_wording(self.current, self.session)
                if "\n\n" in text:
                    self.answer_response.append(text.rsplit("\n\n", 1)[0])
                    self.moved_preamble = self.current
            prefix, _ = _response_prefix(self.current, self.session)
            if prefix and self.current not in {"mitigation_contact_uncertain", "mitigation_settlement_uncertain"}:
                self.answer_response.append(prefix)
                self.moved_preamble = self.current
            if self.current == "language_negotiation":
                self.answer_response.extend(script_text(v.text, self.session) for v in definition.fact_restatements
                                            if _condition(self.session, v.fact_key) == v.equals)
                self.moved_preamble = self.current
        self.answer_response = list(dict.fromkeys(text for text in self.answer_response if text.strip()))

    def preview_response(self, value: str) -> list[str]:
        """Evaluate one draft answer on a disposable copy; never collect or advance it."""
        preview = deepcopy(self)
        preview._apply_answer(GuidedAnswer(node_id=preview.current, value=value))
        return preview.answer_response

    def preview_formatted_response(self, value: str) -> dict:
        preview = deepcopy(self)
        preview._apply_answer(GuidedAnswer(node_id=preview.current, value=value))
        return {"response": preview.answer_response,
                "response_blocks": ScriptFormatter(preview.session).blocks(preview.answer_response)}

    def _answer(self, value: str) -> None:
        node = self.current
        if _is_clarification(node):
            if value not in {"continue", "retry"}:
                raise ValueError("Choose Next to return to the pending question.")
            self.notices = []
            if node in SOL_FIELD_RETURNS:
                self.current, self.pending_preliminary_route = SOL_FIELD_RETURNS[node]
            elif node == "sol_invalid_date_help" and self.session.filing_date is None:
                self.current, self.pending_preliminary_route = "guided_filing_date", "sol_payment_available"
            else:
                self._drain(TREE.route(node, "retry"))
            return
        if node == COMPLETE:
            raise ValueError("This section is already complete.")
        if node in CONTINUE_PAGES:
            if value != "continue":
                raise ValueError("Choose Next to continue.")
            self.notices = []
            if node in SUMMARY_DEFENSES:
                defense = SUMMARY_DEFENSES[node]
                if defense not in self.finish_reasons and defense + "_completed" in TREE.node_map:
                    run_script_action(self.session, "script_confirm:" + defense, tree=TREE)
                order = list(DEFENSES)
                index = order.index(defense) + 1
                if index == len(order):
                    self.current = COMPLETE
                else:
                    following = order[index]
                    self._start_defense(following)
            elif node == PRELIMINARY_SUMMARY:
                target = self.debug_section if self.debug_section in DEFENSES else DEFENSE
                self._start_defense(target)
            elif node in INTRO_DEFENSES:
                if node == "guided_capacity_intro":
                    self.current = "guided_capacity_opening"
                else:
                    self._drain(INTRO_DEFENSES[node] + "_intro")
            elif node in ACTION_SCREENS:
                definition = TREE.node(node)
                run_script_action(self.session, definition.action, tree=TREE)
                if definition.action.startswith("script_finish:"):
                    defense = self._current_defense()
                    self.finish_reasons[defense] = _node_wording(node, self.session)
                    self.session.defense_results[defense]["reason"] = self.finish_reasons[defense]
                    self.current = DEFENSES[defense]["summary"]
                else:
                    self._drain(definition.next)
            elif node in PARENT_SCREENS:
                self.current = DEFENSES[PARENT_SCREENS[node]]["summary"]
            elif node in EXTRA_SCREENS:
                self._drain(EXTRA_SCREENS[node]["defense"] + "_intro")
            else:
                self.current = next(iter(PRELIMINARY_FIELDS))
            return
        if node.startswith("guided_"):
            self._intake(node, value)
            return
        definition = TREE.node(node)
        if definition.kind == "input":
            if value == "unknown":
                branch = "unknown"
                submitted = None
            else:
                branch = "submit"
                submitted = value
            apply_interactive_branch(self.session, node, branch, submitted_text=submitted, tree=TREE)
        else:
            if value not in {b.id for b in definition.branches}:
                raise ValueError("Choose one of the answers shown on this page.")
            branch = value
            apply_interactive_branch(self.session, node, value, tree=TREE)
            if node in {"fraud_linked_decision", "fraud_decision"} and value in {"yes", "no"}:
                self.session.defense_open_questions.pop("fraud_decision_unresolved_issue", None)
        sync_combined_checkbox_choices(self.session, CONTENT["combined_checkbox_choices"])
        sync_checkbox_parents(self.session, CONTENT["checkbox_parents"], tree=TREE, defense=self._current_defense())
        self.notices = []
        self._drain(TREE.route(node, branch))

    def _intake(self, node: str, value: str, *, advance: bool = True) -> None:
        spec = PRELIMINARY_FIELDS.get(node)
        if spec is None:
            raise ValueError("This page is not a preliminary field.")
        kind, binding = spec["input_type"], spec["binding"]
        if kind == "choice":
            if value not in {option["value"] for option in spec["options"]}:
                raise ValueError("Choose one of the answers shown on this page.")
            apply_interactive_branch(self.session, binding, value, tree=TREE)
        elif kind == "date":
            alternatives = {"unknown", "missing"} if spec["allow_missing"] else {"unknown"}
            parsed = None
            if value not in alternatives:
                try:
                    parsed = date.fromisoformat(value)
                except ValueError as exc:
                    raise ValueError("Enter a real date in YYYY-MM-DD format, or choose an available alternative.") from exc
                if parsed.isoformat() != value:
                    raise ValueError("Use YYYY-MM-DD for the date.")
            apply_interactive_branch(self.session, binding, "submit" if parsed else value, submitted_date=parsed, tree=TREE)
        else:
            if not value.strip():
                raise ValueError("Enter an answer to continue.")
            if kind == "currency" and value != "unknown":
                try:
                    amount = Decimal(value.replace("$", "").replace(",", ""))
                    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
                        raise ValueError("Enter a positive amount with no more than two decimal places.")
                except InvalidOperation as exc:
                    raise ValueError("Enter a positive amount of money.") from exc
                value = format(amount, ".2f")
            branch = value if value == "unknown" or (value == "missing" and spec.get("allow_missing")) else "submit"
            apply_interactive_branch(self.session, binding, branch, submitted_text=value if branch == "submit" else None, tree=TREE)
        if spec["field"] not in {"ORAL", "RECOGNIZE", "CONSOLIDATION"}:
            # The form records complaint contents, including a later resolution
            # of an unknown value. Do not retain the old unknown as its contents.
            entry = self.session.preliminary_fields[spec["tag"]]
            entry.complaint_value = entry.value
            entry.complaint_status = "present" if entry.status == "known" else entry.status
            entry.complaint_source = binding
        # The preliminary script derives this value for original-creditor cases.
        if node in {"guided_plaintiff", "guided_creditor_type"} and script_fact(self.session, "field:PLAINTIFF") == "original":
            name = self.session.plaintiff_name
            apply_interactive_branch(self.session, "prelim_original_creditor", "submit" if name else "unknown", submitted_text=name, tree=TREE)
        if not advance:
            return
        self.notices = []
        if self.pending_preliminary_route:
            if value == "unknown":
                resolution = next((key for key, (field, route) in SOL_FIELD_RETURNS.items()
                                   if field == node and route == self.pending_preliminary_route), None)
                if resolution:
                    self._drain(resolution)
                else:
                    self.current = "sol_invalid_date_help" if node == "guided_filing_date" else node
                return
            if node == "guided_filing_date":
                self.session.defense_open_questions.pop("sol_invalid_date_issue", None)
            route = self.pending_preliminary_route
            self.pending_preliminary_route = None
            self._drain(route)
            return
        order = list(PRELIMINARY_FIELDS)
        next_index = order.index(node) + 1
        next_node = order[next_index] if next_index < len(order) else PRELIMINARY_SUMMARY
        if next_node == "guided_original_creditor" and script_fact(self.session, "field:PLAINTIFF") == "original":
            next_node = order[next_index + 1]
        self.current = next_node

    def _drain(self, node_id: str) -> None:
        for _ in range(60):
            if node_id in CONTENT.get("parent_group_screens", {}):
                run_script_action(self.session, TREE.node(node_id).action, tree=TREE)
            if node_id in ACTION_SCREENS:
                self.current = node_id
                return
            if node_id in SOL_FIELD_RETURNS:
                field, _ = SOL_FIELD_RETURNS[node_id]
                self.session.defense_open_questions[node_id] = {
                    "defense": DEFENSE, "reason": PRELIMINARY_FIELDS[field]["title"],
                    "retry_node": PRELIMINARY_FIELDS[field]["binding"],
                }
                self.current = node_id
                return
            if node_id == "sol_payment_available" and self.session.filing_date is None:
                node_id = "sol_invalid_date"
            unresolved_fields = {**PILOT_FIELD_RETURNS,
                                 "mitigation_consolidation_resolve": ("guided_consolidation", "mitigation_consolidation"),
                                 "rescission_consolidation_resolve": ("guided_consolidation", "rescission_consolidation"),
                                 "accord_consolidation_resolve": ("guided_consolidation", "accord_consolidation"),
                                 "common_counts_suit_resolve": ("guided_suit_type", "common_counts_suit"),
                                 "excuse_suit_type_resolve": ("guided_suit_type", "excuse_suit_type")}
            for key, spec in CONTENT.get("field_returns", {}).items():
                fields = spec.get("fields", [spec.get("field")])
                field = next((field for field in fields if field and
                              script_fact(self.session, "complaint:" + PRELIMINARY_FIELDS[field]["tag"]) == "unknown"), fields[0])
                unresolved_fields[key] = (field, spec["route"])
            if node_id in unresolved_fields:
                self.current, self.pending_preliminary_route = unresolved_fields[node_id]
                return
            if node_id in {key + "_confirm" for key in DEFENSES}:
                defense = node_id.removesuffix("_confirm")
                sync_checkbox_parents(self.session, CONTENT["checkbox_parents"], tree=TREE, defense=defense, final=True)
                # The shared parent reminder now belongs on Confirm selections.
                # Keep older screen definitions as provenance, but do not add an
                # extra parent-instruction page to the revised path.
                if self.response_origin and defense not in PRESENTATION["confirmation_on_review_defenses"]:
                    choices = self.session.checkbox_selections.get(defense, {})
                    selected = "include" in choices.values()
                    self.answer_response.append(CONTENT["confirmation"]["selected" if selected else "empty"])
                    # Replay visits earlier summaries on every request. Feedback
                    # needs only the choices, not a full review with edit links.
                    self.answer_response.append("\n".join(
                        label + (": Check this box" if choices[box] == "include" else ": Leave unchecked")
                        for box, label in FEEDBACK_BOX_LABELS[defense].items() if box in choices))
                self.current = DEFENSES[defense]["summary"]
                return
            # Resolve uncertainty only when no Yes establishes Laches.
            if node_id in {"laches_pending", "laches_statements_pending", "laches_lost_info_pending"}:
                node_id = "laches_outcome"
            if node_id == "laches_unresolved":
                node_id = next(issue for fact, issue in [("laches", "laches_unresolved"),
                    ("laches_statements", "laches_statements_unresolved"),
                    ("laches_lost_info", "laches_lost_info_unresolved")]
                    if script_fact(self.session, "answer:" + fact) not in {"yes", "no"})
            definition = TREE.node(node_id)
            if definition.discussion_topic not in {spec["label"] for spec in DEFENSES.values()}:
                raise ValueError("This defense is not included in the guided prototype.")
            if definition.kind == "condition":
                branch = _condition(self.session, definition.condition_key)
                self.calculations[node_id] = branch
                if node_id == "cause_after_breach" and branch == "both":
                    self.at_common_counts_handoff = True
                apply_interactive_branch(self.session, node_id, branch, tree=TREE)
                node_id = TREE.route(node_id, branch)
            elif definition.kind == "action":
                run_script_action(self.session, definition.action, tree=TREE)
                text = render_node(node_id, None, self.session).question.split("\n\n", 1)[-1]
                operation, defense, *parts = definition.action.split(":")
                if operation == "script_issue":
                    self.session.defense_open_questions[parts[0]]["reason"] = text
                    self.session.defense_results[defense]["reason"] = text
                if text.strip() and node_id not in {key + "_intro" for key, spec in DEFENSES.items() if "intro" in spec}:
                    if node_id not in PRESENTATION["response_only_nodes"] and node_id != "sol_missing":
                        target = (self.answer_response if self.response_origin and node_id not in
                                  PRESENTATION["context_actions"] else self.notices)
                        target.append(text)
                if operation == "script_finish":
                    self.session.defense_results[defense]["reason"] = text
                    self.finish_reasons[defense] = text
                    self.current = DEFENSES[defense]["summary"]
                    return
                if operation == "script_resolve":
                    self.finish_reasons[defense] = "Clinic staff have addressed this issue. Follow their guidance when completing Attachment 4. This tool has not selected this defense’s checkbox."
                    if self.response_origin:
                        self.answer_response.append(self.finish_reasons[defense])
                    self.current = DEFENSES[defense]["summary"]
                    return
                node_id = definition.next
            else:
                self.current = node_id
                return
        raise ValueError("The script could not resolve this page.")

    def _intake_page(self) -> dict:
        spec = PRELIMINARY_FIELDS[self.current]
        kind = spec["input_type"]
        default = self.defaults.get(spec["field"])
        if type(default) is bool:
            default = "yes" if default else "no"
        elif default is None and spec["field"] in self.defaults and spec.get("allow_missing"):
            default = "missing"
        if default is not None and kind == "currency":
            default = str(default).replace("$", "").replace(",", "")
        creditor = script_fact(self.session, "field:PLAINTIFF")
        payment = self.session.preliminary_fields.get("LAST-PAYMENT-DATE")
        help_blocks = []
        for block in spec["help"]:
            if "creditor_type" in block and block["creditor_type"] != creditor:
                continue
            if "payment_status" in block and (payment is None or block["payment_status"] != payment.complaint_status):
                continue
            help_blocks.append(script_text(block["text"], self.session))
        help_text = "\n\n".join(help_blocks)
        is_personal = spec["field"] in {"ORAL", "RECOGNIZE", "CONSOLIDATION"}
        body = "Answer about your experience with this account." if is_personal else "Record what the complaint and its attachments say. This does not mean you agree with the claim."
        if self.pending_preliminary_route:
            body = "This preliminary field is still unresolved. Use the explanation or ask clinic staff, then update the field to continue."
        return {"title": spec["title"], "body": [body], "input_type": kind,
                "field_label": spec["label"], "default_value": default, "options": spec.get("options", []), "help_text": help_text,
                "allow_unknown": self.current == "guided_original_creditor",
                "allow_text_missing": self.current == "guided_original_creditor",
                "date_alternatives": ([{"value": "missing", "label": "Not listed in the complaint"}] if kind == "date" and spec["allow_missing"] else []) + ([{"value": "unknown", "label": "I’m not sure"}] if kind == "date" else []),
                "why": help_blocks[0] if help_blocks else "Confirm this preliminary field before reviewing defenses.", "stage": 0}

    def _rows(self, defense: str = DEFENSE) -> list[dict]:
        choices = self.session.checkbox_selections.get(defense, {})
        rows = []
        labels = BOX_LABELS if defense == DEFENSE else {"main": (DEFENSES[defense]["label"], "Main checkbox")}
        if defense not in {DEFENSE, "failure_to_state_cause"}:
            for key, label in CONTENT["summary_labels"].get(defense, {}).items():
                labels[key] = (label, "Nested checkbox")
        if defense == "failure_to_state_cause":
            labels = {"main": (DEFENSES[defense]["label"], "Main checkbox")}
            for key in ("breach_parent", "breach_first", "breach_second", "breach_third", "breach_fourth", "breach_fifth",
                        "common_parent", "common_first", "common_second", "common_third"):
                labels[key] = (CONTENT["summary_labels"][defense][key], "Parent checkbox" if key.endswith("_parent") else "Nested checkbox")
        for box, (label, detail) in labels.items():
            decisions = {answer.node_id: i for i, answer in enumerate(self.history)
                          if answer.node_id in TREE.node_map and any(
                              b.checkbox_id == box and b.defense_id == defense
                              for b in TREE.node(answer.node_id).selection_checkboxes)}
            index = next(iter(decisions.values()), None)
            selection = choices.get(box)
            if defense == "failure_to_state_cause" and box == "breach_fifth" and selection == "include":
                label += " — write in: no proof of plaintiff ownership"
            if defense == "failure_to_state_cause" and box == "common_third":
                included = [text for key, text in [("common_third_ownership", "no proof of plaintiff ownership"),
                                                   ("common_third_recent_debt", "debt incurred after July 1, 2024")]
                            if choices.get(key) == "include"]
                if included:
                    label += " — write in: " + "; ".join(included)
            ordinal = CONTENT["checkbox_ordinals"].get(defense, {}).get(box)
            if box == "main":
                label = CONTENT["main_checkbox_names"].get(defense, label)
            if ordinal:
                label = f"({ordinal}) {label}"
            parents = CONTENT["checkbox_parents"].get(defense, {})
            depth, parent = 0, parents.get(box)
            while parent is not None:
                depth += 1
                parent = parents.get(parent)
            if detail == "Nested checkbox":
                depth = max(1, depth)
            rows.append({"id": box, "defense_id": defense, "label": label, "detail": detail, "depth": depth,
                         "checked": selection == "include", "status": "Selected" if selection == "include" else "Not selected" if selection == "exclude" else "Not offered on this path",
                         "edit_index": index, "derived": box in parents.values() and index is None,
                         "ordinal": ordinal})
            combined = CONTENT["combined_checkbox_choices"].get(defense, {}).get(box, [])
            if combined or len(decisions) > 1:
                rows[-1]["choice_reasons"] = self._choice_answers(combined or list(decisions))
                rows[-1]["edit_index"] = None
            if defense == "rescission" and box == "main":
                skip = self._choice_answers(["rescission_no_request"])
                if skip:
                    rows[-1]["choice_reasons"] = skip + self._choice_answers(
                        [answer.node_id for answer in self.history
                         if answer.node_id in TREE.node_map and any(
                             spec.defense_id == defense for spec in TREE.node(answer.node_id).selection_checkboxes)]
                    )
                    rows[-1]["edit_index"] = None
            if defense == "failure_to_state_cause" and box == "common_third":
                rows[-1]["write_in_reasons"] = []
                for reason, reason_label in [("common_third_ownership", "No proof of plaintiff ownership"),
                                              ("common_third_recent_debt", "Debt incurred after July 1, 2024")]:
                    reason_index = next((i for i, answer in enumerate(self.history) if answer.node_id in TREE.node_map
                                         and any(item.checkbox_id == reason and item.defense_id == defense
                                                 for item in TREE.node(answer.node_id).selection_checkboxes)), None)
                    if reason_index is not None:
                        rows[-1]["write_in_reasons"].append({"label": reason_label,
                            "value": "Include this reason" if choices.get(reason) == "include" else "Do not include this reason",
                            "edit_index": reason_index})
        return rows

    def case_details(self) -> list[dict]:
        labels = {"original": "Original creditor", "buyer": "Debt buyer", "yes": "Yes", "no": "No",
                  "breach": "Breach of contract", "common": "Common counts", "both": "Both"}
        details = []
        for page, spec in PRELIMINARY_FIELDS.items():
            field = self.session.preliminary_fields.get(spec["tag"])
            value = field.value if field else None
            if isinstance(value, date):
                display = f"{value:%B} {value.day}, {value.year}"
            else:
                display = labels.get(str(value), str(value)) if value else "Not stated" if field and field.status == "missing" else "Not yet confirmed"
            indices = [i for i, answer in enumerate(self.history) if answer.node_id == page]
            derived = page == "guided_original_creditor" and script_fact(self.session, "field:PLAINTIFF") == "original"
            details.append({"node_id": page, "label": spec["label"], "value": display, "derived": derived,
                            "edit_index": None if derived else indices[-1] if indices else None})
        return details

    def _choice_answers(self, node_ids: list[str]) -> list[dict]:
        latest = {answer.node_id: (i, answer) for i, answer in enumerate(self.history) if answer.node_id in node_ids}
        labels = {"yes": "Include this defense", "no": "Do not include this defense", "unknown": "Not sure"}
        result = []
        for i, answer in latest.values():
            label = CONTENT["checkbox_choice_labels"].get(answer.node_id)
            values = labels
            bindings = TREE.node(answer.node_id).selection_checkboxes
            if bindings and all(binding.include_on == "no" for binding in bindings):
                values = {**labels, "yes": "Skip this defense", "no": "Include this defense"}
            if answer.node_id == "rescission_no_request":
                label = "Skip Rescission?"
                values = {**labels, "yes": "Skip this defense", "no": "Continue reviewing this defense"}
            if label is None:
                label = _node_wording(answer.node_id, self.session).rsplit("\n\n", 1)[-1]
            result.append({"node_id": answer.node_id, "label": label,
                           "value": values.get(answer.value, answer.value), "edit_index": i})
        return result

    def review_answers(self, defense: str = DEFENSE) -> list[dict]:
        """Factual dependencies and evidence used for this defense's results."""
        if defense not in {DEFENSE, "ambiguity", "laches"}:
            result = []
            dependencies = {"standing_privity": ["guided_creditor_type", "guided_ownership_claim"],
                "failure_to_state_cause": ["guided_creditor_type", "guided_suit_type", "guided_payment_date", "guided_breach_date"],
                "identity_theft": ["guided_plaintiff"], "wrong_party": ["guided_recognize"],
                "failure_to_mitigate": ["guided_consolidation"], "common_counts": ["guided_suit_type"],
                "rescission": ["guided_consolidation"], "lack_of_consideration": ["guided_recognize"],
                "accord_satisfaction": ["guided_consolidation"], "excuse_breach": ["guided_suit_type"],
                "capacity": ["guided_open_date"], "waiver": ["guided_creditor_type"]}
            details = {row["node_id"]: row for row in self.case_details()}
            stolen = script_fact(self.session, "answer:identity_stolen_card")
            if defense == "identity_theft" and stolen != "yes":
                dependencies.setdefault(defense, []).append("guided_recognize")
            if defense == "fraud" and script_fact(self.session, "answer:fraud_hidden_facts") != "unknown":
                dependencies.setdefault(defense, []).extend(["guided_plaintiff", "guided_creditor_type"])
                if script_fact(self.session, "field:PLAINTIFF") == "buyer":
                    dependencies[defense].append("guided_original_creditor")
            result.extend(details[key] for key in dependencies.get(defense, []))
            latest = {answer.node_id: (index, answer) for index, answer in enumerate(self.history)}
            for index, answer in latest.values():
                node = TREE.node_map.get(answer.node_id)
                if (node and node.kind in {"choice", "input"} and answer.node_id not in
                        CONTINUE_PAGES | {"rescission_no_request"}
                        and (node.discussion_topic == DEFENSES[defense]["label"]
                             or defense == "common_counts" and node.id == "fraud_hidden_facts"
                             and "common_counts_fifth_checkbox" in latest and answer.value == "yes")
                        and node.discussion_mode != "questions" and not node.selection_checkboxes):
                    result.append({"node_id": node.id, "label": _node_wording(node.id, self.session),
                                   "value": {"yes": "Yes", "no": "No", "unknown": "Not sure"}.get(answer.value, answer.value), "edit_index": index})
            return result
        if defense == "ambiguity":
            return []
        if defense == "laches":
            records = {answer.node_id: (index, answer) for index, answer in enumerate(self.history)}
            facts = [("laches", "Locked out of online portal"), ("laches_statements", "Relying only on provided statements"),
                     ("laches_lost_info", "Information harder to find because of delay")]
            # One affirmative fact establishes the offer. Otherwise, all three
            # negative answers are needed to explain why it was not offered.
            witness = next((item for item in facts if script_fact(self.session, "answer:" + item[0]) == "yes"), None)
            result = []
            for node, label in [witness] if witness else facts:
                source = node + "_resolve" if node + "_resolve" in records else node
                if source in records:
                    index, answer = records[source]
                    result.append({"node_id": source, "label": label, "value": {"yes": "Yes", "no": "No", "unknown": "Not sure"}[answer.value], "edit_index": index})
            return result
        plan = _dependency_plan(self, {}, None)
        facts = load_dependency_map()["facts"]
        records = {answer.node_id: (index, answer) for index, answer in enumerate(self.history)}
        details = {row["node_id"]: row for row in self.case_details()}
        questions = {"sol_payment_estimate_agree": "Agree with complaint’s last-payment date",
                     "sol_payment_age": _node_wording("sol_payment_age", self.session)}
        rows = {}
        for fact in plan.used_facts:
            spec = facts[fact]
            if "review_evidence" in spec:
                evidence = next((item for item in spec["review_evidence"] if item["answer"] in records
                                 and records[item["answer"]][1].value in item["values"]), None)
                if evidence is None:
                    continue
                fields, answers = evidence["fields"], evidence["questions"]
            else:
                fields, answers = spec["fields"], []
            for node in fields:
                rows[node] = details[node]
            for node in answers:
                if node in records:
                    index, answer = records[node]
                    rows[node] = {"node_id": node, "label": questions[node],
                                  "value": {"yes": "Yes", "no": "No", "unknown": "Not sure"}[answer.value],
                                  "edit_index": index}
        return list(rows.values())

    def _current_defense(self) -> str:
        if self.current in PARENT_SCREENS:
            return PARENT_SCREENS[self.current]
        if self.current in EXTRA_SCREENS:
            return EXTRA_SCREENS[self.current]["defense"]
        if self.current in SUMMARY_DEFENSES:
            return SUMMARY_DEFENSES[self.current]
        if self.current in INTRO_DEFENSES:
            return INTRO_DEFENSES[self.current]
        if self.current in TREE.node_map:
            return next(key for key, spec in DEFENSES.items() if spec["label"] == TREE.node(self.current).discussion_topic)
        return DEFENSE

    def _summary_help(self, defense: str) -> str:
        if defense in self.finish_reasons:
            intro = script_text(CONTENT["nodes"][defense + "_intro"]["explanation"], self.session)
            return intro + "\n\n" + self.finish_reasons[defense]
        return render_node(defense + "_confirm", None, self.session).explanation.text

    def page(self) -> dict:
        preliminary = self.current in PRELIMINARY_FIELDS or self.current in {"guided_welcome", PRELIMINARY_SUMMARY}
        defense = self._current_defense()
        section = DEFENSES[defense]["label"]
        section_number = 1 if preliminary else len(DEFENSES) + 2 if self.current == COMPLETE else list(DEFENSES).index(defense) + 2
        if self.current in PRELIMINARY_FIELDS:
            page = self._intake_page()
        elif self.current == "guided_welcome":
            prototype_scope = "This prototype currently includes preliminary fields and all 21 defenses in Attachment 4 order."
            page = {"title": "Overview", "body": CONTENT["overview"], "input_type": "continue", "stage": 0,
                    "why": prototype_scope, "help_text": "\n\n".join([*CONTENT["overview"], prototype_scope]),
                    "visual": {"type": "overview"}, "next_label": "Start review"}
        elif self.current == PRELIMINARY_SUMMARY:
            page = {"title": "Review your preliminary fields", "body": ["These fields will be reused in the defense sections. Use Change to update an answer."],
                    "input_type": "preliminary_summary", "stage": 2, "next_label": "Continue to Statute of Limitations",
                    "why": "You’ll review each defense using these recorded fields. You do not need to enter them again.",
                    "help_text": "Review the recorded preliminary fields before continuing. Recording a complaint field does not mean you agree with the plaintiff’s claim."}
        elif self.current in INTRO_DEFENSES:
            explanation = script_text(CONTENT["nodes"][defense + "_intro"]["explanation"], self.session)
            restatements = [script_text(v.text, self.session) for v in TREE.node(defense + "_intro").fact_restatements if _condition(self.session, v.fact_key) == v.equals]
            page = {"title": section, "body": [explanation, *restatements], "input_type": "continue", "stage": 1,
                    "next_label": "Review this defense", "why": "We’ll reuse your preliminary fields and ask only the additional questions needed for this defense.",
                    "help_text": explanation}
            if self.current == SOL_INTRO and script_fact(self.session, "field:PLAINTIFF") == "original" and _condition(self.session, "rule:payment_available") == "missing":
                page["body"].append(_node_wording("sol_missing", self.session))
        elif self.current in ACTION_SCREENS or self.current in PARENT_SCREENS or self.current in EXTRA_SCREENS:
            if self.current in ACTION_SCREENS:
                text = _node_wording(self.current, self.session)
            elif self.current in PARENT_SCREENS:
                selected = self.session.checkbox_selections.get(defense, {}).get("main") == "include"
                text = script_text(CONTENT["parent_outcomes"][defense]["selected" if selected else "empty"], self.session)
            else:
                body = next(body for body in EXTRA_SCREENS[self.current]["bodies"]
                            if "fact_key" not in body or _condition(self.session, body["fact_key"]) == body["equals"])
                text = script_text(body["text"], self.session)
            page = {"title": _screen_header(self.current, self.session) or section, "body": [text],
                    "input_type": "continue", "stage": 1, "help_text": text,
                    "why": "Review the guidance before confirming your selections."}
        elif self.current in {*SUMMARIES, COMPLETE}:
            unresolved = list(self.session.defense_open_questions.values())
            rows = self._rows(defense)
            finished = self.current in SUMMARIES and defense in self.finish_reasons
            next_index = list(DEFENSES).index(defense) + 1
            next_label = "Continue to " + DEFENSES[list(DEFENSES)[next_index]]["label"] if next_index < len(DEFENSES) else "Finish review"
            confirmation = CONTENT["confirmation"]["selected" if any(r["checked"] for r in rows) else "empty"]
            page = {"title": "Your review is complete" if self.current == COMPLETE else f"{section} review complete" if finished else f"Review your {section} selections", "stage": 2,
                    "body": ["You’ve reviewed the 21 defenses included in this prototype. Raise your hand and notify clinic staff if you have further questions."] if self.current == COMPLETE else (["No checkboxes were offered in this section. Review the answers below or continue."]
                          if self.finish_reasons[defense] in self.answer_response else [self.finish_reasons[defense]]) if finished else [*self.notices, ("Review the checkbox selections below. Use Change to update an answer before continuing." if confirmation in self.answer_response else confirmation)],
                    "input_type": "complete" if self.current == COMPLETE else "summary", "rows": rows,
                    "review_answers": self.review_answers(defense),
                    "why": "Use Change to revisit an answer or choice." + (" The first and third SOL boxes share one question." if defense == DEFENSE else " Each defense’s checkbox choice is recorded separately."),
                    "help_text": self._summary_help(defense),
                    "open_questions": [x["reason"] for x in unresolved],
                    "next_label": next_label}
            if self.current == COMPLETE:
                page["groups"] = [{"section": spec["label"], "rows": self._rows(key)} for key, spec in DEFENSES.items()]
                page["rows"] = [row for group in page["groups"] for row in group["rows"]]
                page["review_answers"] = list({row["node_id"]: row for key in DEFENSES for row in self.review_answers(key)}.values())
                page["help_text"] = "\n\n".join(self._summary_help(key) for key in DEFENSES)
            elif finished:
                page["body"] = [confirmation]
            if self.current in SUMMARIES and any(row["checked"] for row in rows):
                name = CONTENT["main_checkbox_names"].get(defense, section)
                reminder = CONTENT["confirmation_reminders"].get(defense, CONTENT["confirmation"]["reminder"])
                page["confirmation_reminder"] = reminder.replace("[DEFENSE NAME]", name)
                page["body"].append(page["confirmation_reminder"])
        else:
            definition = TREE.node(self.current)
            rendered = render_node(self.current, None, self.session)
            paragraphs = rendered.question.split("\n\n")[1:]
            question = paragraphs[-1]
            if self.current == self.moved_preamble or self.current in PRESENTATION["response_only_preambles"]:
                paragraphs = [question]
            prefix, remaining_question = _response_prefix(self.current, self.session)
            if prefix:
                question = remaining_question
                paragraphs = [question]
            page = {"title": question, "body": [*self.notices, *paragraphs[:-1]], "input_type": "choice", "stage": 1,
                    "help_text": rendered.explanation.text, "why": "Your answer determines which part of this defense we review next. You choose which offered boxes to check.",
                    "options": [{"value": b.id, "label": b.label} for b in definition.branches]}
            if definition.kind == "input":
                page["input_type"] = "text"
                page["field_label"] = question
                page["allow_unknown"] = any(b.id == "unknown" for b in definition.branches)
            elif definition.discussion_mode == "questions":
                page["title"] = "Ready to return to the pending question?"
                page["body"] = [*self.notices, "Ask a clarifying question here or speak with clinic staff before choosing an answer."]
                page["options"] = [{"value": "retry", "label": "I’m ready to answer again"}, {"value": "unknown", "label": "I still need help"}]
            elif definition.discussion_mode == "referral":
                page["options"] = [{"value": "resolved", "label": "Clinic staff have addressed this issue"},
                                   {"value": "unknown", "label": "I still need clinic staff guidance"}]
            elif self.current == "sol_payment_estimate_agree":
                page["options"] = [{"value": "yes", "label": "Yes, that date is correct"}, {"value": "no", "label": "No, that date is incorrect"}, {"value": "unknown", "label": "I’m not sure"}]
                page["why"] = "Payment timing is one fact used in this section. Check whether the complaint’s date matches your records."
            elif definition.selection_checkboxes:
                page["options"] = [{"value": "yes", "label": "Yes, check both boxes" if definition.checkboxes else "Yes, check this box"}, {"value": "no", "label": "No, leave both unchecked" if definition.checkboxes else "No, leave this box unchecked"}, {"value": "unknown", "label": "I’m not sure yet"}]
                if all(box.include_on == "no" for box in definition.selection_checkboxes):
                    page["options"] = [{"value": "yes", "label": "Yes, skip this defense"},
                                       {"value": "no", "label": "No, include this defense"},
                                       {"value": "unknown", "label": "I’m not sure yet"}]
                if defense == DEFENSE:
                    page["options"] = [{"value": value, "label": label} for value, label in CONTENT["sol_choice_labels"].items()]
                    page["why"] = "Choose whether to include this defense or reason in your Answer. Your selections will be mapped to Attachment 4 at review."
                    page["question_text"] = question
                    if self.current == "sol_written":
                        page["body"].append(question)
            if self.current in {"sol_payment_estimate_agree", "sol_payment_age"}:
                payment = self.session.preliminary_fields.get("LAST-PAYMENT-DATE")
                payment_date = payment.complaint_value if payment else None
                filing = self.session.filing_date
                if isinstance(payment_date, date) and filing:
                    page["visual"] = {"type": "timeline", "payment": payment_date.isoformat(), "filing": filing.isoformat(),
                                      "months": round((filing - payment_date).days / 30.4375, 1)}
            if self.current == "sol_payment_estimate_agree":
                page["title"] = script_text("Do you agree that your last payment date was [LAST.PAYMENT.DATE]?", self.session)
                page["body"] = [*self.notices, _node_wording(self.current, self.session).split("\n\n", 1)[1]]
            if self.current == "sol_payment_age":
                # V3 retains the original footnote header and adds the plaintiff
                # to the quoted question displayed within that screen.
                page["title"] = script_text("Was your last payment after [COMPLAINT.DATE - 1 year]?", self.session)
                page["body"] = [*self.notices, _node_wording(self.current, self.session)]
                page["question_text"] = _node_wording(self.current, self.session)
            if self.current in {"consideration_other_user", "mitigation_contact", "mitigation_settlement",
                                "mitigation_contact_resolve", "mitigation_settlement_resolve"}:
                # Preserve updated quoted questions when the source footnote
                # retains an older version as the screen heading.
                page["body"].append(question)
                page["question_text"] = question
            if _is_clarification(self.current):
                page.update(title=INTERFACE["clarification_title"],
                            body=[CONTENT["shared_clarification"], *self.notices], input_type="continue", options=[])
        if self.current in PRESENTATION["explanation_on_question"].get(defense, []):
            explanation = script_text(CONTENT["nodes"][defense + "_intro"]["explanation"], self.session)
            question = page["title"]
            page["body"] = [explanation, *[text for text in page["body"] if text != explanation], question]
            page["question_text"] = question
            page["title"] = section
        header = _screen_header(self.current, self.session)
        if header is not None:
            if page["input_type"] == "choice" and self.current in TREE.node_map and TREE.node(self.current).selection_checkboxes and defense in CONTENT["combined_checkbox_choices"]:
                question = _node_wording(self.current, self.session).rsplit("\n\n", 1)[-1]
                page["question_text"] = question
                if question != header and question not in page["body"]:
                    page["body"].append(question)
            page["title"] = header
        page.update({"node_id": self.current, "can_back": bool(self.history), "case_details": self.case_details(),
                     "section": "Preliminary fields" if preliminary else section if self.current != COMPLETE else "Review complete",
                     "section_number": section_number, "section_count": len(DEFENSES) + 2,
                     "progress_stage": len(DEFENSES) + 1 if self.current == COMPLETE else section_number - 1,
                     "next_label": page.get("next_label", "Next"), "answer_count": len(self.history)})
        if self.revision:
            page["revision_notice"] = "Your other answers have been kept. Only questions that could affect the available checkboxes need review."
            if self.current in {"statute_of_limitations_decision", "sol_payment_age"}:
                previous = next((record for record in self.revision.saved_answers
                                 if record.answer.node_id == self.current), None)
                allowed = {"yes", "no", "unknown"} if self.current == "sol_payment_age" else {"yes", "no"}
                if (previous and previous.answer.value in allowed and
                        (self.current != "sol_payment_age" or previous.filing_date == self.session.filing_date)):
                    page["default_value"] = previous.answer.value
            if self.current in {*SUMMARIES, COMPLETE}:
                previous_review = ClickthroughReview(self.defaults, debug_section=self.debug_section).replay(self.revision.previous_history)
                before = {(row["defense_id"], row["id"]): row for key in DEFENSES for row in previous_review._rows(key)}
                visited = {answer.node_id for answer in previous_review.history}
                settled = set(previous_review.finish_reasons) | {
                    key for key, spec in DEFENSES.items()
                    if spec["summary"] in visited or previous_review.current == spec["summary"]}
                page["changes"] = []
                compared = False
                for row in page["rows"]:
                    previous = before[row["defense_id"], row["id"]]
                    # An unasked question is not a previous no-offer result.
                    if previous["edit_index"] is None and row["defense_id"] not in settled:
                        continue
                    compared = True
                    if (row["checked"], row["status"]) != (previous["checked"], previous["status"]):
                        row["previous_status"] = previous["status"]
                        page["changes"].append({"label": row["label"], "before": previous["status"], "after": row["status"]})
                    before_reasons = {item["label"]: item["value"] for item in previous.get("write_in_reasons", [])}
                    after_reasons = {item["label"]: item["value"] for item in row.get("write_in_reasons", [])}
                    for label in dict.fromkeys([*before_reasons, *after_reasons]):
                        before_value = before_reasons.get(label, "Not offered on this path")
                        after_value = after_reasons.get(label, "Not offered on this path")
                        if before_value != after_value:
                            page["changes"].append({"label": label, "before": before_value, "after": after_value})
                page["revision_notice"] = ("Your details were updated. Review the checkbox changes below." if page["changes"]
                                           else "Your details were updated. Your checkbox selections are unchanged.")
                if not compared:
                    page.pop("revision_notice", None)
        if page["input_type"] == "choice":
            page["answer_responses"] = {option["value"]: self.preview_response(option["value"])
                                        for option in page["options"]}
        page["dynamic_response"] = (page["input_type"] in {"text", "date", "currency"} and
                                   (self.current in TREE.node_map or self.pending_preliminary_route is not None))
        formatter = ScriptFormatter(self.session)
        page["body_blocks"] = formatter.blocks(page["body"])
        if self.current == "guided_failure_to_state_cause_intro":
            items = [script_text(item["text"], self.session) for item in CONTENT["complaint_contents"]
                     if script_fact(self.session, item["fact_key"]) == "yes"]
            if items:
                caption = CONTENT["complaint_contents_caption"]
                page["body"].extend([caption, *items])
                page["body_blocks"].extend([{"type": "paragraph", "text": caption},
                                            {"type": "list", "ordered": False, "items": [{"text": item} for item in items]}])
                page["help_text"] += "\n\n" + "\n".join([caption, *items])
        page["help_blocks"] = formatter.blocks([page["help_text"]])
        if "answer_responses" in page:
            page["answer_response_blocks"] = {value: formatter.blocks(texts)
                                               for value,texts in page["answer_responses"].items()}
        question_blocks = formatter.blocks([page["title"]])
        if any(block["type"] == "list" for block in question_blocks):
            # Keep list items out of the heading while preserving their place
            # above the answer control on this same question page.
            original_title = page["title"]
            page["title"] = question_blocks[0]["text"]
            page["body_blocks"].extend(question_blocks[1:])
            if page.get("field_label") == original_title:
                page["field_label"] = page["title"]
        if page['input_type'] == 'choice':
            definition = TREE.node_map.get(self.current)
            key = self.current.removesuffix('_resolve')
            if definition and definition.fact_key and definition.fact_key.startswith('answer:'):
                key = definition.fact_key.split(':', 1)[1]
            labels = INTERFACE['response_labels'].get(key, {})
            for variant in INTERFACE.get('response_label_variants', {}).get(key, []):
                if _condition(self.session, variant['fact_key']) == variant['equals']:
                    labels = variant['labels']
                    break
            if definition and definition.selection_checkboxes:
                # Echo the active NEW SCREEN question, including its variants,
                # rather than substituting the Attachment 4 summary wording.
                prompt = page['title'].removeprefix('Do you want to ').rstrip('?')
                prompt = re.sub(r'\byour\b', 'my', prompt)
                prompt = re.sub(r'\byou (made|purchased)\b', r'I \1', prompt)
                prompt = re.sub(r'\byou\b', 'me', prompt)
                if prompt.startswith(('raise ', 'argue ', 'skip ')):
                    labels = {'yes': f'Yes, {prompt}', 'no': f'No, do not {prompt}'}
                else:
                    # A few approved headers contain only the defense name.
                    name = CONTENT['main_checkbox_names'].get(defense, section)
                    labels = {'yes': f'Yes, raise {name}', 'no': f'No, do not raise {name}'}
                labels['unknown'] = 'I’m not sure about this choice'
            labels = {**labels, **PILOT_BUTTONS.get(self.current, {})}
            page['options'] = [{**option, 'label': script_text(labels.get(option['value'], option['label']), self.session)}
                               for option in page['options']]
        page['idle_seconds'] = INTERFACE['idle_seconds']
        return page

    def chat_node(self) -> CurrentNode:
        page = self.page()
        return CurrentNode(node_id=self.current, question=page.get("question_text", page["title"]), discussion_topic=page["section"], discussion_mode="questions",
                           explanation=NodeExplanation(text=page["help_text"]))


def _payment_date(review: ClickthroughReview) -> date | None:
    entry = review.session.preliminary_fields.get("LAST-PAYMENT-DATE")
    return entry.complaint_value if entry and isinstance(entry.complaint_value, date) else None


def _timing_result(payment: date | None, filing: date | None) -> bool | None:
    if payment is None or filing is None or payment > filing:
        return None
    return payment <= calendar_cutoff(filing, 1)


def _saved_answers(defaults: dict, history: list[GuidedAnswer], *, debug_section: str | None = None) -> dict[str, SavedAnswer]:
    review = ClickthroughReview(defaults, debug_section=debug_section)
    saved = {}
    for answer in history:
        # Validate the source path before treating any of its answers as reusable.
        if review._replay_debug_fraud_jump(answer):
            continue
        review._restore_separate_intro(answer)
        review._restore_legacy_defense_page(answer)
        if answer.node_id != review.current and not review._legacy_intro(answer):
            raise ValueError("The saved review no longer matches the script.")
        saved[answer.node_id] = SavedAnswer(answer=answer, payment_date=_payment_date(review), filing_date=review.session.filing_date)
        review._apply_answer(answer)
        review.history.append(answer)
    return saved


def _reusable_answer(review: ClickthroughReview, saved: dict[str, SavedAnswer], plan: SolDependencyPlan | None = None) -> GuidedAnswer | None:
    node = review.current
    record = saved.get(node)
    if node in {"laches", "laches_statements", "laches_lost_info"}:
        resolution = saved.get(node + "_resolve")
        if resolution and resolution.answer.value in {"yes", "no"}:
            return resolution.answer.model_copy(update={"node_id": node, "automatic": True})
    if plan is not None and node in plan.required_questions:
        return None
    if node == "sol_payment_estimate_agree":
        payment, filing = _payment_date(review), review.session.filing_date
        if record and record.answer.value == "yes" and record.payment_date == payment:
            return record.answer.model_copy(update={"automatic": True})
        if record and record.answer.value in {"yes", "reuse_comparison"}:
            before = _timing_result(record.payment_date, record.filing_date)
            after = _timing_result(payment, filing)
            if before is not None and before == after:
                return GuidedAnswer(node_id=node, value="reuse_comparison", automatic=True,
                                    timing_basis=TimingBasis(kind="comparison", payment_date=record.payment_date, filing_date=record.filing_date))
        if record and record.answer.value in {"no", "unknown"} and record.payment_date == payment:
            return record.answer.model_copy(update={"automatic": True})
        estimate = saved.get("sol_payment_age")
        if estimate and estimate.filing_date == filing and estimate.answer.value in {"yes", "no", "unknown"}:
            return GuidedAnswer(node_id=node, value="reuse_estimate", automatic=True,
                                timing_basis=TimingBasis(kind="estimate", filing_date=filing))
        return None
    if record is None:
        if node == "guided_original_creditor":
            # A creditor-type edit may add this name page. SOL eligibility does
            # not depend on the name; leave it unknown instead of asking again.
            return GuidedAnswer(node_id=node, value="unknown", automatic=True)
        return None
    if review.pending_preliminary_route and node in PRELIMINARY_FIELDS and record.answer.value == "unknown":
        return None
    if node in {*SUMMARIES, COMPLETE, "guided_welcome"}:
        return None
    if node in CONTINUE_PAGES:
        return record.answer.model_copy(update={"automatic": True})
    if node.startswith("guided_"):
        return record.answer.model_copy(update={"automatic": True})
    definition = TREE.node(node)
    if plan is not None and definition.selection_checkboxes and definition.selection_checkboxes[0].defense_id == DEFENSE:
        if any(plan.availability[box.checkbox_id] is not True for box in definition.selection_checkboxes):
            return None
    value = record.answer.value
    if node in {"laches", "laches_statements", "laches_lost_info"} and value == "unknown":
        # An explicit unknown may be irrelevant when another fact is Yes. The
        # outcome gate still requires clarification when no Yes is available.
        return record.answer.model_copy(update={"automatic": True})
    if node in {"mitigation_contact", "mitigation_contact_resolve"} and value == "unknown":
        # November 7 permits this uncertainty after the contact clarification.
        return record.answer.model_copy(update={"automatic": True})
    if node == "sol_payment_age":
        return record.answer.model_copy(update={"automatic": True}) if record.filing_date == review.session.filing_date else None
    if definition.kind == "input":
        return record.answer.model_copy(update={"automatic": True}) if value != "unknown" else None
    if definition.discussion_mode == "questions" or value not in {b.id for b in definition.branches}:
        return None
    # A reached decision already passed the current script's eligibility gates.
    # Reuse only a recorded explicit choice for those exact boxes.
    if value in {"yes", "no", "original", "buyer", "resolved"}:
        return record.answer.model_copy(update={"automatic": True})
    return None


def _dependency_plan(review: ClickthroughReview, saved: dict[str, SavedAnswer], changed_field: str | None) -> SolDependencyPlan:
    """Work backward from the checkbox goals using all still-valid known facts."""
    records = {**saved, **_saved_answers(review.defaults, review.history, debug_section=review.debug_section)}
    assessment = ClickthroughReview(review.defaults, debug_section=review.debug_section)
    for node in PRELIMINARY_FIELDS:
        if node in records:
            assessment._intake(node, records[node].answer.value, advance=False)
    for node in ("sol_creditor_type_resolve", "sol_oral_gate_resolve"):
        record = records.get(node)
        if record and record.answer.value in {"yes", "no", "original", "buyer"}:
            apply_interactive_branch(assessment.session, node, record.answer.value, tree=TREE)

    assessment.current = "sol_payment_estimate_agree"
    retained = _reusable_answer(assessment, records)
    timing, timing_question = None, "sol_payment_age"
    if retained and retained.value in {"yes", "reuse_comparison"}:
        result = _timing_result(_payment_date(assessment), assessment.session.filing_date)
        if result is not None:
            timing = "qualifying" if result else "recent"
    elif retained is None and _payment_date(assessment) is not None and assessment.session.filing_date is not None:
        timing_question = "sol_payment_estimate_agree"
    if timing is None:
        estimate = records.get("sol_payment_age")
        if estimate and estimate.filing_date == assessment.session.filing_date:
            timing = {"yes": "recent", "no": "qualifying", "unknown": "uncertain"}.get(estimate.answer.value)

    choices = {}
    for node, record in records.items():
        if node in {"sol_checkbox_second", "sol_written"}:
            expected = "sol_checkbox_second" if script_fact(assessment.session, "field:ORAL") == "yes" else "sol_written"
            if node != expected:
                continue
        if node in TREE.node_map:
            for box in TREE.node(node).selection_checkboxes:
                if box.defense_id == DEFENSE:
                    choices[box.checkbox_id] = record.answer.value
    creditor = script_fact(assessment.session, "field:PLAINTIFF")
    oral = script_fact(assessment.session, "field:ORAL")
    return plan_checkbox_review(
        {"plaintiff_type": creditor if creditor in {"original", "buyer"} else None,
         "payment_timing": timing, "oral_agreement": oral if oral in {"yes", "no"} else None},
        {"plaintiff_type": "guided_creditor_type", "payment_timing": timing_question,
         "oral_agreement": "guided_oral"}, choices, changed_field,
    )


def _resume_review(review: ClickthroughReview, revision: GuidedRevision, *, plan: SolDependencyPlan | None = None) -> ClickthroughReview:
    saved = {record.answer.node_id: record for record in revision.saved_answers}
    plan = plan or _dependency_plan(review, saved, revision.changed_field)
    revision = revision.model_copy(update={"plan": plan})
    for _ in range(400 - len(review.history)):
        if review.current in {*SUMMARIES, COMPLETE}:
            break
        if (review.current == "sol_payment_age" and review.history
                and review.history[-1].node_id == "sol_payment_estimate_agree"
                and not review.history[-1].automatic):
            # Disagreeing with the complaint date must show the personal timing
            # question, even when a previous review has an answer to prefill.
            break
        if (review.current == "statute_of_limitations_decision" and review.history
                and review.history[-1].node_id in {"sol_payment_estimate_agree", "sol_payment_age"}
                and not review.history[-1].automatic):
            # Re-answering timing must lead to the main choice screen. A saved
            # choice can prefill it, but must not skip it during reconciliation.
            break
        answer = _reusable_answer(review, saved, plan)
        if answer is None:
            break
        review._apply_answer(answer)
        review.history.append(answer)
    else:
        raise ValueError("The updated review needs too many steps. Return to the previous page.")
    if review.current in SUMMARY_DEFENSES:
        defense = SUMMARY_DEFENSES[review.current]
        visited = {answer.node_id for answer in review.history}
        # Reaching a summary settles this defense's path. A removed option must
        # not reappear from the edit cache if a later edit makes it eligible.
        saved = {key: record for key, record in saved.items()
                 if key in visited or key not in TREE.node_map or not any(
                     box.defense_id == defense for box in TREE.node(key).selection_checkboxes)}
        revision = revision.model_copy(update={"saved_answers": list(saved.values())})
    review.revision = revision
    return review


def edit_review(defaults: dict, request: GuidedEditRequest) -> ClickthroughReview:
    current = ClickthroughReview(defaults, debug_section=request.debug_section).replay(request.history)
    if request.edit_index >= len(request.history):
        raise ValueError("Choose an answer that is already part of the review.")
    original = request.history[request.edit_index]
    if original.node_id in {*CONTINUE_PAGES, COMPLETE, DEBUG_FRAUD_JUMP}:
        raise ValueError("This page does not contain an editable answer.")
    # A completed revision becomes the baseline for the next edit. Choices that
    # disappeared from that path cannot be resurrected by a later change.
    in_progress = request.revision is not None and current.current not in {*SUMMARIES, COMPLETE}
    saved = {}
    if request.revision:
        for record in request.revision.saved_answers:
            node = TREE.node_map.get(record.answer.node_id)
            # Keep factual answers even when a previous path did not need them.
            # Removed checkbox choices, however, need a fresh explicit choice
            # when a later edit makes those boxes available again.
            future_choice = (node is not None and node.selection_checkboxes and current.current in SUMMARY_DEFENSES
                             and node.discussion_topic in {spec["label"] for spec in DEFENSES.values()}
                             and list(DEFENSES).index(next(key for key, spec in DEFENSES.items() if spec["label"] == node.discussion_topic))
                             > list(DEFENSES).index(SUMMARY_DEFENSES[current.current]))
            if in_progress or node is None or not node.selection_checkboxes or node.discussion_topic == "Ambiguity" or future_choice:
                saved[record.answer.node_id] = record
    saved.update(_saved_answers(defaults, request.history, debug_section=request.debug_section))
    saved.pop(original.node_id, None)
    for field, resolution in {"guided_creditor_type": "sol_creditor_type_resolve", "guided_oral": "sol_oral_gate_resolve"}.items():
        if original.node_id == field and original.value != request.value:
            saved.pop(resolution, None)
    if original.value != request.value:
        if original.node_id in {"guided_creditor_type", "guided_plaintiff", "guided_original_creditor"}:
            # A change to who is named in the question changes the scope of its answer.
            saved.pop("fraud_hidden_facts", None)
        if original.node_id == "guided_recognize":
            saved.pop("consideration_identity_resolve", None)
        if original.node_id in {"laches", "laches_statements", "laches_lost_info"}:
            saved.pop(original.node_id + "_resolve", None)
    revision = GuidedRevision(previous_history=request.revision.previous_history if in_progress else request.history,
                              saved_answers=list(saved.values()), changed_field=original.node_id)
    history = request.history[:request.edit_index] + [GuidedAnswer(node_id=original.node_id, value=request.value)]
    return _resume_review(ClickthroughReview(defaults, debug_section=request.debug_section).replay(history), revision)


def advance_review(defaults: dict, request: GuidedAdvanceRequest) -> ClickthroughReview:
    current = ClickthroughReview(defaults, debug_section=request.debug_section).replay(request.history)
    answer = GuidedAnswer(node_id=current.current, value=request.value)
    history = request.history + [answer]
    updated = ClickthroughReview(defaults, debug_section=request.debug_section).replay(history)
    if request.revision is None or updated.current == COMPLETE:
        updated.revision = request.revision
        return updated
    saved = {r.answer.node_id: r for r in request.revision.saved_answers}
    saved.pop(answer.node_id, None)
    revision = request.revision.model_copy(update={"saved_answers": list(saved.values())})
    return _resume_review(updated, revision)


def recorded_progress(current: ClickthroughReview) -> ClickthroughReview:
    """Recover only already-recorded continuations; stop at every unanswered screen."""
    if current.revision is None:
        return current
    current = deepcopy(current)
    recorded = {a.node_id for a in current.revision.previous_history}
    recorded.update(r.answer.node_id for r in current.revision.saved_answers)
    for _ in range(400 - len(current.history)):
        if current.current not in CONTINUE_PAGES or current.current not in recorded:
            return current
        answer = GuidedAnswer(node_id=current.current, value='continue', automatic=True)
        current._apply_answer(answer)
        current.history.append(answer)
        if current.current != COMPLETE:
            current = _resume_review(current, current.revision, plan=current.revision.plan)
    return current


def edit_landing_index(request: GuidedEditRequest, updated: ClickthroughReview) -> int:
    """An unchanged question path lands on confirmation; changed paths stay visible."""
    if updated.current in SUMMARIES:
        old_end = next((i for i in range(request.edit_index + 1, len(request.history))
                        if request.history[i].node_id == updated.current), len(request.history))
        before = [a.node_id for a in request.history[request.edit_index + 1:old_end]]
        after = [a.node_id for a in updated.history[request.edit_index + 1:]]
        if before == after:
            return len(updated.history)
    return min(request.edit_index + 1, len(updated.history))


def navigation_state(frontier: ClickthroughReview, cursor: int) -> dict:
    """Only validated completed summaries and the actual pending question are reachable."""
    indices = {a.node_id: i for i, a in enumerate(frontier.history)}
    indices[frontier.current] = len(frontier.history)
    sections = {'preliminary': PRELIMINARY_SUMMARY,
                **{key: spec['summary'] for key, spec in DEFENSES.items()},
                'final_review': COMPLETE}
    targets = {key: indices[node] for key, node in sections.items() if node in indices}
    section = None
    if frontier.current != COMPLETE:
        targets['current'] = len(frontier.history)
        section = 'preliminary' if frontier.current in PRELIMINARY_FIELDS or frontier.current in {'guided_welcome', PRELIMINARY_SUMMARY} else frontier._current_defense()
        targets.setdefault(section, len(frontier.history))
    return {'targets': targets, 'frontier_index': len(frontier.history),
            'frontier_node_id': frontier.current, 'frontier_section': section,
            'show_current': frontier.current != COMPLETE and cursor < len(frontier.history)}
