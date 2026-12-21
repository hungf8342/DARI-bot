"""Generate a Word review from the YAML used by the clickthrough pilot."""
import argparse
from pathlib import Path
import re

from docx import Document
from docx.enum.text import WD_BREAK

from advocate_bot_qualtrics.practice_areas.consumer_debt.defense_pilot import load_pilot
from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import TREE

DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "defense-pilot" / "Identity Theft and Fraud - Review.docx"


def add_table(doc, columns, rows):
    table = doc.add_table(rows=1, cols=len(columns), style="Light Shading Accent 1")
    for cell, column in zip(table.rows[0].cells, columns):
        cell.text = column
    for values in rows:
        for cell, text in zip(table.add_row().cells, values):
            cell.text = text


def add_copy(doc, graph, copy):
    doc.add_heading("Script wording", level=2)
    for node_id, words in copy["screens"].items():
        node = graph["nodes"][node_id]
        if (node["kind"] == "condition" or node["discussion_mode"] == "confirmation"
                or node.get("return_to_preliminary")):
            continue
        if not any(words.get(key) for key in ("explanation", "question", "heading")):
            continue
        heading = words.get("heading")
        doc.add_heading(heading or node_id.replace("_", " ").capitalize(), level=3)
        doc.add_paragraph(node_id, style="Caption")
        for text in (words.get("explanation", {}).get("text"), words.get("question")):
            if text and text != heading:
                add_script_text(doc, text)
        for variant in words.get("question_variants", []):
            doc.add_paragraph(f"When {variant['fact_key']} = {variant['equals']}", style="Caption")
            add_script_text(doc, variant["text"])


def add_script_text(doc, text):
    paragraph = []
    for line in [*text.splitlines(), ""]:
        bullet = re.fullmatch(r"( *)- (\S.*)", line)
        if not line.strip() or bullet:
            if paragraph:
                doc.add_paragraph(" ".join(paragraph))
                paragraph.clear()
            if bullet:
                level = min(len(bullet[1]) // 2, 2)
                styles = ("List Bullet", "List Bullet 2", "List Bullet 3")
                doc.add_paragraph(bullet[2], style=styles[level])
        else:
            paragraph.append(line)


def routing_rows(graph, copy):
    for node_id, node in graph["nodes"].items():
        if node["discussion_mode"] == "confirmation":
            yield node_id, "Show defense summary", "Continue to the next defense", ""
            continue
        if field := node.get("return_to_preliminary"):
            target = next(branch["target"] for branch in node["branches"] if branch["id"] != "unknown")
            yield node_id, f"Resolve the preliminary field {field}", target, ""
            continue
        words = copy["screens"][node_id]
        for branch in node.get("branches", []):
            value = branch["id"]
            if fact := node.get("condition_key"):
                condition = f"{fact} = {value}"
            else:
                label = words.get("button_labels", {}).get(value, words["answer_labels"][value])
                condition = f"{label} [{value}]"
            effect = ""
            if (box := node.get("form_checkbox")) and value in {"yes", "no"}:
                effect = f"{'Select' if value == 'yes' else 'Leave unchecked'} {box}"
            yield node_id, condition, branch["target"], effect
        if target := node.get("next"):
            step = "User clicks Next" if node.get("show_screen") or node_id == graph["entry"] else "Continue automatically"
            yield node_id, step, target, ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    defenses, forms = load_pilot()
    doc = Document()
    doc.add_heading("Identity Theft and Fraud", 0)
    doc.add_paragraph(
        "Review copy generated from the prototype YAML. Use the screen ID when suggesting a change. "
        "Routing rows include internal steps. The interface displays shared clarification and confirmation guidance."
    )
    for index, (defense, (graph, copy)) in enumerate(defenses.items()):
        if index:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        boxes = [(key, row["label"]) for key, row in forms.items() if row["defense_id"] == defense]
        doc.add_heading(boxes[0][1], level=1)
        doc.add_heading("Attachment 4", level=2)
        add_table(doc, ("Checkbox ID", "Label"), boxes)
        add_copy(doc, graph, copy)
        doc.add_heading("Routing", level=2)
        for node_id in graph["nodes"]:
            TREE.node(node_id)
        add_table(doc, ("Screen ID", "Answer or condition", "Next screen ID", "Checkbox effect"), routing_rows(graph, copy))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(args.output)
    print(args.output)


if __name__ == "__main__":
    main()
