"""The two migrated defenses keep their public IDs and always offer a choice."""
from collections import deque

import pytest

from advocate_bot_qualtrics.practice_areas.consumer_debt.defense_pilot import load_pilot
from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import TREE


@pytest.mark.parametrize("defense", ["identity_theft", "fraud"])
def test_all_pilot_paths_to_confirmation_include_a_checkbox_decision(defense):
    defenses, forms = load_pilot()
    graph, copy = defenses[defense]
    pending = deque([(graph["entry"], False)])
    seen = set()
    decisions = set()
    reached_confirmation = False
    while pending:
        node_id, decided = pending.popleft()
        if (node_id, decided) in seen:
            continue
        seen.add((node_id, decided))
        spec = graph["nodes"][node_id]
        assert TREE.node(node_id).id == node_id
        if spec["discussion_mode"] == "confirmation":
            assert decided, f"{defense} reached confirmation without a choice"
            reached_confirmation = True
            continue
        if form_id := spec.get("form_checkbox"):
            decisions.add(form_id)
            assert forms[form_id]["defense_id"] == defense
            assert set(copy["screens"][node_id]["answer_labels"]) == {"yes", "no", "unknown"}
        if target := spec.get("next"):
            pending.append((target, decided))
        pending.extend((branch["target"], decided or bool(spec.get("form_checkbox") and branch["id"] in {"yes", "no"}))
                       for branch in spec.get("branches", []))
    assert reached_confirmation
    assert decisions == {f"{defense}.main"}
