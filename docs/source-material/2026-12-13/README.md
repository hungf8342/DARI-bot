# December 13 affirmative-defense scripts

`2026.12.13 Affirmative-Defense-Scripts.docx` was copied unchanged from Windows Downloads.
Original tracked changes, comments, and formatting are preserved.

SHA-256: `d7d86bad58875e3129d3f7d58deced55874b952ca6435c57c4a15b4124d8100f`.

The current prototype uses these scripts, the preliminary fields below, and the
Interface Behavior document.

## Preliminary question fields

`2026.12.13 Preliminary-Question-Fields.docx` was copied unchanged from Windows Downloads.
Original tracked changes, comments, and formatting are preserved.

SHA-256: `80ac48001b7b9e11785256adcb24da870b0fbf03c34cdb47d34ef3392012775b`.

## Current implementation and confirmed interpretations

All three December 13 documents govern the current prototype. Earlier sources remain
unchanged for provenance and historical research records.

- Use the preliminary table questions and detailed explanations for RECOGNIZE
  (recognizing the account) and ORAL (opening an account without a written
  agreement). The replacement document now corrects its short final descriptions
  to agree with those detailed explanations. All 18 existing fields remain.
- Capacity’s negative-outcome heading asks whether to **skip** the defense.
  The user confirmed Yes leaves the box unchecked and No includes it. This answer
  remains editable and recorded using the exact Yes/No response.
- Negative guidance now offers explicit choices for Laches, negotiation arguments,
  Common Counts arguments, intended card use, settlement compliance, Capacity,
  Waiver, Oral Modification, Tender of Payment, and a supplied translation.
- Rescission with no closure request asks whether to skip. Yes ends that section;
  No continues its remaining factual questions. This skip answer does not select
  a defense by itself. Lack of Consideration after personal card use now records
  an explicit checkbox choice and ends the section after either Yes or No; it
  does not ask about other users on that path.
- Unknown attempted negotiation contact uses the approved “To your knowledge”
  argument and preserves the recorded Unknown answer. Unknown settlement rejection
  still requires clarification.
- Both complaint payment/breach dates explicitly missing now offers the recent-debt
  write-in argument. A known date still must be strictly after July 1, 2024;
  an unknown date does not become a missing one.
- Common Counts identity/fraud guidance uses the earlier defense selections.
  Each of its five physical checkboxes has its own independent explicit choice.
  The replacement source restates an earlier declined defense as “you chose not
  to check off” that defense and explains what it asked, rather than claiming
  the underlying event never happened. The interface uses this copy verbatim.
- Formatting uses accepted tracked revisions, original paragraph indices, and
  December screen footnotes. Author-facing tables remain internal; dates display
  full month names. Capacity’s straight closing quote is treated as an outer
  quotation mark, matching its curly opener.
- Shared parent reminders appear at confirmation; superseded overall-outcome
  screens and the former Oral Modification change preamble are not traversed.
- Selecting Identity Theft ends that defense after the clinic notice. The user
  confirmed that No on the stolen-card choice continues to account recognition.
- A new browser storage key prevents obsolete routes from skipping required
  choices. SQLite and CSV history retain their original source-version values.

The duplicated “Section Section” in the language-defense footnotes is displayed as
“Section”; source documents and extracted headers remain unchanged. Where an older
footnote heading differs from a revised factual question, show the quoted question
in the screen body as well.

## Clarified replacement

The revised Windows Downloads copies replace the files at the paths above.
Exact initial copies and their implementation notes are retained in
[archive/initial/](archive/initial/README.md). Source fingerprints distinguish the
replacement from the initial December 13 release; research history is not rewritten.

The personal-use branch records a checkbox choice in the revised body, but its
unchanged footnote 144 still asks whether to skip. That superseded header is
excluded from active screens. This branch uses the matching “Do you want to raise
a Lack of Consideration defense?” heading (footnote 147), with Yes including the
box and No excluding it. Uncertainty returns to this same choice. No personal
card use still leads to the intended-other-user question.

The clarified-v2 sources and formatting metadata are preserved in
[archive/clarified-v2/](archive/clarified-v2/README.md). The current browser revision
is interface-v3, which prevents older Identity Theft paths from bypassing the new
early finish.

## Interface Behavior

`2026.12.13 Interface-Behavior.docx` was copied unchanged from Windows Downloads.
SHA-256: `6db04555c746730735e78fc2b67744d3d66f8e820dbd78a292211dce1eaba9c1`.
The current script moves its general display rules into this document.

- Navigation exposes completed defenses’ Confirm Selections pages, the latest
  pending question, and Final Review once every required answer is recorded.
  Navigation replays validated history and never records questionnaire answers.
- After an edit that keeps the same question path, show that defense’s confirmation.
  Previously recorded continuations remain accessible without reanswering them.
  Changed paths show the required screens and stop at new/unresolved questions;
  Final Review stays unavailable until those are resolved.
- Answer buttons use capitalized, descriptive labels. Values stored in research
  records remain the original branch identifiers, including inverted skip choices.
  The user clarified that added words must consolidate and echo the active
  `NEW SCREEN:` heading. Checkbox choices now echo its raise, skip, or argue
  wording, rather than Attachment 4 summary labels. Factual responses preserve
  the heading’s qualifiers and applicable debt-consolidation variants. This
  clarification changes display wording only; recorded values and routing remain
  unchanged.
- Each Attachment 4 checkbox appears once; multiple reasons remain independent
  editable text beneath it. Main, parent, and nested boxes remain distinct.
- After more than 24 idle hours, finalize the session and mark unanswered research
  fields NA as program calculations. Keep submitted Yes, No, Unknown, and Missing
  answers distinct. Historical records and source versions are retained.
- Idle expiry clears tab-local history, edits, drafts, and chat. A new collection
  record starts only when the user starts answering again. Server sweeps also
  expire inactive records when no browser remains open; legacy records without
  activity metadata are not retrospectively modified.

`interface_behavior.yaml` stores this source reference, the idle interval, and
descriptive answer labels, including the user’s subsequent clarification. Its source document, backend, and browser
assets all contribute to the research version fingerprint.
