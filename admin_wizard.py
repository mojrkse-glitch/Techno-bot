"""معالجات الأدمن: «إدارة حملة» و«إنشاء كوبون» بسؤال واحد في كل خطوة.

- الحالة في جلسة الأدمن (view["wiz"]) فتبقى المدخلات عند «السابق» أو تصحيح خطأ.
- كل خطوة فيها «السابق» و«إلغاء»، والخطوات الاختيارية فيها «تخطي».
- التنفيذ مرة واحدة: رمز التأكيد يُستهلك من الجلسة، وقاعدة البيانات نفسها تمنع التكرار
  (مفتاح confirmation للحملة، والمفتاح الأساسي لرمز الكوبون).
"""
import re
import secrets
import sqlite3
import time
import unicodedata
from decimal import Decimal, InvalidOperation
from html import escape
from urllib.parse import urlsplit

from telebot import types

import api
import broadcast
import commerce_db as store
import database as db
import wallet

AUDIENCES = (("الجميع", "all"), ("من اشتروا", "buyers"), ("أصحاب رصيد", "balance"), ("العربية", "ar"),
             ("English", "en"), ("हिन्दी", "hi"), ("Tiếng Việt", "vi"), ("Français", "fr"))
CATEGORIES = (("كل المنتجات", "*"), ("ألعاب", "games"), ("ذكاء اصطناعي", "ai"), ("تصميم", "design"),
              ("بث", "streaming"), ("أخرى", "other"))
TITLES = {"coupon": "🎟 إنشاء كوبون", "campaign": "📣 إدارة حملة", "method": "💳 إضافة وسيلة شحن"}
DELAYS = (("الآن", 0), ("بعد ساعة", 3600), ("بعد 6 ساعات", 21600), ("غداً", 86400))


def store_button():
    return types.InlineKeyboardButton("🛠 إدارة المتجر", callback_data="op|home")


def digits(raw):
    return unicodedata.normalize("NFKC", raw.strip()).replace("٫", ".").replace(",", ".")


def money(raw, low, high):
    try:
        value = Decimal(digits(raw))
    except InvalidOperation:
        raise ValueError("أدخل رقماً صحيحاً.")
    if not value.is_finite() or not low <= value <= high or value != value.quantize(Decimal("0.01")):
        raise ValueError(f"أدخل قيمة بين {low} و{high} بحد أقصى منزلتين عشريتين.")
    return str(value)


def whole(raw, low, high):
    value = digits(raw)
    if not re.fullmatch(r"\d{1,9}", value) or not low <= int(value) <= high:
        raise ValueError(f"أدخل عدداً صحيحاً بين {low} و{high}.")
    return int(value)


# ───────────────────────── خطوات الكوبون ─────────────────────────

def v_code(raw, data):
    code = raw.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{1,32}", code):
        raise ValueError("الرمز أحرف إنجليزية وأرقام و _ و - فقط، حتى 32 خانة.")
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM coupons WHERE code=?", (code,)).fetchone():
            raise ValueError("هذا الرمز موجود مسبقاً. اختر رمزاً آخر.")
    return code


def v_value(raw, data):
    if data.get("kind") == "percent":
        return money(raw, Decimal("0.01"), Decimal("100"))
    return money(raw, Decimal("0.01"), Decimal("1000000"))


def v_scope(raw, data):
    pid = raw.strip()
    known = {p["id"] for p in api.get_products("ar", include_unavailable=True)}
    if pid not in known:
        raise ValueError("معرّف المنتج غير موجود في الكتالوج الحالي. أرسل معرّفاً صحيحاً أو اختر من الأزرار.")
    return pid


def v_per_user(raw, data):
    value = whole(raw, 1, 1000000)
    if value > data["total"]:
        raise ValueError("حد كل عميل لا يتجاوز الحد الإجمالي.")
    return value


