---
description: Daily meeting. Risk update, then three new strategy proposals.
disable-model-invocation: true
---
Run the daily meeting.

1. Run the `risk-manager` agent: "Run today's macro board and write the morning report."
2. When it finishes, run `analyst-equity`, `analyst-macro` and `analyst-systematic` in parallel: "Propose one new strategy for today."
3. Present to me, briefly:
   - Risk status and the two or three changes that matter, with any effect on holdings.
   - A table of proposals: ID, idea, why it should work, main risk, nearest past idea and score. Mark borderline matches clearly and include why the earlier idea was rejected.
   - Anything already waiting for me (`./desk queue` and strategies in RESEARCHED or EXECUTION_REVIEWED).
4. End with my options: `/research ID`, `/reject ID "reason"`, or the dashboard (`./desk dashboard`).

Don't choose for me. If an analyst found nothing new, say so.
