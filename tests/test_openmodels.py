import contextlib
from http.client import IncompleteRead
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/openmodels/scripts"))
import openmodels


def model(model_id, prompt="0", completion="0", output="text", **pricing):
    return {
        "id": model_id,
        "pricing": dict(prompt=prompt, completion=completion, **pricing),
        "architecture": {"input_modalities": ["text"], "output_modalities": [output]},
        "endpoints": ["/api/v1/chat/completions"],
    }


def command(args, *responses, key="test-key"):
    requests = []

    def serve(request, **kwargs):
        requests.append(request)
        result = responses[len(requests) - 1]
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(json.dumps(result).encode())

    out, err = io.StringIO(), io.StringIO()
    with patch("urllib.request.OpenerDirector.open", side_effect=serve), \
         patch.dict(os.environ, {"OPENROUTER_API_KEY": key}), \
         contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = openmodels.main(args)
    return status, out.getvalue(), err.getvalue(), requests


class CatalogTests(unittest.TestCase):
    def test_rank_uses_base_token_prices_and_handles_unknowns_and_ties(self):
        rows = [
            model("p/cheap-output", ".000004", ".000001"),
            model("p/cheap-input", ".000001", ".000002"),
            model("p/tie", ".000001", ".000002"),
            model("p/dynamic", "-1", "-1"), model("p/missing", None),
            model("p/audio", output="audio"), model("p/free"),
        ]
        catalog = {"data": rows}
        status, out, _, requests = command(["rank", "--paid-only"], catalog, key="")
        self.assertEqual(status, 0)
        self.assertEqual([line.split()[1] for line in out.splitlines()[1:]],
                         ["p/cheap-input", "p/tie", "p/cheap-output"])
        self.assertEqual(out.splitlines()[1].split()[2:], ["1", "2", "1.5"])
        self.assertIsNone(requests[0].get_header("Authorization"))
        status, out, _, _ = command(["rank", "--by", "output", "--limit", "2"], catalog)
        self.assertEqual([line.split()[1] for line in out.splitlines()[1:]],
                         ["p/free", "p/cheap-output"])


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {"data": [
            model("p/free"), model("p/paid", ".01"), model("p/unknown", None),
            model("p/request-fee", request=".01"), model("p/audio", output="audio"),
            model("p/tier", overrides=[{"min_prompt_tokens": 2000, "prompt": ".01"}]),
            model("openrouter/free"),
        ]}

    def test_free_discovery_and_paid_refusal(self):
        music = model("p/music")
        music["architecture"]["output_modalities"] = ["text", "audio"]
        self.catalog["data"].append(music)
        status, out, _, _ = command(["free"], self.catalog, key="")
        self.assertEqual(status, 0)
        self.assertEqual(out.splitlines(), ["openrouter/free", "p/free"])
        for model_id in ["p/paid", "p/unknown", "p/request-fee", "p/tier", "p/audio", "p/absent"]:
            with self.subTest(model_id=model_id):
                status, _, err, requests = command(["chat", "--model", model_id, "hello"], self.catalog)
                self.assertEqual(status, 1)
                self.assertIn("free text chat", err)
                self.assertEqual(len(requests), 1)

    def test_free_chat_default_and_explicit_zero_cap(self):
        answer = {"model": "p/free", "choices": [{"message": {"content": "hello there"}}],
                  "usage": {"cost": 0}}
        for options, route in [([], "openrouter/free"), (["--model", "p/free"], "p/free")]:
            with self.subTest(route=route):
                status, out, err, requests = command(["chat", *options, "hello"], self.catalog, answer)
                self.assertEqual((status, out), (0, "hello there\n"))
                self.assertIn("p/free", err)
                self.assertIn("USD 0", err)
                get, post = requests
                self.assertIsNone(get.get_header("Authorization"))
                self.assertEqual(post.full_url, "https://openrouter.ai/api/v1/chat/completions")
                self.assertEqual(post.get_header("Authorization"), "Bearer test-key")
                body = json.loads(post.data)
                self.assertEqual(body["model"], route)
                self.assertEqual(body["provider"]["max_price"], {"prompt": 0, "completion": 0, "request": 0})
                self.assertEqual(body["messages"], [{"role": "user", "content": "hello"}])

    def test_chat_keeps_missing_usage_and_served_identity_unknown(self):
        status, out, err, _ = command(["chat", "hello"], self.catalog,
                                     {"choices": [{"message": {"content": "Hello"}}]})
        self.assertEqual((status, out), (0, "Hello\n"))
        self.assertIn("served model unavailable", err)
        self.assertIn("usage cost unavailable", err)

    def test_missing_key_has_an_actionable_error(self):
        status, _, err, requests = command(["chat", "hello"], key="")
        self.assertEqual(status, 1)
        self.assertIn("OPENROUTER_API_KEY", err)
        self.assertEqual(requests, [])



class WatchTests(unittest.TestCase):
    def test_watch_baseline_add_remove_and_failed_poll(self):
        with tempfile.TemporaryDirectory() as directory:
            args = ["watch", "--state", str(Path(directory) / "state.sqlite3")]
            first = {"data": [model("stealth/first"), model("public/alpha")]}
            status, out, _, _ = command(args, first)
            self.assertEqual(status, 0)
            self.assertIn("BASELINE", out)
            self.assertIn("CURRENT\tstealth/first", out)
            self.assertNotIn("ADDED", out)
            self.assertNotIn("public/alpha", out)
            status, _, _, _ = command(args, {"data": []})
            self.assertEqual(status, 1)
            second = {"data": [model("stealth/second")]}
            status, out, _, _ = command(args, second)
            self.assertEqual(status, 0)
            self.assertIn("ADDED\tstealth/second", out)
            self.assertIn("REMOVED\tstealth/first", out)
            status, out, _, _ = command(args, second)
            self.assertIn("UNCHANGED", out)
            status, out, _, _ = command(args, {"data": [model("public/model")]})
            self.assertIn("REMOVED\tstealth/second", out)
            self.assertIn("CURRENT\t(none)", out)

    def test_watch_repeats_until_interrupted(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("time.sleep", side_effect=[None, None, KeyboardInterrupt]) as sleep:
                status, out, _, _ = command(["watch", "--every", "60", "--state", directory + "/state.db"],
                                            {"data": [model("public/model")]}, IncompleteRead(b""),
                                            {"data": [model("stealth/new")]})
                self.assertEqual(status, 0)
                self.assertEqual(sleep.call_count, 3)
                self.assertIn("ADDED\tstealth/new", out)
