---
description: Get portfolio advice, or accept / reject a proposed portfolio.
argument-hint: "[accept ID | reject ID \"reason\"]"
disable-model-invocation: true
---
Request: $ARGUMENTS

- **Empty:** run the `pm-assistant` agent. Show me its recommendation, the trades, the risk before and after, and its main concern. Then my options: `/portfolio accept ID` or `/portfolio reject ID "reason"`.
- **accept ID:** record `./desk decide accept ID --portfolio`, then show the new holdings with `./desk portfolio show`.
- **reject ID "reason":** record `./desk decide reject ID --portfolio --reason "my words"`. Ask me if I gave no reason.
