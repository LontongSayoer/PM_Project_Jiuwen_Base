---
description: Send a proposal to the Quantitative Researcher and get the backtest result.
argument-hint: ID
disable-model-invocation: true
---
I want strategy $ARGUMENTS researched.

1. Check its status with `./desk show`. If it is PROPOSED, record my decision: `./desk decide research ID`. If it is already RESEARCH_QUEUED, continue. Otherwise stop and tell me its status.
2. Run the `quant-researcher` agent on that ID.
3. Give me the verdict first, then the key numbers, the gates that failed or warned, and the QR's main worry. Then my options: `/execution ID` or `/reject ID "reason"`.
