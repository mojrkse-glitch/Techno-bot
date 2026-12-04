"""إدارة وسائل الشحن للأدمن: قائمة، بطاقة، تعديل، تفعيل/إيقاف، حذف أو أرشفة، وإضافة بمعالج.

- الوسائل المدمجة (Syriatel Cash وSham Cash وUSDT BEP20) لا تُحذف من الكود. «حذفها» يعني أرشفتها فلا تظهر للعملاء.
- أي وسيلة عليها طلبات شحن سابقة تُؤرشف ولا تُحذف، فتبقى الطلبات القديمة والمعلّقة قابلة للمراجعة.
- كل طلب شحن يحفظ اسم الوسيلة وقاعدتها ووجهته وقت التحويل، فلا يتغير بالتعديل اللاحق.
"""
import time
from html import escape

from telebot import types

import admin_wizard
import commerce_db as store
import database as db
import wallet

STATE_LABELS = {"active": "🟢 مفعّلة", "disabled": "⏸ موقوفة", "archived": "🗄 مؤرشفة"}
FIELDS = {"name": "الاسم", "destination": "وجهة الاستلام", "instructions": "تعليمات التحويل"}


def list_screen(panel, bot, chat, msg, archived=False):
    items = [m for m in wallet.methods(include_archived=True) if (m["state"] == "archived") == archived]
    keys = panel.menu()
    for item in items:
        icon = {"active": "🟢", "disabled": "⏸", "archived": "🗄"}[item["state"]]
        keys.add(panel.button(f"{icon} {item['name'][:30]} · {item['currency']}", f"pm|card|{item['key']}"))
    keys.row(panel.button("➕ إضافة وسيلة شحن", "wz|start|method"),
             panel.button("🗄 المؤرشفة" if not archived else "💳 النشطة", "pm|arch" if not archived else "pm|list"))
    keys.row(types.InlineKeyboardButton("⬅️ إدارة المتجر", callback_data="op|home"))
    text = "💳 <b>وسائل الشحن</b>" + (" · المؤرشفة" if archived else "")
    text += "\nالاسم والعملة والحالة. افتح الوسيلة للتعديل أو التفعيل أو الحذف."
    if not items:
        text += "\n\nلا توجد وسائل في هذا القسم."
    panel.screen(bot, chat, msg, text, keys)


def card(panel, bot, chat, msg, key, note=""):
    info = wallet.method(key)
    if info is None:
        panel.screen(bot, chat, msg, "الوسيلة غير موجودة.", panel.menu(panel.button("⬅️ الوسائل", "pm|list")))
        return
    total, pending = wallet.topup_count(key)
    rule = wallet.RULES[info["rule"]][1]
    text = (f"💳 <b>{escape(info['name'])}</b>\nالعملة: {info['currency']} · الحالة: {STATE_LABELS[info['state']]}\n"
            f"الوجهة: <code>{escape(info['destination'])}</code>\nالتحقق من المرجع: {rule}\n"
            f"التعليمات: {escape(info['instructions']) if info['instructions'] else 'بدون'}\n"
            f"طلبات الشحن المرتبطة: {total} (قيد المراجعة {pending})"
            + (" · وسيلة مدمجة" if info["builtin"] else ""))
    if note:
        text += f"\n\n{escape(note)}"
    keys = panel.menu()
    if info["state"] == "archived":
        keys.row(panel.button("♻️ استعادة", f"pm|restore|{key}"))
    else:
        keys.row(panel.button("✏️ الاسم", f"pm|edit|{key}|name"), panel.button("✏️ الوجهة", f"pm|edit|{key}|destination"))
        keys.row(panel.button("✏️ التعليمات", f"pm|edit|{key}|instructions"),
                 panel.button("⏸ إيقاف" if info["state"] == "active" else "🟢 تفعيل", f"pm|toggle|{key}"))
        if not info["builtin"]:
            keys.row(panel.button("✏️ قاعدة التحقق", f"pm|edit|{key}|rule"))
            if not total:
                keys.row(panel.button("✏️ العملة", f"pm|edit|{key}|currency"))
        keys.row(panel.button("🗑 حذف" if not total and not info["builtin"] else "🗄 أرشفة", f"pm|del|{key}"))
    keys.row(panel.button("⬅️ الوسائل", "pm|list" if info["state"] != "archived" else "pm|arch"),
             panel.button("🔄 تحديث", f"pm|card|{key}"))
    panel.screen(bot, chat, msg, text, keys)


