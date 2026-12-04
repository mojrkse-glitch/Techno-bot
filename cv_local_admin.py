"""شاشات الأدمن لمسار CV 3.0 (التوليد المحلي وتسليم الملفين) وإعداداته."""
import resource
import time
from html import escape

import cv_outputs
import cv_pipeline
import cv_rules
import cv_settings
import commerce_db as store

FORMAT_NAMES = {"pdf": "PDF", "docx": "Word"}
STATE_NAMES = {"pending": "بانتظار الإرسال", "sending": "قيد الإرسال", "sent": "أُرسل", "uncertain": "غير مؤكد", "failed": "رفض مؤكد"}


def dependencies():
    """حالة الاعتماديات بلا أسرار: تُعرض للأدمن لمعرفة سبب عدم جاهزية المسار."""
    items = []
    try:
        import reportlab
        items.append(("reportlab", True, reportlab.Version))
    except ImportError:
        items.append(("reportlab", False, "غير مثبتة: أضفها إلى requirements.txt"))
    from cv_render import FONT_DIR
    items.append(("الخط", (FONT_DIR / "DejaVuSans.ttf").exists(), "مجلد fonts"))
    import cv_intake
    items.append(("CV_WEBAPP_URL", bool(cv_intake.webapp_url()), "رابط Worker"))
    items.append(("Supabase", not cv_pipeline.missing_settings("ready"), "SUPABASE_URL وSUPABASE_SERVICE_ROLE_KEY"))
    return items


def menu(panel, bot, chat, msg, note=""):
    spec = cv_rules.load_spec()
    gen, auto, mode = cv_settings.generator(), cv_settings.auto_deliver(), cv_settings.mode()
    lines = ["📝 <b>إعدادات السيرة 3.1</b>",
             f"المولّد: <b>{'محلي (PDF + Word)' if gen == 'local' else 'Canva (الحالي)'}</b>",
             f"تسليم الملفين: <b>{'تلقائي' if auto else 'بعد موافقتي'}</b>",
             f"فتح التطبيق: <b>{'ضغطة واحدة (inline)' if mode == 'inline' else 'قديم (لوحة أزرار)'}</b>", ""]
    for name, ok, detail in dependencies():
        lines.append(f"{'✅' if ok else '⚠️'} {name}: {escape(str(detail))}")
    keys = panel.menu()
    keys.row(panel.button("المولّد: محلي" if gen != "local" else "المولّد: Canva", f"cvl_set|cv:generator|{'local' if gen != 'local' else 'canva'}"))
    keys.row(panel.button("التسليم: بعد موافقتي" if auto else "التسليم: تلقائي", f"cvl_set|cv:auto_deliver|{'0' if auto else '1'}"))
    keys.row(panel.button("الفتح: القديم" if mode == "inline" else "الفتح: ضغطة واحدة", f"cvl_set|cv:mode|{'legacy' if mode == 'inline' else 'inline'}"))
    days = cv_settings.retention_days()
    lines.append(f"\nالاحتفاظ بالملفات: {days} يوم" if days else "\nالاحتفاظ بالملفات: بلا حذف تلقائي")
    keys.row(*[panel.button("∞" if d == "0" else d+" يوم", f"cvl_set|cv:retention|{d}") for d in ("0","30","90","180")])
    lines.append("\n<b>القوالب</b>")
    for template in sorted(spec["templates"], key=lambda x: x["order"]):
        on = cv_settings.template_enabled(template["id"], spec)
        lines.append(f"{'🟢' if on else '⏸'} {template['name']['ar']} (v{template['version']})")
        keys.row(panel.button(f"{'إيقاف' if on else 'تفعيل'} · {template['name']['ar']}", f"cvl_set|cvtpl:{template['id']}|{'0' if on else '1'}"))
    keys.row(panel.button("🧪 أرسل لي ملفات تجريبية", "cvl_sample"))
    keys.row(panel.button("⬅️ إدارة المتجر", "adm|home") if False else panel.button("⬅️ اللوحة", "home"))
    if note:
        lines.append("\n" + note)
    panel.screen(bot, chat, msg, "\n".join(lines), keys)


