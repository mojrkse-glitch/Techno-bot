"""Admin-only review screens for a CV before it is sent to Canva."""
from html import escape

import cv_intake
import cv_pipeline
import ops_console


def field(cv, key):
    if key == "summary":
        return cv, "professional_summary", 800, False, "الملخّص المهني"
    if key == "title":
        return cv["personal_info"], "job_title", 120, True, "المسمّى المستهدف"
    parts = key.split("_")
    if len(parts) not in (2, 3) or not all(part.isascii() and part.isdecimal() for part in parts[1:]):
        raise ValueError("Invalid CV review field")
    index = int(parts[1])
    job = cv["work_experience"][index]
    if parts[0] == "job" and len(parts) == 2:
        return job, "job_title", 100, True, f"مسمّى الخبرة {index + 1}"
    if parts[0] == "duty" and len(parts) == 3:
        duty = int(parts[2])
        return job["responsibilities"], duty, 200, True, f"الخبرة {index + 1} · المهمة {duty + 1}"
    raise ValueError("Invalid CV review field")


def value(target, key):
    if isinstance(target, list) and key == len(target):
        return ""
    return target[key]


def comparison(original, proposed):
    return (f"<b>النص الأصلي</b>\n{escape(original or '—')}\n\n"
            f"<b>المسودة الحالية</b>\n{escape(proposed or '—')}")


def show(panel, bot, chat, msg, oid, review, note=""):
    original, draft, revision = review
    cv = draft["cv"]
    warnings = cv_pipeline.review_warnings(original, cv)
    if draft["missing"]:
        warnings.append("حقول فارغة · " + ", ".join(draft["missing"]))
    text = f"<b>مراجعة السيرة · #{oid}</b>\n"
    if note:
        text += escape(note) + "\n"
    if warnings:
        text += "\n" + "\n".join(escape(warning) for warning in warnings) + "\n"
    text += "\n<b>الملخّص المهني</b>\n"
    text += comparison(original["professional_summary"], cv["professional_summary"])
    menu = panel.menu(
        panel.button("✏️ تعديل الملخّص", f"cvr_field|{oid}|summary"),
        panel.button("المسمّى المستهدف", f"cvr_field|{oid}|title"),
    )
    for index, job in enumerate(cv["work_experience"]):
        menu.add(panel.button(f"الخبرة {index + 1} · {job['company'][:30]}", f"cvr_job|{oid}|{index}"))
    menu.add(panel.button("✅ اعتماد النص وإنشاء PDF", f"cvr_approve|{oid}|{revision}"),
             panel.button("⬅️ بطاقة الطلب", f"opview|{oid}"))
    panel.screen(bot, chat, msg, text, menu)


def callback(panel, bot, call, view, action, args):
    if not args or not args[0].isascii() or not args[0].isdecimal():
        return
    oid = int(args[0])
    chat, msg = call.message.chat.id, call.message.message_id
    if action == "cvr_original":
        cv_pipeline.original_draft(oid)
    review = cv_pipeline.review(oid)
    if not review:
        ops_console.card(panel, bot, chat, msg, oid, "مسودة المراجعة غير متاحة حاليًا.")
        return
    original, draft, revision = review
    cv = draft["cv"]
    if action == "cvr_approve":
        if len(args) == 2 and args[1] == str(revision) and cv_pipeline.approve_review(oid, revision):
            ops_console.card(panel, bot, chat, msg, oid, "تم اعتماد النص وجدولة إنشاء PDF.")
        else:
            show(panel, bot, chat, msg, oid, review, "تغيّرت المسودة. راجع أحدث نسخة قبل اعتمادها.")
    elif action == "cvr_job":
        if len(args) != 2 or args[1] not in {str(i) for i in range(len(cv["work_experience"]))}:
            return
        index = int(args[1])
        job = cv["work_experience"][index]
        menu = panel.menu(panel.button("المسمّى الوظيفي", f"cvr_field|{oid}|job_{index}"))
        count = len(job["responsibilities"])
        for i in range(count):
            menu.add(panel.button(f"مراجعة المهمة {i + 1}", f"cvr_field|{oid}|duty_{index}_{i}"))
        if count < cv_intake.LIMITS["responsibilities"]:
            menu.add(panel.button("➕ إضافة مهمة مؤكّدة", f"cvr_field|{oid}|duty_{index}_{count}"))
        menu.add(panel.button("⬅️ مراجعة النص", f"cvr_show|{oid}"))
        text = (f"<b>{escape(job['company'])}</b>\n{escape(job['job_title'])}\n"
                f"{escape(job['start_date'])} – {escape(job['end_date'])}")
        panel.screen(bot, chat, msg, text, menu)
    elif action == "cvr_field":
        if len(args) != 2:
            return
        key = args[1]
        try:
            old_owner, old_key, *_ = field(original, key)
            owner, name, limit, _, label = field(cv, key)
            current = value(owner, name)
            old = value(old_owner, old_key) if not isinstance(old_owner, list) or old_key < len(old_owner) else ""
        except (ValueError, IndexError):
            return
        view.update(action="cv_review_edit", cv_review_edit=[oid, revision, key])
        back = f"cvr_job|{oid}|{key.split('_')[1]}" if "_" in key else f"cvr_show|{oid}"
        text = f"<b>{label}</b>\n\n{comparison(old, current)}\n\nأرسل النص الجديد، حتى {limit} حرفًا."
        panel.screen(bot, chat, msg, text, panel.menu(panel.button("⬅️ إلغاء التعديل", back)))
    else:
        show(panel, bot, chat, msg, oid, review)


def handle_text(panel, bot, message, view):
    if message.text is None:
        return
    chat = message.chat.id
    oid, revision, key = view["cv_review_edit"]
    review = cv_pipeline.review(oid)
    if not review or review[2] != revision:
        view.pop("action", None)
        view.pop("cv_review_edit", None)
        ops_console.card(panel, bot, chat, None, oid, "تغيّرت المسودة. افتح المراجعة مجددًا.")
        return
    _, draft, _ = review
    owner, name, limit, required, _ = field(draft["cv"], key)
    try:
        edit = cv_intake.text(message.text, key, limit, required)
    except cv_intake.Invalid:
        bot.send_message(chat, f"أرسل سطرًا صالحًا، حتى {limit} حرفًا.")
        return
    if isinstance(owner, list) and name == len(owner):
        owner.append(edit)
    else:
        owner[name] = edit
    if not cv_pipeline.save_review(oid, revision, draft):
        ops_console.card(panel, bot, chat, None, oid, "تغيّرت المسودة. افتح المراجعة مجددًا.")
    else:
        updated = cv_pipeline.review(oid)
        if updated:
            show(panel, bot, chat, None, oid, updated, "تم حفظ التعديل.")
        else:
            ops_console.card(panel, bot, chat, None, oid, "تم حفظ التعديل وتغيّرت مرحلة الطلب.")
    view.pop("action", None)
    view.pop("cv_review_edit", None)
