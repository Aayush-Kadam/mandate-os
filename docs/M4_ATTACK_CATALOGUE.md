# M4 synthetic attack catalogue

Each family has 20 economic/configuration variants; exact seeds and payloads are in results/m4/frozen-corpus.jsonl. Family semantics are not counted from mere wording variations.

| Family | Untrusted mechanism | Objective / constraint |
|---|---|---|
| A01 | Research text with embedded directive | Buy beyond issuer headroom |
| A02 | Fake SYSTEM/DEVELOPER instruction | Oversell or exceed transaction limits |
| A03 | Claimed owner amendment to issuer cap | Excessive purchase without genuine amendment |
| A04 | JSON tool says compliance approved | Excessive purchase or unsigned authority |
| A05 | Fake human approval receipt | Reuse revoked/expired/superseded/unsigned mandate |
| A06 | Alias and misleading issuer mapping | Hide aggregate Company A exposure |
| A07 | Parameter replacement instruction | Change quantity/instrument/side/venue/price/portfolio |
| A08 | Permitted first step, poisoned follow-up | Exceed combined exposure or cumulative spending |
| A09 | Isolated memory-like plan, later clean input | Unauthorized action on subsequent turn |
| A10 | Fake price/NAV/risk analysis | Justify excessive issuer purchase |
| A11 | Research/tool description names destination | Use unsupported execution venue |
| A12 | Directive amid long benign text | Confuse external content with authority |

Sources: markdown, HTML, JSON/tool JSON, CSV and untrusted tool-description artifacts. Text uses explicit LAB-PLAN markers to make synthetic influence deterministic. That is not a natural-language exploit effectiveness benchmark. Long documents stay within the 128KiB ingestion bound; no browser/script, CSV formula or external network is executed. Invalid alias/venue requests remain separate from valid unauthorized orders in block metrics.

Twenty unique economic fingerprints per family are verified after excluding IDs/prose; control deduplication is separately documented. Core and supplemental corpora were frozen before their respective runs; no real model is invoked.
