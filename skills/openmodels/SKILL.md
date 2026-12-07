---
name: openmodels
description: Find free OpenRouter text models, send a prompt to a free model, rank current models by token price, and watch public stealth model listings for additions and removals. Use when someone asks which OpenRouter model is cheapest, wants to try a free model, or wants to track stealth releases.
---

# OpenModels

Run `python3 scripts/openmodels.py` from this skill's directory. When the working directory is elsewhere, resolve the script relative to this SKILL.md. Python 3.9+ and internet access are required.

| User wants to | Command |
| --- | --- |
| See currently eligible free IDs | `free` |
| Send one prompt using the free router | `chat "Explain a lunar eclipse in one sentence."` |
| Use a particular free model | `chat --model MODEL_ID "Your prompt"` |
| Read a multiline prompt from stdin | `chat --model MODEL_ID -` |
| Rank the cheapest text models | `rank --limit 10` |
| Find low-cost paid options | `rank --paid-only --by blended --limit 10` |
| Check for stealth listings and changes | `watch` |
| Keep checking every five minutes | `watch --every 300` |

Use fresh command output for price and availability questions. The default rank measures USD for 500,000 input and 500,000 output tokens at listed base prices. Use `--by input` or `--by output` to rank one side. Tables show both rates per million tokens. Missing and dynamic rates are excluded. Per-request fees, caching and tiered rates can change an actual bill.

Only chat requires `OPENROUTER_API_KEY`. Ask the user to set it in their own environment if missing. Keep it out of prompts and files. Send the user's requested text to OpenRouter. For piped input, preserve the exact text using stdin. Chat checks the live catalog, applies a zero price cap and never falls back to a paid ID. Return the model's answer as model output. Identify the served model and reported cost if available. On a rate limit or unavailable route, report the error.

Watch compares IDs in OpenRouter's public `stealth/` namespace with the last successful check. The first run establishes a baseline. Report observed additions and removals without guessing who built an anonymous model. Run once unless the user requests ongoing monitoring. `--every` runs for the lifetime of the process. Use `--state PATH` for an independent watch history.