COUPON = (
    {"key": "code", "prompt": "أرسل رمز الكوبون (أحرف إنجليزية وأرقام)، مثل SAVE10.", "text": v_code},
    {"key": "kind", "prompt": "اختر نوع الخصم.", "options": (("نسبة مئوية %", "percent"), ("مبلغ ثابت بالدولار", "fixed_usd"))},
    {"key": "value", "prompt": "أرسل قيمة الخصم (نسبة من 0.01 إلى 100، أو مبلغ بالدولار).", "text": v_value},
    {"key": "scope", "prompt": "اختر المنتجات المشمولة، أو أرسل معرّف منتج محدد.", "options": CATEGORIES, "text": v_scope},
    {"key": "days", "prompt": "مدة الصلاحية بالأيام. اختر أو أرسل رقماً من 1 إلى 3650.",
     "options": (("7", 7), ("30", 30), ("90", 90), ("365", 365)), "text": lambda raw, d: whole(raw, 1, 3650)},
    {"key": "total", "prompt": "حد الاستخدام الإجمالي. اختر أو أرسل رقماً.",
     "options": (("10", 10), ("50", 50), ("100", 100), ("1000", 1000)), "text": lambda raw, d: whole(raw, 1, 1000000)},
    {"key": "per_user", "prompt": "حد الاستخدام لكل عميل.",
     "options": (("1", 1), ("2", 2), ("5", 5)), "text": v_per_user},
)

# ───────────────────────── خطوات الحملة ─────────────────────────


def v_title(raw, data):
    value = raw.strip()
    if not 2 <= len(value) <= 60:
        raise ValueError("اسم الحملة من 2 إلى 60 حرفاً.")
    return value


def v_message(raw, data):
    value = raw.strip()
    if not 1 <= len(value) <= 900:
        raise ValueError("نص الرسالة من 1 إلى 900 حرف.")
    return value


def v_link(raw, data):
    value = raw.strip()
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or len(value) > 300:
        raise ValueError("أرسل رابطاً يبدأ بـ https، أو اضغط تخطي.")
    return value


CAMPAIGN = (
    {"key": "title", "prompt": "أرسل اسم الحملة أو هدفها (للإدارة فقط، لا يصل للعملاء).", "text": v_title},
    {"key": "audience", "prompt": "اختر الجمهور.", "options": AUDIENCES},
    {"key": "message", "prompt": "أرسل نص الرسالة التي ستصل للعملاء.", "text": v_message},
    {"key": "photo", "prompt": "أرسل صورة للحملة، أو اضغط تخطي.", "media": True, "optional": True},
    {"key": "link", "prompt": "أرسل رابط الزر (https)، أو اضغط تخطي.", "text": v_link, "optional": True},
    {"key": "delay", "prompt": "متى تُرسل الحملة؟ (الجدولة بتوقيت الخادم من لحظة التأكيد)", "options": DELAYS},
)


def v_method_name(raw, data, current=None):
    value = " ".join(raw.split())
    if not 2 <= len(value) <= 40:
        raise ValueError("اسم الوسيلة من 2 إلى 40 حرفاً.")
    for item in wallet.methods(include_archived=True):
        if item["key"] != current and item["name"].casefold() == value.casefold():
            raise ValueError("يوجد وسيلة بهذا الاسم. اختر اسماً مختلفاً.")
    return value


def v_destination(raw, data, key=None):
    value = raw.strip()
    pattern = wallet.BUILTIN_DESTINATION.get(key) if key else None
    if pattern:
        if not re.fullmatch(pattern, value):
            raise ValueError("صيغة وجهة الاستلام غير صحيحة لهذه الوسيلة.")
    elif not 3 <= len(value) <= 120 or "\n" in value or any(ord(char) < 32 for char in value):
        raise ValueError("وجهة الاستلام من 3 إلى 120 حرفاً في سطر واحد.")
    return value


def v_instructions(raw, data):
    value = raw.strip()
    if not 1 <= len(value) <= 300:
        raise ValueError("التعليمات من 1 إلى 300 حرف، أو اضغط تخطي.")
    return value