def sample(panel, bot, chat, msg):
    """يولّد ملفين تجريبيين على الاستضافة نفسها ويرسلهما للأدمن مع الزمن والذاكرة، لقياس الموارد الفعلية."""
    import cv_render
    import cv_samples
    started = time.perf_counter()
    try:
        files = cv_render.render_all(cv_samples.arabic_export())
    except cv_render.RenderError as exc:
        menu(panel, bot, chat, msg, f"❌ تعذّر التوليد: {cv_pipeline.RENDER_REASONS.get(exc.code, exc.code)}")
        return
    elapsed = time.perf_counter() - started
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    for fmt in ("pdf", "docx"):
        buffer = __import__("io").BytesIO(files[fmt])
        buffer.name = f"sample.{fmt}"
        bot.send_document(chat, buffer)
    menu(panel, bot, chat, None, f"🧪 التوليد استغرق {elapsed:.2f} ث · ذروة الذاكرة للعملية {peak:.0f} MB")


def callback(panel, bot, call, view, action, args):
    uid, chat, msg = call.from_user.id, call.message.chat.id, call.message.message_id
    if action == "cvl_menu":
        menu(panel, bot, chat, msg)
    elif action == "cvl_set" and len(args) == 2:
        ok = cv_settings.set_value(args[0], args[1], uid)
        menu(panel, bot, chat, msg, "✅ تم الحفظ." if ok else "تعذّر الحفظ (قيمة غير صالحة، أو هذا آخر قالب مفعّل).")
    elif action == "cvl_sample":
        sample(panel, bot, chat, msg)
    elif action in {"cvl_use", "cvl_release", "cvl_get", "cvl_ok", "cvl_re", "cvl_reopen"} and args and args[0].isdigit():
        import ops_console
        oid = int(args[0])
        note = ""
        if action == "cvl_reopen":
            import cv_sync
            note = "تم فتح المسودة مجدداً دون دفع، اطلب من العميل فتح زر النموذج مجدداً." if cv_sync.reopen_rejected(oid, uid) else "تعذر فتح المسودة؛ تحقق من حالة الطلب واتصال Supabase."
        elif action == "cvl_use":
            note = "تحوّل الطلب إلى التوليد المحلي." if cv_pipeline.use_local(oid, uid) else "لا يمكن التحويل الآن (مرحلة قيد العمل أو أُرسل ملف)."
        elif action == "cvl_release":
            note = "سيُرسل الملفان خلال لحظات." if cv_pipeline.release_hold(oid, uid) else "لا توجد ملفات محجوزة لهذا الطلب."
        elif action == "cvl_get" and len(args) == 2 and args[1] in cv_outputs.FORMATS:
            file = cv_outputs.file_for_admin(oid, args[1])
            if file:
                bot.send_document(chat, file)
            return
        elif action in {"cvl_ok", "cvl_re"} and len(args) == 2 and args[1] in cv_outputs.FORMATS:
            if action == "cvl_ok":
                done = cv_outputs.confirm_arrived(oid, args[1], uid)
                note = "سُجّل أن الملف وصل." if done else "الملف ليس في حالة غير مؤكدة."
                if done and cv_pipeline.resume_after_confirm(oid):
                    note += " سيُستكمل ما بقي."
            else:
                note = "سيُعاد إرسال الملف." if cv_outputs.allow_resend(oid, args[1], uid) and cv_pipeline.resume_after_confirm(oid) else "لا يمكن إعادة الإرسال الآن."
        ops_console.card(panel, bot, chat, msg, oid, note)


def card_lines(oid):
    """سطور بطاقة الطلب لحالة الملفين."""
    files = cv_outputs.status(oid)
    if not files:
        return ""
    return "\n📎 الملفان: " + " · ".join(f"{FORMAT_NAMES[f]}: {STATE_NAMES.get(r['state'], r['state'])}" for f, r in files.items())
