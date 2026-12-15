# December 13 affirmative-defense scripts

`2026.12.13 Affirmative-Defense-Scripts.docx` was copied unchanged from Windows Downloads.
Original tracked changes, comments, and formatting are preserved.

SHA-256: `cc90c547ed5d946e366033983b6c72c737c512bf14e9e9ab235ff224cd667c20`.

The current prototype uses these scripts and the preliminary fields below.

## Preliminary question fields

`2026.12.13 Preliminary-Question-Fields.docx` was copied unchanged from Windows Downloads.
Original tracked changes, comments, and formatting are preserved.

SHA-256: `80ac48001b7b9e11785256adcb24da870b0fbf03c34cdb47d34ef3392012775b`.

## Current implementation and confirmed interpretations

Both December 13 documents govern the current prototype. Earlier sources remain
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

Browser storage uses the clarified-v2 revision so an old skip answer cannot be
replayed as a checkbox choice with the same node ID.
