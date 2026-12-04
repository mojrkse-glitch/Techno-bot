"""جسر البوت ↔ Supabase لتطبيق CV 3.0.

البوت وحده يعرف ملكية الطلب وحالة الدفع، فيدفع «جلسة» لكل طلب مدفوع مفتوح إلى Supabase (techno_cv_sessions)، وتتحقق منها
دالة techno-cv-app عند كل طلب من التطبيق (مع initData الموقّعة من تيليغرام). وعندما يعتمد العميل بياناته يسحب البوت التقديم
(techno_cv_drafts.status='submitted') ويعيد التحقق منه محلياً ثم يحفظه في SQLite ويبدأ المعالجة.

لا يوجد منفذ عام على البوت: كل الاتصالات صادرة (بوت ← Supabase). أي فشل شبكة يُعاد لاحقاً، والاستيراد آمن التكرار.
"""
import json
import logging
import time

import requests

import cv_intake
import cv_pipeline
import cv_settings
from database import transaction

LOG = logging.getLogger(__name__)
PULL_EVERY = 6
SYNC_EVERY = 30
_last = {"pull": 0.0, "sync": 0.0, "cleanup": 0.0}


def init(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS cv_retention_done (order_id INTEGER PRIMARY KEY)")
    conn.execute("""CREATE TABLE IF NOT EXISTS cv_sync_rejected (
        order_id INTEGER PRIMARY KEY, reason TEXT NOT NULL, updated INTEGER NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS cv_sync_state (
        order_id INTEGER PRIMARY KEY, state TEXT NOT NULL, signature TEXT NOT NULL, pushed INTEGER NOT NULL)""")


def configured():
    return not cv_pipeline.missing_settings("ready")


def _rest(method, path, **kwargs):
    headers = {**cv_pipeline.supabase_headers(), "Content-Type": "application/json", **kwargs.pop("headers", {})}
    return cv_pipeline.request(method, cv_pipeline.supabase_url(path), headers, **kwargs)


def _session_row(conn, oid):
    """الحالة المطلوبة للجلسة في Supabase: open للطلب المدفوع المفتوح بلا تقديم، وإلا closed."""
    order = conn.execute("SELECT * FROM checkout_orders WHERE id=?", (oid,)).fetchone()
    if not order or order["product_id"] != "cv" or order["paid"] is None:
        return None
    submitted = conn.execute("SELECT 1 FROM cv_submissions WHERE order_id=?", (oid,)).fetchone()
    is_open = order["state"] in cv_pipeline.cv_intake_open_states() and not submitted
    lang = conn.execute("SELECT lang FROM users WHERE user_id=?", (order["user_id"],)).fetchone()
    return {"order_id": oid, "user_id": order["user_id"], "state": "open" if is_open else "closed",
            "templates": cv_settings.enabled_templates() if is_open else None,
            "language": (lang["lang"] if lang and lang["lang"] in ("ar", "en") else None)}


def push_session(oid):
    """يدفع جلسة الطلب فوراً. يرجع True عند النجاح. لا يرمي استثناءً عند غياب الإعداد أو فشل الشبكة."""
    if not configured():
        return False
    with transaction() as conn:
        row = _session_row(conn, oid)
    if not row:
        return False
    signature = json.dumps(row, sort_keys=True)
    try:
        _rest("POST", "/rest/v1/techno_cv_sessions", headers={"Prefer": "resolution=merge-duplicates,return=minimal"}, json=row)
    except (requests.RequestException, ValueError):
        LOG.warning("CV session %s could not be pushed", oid)
        return False
    with transaction(write=True) as conn:
        conn.execute("""INSERT INTO cv_sync_state(order_id,state,signature,pushed) VALUES(?,?,?,?)
            ON CONFLICT(order_id) DO UPDATE SET state=excluded.state,signature=excluded.signature,pushed=excluded.pushed""",
                     (oid, row["state"], signature, int(time.time())))
    return True


def sync_sessions():
    """يضمن وجود جلسة لكل طلب مفتوح ويغلق جلسات الطلبات المنتهية. يعالج الطلبات المدفوعة قبل الترقية أيضاً."""
    if not configured():
        return 0
    now = int(time.time())
    with transaction() as conn:
        ids = [r["id"] for r in conn.execute("""SELECT o.id FROM checkout_orders o WHERE o.product_id='cv' AND o.paid IS NOT NULL
            AND (o.state IN ('cv_details','cv_work') OR EXISTS (SELECT 1 FROM cv_sync_state s WHERE s.order_id=o.id AND s.state='open'))""")]
        known = {r["order_id"]: r for r in conn.execute("SELECT * FROM cv_sync_state")}
        todo = []
        for oid in ids:
            row = _session_row(conn, oid)
            if not row:
                continue
            old = known.get(oid)
            if not old or old["signature"] != json.dumps(row, sort_keys=True) or now - old["pushed"] > 3600:
                todo.append(oid)
    return sum(push_session(oid) for oid in todo[:20])


def _mark(oid, error=None):
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _rest("PATCH", f"/rest/v1/techno_cv_drafts?order_id=eq.{int(oid)}", headers={"Prefer": "return=minimal"},
          json={"ingested_at": iso, "ingest_error": error})


def pull(bot=None):
    """يسحب التقديمات المعتمدة ويحفظها. يرجع عدد ما حُفظ. الاستيراد idempotent: التكرار يُعامل كمُستلَم."""
    if not configured():
        return 0
    try:
        rows = _rest("GET", "/rest/v1/techno_cv_drafts", params={
            "status": "eq.submitted", "ingested_at": "is.null", "select": "order_id,user_id,final",
            "order": "submitted_at.asc", "limit": "10"}).json()
    except (requests.RequestException, ValueError):
        LOG.warning("CV submissions could not be fetched")
        return 0
    saved = 0
    for record in rows if isinstance(rows, list) else []:
        oid, uid, final = record.get("order_id"), record.get("user_id"), record.get("final")
        if not isinstance(oid, int) or not isinstance(uid, int) or not isinstance(final, dict):
            continue
        result, reason = cv_intake.save_v2(oid, uid, final)
        try:
            if result:
                saved += 1
                _queue(oid, uid, "cv_v3_received", oid)
                _queue(oid, 0, "cv_v3_admin", oid)
                _mark(oid)
                with transaction(write=True) as conn:
                    conn.execute("DELETE FROM cv_sync_rejected WHERE order_id=?", (oid,))
                push_session(oid)
            elif reason == "duplicate":
                _mark(oid)
            else:
                LOG.warning("CV submission %s rejected (%s)", oid, reason)
                _queue(oid, 0, "cv_v3_rejected", f"{oid}:{reason}")
                with transaction(write=True) as conn:
                    conn.execute("INSERT INTO cv_sync_rejected VALUES(?,?,?) ON CONFLICT(order_id) DO UPDATE SET reason=excluded.reason,updated=excluded.updated",
                                 (oid, reason, int(time.time())))
                _mark(oid, reason)
        except (requests.RequestException, ValueError):
            LOG.warning("CV submission %s could not be marked as ingested", oid)
    return saved


def _queue(oid, uid, kind, ref):
    from app_settings import ADMIN_ID
    target = uid or ADMIN_ID
    if not target:
        return
    with transaction(write=True) as conn:
        conn.execute("INSERT OR IGNORE INTO push_queue(uid,kind,ref,unique_key) VALUES(?,?,?,?)",
                     (target, kind, str(ref), f"{kind}:{oid}"))


def tick(bot=None):
    now = time.monotonic()
    if now - _last["pull"] >= PULL_EVERY:
        _last["pull"] = now
        pull(bot)
    if now - _last["sync"] >= SYNC_EVERY:
        _last["sync"] = now
        sync_sessions()
    if not _last["cleanup"] or now - _last["cleanup"] >= 3600:
        _last["cleanup"] = now
        cleanup_delivered()


def rejected(oid):
    with transaction() as conn:
        row = conn.execute("SELECT reason FROM cv_sync_rejected WHERE order_id=?", (oid,)).fetchone()
    return row["reason"] if row else None


def reopen_rejected(oid, actor):
    # Only paid, open orders without an accepted local submission may be reopened.
    import commerce_db as store
    with transaction() as conn:
        order = conn.execute("SELECT user_id FROM checkout_orders WHERE id=?", (oid,)).fetchone()
        if not order or not cv_intake.eligible(conn, order["user_id"], oid):
            return False
        uid = order["user_id"]
    if not configured() or not push_session(oid):
        return False
    try:
        rows = _rest("GET", "/rest/v1/techno_cv_drafts", params={"order_id": f"eq.{oid}", "user_id": f"eq.{uid}", "select":"revision,status,ingest_error"}).json()
        if not rows or not rows[0].get("ingest_error") or rows[0]["status"] != "submitted":
            return False
        rev = rows[0]["revision"]
        result = _rest("PATCH", f"/rest/v1/techno_cv_drafts?order_id=eq.{oid}&user_id=eq.{uid}&revision=eq.{rev}&status=eq.submitted&ingest_error=not.is.null",
            headers={"Prefer":"return=representation"}, json={"status":"draft","revision":rev+1,"final":None,"submitted_at":None,"ingested_at":None,"ingest_error":None}).json()
        if not result:
            return False
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return False
    with transaction(write=True) as conn:
        conn.execute("DELETE FROM cv_sync_rejected WHERE order_id=?", (oid,))
        store.audit(conn,"cv_draft_reopened",actor,oid)
    return True


def cleanup_delivered():
    # Opt-in. Clear bytes, preserve delivery status and all financial records.
    days = cv_settings.retention_days()
    if not days:
        return 0
    cutoff = int(time.time()) - days * 86400
    with transaction(write=True) as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM checkout_orders WHERE product_id='cv' AND state='delivered' AND delivered IS NOT NULL AND delivered<? AND NOT EXISTS (SELECT 1 FROM cv_retention_done r WHERE r.order_id=checkout_orders.id) LIMIT 5", (cutoff,))]
        conn.execute("PRAGMA secure_delete=ON")
        changed = conn.execute("UPDATE cv_outputs SET data=X'' WHERE state='sent' AND length(data)>0 AND order_id IN (SELECT id FROM checkout_orders WHERE product_id='cv' AND state='delivered' AND delivered IS NOT NULL AND delivered<?)", (cutoff,)).rowcount
    # Scrub ingested remote drafts only; retain submitted tombstone to prevent reuse.
    if configured():
        for oid in ids[:100]:
            try:
                _rest("PATCH", f"/rest/v1/techno_cv_drafts?order_id=eq.{oid}&status=eq.submitted&ingested_at=not.is.null&final=not.is.null",
                      headers={"Prefer":"return=minimal"}, json={"answers":{},"meta":{},"final":None})
                with transaction(write=True) as conn:
                    conn.execute("INSERT OR IGNORE INTO cv_retention_done VALUES(?)", (oid,))
            except (requests.RequestException, ValueError):
                LOG.warning("CV retention remote cleanup failed for order %s", oid)
    return changed
