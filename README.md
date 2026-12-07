# OpenModels

An agent skill for chatting with free OpenRouter models, comparing token prices, and watching the public stealth catalog. It runs locally with Python 3.9+ and its standard library.

## Install

[Download the skill ZIP](https://github.com/Sam-Bombay/openmodels/releases/latest/download/openmodels.zip). Extract the `openmodels` folder into your agent's skills directory. For Codex, the default is `~/.codex/skills/`. Start a new session and ask `$openmodels` to list free models.

With the skills CLI, install it in your current project using:

```sh
npx skills add Sam-Bombay/openmodels --skill openmodels
```

To run without an agent, extract the ZIP, open a terminal in the extracted `openmodels` directory, and use the commands below.

## Find and use free models

```sh
python3 scripts/openmodels.py free
python3 scripts/openmodels.py chat "Explain how a sundial works in one sentence."
```

For chat, create an [OpenRouter API key](https://openrouter.ai/settings/keys) and set `OPENROUTER_API_KEY` in the environment where your agent or terminal runs. Catalog commands work without a key. Chat sends a single prompt to OpenRouter, which routes it to a provider. The default route is `openrouter/free`. Select a specific model with `chat --model MODEL_ID "Your prompt"` or pass `-` as the prompt to read stdin.

OpenModels checks for text-only output, zero listed prices, and zero-priced tiers before sending a prompt. It also sets OpenRouter's provider price caps for input, output and requests to zero. The answer goes to stdout. The served model and cost, when returned by OpenRouter, go to stderr. Free providers can be busy or rate-limited. [OpenRouter free routing](https://openrouter.ai/docs/guides/routing/routers/free-router)

## Rank prices

```sh
python3 scripts/openmodels.py rank --limit 10
python3 scripts/openmodels.py rank --paid-only --by output --limit 10
```

Each row shows base USD per million input and output tokens. The default score estimates the cost of one million tokens split evenly between input and output. Rank by either side with `--by input` or `--by output`. Ties sort by model ID. `--paid-only` omits models with zero base rates on both sides. The ranking covers text chat models with published, nonnegative token prices. Tiered pricing, request fees, caching and add-ons can change your bill.

## Watch stealth models

```sh
python3 scripts/openmodels.py watch
python3 scripts/openmodels.py watch --every 300
```

The first check lists the current public `stealth/` IDs and saves a baseline. Later checks print additions, removals, and the current list. A failed catalog request preserves the previous snapshot. Continuous mode polls until you press Ctrl+C. A listing that appears and disappears between polls can go unseen.

The snapshot stores IDs locally in `~/.local/state/openmodels/stealth.sqlite3`, or under `XDG_STATE_HOME` if set. Use `--state PATH` for a separate history.

## Development

From the repository root, run `python3 -m unittest discover -s tests`. The installable skill is under `skills/openmodels/`. Released under the [MIT License](LICENSE).