METHOD = (
    {"key": "name", "prompt": "أرسل اسم الوسيلة كما سيظهر للعميل، مثل «تحويل بنكي».", "text": v_method_name},
    {"key": "currency", "prompt": "اختر عملة التحويل.", "options": tuple((c, c) for c in wallet.CURRENCIES)},
    {"key": "destination", "prompt": "أرسل رقم أو عنوان الاستلام الذي سيحوّل إليه العميل.", "text": v_destination},
    {"key": "rule", "prompt": "اختر قاعدة التحقق من مرجع التحويل الذي يرسله العميل.",
     "options": tuple((label, key) for key, (_, label) in wallet.RULES.items())},
    {"key": "instructions", "prompt": "أرسل تعليمات التحويل التي تظهر للعميل، أو اضغط تخطي.",
     "text": v_instructions, "optional": True},
)
STEPS = {"coupon": COUPON, "campaign": CAMPAIGN, "method": METHOD}


# ───────────────────────── العرض ─────────────────────────

def label_of(step, value):
    for name, option in step.get("options", ()):
        if option == value:
            return name
    return str(value)


def shown(kind, key, value):
    step = next(item for item in STEPS[kind] if item["key"] == key)
    if value in (None, ""):
        return "—"
    return escape(label_of(step, value))


def summary(wiz):
    data, kind = wiz["data"], wiz["kind"]
    if kind == "coupon":
        unit = "%" if data["kind"] == "percent" else " USD"
        scope = "كل المنتجات" if data["scope"] == "*" else escape(data["scope"])
        return (f"الرمز: <code>{escape(data['code'])}</code>\nالخصم: <b>{data['value']}{unit}</b>\n"
                f"المنتجات: {scope}\nالصلاحية: {data['days']} يوماً من التفعيل\n"
                f"الاستخدام: {data['total']} إجمالاً · {data['per_user']} لكل عميل")
    if kind == "method":
        return (f"الاسم: <b>{escape(data['name'])}</b>\nالعملة: {data['currency']}\n"
                f"الوجهة: <code>{escape(data['destination'])}</code>\nالتحقق: {shown(kind, 'rule', data['rule'])}\n"
                f"التعليمات: {escape(data['instructions']) if data.get('instructions') else 'بدون'}\n\n"
                "تظهر الوسيلة للعملاء فور التفعيل.")
    count = broadcast.audience_count(data["audience"])
    delay = next(name for name, seconds in DELAYS if seconds == data["delay"])
    return (f"الاسم: {escape(data['title'])}\nالجمهور: {shown(kind, 'audience', data['audience'])} · <b>{count}</b> عميل\n"
            f"الإرسال: {delay}\nالصورة: {'نعم' if data.get('photo') else 'بدون'} · الرابط: "
            f"{escape(data['link']) if data.get('link') else 'بدون'}\n\n<blockquote>{escape(data['message'])}</blockquote>")


