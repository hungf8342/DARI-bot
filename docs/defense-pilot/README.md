# Identity Theft and Fraud YAML pilot

The clickthrough reads the pilot YAML at startup. The Word review is generated from those same files. The December Word scripts remain the source record for the original wording and logic.

| To change | Edit |
| --- | --- |
| Titles, explanations, questions, answer labels, or wording for a specific condition | `identity_theft/content.yaml` or `fraud/content.yaml` |
| The next screen, condition, or checkbox linked to a choice | `identity_theft/graph.yaml` or `fraud/graph.yaml` |
| The label of a physical Attachment 4 checkbox | `attachment4.yaml` |

These files live in `src/advocate_bot_qualtrics/practice_areas/consumer_debt/defense_pilot/`.

Keep existing screen keys and answer values stable when changing wording or order. A branch is identified by the pair of screen key and answer value, such as `fraud_linked_decision / no`. Both Fraud decision screens point to `fraud.main` in the form file. The summary shows one physical checkbox and links back to the decision the user actually saw. The other defenses still use the shared tree and overlays.

The pilot uses the existing clickthrough conventions for shared steps, preliminary field resolution, and list formatting. The graph identifies the distinct screens and their destinations. The content file can override individual button labels. The Word review shows the script and a routing table with the IDs to reference when requesting changes.

For bullets, put `- ` before each item inside a YAML text block. Indent an item by two extra spaces for a nested bullet. Both the clickthrough and Word render these as lists. See the Identity Theft introduction in `identity_theft/content.yaml`.

## Regenerate the Word review

From the project root, with the dev dependencies installed:

```bash
.venv/bin/python scripts/generate_defense_pilot_review.py
```

The command writes `docs/defense-pilot/Identity Theft and Fraud - Review.docx`. Give suggested changes by screen ID or checkbox ID. Update the YAML and regenerate the review to apply them.
