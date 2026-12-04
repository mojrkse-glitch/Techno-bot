import io
import json
import time
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from telebot import apihelper

import admin_panel
import checkout
import commerce_db as store
import cv_intake
import cv_local_admin
import cv_outputs
import cv_pipeline
import cv_render
import cv_rules
import cv_samples
import cv_settings
import cv_sync
import database
import main
import notifications
import ops_console
import shop_ui

ENV = {"TEC_PAY_STARS_ENABLED": "1", "TEC_PAY_MANUAL_WALLET_ENABLED": "1", "CV_WEBAPP_URL": "https://app.example.invalid/", "CV_LEGACY_WEBAPP_URL":"https://legacy.example.invalid/", "CV_AUTO_DELIVER":"1",
       "SUPABASE_URL": "https://db.example.invalid", "SUPABASE_SERVICE_ROLE_KEY": "fixture"}
V1 = {"personal_info": {"full_name": "Example Person", "job_title": "Analyst", "location": "Example City", "phone": "+12025550100",
                        "email": "example@example.test"}, "professional_summary": "Reviewed reports",
      "work_experience": [{"job_title": "Analyst", "company": "Example Firm", "start_date": "2020", "end_date": "2024",
                           "responsibilities": ["Wrote 2 reports"]}], "education": [], "skills": [], "languages": []}


class FakeSupabase:
    """بديل REST لجداول CV 3.0: الجلسات والمسودات."""

    def __init__(self):
        self.sessions, self.drafts, self.fail = {}, {}, False

    def __call__(self, method, url, headers, **kwargs):
        if self.fail:
            raise cv_pipeline.requests.ConnectionError("down")
        path = url.split("invalid", 1)[1]
        reply = lambda data: NS(json=lambda: data, status_code=200)
        if method == "POST" and path.endswith("techno_cv_sessions"):
            self.sessions[kwargs["json"]["order_id"]] = kwargs["json"]
            return reply([])
        if method == "GET" and path.endswith("techno_cv_drafts"):
            if "order_id" in kwargs.get("params", {}):
                oid = int(kwargs["params"]["order_id"].split(".")[1])
                return reply([self.drafts[oid]] if oid in self.drafts else [])
            return reply([{"order_id": k, "user_id": v["user_id"], "final": v["final"]} for k, v in self.drafts.items()
                          if v["status"] == "submitted" and not v.get("ingested_at")])
        if method == "PATCH":
            oid = int(path.split("eq.")[1].split("&")[0])
            if oid not in self.drafts: return reply([])
            self.drafts[oid].update(kwargs["json"])
            return reply([self.drafts[oid]] if headers.get("Prefer") == "return=representation" else [])
        raise AssertionError(f"unexpected {method} {path}")


