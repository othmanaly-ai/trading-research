# Decision 1 approval record (scratch; not yet copied into the project)

Recorded: 2026-11-21 23:40 UTC (18:40 ET), from the owner's chat message.

## Owner's words

"I accept revised R4 and R5 and approve Decision 1, adopting sections 1-7 and section 10,
including D1a-D1h and R1-R5, as the Stage A pre-registration."

## What is approved

- Stage A pre-registration = `STAGE_A_PROPOSAL.draft.md` sections 1-7 and section 10
  (D1a-D1h, accepted 2026-11-21 17:23 UTC) and section 10.1 (R1-R5, revision 3).
- Fingerprints of the approved scratch files at the time of approval (SHA-256):
  - STAGE_A_PROPOSAL.draft.md  f680b0da1fa64303c198a9e8eb5cfa6876db247c9b44014e60e1c573098dff14
  - DECISION_1_FOR_REVIEW.md   919cbc233a8dd8e0e713fac743b4113d4a9f13f3803b4a6773ccfa622dfef848
  - stage_a_prototype.py       b95fc642a463a9df8ef2843d527b1246d2c231f056c0b2fc4fffc1480f189688
  - test_stage_a_prototype.py  e9336d565b8e5b315c5bc0e81528a0067defb9b0fb46ed949e62e80532753e14

## What is NOT approved

- Decision 2 (the actual data fetch). No request to Alpaca until a separate owner approval.
- Any change to the candidate status: it stays PROPOSED.
- Any project-side work before the owner confirms the folder move is finished.

## Build instructions from the owner (to run only after the move is confirmed)

1. Build and test the guards offline in the project (synthetic fixtures only, no network).
2. The final report must display the incomplete-run reason alongside every UNDETERMINED verdict
   (for example: "UNDETERMINED (incomplete run): logs not stored" or
   "... : 1 scheduled window untried (2021-04-23 X XLY, access failure)").
   Add tests for this.
3. Show the owner the commit and test results for review.
