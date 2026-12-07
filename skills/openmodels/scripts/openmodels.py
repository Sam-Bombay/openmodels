#!/usr/bin/env python3
"""Find and use text models from OpenRouter's public catalog."""

import argparse
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://openrouter.ai/api/v1"
CHAT_ENDPOINT = "/api/v1/chat/completions"
MILLION = 1_000_000


class Problem(Exception):
    """An error the person running the command can act on."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(path, *, body=None, key=None):
    headers = {"Accept": "application/json", "User-Agent": "OpenModels/0.1"}
    data = None
    if body is not None:
        headers.update({"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        data = json.dumps(body).encode()
    req = Request(API + path, data=data, headers=headers)
    try:
        with build_opener(NoRedirect).open(req, timeout=90) as response:
            result = json.load(response)
    except HTTPError as exc:
        hints = {401: "Check OPENROUTER_API_KEY.", 402: "Check your account limits.",
                 404: "The requested route may be unavailable.", 429: "Try again after the rate limit resets."}
        raise Problem(f"OpenRouter returned HTTP {exc.code}. {hints.get(exc.code, 'Try again later.')}") from exc
    except (HTTPException, URLError, TimeoutError, OSError, ValueError) as exc:
        raise Problem("Could not read OpenRouter's response. Check your connection and try again.") from exc
    if not isinstance(result, dict) or "error" in result:
        raise Problem("OpenRouter returned an error or an unexpected response.")
    return result


def catalog():
    rows = request_json("/models").get("data")
    if not isinstance(rows, list) or not rows or any(
        not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]
        for row in rows
    ):
        raise Problem("OpenRouter returned an empty or invalid model catalog.")
    return rows


def text_chat(row):
    architecture = row.get("architecture") or {}
    return ("text" in architecture.get("input_modalities", []) and
            architecture.get("output_modalities") == ["text"] and
            CHAT_ENDPOINT in row.get("endpoints", [CHAT_ENDPOINT]))


def price(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number >= 0 else None


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def usd(number):
    return format(number.normalize(), "f")


def rank(args):
    ranked = []
    for row in catalog():
        if not text_chat(row):
            continue
        pricing = row.get("pricing") or {}
        input_rate, output_rate = (price(pricing.get(k)) for k in ("prompt", "completion"))
        if input_rate is None or output_rate is None:
            continue
        if args.paid_only and input_rate == output_rate == 0:
            continue
        rates = {"input": input_rate, "output": output_rate, "blended": (input_rate + output_rate) / 2}
        ranked.append((rates[args.by], row["id"], input_rate, output_rate))
    print(f"Rank\tModel\tInput-USD/1M\tOutput-USD/1M\t{args.by.title()}-USD/1M")
    for number, (score, model_id, input_rate, output_rate) in enumerate(sorted(ranked)[:args.limit], 1):
        print(number, model_id, *(usd(rate * MILLION) for rate in (input_rate, output_rate, score)), sep="\t")


def free_prices(pricing, tier=False):
    if not isinstance(pricing, dict):
        return False
    if not tier and any(key not in pricing for key in ("prompt", "completion")):
        return False
    for field, value in pricing.items():
        if field == "overrides":
            if not isinstance(value, list) or not all(free_prices(item, tier=True) for item in value):
                return False
        elif tier and field == "min_prompt_tokens":
            continue
        elif price(value) != 0:
            return False
    return True


def free_ids():
    return sorted(row["id"] for row in catalog() if text_chat(row) and free_prices(row.get("pricing")))


def list_free(args):
    ids = free_ids()
    if ids:
        print("\n".join(ids))
    else:
        print("No free text chat models are currently listed.", file=sys.stderr)


def chat(args):
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise Problem("Set OPENROUTER_API_KEY in your environment to send a chat.")
    prompt = sys.stdin.read() if args.prompt == "-" else args.prompt
    if not prompt.strip():
        raise Problem("Provide a text prompt or pipe one to chat -.")
    if args.model not in free_ids():
        raise Problem(f"{args.model} is unavailable for verified free text chat. Run free for current IDs.")
    result = request_json("/chat/completions", key=key, body={
        "model": args.model,
        "messages": [{"role": "user", "content": prompt}],
        "provider": {"max_price": {"prompt": 0, "completion": 0, "request": 0}},
        "max_tokens": 1024,
    })
    choices = result.get("choices") or []
    message = choices[0].get("message") if choices and isinstance(choices[0], dict) else None
    answer = message.get("content") if isinstance(message, dict) else None
    cost = price((result.get("usage") or {}).get("cost"))
    if cost is not None and cost != 0:
        raise Problem(f"OpenRouter reported a charge of USD {usd(cost)} despite the zero price cap. Check your activity.")
    if not isinstance(answer, str) or not answer.strip():
        raise Problem("The model returned no text. Try another listed free model.")
    reported = "usage cost unavailable" if cost is None else "USD " + usd(cost)
    served = f"Model {result['model']}" if result.get("model") else "served model unavailable"
    print(f"{served} | {reported}", file=sys.stderr)
    print(answer)


def poll(state):
    state.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(state, timeout=100)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS snapshot (id INTEGER PRIMARY KEY, models TEXT NOT NULL)")
        previous = db.execute("SELECT models FROM snapshot WHERE id = 1").fetchone()
        current = {row["id"] for row in catalog() if row["id"].startswith("stealth/")}
        db.execute("INSERT OR REPLACE INTO snapshot VALUES (1, ?)", (json.dumps(sorted(current)),))
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if previous is None:
        print(f"BASELINE\t{observed}")
    else:
        before = set(json.loads(previous[0]))
        print(f"{'UNCHANGED' if before == current else 'CHANGED'}\t{observed}")
        for label, ids in [("ADDED", current - before), ("REMOVED", before - current)]:
            for model_id in sorted(ids):
                print(label, model_id, sep="\t")
    for model_id in sorted(current) or ["(none)"]:
        print("CURRENT", model_id, sep="\t", flush=True)


def watch(args):
    default_dir = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    state = args.state or default_dir / "openmodels" / "stealth.sqlite3"
    while True:
        try:
            poll(state)
        except Problem as exc:
            if not args.every:
                raise
            print(f"Poll failed. {exc} Retrying in {args.every}s.", file=sys.stderr)
        if not args.every:
            return
        time.sleep(args.every)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    ranks = commands.add_parser("rank", help="rank text models by base token prices")
    ranks.add_argument("--by", choices=["blended", "input", "output"], default="blended")
    ranks.add_argument("--limit", type=positive, default=20)
    ranks.add_argument("--paid-only", action="store_true", help="skip zero base token prices")
    ranks.set_defaults(run=rank)
    commands.add_parser("free", help="list free text chat model IDs").set_defaults(run=list_free)
    chats = commands.add_parser("chat", help="send one prompt to a free model")
    chats.add_argument("prompt", help="text to send, or - to read stdin")
    chats.add_argument("--model", default="openrouter/free", help="exact free model ID")
    chats.set_defaults(run=chat)
    watches = commands.add_parser("watch", help="report changes to public stealth/ model IDs")
    watches.add_argument("--state", type=Path, help="snapshot database path")
    watches.add_argument("--every", type=positive, metavar="SECONDS", help="repeat until interrupted")
    watches.set_defaults(run=watch)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except KeyboardInterrupt:
        return 0
    except (Problem, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
