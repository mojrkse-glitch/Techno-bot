"""كشف حساب العميل للأدمن: الرصيد وحركات الشحن والخصم والاسترداد مع التاريخ ومرجع الطلب.

حدود البيانات (تظهر للأدمن في الشاشة):
- لا يوجد جدول حركات موحّد في النظام الحالي، فالكشف يُجمَّع من سجلات: طلبات الشحن اليدوي، طلبات الدفع من المحفظة
  واستردادها، مكافآت الإحالة، وتعديلات الأدمن المسجّلة بمعرّف العميل، وطلبات النظام السابق.
- تعديلات الرصيد اليدوية قبل هذا التحديث لم تُسجَّل بمعرّف العميل، فلا تظهر هنا.
- طلبات النظام السابق لا تحوي تاريخ الاسترداد الجزئي أو الفعلي، فيُقدَّر بتاريخ إنشاء الطلب.
- أي فرق بين الرصيد الحالي ومجموع الحركات المعروضة يُذكر صراحة ولا يُخفى.
"""
from datetime import datetime, timezone
from decimal import Decimal
from html import escape

import database as db
from database import FAILED_STATES
from shop_ui import date

PAGE = 10


def legacy_time(value):
    try:
        return int(datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return 0


def find_user(query):
    """معرّف تيليغرام أو اسم مستخدم مسجّل. يرجع صف المستخدم أو None."""
    query = (query or "").strip().lstrip("@")
    if not query or len(query) > 64:
        return None
    rows = db.find_users(query, 0)
    return rows[0] if rows else None


def entries(uid):
    """يرجع (قائمة الحركات من الأحدث، مجموع الحركات المحتسبة)."""
    items = []
    with db.transaction() as conn:
        for row in conn.execute("SELECT * FROM wallet_topups WHERE user_id=?", (uid,)):
            credit = Decimal(row["credit"])
            at = row["reviewed"] or row["submitted"]
            ref = f"شحن #{row['id']} · {row['method']} · {row['reference']}"
            if row["state"] == "approved":
                items.append((at, "➕ شحن مقبول", credit, ref))
            elif row["state"] == "pending":
                items.append((at, "⏳ شحن قيد المراجعة (غير محتسب)", None, ref))
            else:
                items.append((at, "✖️ شحن مرفوض", None, ref))
        for row in conn.execute("SELECT * FROM checkout_orders WHERE user_id=? AND wallet_amount IS NOT NULL", (uid,)):
            amount = Decimal(row["wallet_amount"])
            ref = f"طلب #{row['id']} · {escape(row['name'][:40])}"
            legacy = row["token"].startswith("legacy-cv-")
            if row["paid"] and not legacy:
                items.append((row["paid"], "➖ خصم شراء", -amount, ref))
            if row["refunded"]:
                items.append((row["refunded"], "↩️ استرداد", amount, ref))
        for row in conn.execute("SELECT * FROM checkout_events WHERE action='referral_reward' AND actor=?", (uid,)):
            items.append((row["at"], "🎁 مكافأة إحالة", Decimal(row["new"]), f"طلب #{row['order_id']}"))
        for row in conn.execute("SELECT * FROM checkout_events WHERE action LIKE 'adjust:%' AND detail LIKE ?",
                                (f"user:{uid} %",)):
            try:
                amount = Decimal(row["new"]) - Decimal(row["old"])
            except Exception:
                amount = None
            items.append((row["at"], "🛠 تعديل يدوي", amount, escape(row["detail"].split(" ", 1)[1][:60])))
        for row in conn.execute("SELECT * FROM orders WHERE user_id=?", (uid,)):
            price = Decimal(row["sell_price"] or "0")
            at = legacy_time(row["created_at"])
            ref = f"طلب سابق #{row['id']} · {escape((row['product_name'] or '')[:40])}"
            items.append((at, "➖ خصم (النظام السابق)", -price, ref))
            if row["status"] in FAILED_STATES or (row["status"] == "cancelled"):
                items.append((at, "↩️ استرداد (النظام السابق)", price, ref))
    items.sort(key=lambda item: item[0] or 0, reverse=True)
    total = sum((amount for _, _, amount, _ in items if amount is not None), Decimal("0"))
    return items, total


def show(panel, bot, chat, msg, uid, page=0):
    user = db.admin_user_stats(uid)
    keys = panel.menu()
    if user is None:
        panel.screen(bot, chat, msg, "العميل غير موجود.", panel.menu(
            panel.button("🔎 بحث عن عميل", "ask|stmt_search"), panel.button("⬅️ الإحصائيات والمالية", "hub|finance")))
        return
    account = user[0]
    items, total = entries(uid)
    page = max(0, min(page, max(0, (len(items) - 1) // PAGE)))
    balance = Decimal(account["balance"])
    username = f"@{escape(account['username'])}" if account["username"] else "—"
    text = (f"🧾 <b>كشف حساب العميل</b>\n🆔 <code>{uid}</code> · {username}\n"
            f"💳 الرصيد الحالي: <b>{balance:.2f} USD</b>\n"
            f"عدد الحركات: {len(items)} · صفحة {page + 1}\n")
    if not items:
        text += "\nلا توجد حركات مسجّلة لهذا العميل."
    for at, kind, amount, ref in items[page * PAGE:(page + 1) * PAGE]:
        sign = f"{amount:+.2f} USD" if amount is not None else "—"
        text += f"\n{date(at)}\n  {kind} · <b>{sign}</b>\n  {ref}"
    difference = balance - total
    if abs(difference) >= Decimal("0.01"):
        text += (f"\n\n⚠️ مجموع الحركات المحتسبة {total:.2f} USD والرصيد الحالي {balance:.2f} USD (فرق {difference:+.2f}). "
                 "قد يعود الفرق إلى بيانات سابقة غير مسجّلة بمعرّف العميل أو إلى استرداد جزئي قديم.")
    else:
        text += "\n\n✅ مجموع الحركات المحتسبة يطابق الرصيد الحالي."
    text += ("\n\nحدود البيانات: تعديلات الرصيد اليدوية قبل هذا التحديث وتواريخ الاستردادات القديمة غير متوفرة، "
             "ولا تُعرض مشتريات Stars لأنها لا تمس المحفظة.")
    panel.add_pages(keys, page, len(items) > (page + 1) * PAGE, f"st|{uid}")
    keys.row(panel.button("🔎 عميل آخر", "ask|stmt_search"), panel.button("👤 بطاقة العميل", f"user|{uid}"))
    keys.row(panel.button("🔄 تحديث", f"st|{uid}|{page}"), panel.button("⬅️ الإحصائيات والمالية", "hub|finance"))
    panel.screen(bot, chat, msg, text, keys)

