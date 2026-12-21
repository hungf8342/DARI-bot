"""Compile the Identity Theft and Fraud pilot into the clickthrough's tree schema."""
from pathlib import Path

import yaml

PILOT_ROOT = Path(__file__).with_suffix("")
PILOT_DEFENSES = ("identity_theft", "fraud")
PILOT_FILES = (
    PILOT_ROOT / "attachment4.yaml",
    *(PILOT_ROOT / defense / layer for defense in PILOT_DEFENSES for layer in ("content.yaml", "graph.yaml")),
)


def load_pilot():
    forms = yaml.safe_load(PILOT_FILES[0].read_text(encoding="utf-8"))["checkboxes"]
    defenses = {}
    for defense in PILOT_DEFENSES:
        directory = PILOT_ROOT / defense
        graph = yaml.safe_load((directory / "graph.yaml").read_text(encoding="utf-8"))
        copy = yaml.safe_load((directory / "content.yaml").read_text(encoding="utf-8"))
        if graph["defense_id"] != defense or graph["entry"] != defense + "_intro" or graph["entry"] not in graph["nodes"]:
            raise ValueError(f"Invalid pilot entry for {defense}")
        if set(copy["screens"]) != set(graph["nodes"]):
            raise ValueError(f"Content and graph must describe the same screens for {defense}")
        defenses[defense] = (graph, copy)
    return defenses, forms


def compile_pilot():
    defenses, forms = load_pilot()
    compiled = {}
    headings = {}
    buttons = {}
    preliminary_returns = {}
    information_screens = set()
    for defense, (graph, copy) in defenses.items():
        for node_id, transition in graph["nodes"].items():
            words = copy["screens"][node_id].copy()
            labels = words.pop("answer_labels", {})
            if overrides := words.pop("button_labels", {}):
                if not overrides.keys() <= labels.keys():
                    raise ValueError(f"Button labels must refer to a branch on {node_id}")
                buttons[node_id] = overrides
            heading = words.pop("heading", None)
            variants = words.pop("heading_variants", [])
            if heading:
                headings[node_id] = {"text": heading, "variants": variants}
            node = {"id": node_id, "discussion_topic": copy["section"], **transition, **words}
            if field := node.pop("return_to_preliminary", None):
                retry = next((branch["target"] for branch in transition["branches"]
                              if branch["id"] != "unknown"), None)
                preliminary_returns[node_id] = (field, retry)
            if node.pop("show_screen", False):
                information_screens.add(node_id)
            if set(labels) != {branch["id"] for branch in transition.get("branches", [])}:
                raise ValueError(f"Answer labels must match graph branches for {node_id}")
            if labels:
                node["branches"] = [{**branch, "label": labels[branch["id"]]}
                                    for branch in transition["branches"]]
            if form_id := node.pop("form_checkbox", None):
                if form_id not in forms or forms[form_id]["defense_id"] != defense:
                    raise ValueError(f"Unknown Attachment 4 checkbox {form_id} on {node_id}")
                node["checkbox"] = forms[form_id]
            if node_id in compiled:
                raise ValueError(f"Duplicate pilot screen ID {node_id}")
            compiled[node_id] = node
    return compiled, headings, forms, information_screens, buttons, preliminary_returns
