"""Offline package checks; never contacts a remote service."""
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, ValidationError


ROOT = Path(__file__).parent


def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


class ValidateBundle(unittest.TestCase):
    def test_create_payload_is_inactive_by_construction(self):
        spec = load("create-config.json")
        self.assertEqual(spec["key"], "melodyfire-rpe-completions")
        self.assertEqual(spec["mode"], "completion")
        self.assertNotIn("defaultVariation", spec)

    def test_variation_matches_instruction_source_and_has_no_tools(self):
        variation = load("create-variation.template.json")
        self.assertEqual(variation["messages"], [
            {"role": "system", "content": (ROOT / "completion-system.txt").read_text(encoding="utf-8").strip()}])
        self.assertTrue(variation["modelConfigKey"].startswith("REPLACE_WITH_"))
        for key in ("tools", "toolKeys", "skills", "judgeConfiguration", "instructions"):
            self.assertNotIn(key, variation)

    def test_example_candidates(self):
        schema = load("completion-output.schema.json")
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        self.assertGreater(len(list((ROOT/"fixtures").glob("*.json"))), 1)
        for example in (ROOT/"fixtures").glob("*.json"):
            with self.subTest(example=example.name):
                validator.validate(load(example.relative_to(ROOT))["candidate"])

    def test_invalid_candidate_is_rejected(self):
        validator = Draft202012Validator(load("completion-output.schema.json"))
        for bad in ({"prompt":"a","notes":[],"verified":True},
                    {"prompt":"","notes":[]}, {"prompt":"x"*3201,"notes":[]},
                    {"prompt":"a","notes":["x"*321]}, {"prompt":"a","notes":["x"]*13},
                    {"prompt":"a","notes":[2]}, {"prompt":"a"}):
            with self.subTest(bad=str(bad)[:80]), self.assertRaises(ValidationError):
                validator.validate(bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
