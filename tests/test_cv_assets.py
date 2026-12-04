import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

import cv_rules

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_cv_assets  # noqa: E402


class AssetsTest(unittest.TestCase):
    def test_shared_files_are_identical_across_miniapp_function_and_spec(self):
        self.assertEqual(build_cv_assets.check(), [])

    def test_three_launch_templates_with_small_webp_previews(self):
        spec = cv_rules.load_spec()
        self.assertEqual([t["id"] for t in sorted(spec["templates"], key=lambda x: x["order"])], ["experience", "education", "skills_projects"])
        for template in spec["templates"]:
            data = (ROOT / "miniapp" / template["preview"]).read_bytes()
            self.assertEqual((data[:4], data[8:12]), (b"RIFF", b"WEBP"))
            self.assertLess(len(data), 30_000)
            for key in ("name", "tagline", "for", "priority"):
                self.assertTrue(template[key]["ar"] and template[key]["en"], (template["id"], key))
        # التصنيفات المطلوبة
        names = {t["name"]["ar"] for t in spec["templates"]}
        self.assertEqual(names, {"الخبرة المهنية", "التعليم والشهادات", "المهارات والمشاريع"})

    def test_worker_builds_without_secrets_and_with_csp(self):
        out = ROOT / "dist" / "test-worker.js"
        size = build_cv_assets.build_worker(ROOT / "miniapp", out, "https://abc.supabase.co/functions/v1/techno-cv-app")
        code = out.read_text(encoding="utf-8")
        out.unlink()
        self.assertGreater(size, 50_000)
        self.assertLess(size, 1_000_000)
        self.assertIn("connect-src 'self' https://abc.supabase.co", code)
        self.assertIn("frame-ancestors https://web.telegram.org", code)
        self.assertNotIn("YOUR-PROJECT-REF", code)
        for secret in ("service_role", "SUPABASE_SERVICE_ROLE_KEY", "BOT_TOKEN", "GEMINI_API_KEY"):
            self.assertNotIn(secret, code)

    def test_legacy_miniapp_is_kept_for_rollback(self):
        self.assertIn("sendData", (ROOT / "miniapp-legacy" / "form.js").read_text(encoding="utf-8"))

    def test_deploy_files_exist_and_are_consistent(self):
        sql = (ROOT / "supabase" / "migrations" / "20261201000000_techno_cv_v3.sql").read_text(encoding="utf-8")
        for needle in ("techno_cv_sessions", "techno_cv_drafts", "enable row level security", "revoke all"):
            self.assertIn(needle, sql)
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("reportlab", requirements)
        env = (ROOT / ".env.example").read_text(encoding="utf-8")
        for name in ("CV_GENERATOR", "CV_AUTO_DELIVER", "CV_MINIAPP_MODE", "TEC_WEBAPP_SECRET", "TEC_GEMINI_API_KEY", "TEC_ALLOWED_ORIGINS"):
            self.assertIn(name, env)
        self.assertTrue((ROOT / "fonts" / "DejaVuSans.ttf").exists() and (ROOT / "fonts" / "DEJAVU_LICENSE.txt").exists())

    def test_no_secret_like_values_are_committed(self):
        pattern = re.compile(r"(AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9]{20,}|\d{8,10}:[A-Za-z0-9_\-]{30,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,})")
        for path in ROOT.rglob("*"):
            if path.is_file() and path.suffix in {".py", ".js", ".ts", ".md", ".sql", ".json", ".example", ".txt", ".html", ".css"} \
                    and ".git" not in path.parts and "dist" not in path.parts and "node_modules" not in path.parts:
                self.assertIsNone(pattern.search(path.read_text(encoding="utf-8", errors="ignore")), str(path))


if __name__ == "__main__":
    unittest.main()
