import json
import unittest
from pathlib import Path

import cv_rules

VECTORS = json.loads((Path(__file__).parent.parent / "cv_spec" / "rule_vectors.json").read_text(encoding="utf-8"))["vectors"]


class RuleVectorsTest(unittest.TestCase):
    def test_python_matches_shared_vectors(self):
        spec = cv_rules.load_spec()
        for vector in VECTORS:
            with self.subTest(vector["name"]):
                result = cv_rules.validate_answers(spec, vector["template"], vector["lang"], vector["answers"], vector["now"])
                got = sorted([e["field"], e["code"], e["severity"]] for e in result["errors"])
                self.assertEqual(got, sorted(vector["expect"]))
                self.assertEqual(result["ok"], vector["ok"])

    def test_export_shape_and_unused_answers(self):
        spec = cv_rules.load_spec()
        vector = next(v for v in VECTORS if v["name"] == "valid_ar")
        answers = {**vector["answers"], "certifications": [{"name": "PMP"}]}
        result = cv_rules.validate_answers(spec, "experience", "ar", answers, vector["now"])
        self.assertEqual(result["unused"], ["certifications"])
        export = cv_rules.build_export(spec, 7, "experience", "ar", result["clean"], "2026-12-02T10:00:00Z")
        self.assertEqual([s["id"] for s in export["sections"]], ["summary", "experience", "skills", "education", "languages"])
        self.assertEqual(export["schema_version"], 2)
        self.assertEqual(export["cvData"]["languages"][0]["level"], "جيد")


if __name__ == "__main__":
    unittest.main()