def save(key, field, value, actor):
    """يحفظ تعديلاً على وسيلة مدمجة (إعدادات) أو مضافة (جدول)، مع السجل."""
    info = wallet.method(key)
    now = int(time.time())
    if info["builtin"]:
        setting = {"name": "name:", "destination": "dest:", "instructions": "instr:"}[field] + key
        store.set_setting(setting, value, actor)
        return
    with db.transaction(write=True) as conn:
        conn.execute(f"UPDATE payment_methods SET {field}=?,updated=? WHERE key=?", (value, now, key))
        store.audit(conn, "method_edit", actor, detail=key, old=str(info.get(field))[:100], new=str(value)[:100])


def set_state(key, state, actor):
    info = wallet.method(key)
    if info["builtin"]:
        if state == "archived":
            store.set_setting("archived:" + key, 1, actor)
        else:
            store.set_setting("archived:" + key, 0, actor)
            store.set_setting("enable:" + key, int(state == "active"), actor)
        return
    with db.transaction(write=True) as conn:
        conn.execute("UPDATE payment_methods SET state=?,updated=? WHERE key=?", (state, int(time.time()), key))
        store.audit(conn, "method_state", actor, detail=key, old=info["state"], new=state)


def remove(key, actor):
    """يحذف وسيلة بلا طلبات، وإلا يؤرشفها. يرجع deleted أو archived."""
    info = wallet.method(key)
    total, _ = wallet.topup_count(key)
    if info["builtin"] or total:
        set_state(key, "archived", actor)
        return "archived"
    with db.transaction(write=True) as conn:
        conn.execute("DELETE FROM payment_methods WHERE key=?", (key,))
        store.audit(conn, "method_delete", actor, detail=key, old=info["name"])
    return "deleted"


