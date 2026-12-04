"""الملفان المولَّدان (PDF وWord): التخزين والتسليم لكل ملف على حدة.

- كل ملف له حالة مستقلة: pending ← sending ← sent، أو uncertain عند عدم التأكد من الوصول، أو failed عند رفض مؤكد.
- التسليم يستأنف من الملف الناقص فقط، ولا يعاد إرسال ملف ثبت إرساله.
- لا يُعاد إرسال ملف غير مؤكد تلقائياً (قد يكون وصل). يقرّر الأدمن: «وصل» أو «إعادة الإرسال».
- يُغلق الطلب كمسلَّم بعد نجاح الملفين فقط، عبر المسار نفسه الذي يستعمله التسليم الإداري.
- لا تُسجَّل محتويات الملفات أو البيانات الشخصية. السجلات تحمل رمز الحالة فقط.
"""
import io
import logging
import time

from telebot import apihelper

import commerce_db as store
import cv_delivery
import database as db
from database import transaction

LOG = logging.getLogger(__name__)
FORMATS = ("pdf", "docx")
DEFINITE = {400, 401, 403, 404, 429}
STALE_SENDING = 180
MIME = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS cv_outputs (
        order_id INTEGER NOT NULL, fmt TEXT NOT NULL, name TEXT NOT NULL, data BLOB NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, error TEXT,
        message_id INTEGER, created INTEGER NOT NULL, updated INTEGER NOT NULL, PRIMARY KEY(order_id, fmt))""")


def status(oid):
    with transaction() as conn:
        return {row["fmt"]: row for row in conn.execute(
            "SELECT order_id,fmt,name,state,attempts,error,message_id,updated,length(data) AS size FROM cv_outputs WHERE order_id=?", (oid,))}


def generate(oid, export):
    """يولّد الملفين من البيانات المعتمدة ويحفظهما. يعيد توليد ما لم يُرسل فقط، ولا يلمس ملفاً أُرسل."""
    import cv_render
    files = cv_render.render_all(export)
    now = int(time.time())
    with transaction(write=True) as conn:
        for fmt in FORMATS:
            name = f"{files['stem']}.{fmt}"
            conn.execute("""INSERT INTO cv_outputs(order_id,fmt,name,data,state,created,updated) VALUES(?,?,?,?,'pending',?,?)
                ON CONFLICT(order_id,fmt) DO UPDATE SET name=excluded.name,data=excluded.data,updated=excluded.updated
                WHERE cv_outputs.state IN ('pending','failed')""", (oid, fmt, name, files[fmt], now, now))
        store.audit(conn, "cv_files_generated", None, oid, new=str(len(files["pdf"]) + len(files["docx"])))
    return True


def reset_stale(conn, oid, now):
    conn.execute("""UPDATE cv_outputs SET state='uncertain',error='stale_sending',updated=?
        WHERE order_id=? AND state='sending' AND updated<?""", (now, oid, now - STALE_SENDING))


def deliver(bot, oid):
    """يرسل الملفات الناقصة. يرجع done | retry | uncertain | order. لا يرمي استثناءات تيليغرام."""
    from locales import t
    now = int(time.time())
    with transaction(write=True) as conn:
        order = cv_delivery.open_order(conn, oid)
        reset_stale(conn, oid, now)
        rows = {r["fmt"]: r for r in conn.execute("SELECT fmt,state,name FROM cv_outputs WHERE order_id=?", (oid,))}
    if not order:
        # أُغلق الطلب أو استُرد: لا إرسال
        done = rows and all(r["state"] == "sent" for r in rows.values())
        return "done" if done else "order"
    if set(rows) != set(FORMATS):
        return "retry"
    lang = db.get_user(order["user_id"])["lang"]
    for fmt in FORMATS:
        if rows[fmt]["state"] == "sent":
            continue
        if rows[fmt]["state"] in ("uncertain", "sending"):
            return "uncertain"                                    # لا إرسال مكرر قبل قرار الأدمن
        with transaction(write=True) as conn:
            claimed = conn.execute("""UPDATE cv_outputs SET state='sending',attempts=attempts+1,error=NULL,updated=?
                WHERE order_id=? AND fmt=? AND state IN ('pending','failed')""", (now, oid, fmt)).rowcount
            data = conn.execute("SELECT data,name,attempts FROM cv_outputs WHERE order_id=? AND fmt=?", (oid, fmt)).fetchone()
        if not claimed:
            return "retry"
        buffer = io.BytesIO(data["data"])
        buffer.name = data["name"]
        try:
            message = bot.send_document(order["user_id"], buffer, caption=t(lang, "cv_files_caption", order_id=oid, fmt=fmt.upper()),
                                        visible_file_name=data["name"])
        except apihelper.ApiTelegramException as exc:
            code = getattr(exc, "error_code", None)
            _mark(oid, fmt, "failed" if code in DEFINITE else "uncertain", f"api:{code}")
            LOG.warning("CV file %s for order %s was not delivered (api %s)", fmt, oid, code)
            return "retry" if code in DEFINITE else "uncertain"
        except Exception as exc:
            _mark(oid, fmt, "uncertain", type(exc).__name__)
            LOG.warning("CV file %s for order %s delivery is uncertain (%s)", fmt, oid, type(exc).__name__)
            return "uncertain"
        _mark(oid, fmt, "sent", None, getattr(message, "message_id", None))
    cv_delivery.complete_order(oid, None, "pdf+docx")
    return "done"


def _mark(oid, fmt, state, error, message_id=None):
    with transaction(write=True) as conn:
        conn.execute("UPDATE cv_outputs SET state=?,error=?,message_id=?,updated=? WHERE order_id=? AND fmt=?",
                     (state, error, message_id, int(time.time()), oid, fmt))


def confirm_arrived(oid, fmt, actor):
    """الأدمن تحقق أن العميل استلم الملف رغم عدم التأكد."""
    with transaction(write=True) as conn:
        changed = conn.execute("""UPDATE cv_outputs SET state='sent',error='admin_confirmed',updated=?
            WHERE order_id=? AND fmt=? AND state='uncertain'""", (int(time.time()), oid, fmt)).rowcount
        if changed:
            store.audit(conn, "cv_output_confirmed", actor, oid, detail=fmt)
    return bool(changed)


def allow_resend(oid, fmt, actor):
    """الأدمن قرر أن الملف لم يصل: يعود إلى pending ليُرسل في الدورة التالية."""
    with transaction(write=True) as conn:
        changed = conn.execute("""UPDATE cv_outputs SET state='pending',error=NULL,updated=?
            WHERE order_id=? AND fmt=? AND state IN ('uncertain','failed')""", (int(time.time()), oid, fmt)).rowcount
        if changed:
            store.audit(conn, "cv_output_resend", actor, oid, detail=fmt)
    return bool(changed)


def file_for_admin(oid, fmt):
    with transaction() as conn:
        row = conn.execute("SELECT data,name FROM cv_outputs WHERE order_id=? AND fmt=?", (oid, fmt)).fetchone()
    if not row or not row["data"]:
        return None
    buffer = io.BytesIO(row["data"])
    buffer.name = row["name"]
    return buffer


def blocks_refund(conn, oid):
    return bool(conn.execute("SELECT 1 FROM cv_outputs WHERE order_id=? AND state IN ('sending','uncertain','sent')", (oid,)).fetchone())
