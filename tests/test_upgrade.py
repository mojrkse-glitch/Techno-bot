import json
import time
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import admin_panel
import api
import checkout
import commerce_db as store
import cv_delivery
import cv_intake
import cv_pipeline
import database
import main
import notifications
import partner_orders
import shop_ui
import wallet
from telebot import types


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "store.db"))
        self.enterContext(patch.dict("os.environ", {"TEC_PAY_STARS_ENABLED": "1",
                                                    "TEC_PAY_MANUAL_WALLET_ENABLED": "1"}, clear=True))
        database.init_db()
        store.init()
        database.get_user(101)
        store.set_setting("stars:cv", "50", 999)
        self.bot = self.enterContext(patch.object(main, "bot"))
        self.bot.send_document.return_value = NS(message_id=987)
        self.cv = {
            "personal_info": {"full_name": "Example Person", "job_title": "Analyst", "location": "Example City",
                              "phone": "+12025550100", "email": "example@example.test"},
            "professional_summary": "Reviewed reports",
            "work_experience": [{"job_title": "Analyst", "company": "Example Firm", "start_date": "2020",
                                 "end_date": "2024", "responsibilities": ["Wrote 2 reports"]}],
            "education": [], "skills": [], "languages": [],
        }

    def payment(self, complete=True):
        # Use the real CV entry, invoice review, pre-checkout and Telegram payment handler.
        states = {}
        shop_ui.begin(self.bot, 101, None, 101, "cv", "en", states)
        self.assertEqual(states[101]["usd"], Decimal("5"))
        shop_ui.issue(self.bot, 101, None, 101, "en", states, states[101]["review_token"])
        arguments = self.bot.send_invoice.call_args.kwargs
        token = arguments["invoice_payload"]
        oid = store.find_invoice(token)["id"]
        self.assertIsNone(cv_intake.issue_token(101, oid))
        if complete:
            query = NS(invoice_payload=token, from_user=NS(id=101), currency="XTR", total_amount=50, id="query")
            checkout.precheck(self.bot, query)
            self.bot.answer_pre_checkout_query.assert_called_with("query", True, error_message=None)
            event = NS(chat=NS(id=101, type="private"), from_user=NS(id=101), refunded_payment=None,
                       successful_payment=NS(invoice_payload=token, currency="XTR", total_amount=50,
                                             telegram_payment_charge_id="synthetic-charge"))
            main.payment_result(event)
            main.payment_result(event)
            self.assertEqual(store.order(oid)["state"], "cv_details")
        return oid

    def submission(self):
        oid = self.payment()
        token = cv_intake.issue_token(101, oid)
        self.assertEqual(cv_intake.save(101, token, "en", self.cv), (oid, None))
        return oid

    def test_paid_notifications_card_and_intake(self):
        # مسار الإطلاق القديم (لوحة أزرار + sendData) يبقى للرجوع عبر CV_MINIAPP_MODE=legacy
        self.enterContext(patch.dict("os.environ", {"CV_MINIAPP_MODE": "legacy"}))
        oid = self.payment()
        with patch.object(cv_intake, "webapp_url", return_value="https://example.invalid/form"):
            notifications.push(self.bot)
            offer = self.bot.send_message.call_args.kwargs["reply_markup"]
            self.assertIn(f"o={oid}", offer.keyboard[0][0]["web_app"]["url"])
            self.assertEqual(offer.keyboard[1][0]["text"], f"⬅️ Back · #{oid}")
            shop_ui.show_order(self.bot, 101, None, 101, oid, "ar")
            card = self.bot.send_message.call_args.kwargs["reply_markup"]
            self.assertEqual(card.keyboard[0][0].callback_data, f"cvapp|{oid}")
            self.assertIsNone(cv_intake.issue_token(102, oid))
            token = cv_intake.issue_token(101, oid, reuse=True)
        self.assertEqual(cv_intake.save(102, token, "en", self.cv), (None, "token"))
        payload = json.dumps({"token": token, "resume_language": "en", "cvData": self.cv})
        event = NS(chat=NS(id=101, type="private"), from_user=NS(id=101), web_app_data=NS(data=payload))
        cv_intake.handle(self.bot, event)
        cv_intake.handle(self.bot, event)
        self.assertEqual(json.loads(cv_intake.submission(oid)["payload"])["cvData"], self.cv)
        self.assertEqual(cv_intake.save(101, token, "en", self.cv), (None, "used"))
        self.assertIsNone(cv_intake.issue_token(101, oid))
        with self.assertRaises(cv_intake.Invalid):
            cv_intake.parse(json.dumps({"token": token, "resume_language": [], "cvData": self.cv}))

    def test_legacy_paid_cv_migrates_once_without_second_debit(self):
        with database.transaction(write=True) as conn:
            database.change_balance(conn, 101, Decimal("10"))
        old, created = database.create_cv_order(101, "synthetic-intent", "Legacy CV")
        self.assertTrue(created)
        database.change_cv_status(old["id"], "in_progress")
        store.init()
        store.init()
        row = store.legacy_cv_order(old["id"], 101)
        self.assertEqual(row["state"], "cv_work")
        self.assertIsNotNone(cv_intake.issue_token(101, row["id"]))
        self.assertIsNone(store.legacy_cv_order(old["id"], 102))
        self.assertEqual(database.get_user(101)["balance"], 5)
        self.assertFalse(database.change_cv_status(old["id"], "cancelled")[1])

    def test_direct_canva_design_selects_resume_language_page(self):
        cv = self.cv
        cv["work_experience"] *= 3
        cv["languages"] = [{"language": "Arabic", "level": "Native"}]
        env = {key: "fixture" for key in cv_pipeline.REQUIRED if key not in cv_pipeline.BRAND_SETTINGS}
        env.update(SUPABASE_URL="https://example.invalid", CANVA_DESIGN_ID="design-master")
        for language, suffix, page in (("ar", "_ar", 2), ("en", "", 1)):
            with self.subTest(language=language):
                values = cv_pipeline.design_values(cv, language)
                self.assertEqual(len(values), 13)
                self.assertIn("example@example.test", values[f"contact_line{suffix}"])
                self.assertIn("Arabic", values[f"skills_block{suffix}"])
                self.assertIn("Example Firm", values[f"experience_2_bullets{suffix}"])
                self.assertEqual(values[f"project_header{suffix}"], "")
                dataset = {label: {"type": "text"} for label in values}
                with (patch.dict("os.environ", env),
                      patch.object(cv_pipeline, "checkpoint") as checkpoint,
                      patch.object(cv_pipeline, "canva", side_effect=[
                          {"dataset": dataset}, {"job": {"id": "export-1"}}]) as canva,
                      patch.object(cv_pipeline, "request", return_value=Mock(
                          json=lambda: {"job_id": "job-1"})) as request):
                    self.assertEqual(cv_pipeline.missing_settings(), [])
                    updates = cv_pipeline.autofill(1, {"cv": cv, "language": language})
                    canva.assert_called_once_with("GET", "/designs/design-master/dataset")
                    payload = request.call_args.kwargs["json"]
                    self.assertEqual(payload["design_id"], "design-master")
                    self.assertNotIn("brand_template_id", payload)
                    self.assertEqual(payload["data"][f"full_name{suffix}"]["text"], "Example Person")
                    self.assertEqual(checkpoint.call_args.args[2]["canva_export_page"], page)
                    cv_pipeline.run_stage({"order_id": 1, "stage": "export", "design_id": "filled-design",
                                           "organized": updates["organized"]}, None)
                    canva.assert_called_with("POST", "/exports", json={
                        "design_id": "filled-design", "format": {"type": "pdf", "pages": [page]},
                    })

    def test_recovered_design_keeps_export_page(self):
        oid = self.submission()
        local = {"cv": self.cv, "language": "ar"}
        remote = {**local, "canva_export_page": 2}
        with database.transaction(write=True) as connection:
            connection.execute("""INSERT INTO cv_pipeline(order_id,stage,error,organized)
                VALUES(?,'autofill','uncertain',?)""", (oid, json.dumps(local)))
        with (patch.dict("os.environ", {"SUPABASE_URL": "https://example.invalid",
                                        "SUPABASE_SERVICE_ROLE_KEY": "fixture"}),
              patch.object(cv_pipeline, "request", return_value=Mock(
                  json=lambda: [{"canva_job": "job-1", "organized": remote}]))):
            self.assertTrue(cv_pipeline.reconcile(oid))
        self.assertEqual(json.loads(cv_pipeline.status(oid)["organized"])["canva_export_page"], 2)

    def test_pipeline_checkpoints_and_admin_delivery(self):
        oid = self.submission()
        mapping = {key: f"L_{key}" for key in cv_pipeline.template_values(self.cv)}
        env = {key: "fixture" for key in cv_pipeline.REQUIRED}
        env.update(SUPABASE_URL="https://example.invalid", CANVA_FIELD_MAP=json.dumps(mapping))
        stages = []
        canva_posts = []

        def service(method, url, headers, **kwargs):
            if url.endswith(":generateContent"):
                text = kwargs["json"]["contents"][0]["parts"][1]["text"]
                for value in self.cv["personal_info"].values():
                    self.assertNotIn(value, text)
                result = {"items": ["Reviewed reports.", "Wrote 2 reports."]}
                return Mock(json=lambda: {"candidates": [{"content": {"parts": [{"text": json.dumps(result)}]}}]})
            if url.endswith("/rest/v1/techno_cv_jobs"):
                if method == "GET":
                    return Mock(json=lambda: [{"canva_job": "canva-1"}])
                stages.append(kwargs["json"]["stage"])
                return Mock()
            if url.endswith("/dataset"):
                return Mock(json=lambda: {"dataset": {name: {"type": "text"} for name in mapping.values()}})
            if url.endswith("/functions/v1/techno-cv-autofill"):
                canva_posts.append(kwargs["json"])
                self.assertEqual(kwargs["json"]["data"]["L_full_name"]["text"], "Example Person")
                raise cv_pipeline.requests.Timeout()
            if url.endswith("/autofills/canva-1"):
                return Mock(json=lambda: {"job": {"status": "success", "result": {"design": {"id": "design-1"}}}})
            if url.endswith("/exports"):
                return Mock(json=lambda: {"job": {"id": "export-1"}})
            if url.endswith("/exports/export-1"):
                return Mock(json=lambda: {"job": {"status": "success", "urls": ["https://export-download.canva.com/pdf"]}})
            self.fail(f"Unexpected mock endpoint: {url}")

        with (patch.dict("os.environ", env), patch.object(cv_pipeline, "request", side_effect=service),
              patch.object(cv_pipeline, "download", return_value=b"%PDF-test")):
            cv_pipeline.tick()
            cv_pipeline.tick()
            self.assertEqual(cv_pipeline.status(oid)["stage"], "review")
            self.assertEqual(stages, [])
            self.assertEqual(canva_posts, [])
            self.assertTrue(cv_pipeline.approve_review(oid, 0))
            self.assertFalse(cv_pipeline.approve_review(oid, 0))
            cv_pipeline.tick()
            self.assertEqual(cv_pipeline.status(oid)["error"], "uncertain")
            self.assertFalse(cv_pipeline.resume(oid))
            self.assertTrue(cv_pipeline.reconcile(oid))
            for _ in range(5):
                cv_pipeline.tick()
        self.assertEqual(len(canva_posts), 1)
        self.assertEqual(stages, ["autofill", "design", "export", "pdf", "ready"])
        self.assertEqual(cv_pipeline.status(oid)["stage"], "ready")
        self.assertEqual(self.bot.send_document.call_count, 0)
        call = NS(id="c", message=NS(message_id=10, chat=NS(type="private", id=999)), from_user=NS(id=998),
                  data=f"adm|cvsendpdfgo|{oid}")
        states = {}
        with patch.object(admin_panel, "ADMIN_ID", 999):
            admin_panel.handle_callback(self.bot, call, states)
            self.assertEqual(self.bot.send_document.call_count, 0)
            call.from_user.id = 999
            call.data = f"adm|cvpdf|{oid}"
            admin_panel.handle_callback(self.bot, call, states)
            self.assertEqual(self.bot.send_document.call_args.args[0], 999)
            self.bot.send_document.reset_mock()
            call.data = f"adm|cvsendpdf|{oid}"
            admin_panel.handle_callback(self.bot, call, states)
            self.assertEqual(self.bot.send_document.call_count, 0)
            call.data = f"adm|cvsendpdfgo|{oid}"
            admin_panel.handle_callback(self.bot, call, states)
            admin_panel.handle_callback(self.bot, call, states)
        self.assertEqual(self.bot.send_document.call_count, 1)
        self.assertEqual(self.bot.send_document.call_args.args[0], 101)
        self.assertEqual(store.order(oid)["state"], "delivered")

    def test_admin_review_corrects_draft_and_rejects_stale_approval(self):
        original = self.cv
        original["personal_info"]["job_title"] = "صيدليي"
        original["professional_summary"] = "قمت بالصيدلة منذ سنتين تقريبا الا شهرين"
        original["work_experience"][0].update(start_date="01/01/2025", end_date="01/01/2026",
                                             responsibilities=[])
        oid = self.payment()
        token = cv_intake.issue_token(101, oid)
        self.assertEqual(cv_intake.save(101, token, "ar", original), (oid, None))
        result = {"items": ["عملت في الصادلة منذ نحو سنتين إلا شهرين."]}
        response = Mock(json=lambda: {"candidates": [{"content": {"parts": [{"text": json.dumps(result)}]}}]})
        with (patch.dict("os.environ", {"GEMINI_API_KEY": "fixture"}),
              patch.object(cv_pipeline, "request", return_value=response)):
            cv_pipeline.tick()
        states = {}
        chat = NS(type="private", id=999)
        call = NS(id="c", message=NS(message_id=10, chat=chat), from_user=NS(id=998),
                  data=f"adm|cvr_approve|{oid}|0")
        with patch.object(admin_panel, "ADMIN_ID", 999):
            admin_panel.handle_callback(self.bot, call, states)
            self.assertEqual(cv_pipeline.status(oid)["stage"], "review")
            call.from_user.id = 999
            call.data = f"adm|cvr_show|{oid}"
            admin_panel.handle_callback(self.bot, call, states)
            preview = self.bot.edit_message_text.call_args.args[0]
            self.assertIn("22 شهرًا", preview)
            self.assertIn("12 شهرًا", preview)
            self.assertIn("الصادلة", preview)
            for field, text in (("title", "صيدلي"), ("summary", "عملت في الصيدلة لمدة سنة.")):
                call.data = f"adm|cvr_field|{oid}|{field}"
                admin_panel.handle_callback(self.bot, call, states)
                admin_panel.handle_text(self.bot, NS(chat=chat, from_user=call.from_user, text=text), states[999])
            call.data = f"adm|cvr_approve|{oid}|0"
            admin_panel.handle_callback(self.bot, call, states)
            self.assertEqual(cv_pipeline.status(oid)["stage"], "review")
            call.data = f"adm|cvr_approve|{oid}|2"
            admin_panel.handle_callback(self.bot, call, states)
        job = cv_pipeline.status(oid)
        self.assertEqual(job["stage"], "autofill")
        corrected = json.loads(job["organized"])["cv"]
        self.assertEqual(corrected["personal_info"]["job_title"], "صيدلي")
        self.assertEqual(corrected["professional_summary"], "عملت في الصيدلة لمدة سنة.")
        self.assertEqual(json.loads(cv_intake.submission(oid)["payload"])["cvData"], original)

    def test_review_can_start_from_original_without_gemini(self):
        oid = self.submission()
        with patch.object(cv_pipeline, "request") as request:
            self.assertTrue(cv_pipeline.original_draft(oid))
            self.assertFalse(cv_pipeline.original_draft(oid))
            cv_pipeline.tick()
            request.assert_not_called()
        self.assertEqual(cv_pipeline.review(oid)[1]["cv"], self.cv)

    def test_review_migration_stops_queued_job_and_preserves_uncertain_submission(self):
        queued = self.submission()
        with database.transaction(write=True) as conn:
            conn.execute("ALTER TABLE cv_pipeline DROP COLUMN review_revision")
            conn.execute("INSERT INTO cv_pipeline(order_id,stage,organized) VALUES(?,'autofill','{}')", (queued,))
            cv_pipeline.init(conn)
            self.assertEqual(conn.execute("SELECT stage FROM cv_pipeline").fetchone()[0], "review")
            conn.execute("UPDATE cv_pipeline SET stage='autofill',error='uncertain' WHERE order_id=?", (queued,))
            conn.execute("ALTER TABLE cv_pipeline DROP COLUMN review_revision")
            cv_pipeline.init(conn)
            row = conn.execute("SELECT stage,error FROM cv_pipeline WHERE order_id=?", (queued,)).fetchone()
            self.assertEqual(tuple(row), ("autofill", "uncertain"))

    def test_failed_integration_retains_input_and_resumes(self):
        oid = self.submission()
        env = {key: "fixture" for key in cv_pipeline.REQUIRED}
        with patch.dict("os.environ", env), patch.object(cv_pipeline, "rewrite", side_effect=ValueError):
            for now in (1000, 1100, 1200):
                with patch.object(cv_pipeline.time, "time", return_value=now):
                    cv_pipeline.tick()
        self.assertEqual(cv_pipeline.status(oid)["error"], "failed")
        self.assertIsNotNone(cv_intake.submission(oid))
        self.assertTrue(cv_pipeline.resume(oid))
        self.assertEqual(cv_pipeline.status(oid)["attempts"], 0)

    def test_refund_stops_processing_and_manual_delivery_still_works(self):
        oid = self.submission()
        store.transition(oid, ("cv_details",), "refund_requested", 999)
        env = {key: "fixture" for key in cv_pipeline.REQUIRED}
        with patch.dict("os.environ", env), patch.object(cv_pipeline, "request") as request:
            cv_pipeline.tick()
        request.assert_not_called()
        self.assertEqual(cv_delivery.send(self.bot, oid, 999, "fixture", "fixture", "cv.pdf")[0], "order")
        store.transition(oid, ("refund_requested",), "cv_work", 999)
        self.assertEqual(cv_delivery.send(self.bot, oid, 999, "fixture", "fixture", "cv.pdf")[0], "sent")

    def test_commands_and_back_while_searching(self):
        oid = self.payment()
        self.bot.reset_mock()
        user = {"id": 101, "is_bot": False, "first_name": "Example", "language_code": "en"}

        def event(text):
            return types.Message.de_json({"message_id": 123, "date": 0, "text": text,
                                          "chat": {"id": 101, "type": "private"}, "from": user})

        for code, command in [("en", "/help"), ("ar", "/help"), ("ar", "/language"), ("en", "/start")]:
            self.bot.reset_mock()
            database.set_lang(101, code)
            with database.transaction(write=True) as conn:
                conn.execute("INSERT OR REPLACE INTO user_sessions VALUES(?,?,unixepoch()+60)",
                             (101, '{"mode":"search"}'))
            with patch.object(main, "is_subscribed", return_value=True):
                # Dispatch from a real TeleBot, using the handlers registered by main.
                self.dispatch(event(command))
            self.assertIn(101, [call.args[0] for call in self.bot.send_message.call_args_list])
            self.assertNotIn(101, main.user_states)
        click = NS(id="lang", message=NS(message_id=10, chat=NS(type="private", id=101)),
                   from_user=NS(id=101, first_name="Example"), data="setlang_ar")
        with patch.object(main, "is_subscribed", return_value=False):
            main.callbacks(click)
        self.assertEqual(database.get_user(101)["lang"], "ar")
        self.dispatch(event(f"⬅️ رجوع · #{oid}"))
        self.assertEqual(store.order(oid)["state"], "cv_details")

    def dispatch(self, message):
        # Dispatch through the real pyTelegramBotAPI matching code.
        real = types.Update.de_json({"update_id": 123})
        real.message = message
        REGISTERED_BOT.threaded = False
        REGISTERED_BOT.process_new_updates([real])

    def test_checkout_requires_fresh_price_and_availability(self):
        state = {"mode": "checkout", "pid": "plan", "qty": 1, "name": "Plan", "cost": Decimal("2"),
                 "usd": Decimal("2.40"), "stars": None, "review_token": "presented", "syp_rate": None}
        self.assertEqual(api.calc_price(Decimal("2"), "plan"), Decimal("2.40"))
        for fresh in (Decimal("3"), None):
            with (patch.object(shop_ui, "product", return_value={"id": "plan"}),
                  patch.object(checkout, "supplier_quote", return_value=fresh),
                  patch.object(store, "wallet_purchase") as purchase):
                shop_ui.issue(self.bot, 101, None, 101, "en", {101: state.copy()}, "presented", "wallet")
            purchase.assert_not_called()

    def supplier_order(self, body):
        with database.transaction(write=True) as conn:
            database.change_balance(conn, 101, Decimal("20"))
        row, created = store.wallet_purchase(101, "plan", "Fixture plan", 1, Decimal("5"), "3",
                                             body, f"test-order-{time.time_ns()}")
        self.assertTrue(created)
        return row

    def test_jrk_recovery_never_resubmits_from_incomplete_history(self):
        row = self.supplier_order({"product_id": "plan"})
        store.transition(row["id"], ("paid",), "sending")
        with patch.object(api, "jrk_request", return_value=(200, {
            "data": [], "pagination": {"next_offset": 50},
        })) as provider:
            checkout.process(row["id"])
        self.assertTrue(all(call.args[0] == "GET" for call in provider.call_args_list))
        self.assertEqual(store.order(row["id"])["reason"], "supplier_reconciliation_unavailable")

    def test_invalid_supplier_order_does_not_block_later_orders(self):
        invalid = self.supplier_order(None)
        valid = self.supplier_order({"product_id": "plan"})
        self.assertEqual(store.next_work()["id"], invalid["id"])
        with patch.object(api, "jrk_request") as provider:
            checkout.process(invalid["id"])
            provider.assert_not_called()
        self.assertEqual(store.order(invalid["id"])["state"], "review")
        self.assertEqual(store.next_work()["id"], valid["id"])

    def test_partner_lookup_requires_matching_reference_and_preserves_known_order(self):
        row = self.supplier_order({"supplier": "gs", "product_slug": "plan", "quantity": 1})
        with patch.object(partner_orders.partner_api, "request", return_value=(200, {
            "data": [{"orderCode": "different", "externalOrderId": "different"}],
        })), patch.object(partner_orders.partner_api, "get_order") as lookup:
            self.assertEqual(partner_orders.find_existing(row["token"]), ("error", None))
            lookup.assert_not_called()
        self.assertTrue(store.transition(row["id"], ("paid",), "processing", supplier_id="existing"))
        rejected = {"error": {"code": "PRODUCT_NOT_FOUND"}}
        with patch.object(partner_orders.partner_api, "get_order", return_value=(404, rejected)):
            checkout.process(row["id"])
        updated = store.order(row["id"])
        self.assertEqual(updated["state"], "processing")
        self.assertEqual(updated["supplier_id"], "existing")
        self.assertEqual(updated["reason"], "partner_status_unavailable")
        self.assertFalse(checkout.request_refund(row["id"], 999, "fixture"))

    def test_duplicate_supplier_reference_is_sent_to_review(self):
        original = self.supplier_order({"product_id": "plan"})
        duplicate = self.supplier_order({"product_id": "plan"})
        store.transition(original["id"], ("paid",), "processing", supplier_id="same")
        store.transition(duplicate["id"], ("paid",), "sending")
        checkout.supplier_result(store.order(duplicate["id"]), {"id": "same", "status": "completed"})
        row = store.order(duplicate["id"])
        self.assertEqual(row["state"], "review")
        self.assertIsNone(row["supplier_id"])
        self.assertEqual(row["reason"], "supplier_reference_already_assigned")

    def test_cv_delivery_blocks_refund_and_emits_one_status_notification(self):
        oid = self.submission()

        def send(*args, **kwargs):
            self.assertFalse(checkout.request_refund(oid, 999, "fixture"))
            return NS(message_id=987)

        self.bot.send_document.side_effect = send
        self.assertEqual(cv_delivery.send(self.bot, oid, 999, "fixture", "fixture", "cv.pdf")[0], "sent")
        self.assertTrue(cv_delivery.reconcile(oid, 999))
        with database.transaction() as conn:
            notices = conn.execute("SELECT unique_key FROM push_queue WHERE kind='order' AND ref=?",
                                   (str(oid),)).fetchall()
        self.assertEqual([notice["unique_key"] for notice in notices], [f"{oid}:delivered"])

    def test_topup_notifications_are_saved_with_state_and_credit_is_idempotent(self):
        row, outcome = wallet.submit(101, "sham_usd", Decimal("5"), Decimal("1"), "123456789", "nonce")
        self.assertEqual(outcome, "created")
        self.assertEqual(wallet.submit(102, "sham_usd", Decimal("5"), Decimal("1"), "123456789", "nonce"),
                         (None, "duplicate"))
        with database.transaction() as conn:
            self.assertEqual(conn.execute("SELECT kind FROM push_queue").fetchone()[0], "topup_staff")
        self.assertEqual(wallet.decide(row["id"], 999, "approved", received=Decimal("5")), "approved")
        self.assertEqual(wallet.decide(row["id"], 999, "approved", received=Decimal("5")), "closed")
        self.assertEqual(database.get_user(101)["balance"], 5)
        notifications.push(self.bot)
        self.bot.send_message.assert_called_once()
        self.assertEqual(self.bot.send_message.call_args.args[0], 101)

    def test_catalog_keeps_last_good_snapshot_on_malformed_later_page(self):
        cached = [{"id": "old", "name": "Old product"}]
        responses = [(200, {"data": [{"id": "new", "name": "New product"}],
                            "pagination": {"next_offset": 100}}),
                     (200, {"data": [None], "pagination": {}})]
        with patch.object(api, "CACHE", {"ar": (0, cached)}), patch.object(api, "RETRY_AFTER", {}):
            with patch.object(api, "jrk_request", side_effect=responses) as provider:
                self.assertEqual(api.load_catalog("ar", force=True), cached)
                self.assertEqual(api.load_catalog("ar", force=False), cached)
                self.assertEqual(provider.call_count, 2)

    def test_search_matches_eastern_arabic_digits(self):
        item = {"id": "plan", "name": "اشتراك كانفا 30 يوم"}
        with patch.object(api, "listing_products", side_effect=lambda lang: [item] if lang == "ar" else []):
            self.assertEqual(shop_ui.search_results("ar", "٣٠ يوم"), [item])

    def test_catalog_backoff_and_local_edits(self):
        expired = time.monotonic() - api.CATALOG_TTL - 1
        cached = [{"id": "test", "name": "Test", "smart_cat": "other", "icon": "x"}]
        with (patch.object(api, "CACHE", {"en": (expired, cached)}),
              patch.object(api, "RETRY_AFTER", {}),
              patch.object(api, "jrk_request", return_value=(503, {})) as supplier):
            self.assertEqual(len(api.listing_products("en")), 1)
            store.edit_product("test", "hidden", True, 999)
            self.assertEqual(api.listing_products("en"), [])
            self.assertEqual(supplier.call_count, 1)


REGISTERED_BOT = main.bot