def render(panel, bot, chat, msg, view):
    wiz = view["wiz"]
    steps = STEPS[wiz["kind"]]
    i = wiz["i"]
    keys = None
    if i >= len(steps):
        view.pop("action", None)
        verb = {"coupon": "✅ فعّل الكوبون", "method": "✅ أضف الوسيلة"}.get(wiz["kind"]) or (
            "📣 أرسل الحملة" if not wiz["data"]["delay"] else "⏰ جدولة الحملة")
        keys = panel.grid(panel.button(verb, f"wz|go|{wiz['nonce']}"), wide=())
        keys.row(panel.button("⬅️ السابق", "wz|back"), panel.button("✖️ إلغاء", "wz|cancel"))
        panel.screen(bot, chat, msg, f"{TITLES[wiz['kind']]} · <b>المعاينة النهائية</b>\n\n{summary(wiz)}\n\n"
                     "راجع البيانات ثم اضغط الزر. لن يُنفَّذ شيء قبل ذلك.", keys)
        return
    step = steps[i]
    text = f"{TITLES[wiz['kind']]} · الخطوة {i + 1} من {len(steps)}\n\n{step['prompt']}"
    if step["key"] in wiz["data"]:
        text += f"\n\nالقيمة الحالية: <b>{shown(wiz['kind'], step['key'], wiz['data'][step['key']])}</b>"
    options = [panel.button(name, f"wz|pick|{n}") for n, (name, _) in enumerate(step.get("options", ()))]
    keys = panel.grid(*options)
    extra = []
    if step["key"] in wiz["data"]:
        extra.append(panel.button("✅ إبقاء القيمة الحالية", "wz|keep"))
    if step.get("optional"):
        extra.append(panel.button("⏭ تخطي", "wz|skip"))
    if extra:
        keys.row(*extra)
    keys.row(panel.button("⬅️ السابق", "wz|back"), panel.button("✖️ إلغاء", "wz|cancel"))
    if step.get("text") or step.get("media"):
        view["action"] = "wizard"
    else:
        view.pop("action", None)
    panel.screen(bot, chat, msg, text, keys)


def start(panel, bot, chat, msg, view, kind):
    view["wiz"] = {"kind": kind, "i": 0, "data": {}, "nonce": secrets.token_hex(8)}
    render(panel, bot, chat, msg, view)


def advance(view, value):
    wiz = view["wiz"]
    step = STEPS[wiz["kind"]][wiz["i"]]
    wiz["data"][step["key"]] = value
    if step["key"] == "total" and wiz["data"].get("per_user", 0) > value:
        wiz["data"].pop("per_user")  # تغيّر الحد الإجمالي فيُعاد سؤال حد العميل
    wiz["i"] += 1


# ───────────────────────── التنفيذ ─────────────────────────

def apply_coupon(data, actor):
    expires = int(time.time()) + data["days"] * 86400
    try:
        with db.transaction(write=True) as conn:
            conn.execute("INSERT INTO coupons VALUES(?,?,?,?,?,?,?,?,?)",
                         (data["code"], data["kind"], data["value"], "0", None, expires, data["total"],
                          data["per_user"], "" if data["scope"] == "*" else data["scope"]))
            store.audit(conn, "coupon_create", actor, detail=data["code"])
    except sqlite3.IntegrityError:
        return "exists"
    return "ok"


def apply_campaign(data, actor, nonce):
    send_at = int(time.time()) + data["delay"] if data["delay"] else None
    return broadcast.create(actor, data["message"], data.get("photo") or "", data.get("link") or "",
                            data["audience"], nonce, title=data["title"], send_at=send_at)


def apply_method(data, actor, nonce):
    key = "m_" + nonce[:12]
    now = int(time.time())
    try:
        with db.transaction(write=True) as conn:
            conn.execute("INSERT INTO payment_methods(key,name,currency,destination,rule,instructions,state,created,updated)"
                         " VALUES(?,?,?,?,?,?,'active',?,?)",
                         (key, data["name"], data["currency"], data["destination"], data["rule"],
                          data.get("instructions") or "", now, now))
            store.audit(conn, "method_add", actor, detail=key, new=data["name"])
    except sqlite3.IntegrityError:
        return "exists", key
    return "ok", key


def finish(panel, bot, chat, msg, view, actor):
    wiz = view.pop("wiz")  # يُستهلك هنا: أي ضغطة ثانية ترى أن المعالج انتهى
    view.pop("action", None)
    back = panel.grid(store_button(), wide=())
    if wiz["kind"] == "coupon":
        result = apply_coupon(wiz["data"], actor)
        text = (f"✅ فُعّل الكوبون <code>{escape(wiz['data']['code'])}</code>." if result == "ok" else
                "ℹ️ هذا الكوبون موجود مسبقاً ولم يُنشأ مرة ثانية.")
    elif wiz["kind"] == "method":
        result, key = apply_method(wiz["data"], actor, wiz["nonce"])
        text = "✅ أُضيفت وسيلة الشحن وصارت متاحة للعملاء." if result == "ok" else "ℹ️ الوسيلة مضافة مسبقاً ولم تتكرر."
        back = panel.grid(panel.button("💳 وسائل الشحن", "pm|list"), wide=())
    else:
        campaign = apply_campaign(wiz["data"], actor, wiz["nonce"])
        when = "ستُرسل الآن تدريجياً." if not wiz["data"]["delay"] else "جُدولت وستُرسل في موعدها."
        text = f"✅ سُجّلت الحملة #{campaign}. {when} سيصلك ملخص النتيجة عند اكتمالها."
    panel.screen(bot, chat, msg, text, back)


