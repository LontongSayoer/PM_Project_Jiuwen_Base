"""Runs inside .venv-quantmind. Prints one JSON line; imports nothing from pmdesk."""

import asyncio
import json
import re
import sys
from datetime import date, datetime, time, timedelta, timezone


async def news(start: str, end: str, path: str, *keywords: str) -> dict:
    from quantmind.configs import NewsCollectionCfg, NewsWindow
    from quantmind.flows import collect_news

    day, stop = date.fromisoformat(start), date.fromisoformat(end)
    count, seen, incomplete = 0, 0, []
    with open(path, "w") as out:
        while day < stop:
            begin = datetime.combine(day, time(), timezone.utc)
            window = NewsWindow(source="pr-newswire", start=begin, end=begin + timedelta(days=1))
            batch = await collect_news(window, cfg=NewsCollectionCfg())
            if not batch.complete:
                incomplete.append(str(day))
            for doc in batch.documents:
                seen += 1
                text = f"{doc.title}\n{doc.cleaned_markdown}"
                hits = [k for k in keywords if re.search(rf"\b{re.escape(k)}\b", text, re.IGNORECASE)]
                if doc.published_at is None or (keywords and not hits):
                    continue
                when = doc.published_at if doc.published_at.tzinfo else doc.published_at.replace(tzinfo=timezone.utc)
                out.write(json.dumps({
                    "available_at": when.isoformat(), "headline": doc.title, "url": doc.canonical_url,
                    "tickers": [h.symbol for h in doc.ticker_hints], "keywords": hits, "content_hash": doc.content_hash,
                }) + "\n")
                count += 1
            day += timedelta(days=1)
    return {"start": start, "end": end, "documents": seen, "saved": count, "incomplete_days": incomplete}


async def paper(source: str) -> dict:
    from quantmind.configs import PaperSemanticCfg
    from quantmind.configs.paper import ArxivIdentifier
    from quantmind.flows import PaperFlow

    result = await PaperFlow(PaperSemanticCfg()).build(ArxivIdentifier(id=source))
    return {"source": source, "summary": result.global_summary.model_dump(mode="json")}


if __name__ == "__main__":
    command, *rest = sys.argv[1:]
    print(json.dumps(asyncio.run({"news": news, "paper": paper}[command](*rest))))