class CvV3Test(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "store.db"))
        self.enterContext(patch.dict("os.environ", ENV, clear=True))
        database.init_db()
        store.init()
        database.get_user(101, "buyer")
        database.get_user(102, "other")
        store.set_setting("stars:cv", "50", 999)
        self.bot = Mock()
        self.bot.send_document.return_value = NS(message_id=77)
        self.main_bot = self.enterContext(patch.object(main, "bot", self.bot))
        self.sb = FakeSupabase()
        self.enterContext(patch.object(cv_pipeline, "request", self.sb))
        cv_sync._last.update(pull=0.0, sync=0.0)

    # ───────── أدوات ─────────
    def paid_order(self, token="t1"):
        database.update_balance(101, Decimal("5"))
        row, created = store.wallet_purchase(101, "cv", "CV", 1, Decimal("5"), None, None, token, None)
        self.assertTrue(created)
        with database.transaction() as conn:
            self.assertIsNotNone(conn.execute("SELECT paid FROM checkout_orders WHERE id=?", (row["id"],)).fetchone()["paid"])
        return row["id"]

    def submit_v3(self, oid, export=None, user=101):
        export = dict(export or cv_samples.arabic_export())
        export["order_id"] = oid
        self.sb.drafts[oid] = {"user_id": user, "status": "submitted", "final": export}
        return export

    def run_ticks(self, count=8):
        for _ in range(count):
            cv_pipeline.tick(self.bot)

    def outputs(self, oid):
        return {fmt: row["state"] for fmt, row in cv_outputs.status(oid).items()}

    # ───────── فتح التطبيق بضغطة واحدة ─────────
    def test_card_and_paid_message_open_the_app_directly(self):
        oid = self.paid_order()
        notifications.push(self.bot)
        shop_ui.show_order(self.bot, 101, None, 101, oid, "ar")
        card = self.bot.send_message.call_args.kwargs["reply_markup"]
        launch = card.keyboard[0][0]
        self.assertEqual(launch.text, "📝 تعبئة عبر Mini App")
        self.assertIsNotNone(launch.web_app, "الزر نفسه يفتح التطبيق، لا callback ثانٍ")
        self.assertIsNone(launch.callback_data)
        self.assertEqual(launch.web_app.url, f"https://app.example.invalid/?o={oid}&v=3")
        self.assertNotIn("t=", launch.web_app.url)
        # رسالة بعد الدفع (مدفوع بمحفظة هنا فيُدفع الإشعار يدوياً كما يفعل المجدول)
        with database.transaction(write=True) as conn:
            conn.execute("INSERT OR IGNORE INTO push_queue(uid,kind,ref,unique_key) VALUES(101,'cv_paid',?,?)", (str(oid), f"cv_paid:{oid}:x"))
        notifications.push(self.bot)
        markup = self.bot.send_message.call_args.kwargs["reply_markup"]
        self.assertEqual(markup.keyboard[0][0].web_app.url, f"https://app.example.invalid/?o={oid}&v=3")
        self.assertEqual(len(markup.keyboard), 1, "زر واحد فقط، بلا لوحة أزرار ثانية")
        self.assertIn("open the app", self.bot.send_message.call_args.args[1])

    def test_old_callback_still_works_and_legacy_mode_keeps_two_step_keyboard(self):
        oid = self.paid_order()
        cv_intake.offer(self.bot, 101, 101, oid, "ar")
        self.assertIsNotNone(self.bot.send_message.call_args.kwargs["reply_markup"].keyboard[0][0].web_app)
        with patch.dict("os.environ", {"CV_MINIAPP_MODE": "legacy"}):
            shop_ui.show_order(self.bot, 101, None, 101, oid, "ar")
            self.assertEqual(self.bot.send_message.call_args.kwargs["reply_markup"].keyboard[0][0].callback_data, f"cvapp|{oid}")
        store.set_setting("cv:mode", "legacy", 999)
        self.assertEqual(cv_settings.mode(), "legacy")
        store.set_setting("cv:mode", "inline", 999)
        self.assertEqual(cv_settings.mode(), "inline")

    # ───────── جلسات Supabase ─────────
    def test_session_push_carries_owner_state_and_templates_and_closes_after_submit(self):
        oid = self.paid_order()
        self.assertTrue(cv_sync.push_session(oid))
        session = self.sb.sessions[oid]
        self.assertEqual((session["user_id"], session["state"]), (101, "open"))
        self.assertEqual(session["templates"], ["experience", "education", "skills_projects"])
        store.set_setting("cvtpl:education", "0", 999)
        cv_sync.push_session(oid)
        self.assertEqual(self.sb.sessions[oid]["templates"], ["experience", "skills_projects"])
        self.submit_v3(oid)
        cv_sync.pull(self.bot)
        self.assertEqual(self.sb.sessions[oid]["state"], "closed")
        self.sb.fail = True
        self.assertFalse(cv_sync.push_session(oid), "فشل الشبكة لا يرمي استثناءً")

    def test_sync_heals_orders_paid_before_the_upgrade_and_is_quiet_when_unchanged(self):
        oid = self.paid_order()
        self.assertEqual(cv_sync.sync_sessions(), 1)
        self.assertEqual(cv_sync.sync_sessions(), 0)
        self.assertIn(oid, self.sb.sessions)

    # ───────── استلام التقديم ─────────
    def test_ingest_saves_v2_once_notifies_and_starts_generation_when_local(self):
        store.set_setting("cv:generator", "local", 999)
        oid = self.paid_order()
        self.submit_v3(oid)
        self.assertEqual(cv_sync.pull(self.bot), 1)
        row = cv_intake.submission(oid)
        self.assertEqual((row["schema_version"], row["template_id"], row["template_version"], row["resume_language"]), (2, "experience", 1, "ar"))
        payload = json.loads(row["payload"])
        self.assertEqual(payload["cvData"]["personal_info"]["full_name"], "سارة أحمد")
        self.assertEqual(cv_pipeline.status(oid)["stage"], "generate")
        self.assertIsNotNone(self.sb.drafts[oid]["ingested_at"])
        self.assertEqual(cv_sync.pull(self.bot), 0)                  # لا تكرار
        with database.transaction() as conn:
            kinds = [r["kind"] for r in conn.execute("SELECT kind FROM push_queue WHERE kind LIKE 'cv_v3%' ORDER BY kind")]
        self.assertIn("cv_v3_received", kinds)

    def test_ingest_uses_existing_canva_path_when_generator_is_canva(self):
        oid = self.paid_order()
        self.submit_v3(oid)
        cv_sync.pull(self.bot)
        self.assertIsNone(cv_pipeline.status(oid))                    # يبدأ المسار الحالي عند tick (Gemini ثم مراجعة)
        self.assertEqual(json.loads(cv_intake.submission(oid)["payload"])["schema_version"], 2)

    def test_ingest_rechecks_rules_and_rejects_tampered_wrong_owner_disabled_and_closed(self):
        oid = self.paid_order()
        bad = cv_samples.arabic_export()
        bad["answers"]["personal"]["full_name"] = "0944123456"          # رقم هاتف في الاسم: يرفضه البوت أيضاً
        self.submit_v3(oid, bad)
        self.assertEqual(cv_intake.save_v2(oid, 101, {**bad, "order_id": oid}), (None, "invalid"))
        cv_sync.pull(self.bot)
        self.assertEqual(self.sb.drafts[oid]["ingest_error"], "invalid")
        self.assertIsNone(cv_intake.submission(oid))
        good = {**cv_samples.arabic_export(), "order_id": oid}
        self.assertEqual(cv_intake.save_v2(oid, 102, good), (None, "order"))       # مالك مختلف
        self.assertEqual(cv_intake.save_v2(oid + 99, 101, {**good, "order_id": oid + 99}), (None, "order"))
        self.assertEqual(cv_intake.save_v2(oid, 101, {**good, "order_id": oid + 1}), (None, "invalid"))
        store.set_setting("cvtpl:experience", "0", 999)
        self.assertEqual(cv_intake.save_v2(oid, 101, good), (None, "template"))
        store.set_setting("cvtpl:experience", "1", 999)
        future = cv_samples.arabic_export()
        future["answers"]["experience"][0].update(current=False, end="2029")
        self.assertEqual(cv_intake.save_v2(oid, 101, {**future, "order_id": oid}), (None, "invalid"))
        self.assertEqual(cv_intake.save_v2(oid, 101, good), (oid, None))
        self.assertEqual(cv_intake.save_v2(oid, 101, good), (None, "duplicate"))

    def test_v2_payload_is_still_valid_for_the_canva_fallback_path(self):
        for export in (cv_samples.arabic_export(), cv_samples.english_export(), cv_samples.long_cv("ar"),
                       cv_samples.education_cv(), cv_samples.projects_cv("en"), cv_samples.projects_cv("ar")):
            cv = cv_intake.validate_cv(export["cvData"], export["resume_language"])
            self.assertEqual(cv["personal_info"]["email"], export["answers"]["personal"]["email"])

    def test_last_enabled_template_cannot_be_disabled(self):
        self.assertTrue(cv_settings.set_value("cvtpl:education", "0", 1))
        self.assertTrue(cv_settings.set_value("cvtpl:skills_projects", "0", 1))
        self.assertFalse(cv_settings.set_value("cvtpl:experience", "0", 1))
        self.assertEqual(cv_settings.enabled_templates(), ["experience"])
        self.assertFalse(cv_settings.set_value("cv:generator", "chromium", 1))
        self.assertFalse(cv_settings.set_value("cvtpl:nope", "1", 1))

    def test_environment_defaults_and_admin_override(self):
        with patch.dict("os.environ", {"CV_AUTO_DELIVER": ""}):
            self.assertEqual((cv_settings.generator(), cv_settings.auto_deliver(), cv_settings.mode()), ("canva", False, "inline"))
        with patch.dict("os.environ", {"CV_GENERATOR": "local"}):
            self.assertEqual(cv_settings.generator(), "local")
            store.set_setting("cv:generator", "canva", 999)
            self.assertEqual(cv_settings.generator(), "canva")        # إعداد الأدمن يغلب البيئة

    # ───────── التوليد المحلي والتسليم ─────────
    def local_order(self, export=None):
        store.set_setting("cv:generator", "local", 999)
        oid = self.paid_order()
        self.submit_v3(oid, export)
        cv_sync.pull(self.bot)
        return oid

    def test_generate_then_auto_deliver_both_files_and_close_the_order(self):
        oid = self.local_order()
        self.run_ticks()
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "sent"})
        names = [c.kwargs["visible_file_name"] for c in self.bot.send_document.call_args_list]
        self.assertEqual(sorted(n.rsplit(".", 1)[1] for n in names), ["docx", "pdf"])
        sent = [c.args[1].read() for c in self.bot.send_document.call_args_list]
        self.assertTrue(any(b.startswith(b"%PDF-") for b in sent))
        self.assertTrue(any(b.startswith(b"PK") for b in sent))
        self.assertEqual(store.order(oid)["state"], "delivered")
        self.assertEqual(cv_pipeline.status(oid)["error"], "done")
        calls = self.bot.send_document.call_count
        self.run_ticks(3)
        self.assertEqual(self.bot.send_document.call_count, calls, "لا إرسال مكرر")

    def test_hold_mode_waits_for_admin_then_sends(self):
        store.set_setting("cv:auto_deliver", "0", 999)
        oid = self.local_order()
        self.run_ticks()
        self.assertEqual(cv_pipeline.status(oid)["stage"], "hold")
        self.bot.send_document.assert_not_called()
        self.assertTrue(cv_pipeline.release_hold(oid, 999))
        self.assertFalse(cv_pipeline.release_hold(oid, 999))
        self.run_ticks()
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "sent"})

    def test_one_file_fails_definitely_then_only_the_missing_file_is_resumed(self):
        oid = self.local_order()
        attempts = {"docx": 0}

        def send(chat, file, **kwargs):
            if kwargs["visible_file_name"].endswith(".docx") and attempts["docx"] == 0:
                attempts["docx"] += 1
                raise apihelper.ApiTelegramException("sendDocument", None, {"error_code": 429, "description": "slow down"})
            return NS(message_id=5)

        self.bot.send_document.side_effect = send
        with patch.object(cv_pipeline.time, "time", return_value=int(time.time())):
            cv_pipeline.tick(self.bot)      # generate
            cv_pipeline.tick(self.bot)      # deliver: pdf ok, docx 429
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "failed"})
        self.assertEqual(store.order(oid)["state"], "cv_details")
        with database.transaction(write=True) as conn:
            conn.execute("UPDATE cv_pipeline SET due=0 WHERE order_id=?", (oid,))
        self.run_ticks()
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "sent"})
        sent_pdf = [c for c in self.bot.send_document.call_args_list if c.kwargs["visible_file_name"].endswith(".pdf")]
        self.assertEqual(len(sent_pdf), 1, "الملف الذي وصل لا يُعاد")
        self.assertEqual(store.order(oid)["state"], "delivered")

    def test_uncertain_file_is_never_resent_automatically_and_admin_can_confirm_or_resend(self):
        oid = self.local_order()
        self.bot.send_document.side_effect = [NS(message_id=1), TimeoutError()]
        cv_pipeline.tick(self.bot)
        cv_pipeline.tick(self.bot)
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "uncertain"})
        job = cv_pipeline.status(oid)
        self.assertEqual(job["error"], "uncertain")
        self.assertIn("غير مؤكد", job["last_failure"])
        self.bot.send_document.side_effect = None
        self.run_ticks(3)
        self.assertEqual(self.bot.send_document.call_count, 2)
        # لا يمكن طلب استرداد أثناء الإرسال غير المؤكد
        self.assertFalse(store.transition(oid, ("cv_details", "cv_work"), "refund_requested", 999))
        self.assertTrue(cv_outputs.confirm_arrived(oid, "docx", 999))
        self.assertTrue(cv_pipeline.resume_after_confirm(oid))
        self.run_ticks(3)
        self.assertEqual(self.bot.send_document.call_count, 2, "الأدمن أكّد الوصول: لا إعادة")
        self.assertEqual(store.order(oid)["state"], "delivered")

    def test_admin_resend_after_uncertain_sends_that_file_only(self):
        oid = self.local_order()
        self.bot.send_document.side_effect = [NS(message_id=1), OSError("net")]
        cv_pipeline.tick(self.bot)
        cv_pipeline.tick(self.bot)
        self.bot.send_document.side_effect = None
        self.assertTrue(cv_outputs.allow_resend(oid, "docx", 999))
        self.assertFalse(cv_outputs.allow_resend(oid, "pdf", 999))
        cv_pipeline.resume_after_confirm(oid)
        self.run_ticks(3)
        self.assertEqual(self.bot.send_document.call_count, 3)
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "sent"})

    def test_blocked_customer_leaves_files_for_admin_and_does_not_loop_forever(self):
        oid = self.local_order()
        self.bot.send_document.side_effect = apihelper.ApiTelegramException("sendDocument", None, {"error_code": 403, "description": "blocked"})
        for _ in range(12):
            cv_pipeline.tick(self.bot)
            with database.transaction(write=True) as conn:
                conn.execute("UPDATE cv_pipeline SET due=0 WHERE order_id=? AND error='retry'", (oid,))
        job = cv_pipeline.status(oid)
        self.assertEqual(job["error"], "failed")
        self.assertEqual(store.order(oid)["state"], "cv_details")
        self.assertEqual(len(cv_outputs.status(oid)), 2, "الملفان محفوظان للأدمن")
        self.assertTrue(cv_pipeline.resume(oid))

    def test_refund_stays_possible_before_any_file_was_sent(self):
        oid = self.local_order()
        cv_pipeline.tick(self.bot)               # generate فقط
        self.assertEqual(self.outputs(oid), {"pdf": "pending", "docx": "pending"})
        self.assertTrue(store.transition(oid, ("cv_details", "cv_work"), "refund_requested", 999))

    # ───────── الطلبات القديمة ─────────
    def test_legacy_v1_order_can_be_generated_locally_without_new_payment(self):
        oid = self.paid_order()
        token = cv_intake.issue_token(101, oid)
        self.assertEqual(cv_intake.save(101, token, "en", V1), (oid, None))
        row = cv_intake.submission(oid)
        self.assertEqual((row["schema_version"], row["template_id"]), (1, None))
        self.assertTrue(cv_pipeline.use_local(oid, 999))
        self.run_ticks()
        self.assertEqual(self.outputs(oid), {"pdf": "sent", "docx": "sent"})
        self.assertEqual(store.order(oid)["state"], "delivered")
        files = {c.kwargs["visible_file_name"]: c.args[1].getvalue() for c in self.bot.send_document.call_args_list}
        self.assertTrue(any(name.startswith("Example_Person_CV_EN") for name in files))
        document = zipfile.ZipFile(io.BytesIO(next(v for k, v in files.items() if k.endswith(".docx")))).read("word/document.xml").decode()
        self.assertIn("Example Firm", document)
        self.assertIn("2020 – 2024", document)                       # نص التواريخ القديم كما كُتب

    def test_use_local_is_refused_after_a_file_was_sent_or_while_a_canva_stage_is_running(self):
        oid = self.local_order()
        self.run_ticks()
        self.assertFalse(cv_pipeline.use_local(oid, 999))

    # ───────── الأعطال تظهر للأدمن ─────────
    def test_missing_renderer_is_visible_and_recoverable(self):
        oid = self.local_order()
        with patch.object(cv_render, "_load_reportlab", side_effect=cv_render.RenderError("render_unavailable")):
            for _ in range(4):
                cv_pipeline.tick(self.bot)
                with database.transaction(write=True) as conn:
                    conn.execute("UPDATE cv_pipeline SET due=0 WHERE order_id=? AND error='retry'", (oid,))
        job = cv_pipeline.status(oid)
        self.assertEqual((job["stage"], job["error"]), ("generate", "failed"))
        self.assertIn("reportlab", job["last_failure"])
        self.assertTrue(cv_pipeline.resume(oid))
        self.run_ticks()
        self.assertEqual(store.order(oid)["state"], "delivered")

    def test_unknown_template_is_not_silently_replaced(self):
        oid = self.local_order()
        with database.transaction(write=True) as conn:
            payload = json.loads(conn.execute("SELECT payload FROM cv_submissions WHERE order_id=?", (oid,)).fetchone()[0])
            payload["template"]["id"] = "retired_template"
            conn.execute("UPDATE cv_submissions SET payload=? WHERE order_id=?", (json.dumps(payload), oid))
        for _ in range(3):
            cv_pipeline.tick(self.bot)
        job = cv_pipeline.status(oid)
        self.assertEqual(job["error"], "failed")
        self.assertIn("لم يُبدَّل", job["last_failure"])
        self.bot.send_document.assert_not_called()

    # ───────── شاشات الأدمن ─────────
    def admin_press(self, data):
        call = NS(id="c", message=NS(message_id=10, chat=NS(type="private", id=999)), from_user=NS(id=999), data=data)
        self.bot.reset_mock()
        with patch.object(admin_panel, "ADMIN_ID", 999):
            admin_panel.handle_callback(self.bot, call, {})
        edit = self.bot.edit_message_text.call_args
        return (edit.args[0] if edit else ""), [b for row in (edit.kwargs["reply_markup"].keyboard if edit else []) for b in row]

    def test_admin_settings_screen_toggles_and_sample_files(self):
        text, buttons = self.admin_press("adm|cvl_menu")
        self.assertIn("إعدادات السيرة 3.1", text)
        self.assertIn("المولّد", text)
        self.assertTrue(any(b.callback_data == "adm|cvl_set|cv:generator|local" for b in buttons))
        text, _ = self.admin_press("adm|cvl_set|cv:generator|local")
        self.assertEqual(cv_settings.generator(), "local")
        self.assertIn("✅ تم الحفظ", text)
        text, _ = self.admin_press("adm|cvl_set|cv:generator|bogus")
        self.assertEqual(cv_settings.generator(), "local")
        self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in buttons))
        self.admin_press("adm|cvl_sample")
        self.assertEqual(self.bot.send_document.call_count, 2)

    def test_order_card_shows_template_files_and_actions(self):
        store.set_setting("cv:auto_deliver", "0", 999)
        oid = self.local_order()
        self.run_ticks()
        text, buttons = self.admin_press(f"adm|opview|{oid}")
        self.assertIn("القالب: experience v1", text)
        self.assertIn("PDF: بانتظار الإرسال", text)
        callbacks = {b.callback_data for b in buttons}
        self.assertIn(f"adm|cvl_release|{oid}", callbacks)
        self.assertIn(f"adm|cvl_get|{oid}|pdf", callbacks)
        self.admin_press(f"adm|cvl_get|{oid}|docx")
        self.assertEqual(self.bot.send_document.call_count, 1)
        text, _ = self.admin_press(f"adm|cvl_release|{oid}")
        self.assertIn("سيُرسل", text)


    def test_reopen_rejected_paid_order_without_repayment(self):
        oid = self.paid_order()
        invalid = self.submit_v3(oid)
        invalid["answers"]["personal"]["full_name"] = "123456789"
        self.sb.drafts[oid]["revision"] = 4
        cv_sync.pull(self.bot)
        self.assertIsNotNone(cv_sync.rejected(oid))
        self.assertTrue(cv_sync.reopen_rejected(oid, 999))
        self.assertEqual(self.sb.drafts[oid]["status"], "draft")
        self.assertEqual(self.sb.drafts[oid]["revision"], 5)
        self.assertIsNone(cv_sync.rejected(oid))
        self.assertEqual(store.order(oid)["state"], "cv_details")

    def test_retention_is_opt_in_and_keeps_delivery_status(self):
        oid = self.local_order()
        self.run_ticks()
        with database.transaction(write=True) as conn:
            conn.execute("UPDATE checkout_orders SET delivered=? WHERE id=?", (int(time.time())-40*86400,oid))
        self.assertEqual(cv_sync.cleanup_delivered(),0)
        self.assertIsNotNone(cv_outputs.file_for_admin(oid,"pdf"))
        self.assertTrue(cv_settings.set_value("cv:retention","30",999))
        self.assertEqual(cv_sync.cleanup_delivered(),2)
        self.assertIsNone(cv_outputs.file_for_admin(oid,"pdf"))
        self.assertEqual(self.outputs(oid),{"pdf":"sent","docx":"sent"})
        self.assertEqual(store.order(oid)["state"],"delivered")
        self.assertIsNone(self.sb.drafts[oid]["final"])

    def test_legacy_requires_distinct_configured_url(self):
        with patch.dict("os.environ", {"CV_LEGACY_WEBAPP_URL":""}):
            self.assertFalse(cv_settings.set_value("cv:mode","legacy",999))
        self.assertTrue(cv_settings.set_value("cv:mode","legacy",999))
        self.assertEqual(cv_intake.webapp_url(),"https://legacy.example.invalid/")

if __name__ == "__main__":
    unittest.main()