def callback(panel, bot, call, view, args):
    uid, chat, msg = call.from_user.id, call.message.chat.id, call.message.message_id
    action = args[0] if args else ""
    if action == "start" and len(args) > 1 and args[1] in STEPS:
        start(panel, bot, chat, msg, view, args[1])
        return
    wiz = view.get("wiz")
    if not wiz:
        panel.screen(bot, chat, msg, "هذا الزر قديم أو اكتمل المعالج مسبقاً. لم يُنفَّذ شيء جديد.",
                     panel.grid(store_button(), wide=()))
        return
    steps = STEPS[wiz["kind"]]
    if action == "cancel":
        view.pop("wiz", None)
        view.pop("action", None)
        panel.screen(bot, chat, msg, "تم إلغاء المعالج ولم يُحفظ شيء.",
                     panel.grid(store_button(), wide=()))
    elif action == "back":
        if wiz["i"] == 0:
            view.pop("wiz", None)
            view.pop("action", None)
            panel.screen(bot, chat, msg, "رجعت إلى بداية المعالج. لم يُحفظ شيء.",
                         panel.grid(store_button(), wide=()))
            return
        wiz["i"] -= 1
        render(panel, bot, chat, msg, view)
    elif action == "go":
        if wiz["i"] < len(steps) or len(args) < 2 or args[1] != wiz["nonce"]:
            render(panel, bot, chat, msg, view)
            return
        finish(panel, bot, chat, msg, view, uid)
    elif wiz["i"] >= len(steps):
        render(panel, bot, chat, msg, view)
    elif action == "pick":
        options = steps[wiz["i"]].get("options", ())
        index = int(args[1])
        if not 0 <= index < len(options):
            raise IndexError
        advance(view, options[index][1])
        render(panel, bot, chat, msg, view)
    elif action == "keep" and steps[wiz["i"]]["key"] in wiz["data"]:
        wiz["i"] += 1
        render(panel, bot, chat, msg, view)
    elif action == "skip" and steps[wiz["i"]].get("optional"):
        wiz["data"][steps[wiz["i"]]["key"]] = ""
        wiz["i"] += 1
        render(panel, bot, chat, msg, view)
    else:
        render(panel, bot, chat, msg, view)


def handle_text(panel, bot, message, view):
    wiz = view.get("wiz")
    chat = message.chat.id
    if not wiz or wiz["i"] >= len(STEPS[wiz["kind"]]):
        view.pop("action", None)
        return
    step = STEPS[wiz["kind"]][wiz["i"]]
    if step.get("media"):
        photos = getattr(message, "photo", None)
        if not photos:
            bot.send_message(chat, "أرسل صورة، أو اضغط تخطي من الشاشة السابقة.")
            return
        advance(view, photos[-1].file_id)
    else:
        raw = (getattr(message, "text", None) or "").strip()
        if not raw or not step.get("text"):
            bot.send_message(chat, "اختر من الأزرار الظاهرة في الشاشة السابقة.")
            return
        try:
            value = step["text"](raw, wiz["data"])
        except ValueError as exc:
            # يبقى السؤال نفسه وتُحفظ المدخلات السابقة
            bot.send_message(chat, f"⚠️ {exc}")
            return
        advance(view, value)
    render(panel, bot, chat, None, view)