def callback(panel, bot, call, view, args):
    uid, chat, msg = call.from_user.id, call.message.chat.id, call.message.message_id
    action = args[0] if args else "list"
    key = args[1] if len(args) > 1 else ""
    if action == "list":
        list_screen(panel, bot, chat, msg)
    elif action == "arch":
        list_screen(panel, bot, chat, msg, archived=True)
    elif action == "card":
        card(panel, bot, chat, msg, key)
    elif not wallet.method(key):
        panel.screen(bot, chat, msg, "هذه الوسيلة لم تعد موجودة (زر قديم).", panel.menu(panel.button("⬅️ الوسائل", "pm|list")))
    elif action == "toggle":
        info = wallet.method(key)
        if info["state"] == "archived":
            card(panel, bot, chat, msg, key, "الوسيلة مؤرشفة. استعدها أولاً.")
            return
        target = "disabled" if info["state"] == "active" else "active"
        set_state(key, target, uid)
        card(panel, bot, chat, msg, key, "تم الإيقاف. لن تظهر للعملاء." if target == "disabled" else "تم التفعيل.")
    elif action == "restore":
        set_state(key, "active", uid)
        card(panel, bot, chat, msg, key, "تمت الاستعادة وصارت مفعّلة.")
    elif action == "del":
        info = wallet.method(key)
        total, pending = wallet.topup_count(key)
        archive = info["builtin"] or total > 0
        text = (f"{'🗄 أرشفة' if archive else '🗑 حذف'} <b>{escape(info['name'])}</b>؟\n")
        text += ("ستختفي من خيارات العملاء، وتبقى طلبات الشحن القديمة والمعلّقة كما سُجّلت وتُراجَع طبيعياً. "
                 "يمكنك استعادتها لاحقاً." if archive else "لا توجد طلبات شحن عليها، فتُحذف نهائياً.")
        if pending:
            text += f"\n⚠️ يوجد {pending} طلب قيد المراجعة، ويبقى قابلاً للقبول أو الرفض."
        keys = panel.grid(panel.button("✅ تأكيد", f"pm|delgo|{key}"), panel.button("⬅️ رجوع", f"pm|card|{key}"))
        panel.screen(bot, chat, msg, text, keys)
    elif action == "delgo":
        result = remove(key, uid)
        panel.screen(bot, chat, msg, "🗑 حُذفت الوسيلة." if result == "deleted" else "🗄 أُرشفت الوسيلة وبقيت طلباتها السابقة.",
                     panel.menu(panel.button("⬅️ الوسائل", "pm|list")))
    elif action == "edit" and len(args) > 2:
        field = args[2]
        info = wallet.method(key)
        total, _ = wallet.topup_count(key)
        if field == "rule" and not info["builtin"]:
            keys = panel.grid(*[panel.button(label, f"pm|setrule|{key}|{rule}") for rule, (_, label) in wallet.RULES.items()])
            keys.row(panel.button("⬅️ رجوع", f"pm|card|{key}"))
            panel.screen(bot, chat, msg, "اختر قاعدة التحقق الجديدة. الطلبات السابقة تحتفظ بقاعدتها وقت التحويل.", keys)
        elif field == "currency" and not info["builtin"] and not total:
            keys = panel.grid(*[panel.button(c, f"pm|setcur|{key}|{c}") for c in wallet.CURRENCIES])
            keys.row(panel.button("⬅️ رجوع", f"pm|card|{key}"))
            panel.screen(bot, chat, msg, "اختر العملة الجديدة.", keys)
        elif field in FIELDS:
            view.update(action="method_input", pm_edit=[key, field])
            hint = {"name": "أرسل الاسم الجديد.", "destination": "أرسل وجهة الاستلام الجديدة.",
                    "instructions": "أرسل التعليمات الجديدة (يظهر للعميل)."}[field]
            panel.screen(bot, chat, msg, hint, panel.menu(panel.button("⬅️ إلغاء", f"pm|card|{key}")))
        else:
            card(panel, bot, chat, msg, key, "هذا الحقل غير قابل للتعديل لهذه الوسيلة.")
    elif action == "setrule" and len(args) > 2 and args[2] in wallet.RULES and not wallet.method(key)["builtin"]:
        save(key, "rule", args[2], uid)
        card(panel, bot, chat, msg, key, "تم حفظ قاعدة التحقق.")
    elif action == "setcur" and len(args) > 2 and args[2] in wallet.CURRENCIES and not wallet.topup_count(key)[0]:
        save(key, "currency", args[2], uid)
        card(panel, bot, chat, msg, key, "تم حفظ العملة.")
    else:
        card(panel, bot, chat, msg, key, "تعذّر تنفيذ الإجراء. افتح الوسيلة من جديد.")


def handle_text(panel, bot, message, view):
    chat, uid = message.chat.id, message.from_user.id
    edit = view.get("pm_edit")
    raw = (message.text or "").strip()
    if not edit or not raw:
        bot.send_message(chat, "أرسل القيمة كنص.")
        return
    key, field = edit
    info = wallet.method(key)
    if info is None:
        view.pop("action", None)
        view.pop("pm_edit", None)
        return
    try:
        if field == "name":
            value = admin_wizard.v_method_name(raw, {}, current=key)
        elif field == "destination":
            value = admin_wizard.v_destination(raw, {}, key if info["builtin"] else None)
        else:
            value = admin_wizard.v_instructions(raw, {})
    except ValueError as exc:
        bot.send_message(chat, f"⚠️ {exc}")
        return
    view.pop("action", None)
    view.pop("pm_edit", None)
    save(key, field, value, uid)
    card(panel, bot, chat, None, key, "تم الحفظ. الطلبات المعلّقة تحتفظ ببيانات التحويل كما سُجّلت.")

