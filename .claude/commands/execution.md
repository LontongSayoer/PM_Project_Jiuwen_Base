---
description: Send a researched strategy to the Execution agent.
argument-hint: ID ["reason, if overruling a FAIL"]
disable-model-invocation: true
---
I want the execution check for: $ARGUMENTS

1. Check its status with `./desk show`. If it is RESEARCHED, record my decision: `./desk decide execution ID` (add `--reason` with my words if I gave any). If it is already EXECUTION_QUEUED, continue. Otherwise stop and tell me its status.
2. If the desk says I'm overruling a failed backtest without a reason, ask me for one. Never write it for me.
3. Run the `execution-analyst` agent on that ID.
4. Give me the verdict, why, and the conditions. Then my options: `/approve ID` or `/reject ID "reason"`.
