---
description: Run everything queued on the dashboard.
disable-model-invocation: true
---
Run `./desk queue`. I already made these decisions on the dashboard, so don't record them again.

- RESEARCH_QUEUED: run `quant-researcher` on each ID.
- EXECUTION_QUEUED: run `execution-analyst` on each ID.
- APPROVED: run `pm-assistant` once for all of them.

Different strategies can run in parallel. Summarise each result with its verdict first, then what needs my decision next.
