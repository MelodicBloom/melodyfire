import base64
import json
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from jsonschema import Draft202012Validator
from test_rpe_gateway import g, image, TOKEN


class ReviewRegressionTests(unittest.TestCase):
    def test_completion_schema_rejects_whitespace(self):
        path = Path(__file__).resolve().parents[1] / "docs/reverse-prompt/launchdarkly/completion-output.schema.json"
        schema = Draft202012Validator(json.loads(path.read_text()))
        self.assertTrue(schema.is_valid({"prompt": "Draw a square", "notes": []}))
        for candidate in [{"prompt": " \t", "notes": []}, {"prompt": "Draw", "notes": [""]},
                          {"prompt": "Draw", "notes": [" \t"]}]:
            self.assertFalse(schema.is_valid(candidate))

    def test_invalid_provider_bytes_are_not_user_input_errors(self):
        payload = {"image_base64": image("pink", (18, 24)), "consent": True}
        with patch.object(g, "check_owner"), patch.object(g.upstream, "edits") as edit:
            for output in [b"not an image", base64.b64decode(image("pink", (8193, 1)))]:
                edit.return_value = (output, {})
                with self.assertRaises(g.upstream.Upstream):
                    g.dispatch("generate", TOKEN, payload)
            edit.reset_mock()
            with self.assertRaises(ValueError) as ctx:
                g.dispatch("generate", TOKEN, {**payload, "image_base64": base64.b64encode(b"bad").decode()})
            self.assertNotIsInstance(ctx.exception, g.upstream.Upstream)
            edit.assert_not_called()

    def test_launchdarkly_config_is_set_before_get_and_only_once(self):
        sdk = ModuleType("ldclient")
        config = ModuleType("ldclient.config")
        config.Config = Mock()
        client = Mock()
        calls = Mock()
        sdk.set_config = calls.config
        sdk.get = calls.get
        sdk.get.return_value = client
        sdk.Context = Mock()
        env = {"MELODYFIRE_ALLOW_REMOTE":"1", "OPENAI_API_KEY":"fixture",
               "RPE_VISION_MODEL":"fixture", "RPE_LD_GATE_FLAG":"gate", "LD_SDK_KEY":"fixture"}
        with patch.dict(sys.modules, {"ldclient": sdk, "ldclient.config": config}), \
             patch.dict(g.upstream.os.environ, env, clear=True), patch.object(g.upstream, "_ld_client", None, create=True):
            client.variation.return_value = False
            with self.assertRaises(g.upstream.Disabled):
                g.upstream.permission("RPE_VISION_MODEL")
            client.variation.return_value = True
            self.assertEqual(g.upstream.permission("RPE_VISION_MODEL"), "fixture")
        self.assertEqual([c[0] for c in calls.mock_calls if c[0] in {"config", "get"}], ["config", "get"])
        self.assertFalse(client.variation.call_args.args[2])
