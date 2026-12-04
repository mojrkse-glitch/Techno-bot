"""توليد PDF وWord من بيانات CV معتمدة. بلا خدمات مدفوعة ولا Chromium.

- نموذج واحد (build_model) يغذّي الملفين، فيتطابق ترتيب الأقسام ومحتواها بالبناء.
- PDF: reportlab + تشكيل/ترتيب اتجاه داخلي (cv_text) + خط DejaVu مضمَّن. عمود واحد ونص قابل للتحديد،
  وActualText بالنص المنطقي لكل سطر ليُستخرج العربي بترتيبه الصحيح في القارئات التي تدعمه.
- Word: ملف OOXML يُكتب مباشرة بلا اعتماديات (فقرات وعناوين وقوائم حقيقية قابلة للتعديل، bidi للعربية).
- الموارد: تُفتح الخطوط مرة واحدة، ولا ملفات مؤقتة على القرص (كل شيء في الذاكرة).
"""
import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import cv_rules
import cv_text

FONT_DIR = Path(__file__).with_name("fonts")
INK, MUTED, RULE = "#1b1b1b", "#555555", "#c9c9c9"
LABELS = {
    "ar": {"tools": "الأدوات", "page": "صفحة"},
    "en": {"tools": "Tools", "page": "Page"},
}


class RenderError(Exception):
    """كود قصير بلا بيانات شخصية (render_unavailable / template_unknown / bad_export)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ───────────────────────── النموذج المشترك ─────────────────────────

SEPARATORS = {"ar": (" \u200f|\u200f ", " \u200f•\u200f "), "en": (" | ", " • ")}


@dataclass
class Entry:
    title: str
    meta: str = ""                      # الجهة والتواريخ (سطر ثانٍ)
    groups: list = field(default_factory=list)   # [(تسمية أو None, [أسطر])]
    note: str = ""


@dataclass
class Section:
    id: str
    title: str
    kind: str                           # para | tags | entries | lines
    text: str = ""
    items: list = field(default_factory=list)
    entries: list = field(default_factory=list)


@dataclass
class Model:
    lang: str
    template_id: str
    accent: str
    name: str
    job_title: str
    contact: list
    sections: list
    sep: str = " | "
    dot: str = " • "


def _dates(spec, lang, start, end, current):
    present = spec["present"][lang]
    a = cv_rules.format_date(start, lang)
    b = present if current else cv_rules.format_date(end, lang)
    return f"{a} – {b}" if a and b else (a or b)


def _legacy_to_answers(spec, cv):
    """طلب schema_version=1: نبني إجابات تقابل قالب «الخبرة» دون خسارة نصوص التواريخ كما كُتبت."""
    experience = []
    for job in cv["work_experience"]:
        experience.append({"job_title": job["job_title"], "company": job["company"], "start": job["start_date"],
                           "end": job["end_date"], "current": False, "duties": job["responsibilities"], "achievements": []})
    return {
        "personal": {**cv["personal_info"], "link": ""},
        "summary": {"text": cv["professional_summary"]} if cv["professional_summary"] else None,
        "experience": experience,
        "skills": {"items": cv["skills"]},
        "education": [{"degree": e["degree"], "institution": e["institution"], "status": "completed",
                      "year": e["year_or_status"], "gpa": ""} for e in cv["education"]],
        "languages": [{"language": l["language"], "level": l["level"]} for l in cv["languages"]],
    }


def build_model(export, spec=None):
    """يقبل تصدير v2 (القالب المختار) أو v1 القديم (يُعرض بقالب الخبرة)."""
    spec = spec or cv_rules.load_spec()
    try:
        lang = export["resume_language"]
        if lang not in ("ar", "en"):
            raise KeyError
        if export.get("schema_version") == 2:
            template = cv_rules.find_template(spec, export["template"]["id"])
            answers = export["answers"]
            legacy = False
        else:
            template = cv_rules.find_template(spec, "experience")
            answers = _legacy_to_answers(spec, export["cvData"])
            legacy = True
    except (KeyError, TypeError):
        raise RenderError("bad_export") from None
    if template is None:
        raise RenderError("template_unknown")   # لا نبدّل قالب العميل بصمت
    labels, out_labels = LABELS[lang], spec["output_labels"]
    sep, dot = SEPARATORS[lang]
    p = answers["personal"]
    contact = [x for x in (p.get("phone"), p.get("email"), p.get("location"), p.get("link")) if x]
    sections = []
    for ref in template["sections"]:
        sid, data = ref["id"], answers.get(ref["id"])
        if sid == "personal" or not data:
            continue
        title = spec["sections"][sid]["title"][lang]
        if sid == "summary":
            sections.append(Section(sid, title, "para", text=data["text"]))
        elif sid == "skills":
            if data["items"]:
                sections.append(Section(sid, title, "tags", items=data["items"]))
        elif sid == "experience":
            entries = []
            for e in data:
                groups = []
                if e.get("duties") and e.get("achievements"):
                    groups = [(out_labels["duties"][lang], e["duties"]), (out_labels["achievements"][lang], e["achievements"])]
                else:
                    groups = [(None, [*e.get("duties", []), *e.get("achievements", [])])]
                meta = sep.join(x for x in (e["company"], _dates(spec, lang, e["start"], e["end"], e.get("current"))) if x)
                entries.append(Entry(e["job_title"], meta, [g for g in groups if g[1]]))
            sections.append(Section(sid, title, "entries", entries=entries))
        elif sid == "education":
            entries = []
            for e in data:
                if e["status"] == "expected":
                    when = f"{out_labels['expected'][lang]} {cv_rules.format_date(e['year'], lang)}".strip()
                elif e["status"] == "ongoing":
                    when = out_labels["ongoing"][lang]
                else:
                    when = cv_rules.format_date(e["year"], lang) if e["year"] else ""
                extra = f"{out_labels['gpa'][lang]}: {e['gpa']}" if e.get("gpa") else ""
                meta = sep.join(x for x in (e["institution"], when, extra) if x)
                entries.append(Entry(e["degree"], meta))
            sections.append(Section(sid, title, "entries", entries=entries))
        elif sid == "certifications":
            entries = [Entry(c["name"], sep.join(x for x in (c.get("issuer"), cv_rules.format_date(c["year"], lang) if c.get("year") else "") if x))
                       for c in data]
            sections.append(Section(sid, title, "entries", entries=entries))
        elif sid == "projects":
            entries = []
            for x in data:
                tools = f"{labels['tools']}: {', '.join(x['tools'])}" if x.get("tools") else ""
                meta = sep.join(v for v in (x["role"], tools, x.get("link")) if v)
                entries.append(Entry(x["name"], meta, [(None, x["outcomes"])]))
            sections.append(Section(sid, title, "entries", entries=entries))
        elif sid == "languages":
            levels = cv_rules.LEVEL_LABELS[lang]
            sections.append(Section(sid, title, "tags", items=[f"{l['language']} — {levels.get(l['level'], l['level'])}" for l in data]))
    return Model(lang, template["id"], template["accent"], p["full_name"], p["job_title"], contact, sections, sep, dot)


def file_stem(export):
    name = re.sub(r"[^\w\- ]+", "", export["cvData"]["personal_info"]["full_name"] if "cvData" in export else "", flags=re.U).strip()
    name = re.sub(r"\s+", "_", name)[:40] or f"CV_{export.get('order_id', 'x')}"
    return f"{name}_CV_{export['resume_language'].upper()}"


# ───────────────────────── PDF ─────────────────────────

def _install_unicode_map():
    """خريطة ToUnicode تُرجع أشكال العرض العربية (FExx) إلى الحروف الأساسية.

    بدونها تستخرج القارئات حروفاً من نطاق الأشكال التمثيلية فلا تعرف أنها عربية ولا تعيد ترتيبها منطقياً.
    مع الحروف الأساسية يستخرج poppler النص العربي بترتيبه الصحيح. الدالة الأصلية تبقى للرجوع إن اختلف reportlab.
    """
    import unicodedata
    from reportlab.pdfbase import ttfonts
    original = getattr(ttfonts, "makeToUnicodeCMap", None)
    if original is None or getattr(original, "_techno", False):
        return

    def base(code):
        if 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF:
            text = unicodedata.normalize("NFKC", chr(code))
            # لام-ألف: القارئات تعكس السطر البصري كاملاً فتنقلب «لا» إلى «ال»، فنخزّنها معكوسة لتعود صحيحة.
            return text[::-1] if 0xFEF5 <= code <= 0xFEFC else (text or chr(code))
        return chr(code)

    def make(fontname, subset):
        lines = original(fontname, []).split("\n")
        head = [l for l in lines if not l.startswith(("1 begincodespacerange", "<00>", "0 beginbfchar"))]
        cut = head.index("endcodespacerange") if "endcodespacerange" in head else None
        entries = ["<%02X> <%s>" % (i, "".join("%04X" % u for u in struct_utf16(base(v)))) for i, v in enumerate(subset)]
        body = ["1 begincodespacerange", "<00> <%02X>" % (len(subset) - 1), "endcodespacerange", "%d beginbfchar" % len(subset), *entries, "endbfchar"]
        start = lines.index("/CMapType 2 def") + 1
        end = lines.index("endcmap")
        return "\n".join(lines[:start] + body + lines[end:])

    def struct_utf16(text):
        units = []
        for ch in text:
            c = ord(ch)
            if c > 0xFFFF:
                c -= 0x10000
                units += [0xD800 + (c >> 10), 0xDC00 + (c & 0x3FF)]
            else:
                units.append(c)
        return units

    make._techno = True
    ttfonts.makeToUnicodeCMap = make


def _load_reportlab():
    try:
        from reportlab.lib.colors import HexColor
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen import canvas
    except ImportError:
        raise RenderError("render_unavailable") from None
    try:
        _install_unicode_map()
    except Exception:
        pass     # الاستخراج يتدهور فقط، والرسم سليم
    regular = os.environ.get("CV_FONT_REGULAR") or str(FONT_DIR / "DejaVuSans.ttf")
    bold = os.environ.get("CV_FONT_BOLD") or str(FONT_DIR / "DejaVuSans-Bold.ttf")
    try:
        if "CVSans" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("CVSans", regular))
            pdfmetrics.registerFont(TTFont("CVSans-Bold", bold))
    except Exception:
        raise RenderError("font_unavailable") from None
    return canvas, pdfmetrics, HexColor


class _Layout:
    PAGE_W, PAGE_H = 595.2756, 841.8898
    MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 46, 48, 52

    def __init__(self, model, pdfmetrics):
        self.m, self.pm, self.rtl = model, pdfmetrics, model.lang == "ar"
        self.avail = set(pdfmetrics.getFont("CVSans").face.charToGlyph)
        self.pages, self.y = [[]], self.PAGE_H - self.MARGIN_TOP
        self.left, self.right = self.MARGIN_X, self.PAGE_W - self.MARGIN_X
        self.width = self.right - self.left

    # قياس وتفاف على مستوى النص المنطقي
    def _w(self, text, font, size):
        return self.pm.stringWidth(cv_text.shape(cv_text.isolate_numbers(text), self.avail).replace("\u200e", "").replace("\u200f", ""), font, size)

    def wrap(self, text, font, size, width):
        words, lines, cur = text.split(), [], ""
        space = self._w(" ", font, size)
        for word in words:
            while self._w(word, font, size) > width and len(word) > 1:      # كلمة أطول من السطر: تُقسَّم
                cut = len(word)
                while cut > 1 and self._w(word[:cut], font, size) > width:
                    cut -= 1
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(word[:cut])
                word = word[cut:]
            candidate = f"{cur} {word}" if cur else word
            if cur and self._w(candidate, font, size) > width:
                lines.append(cur)
                cur = word
            else:
                cur = candidate
        if cur:
            lines.append(cur)
        return lines or [""]

    # عناصر الصفحة: كل عنصر سطر واحد بارتفاعه
    def item(self, text, font, size, color, indent=0.0, before=0.0, bullet=False, rule=False, center=False):
        lead = size * 1.38
        return {"text": text, "font": font, "size": size, "color": color, "indent": indent, "before": before,
                "h": lead + before, "bullet": bullet, "rule": rule, "center": center}

    def paragraph(self, text, font="CVSans", size=10, color=INK, indent=0.0, before=0.0, bullet=False):
        marker = 11.0 if bullet else 0.0
        lines = self.wrap(text, font, size, self.width - indent - marker)
        out = []
        for i, line in enumerate(lines):
            out.append(self.item(line, font, size, color, indent, before if i == 0 else 0.0, bullet and i == 0))
            if bullet:
                out[-1]["marker_space"] = marker
        return out

    def emit(self, items, keep=1):
        """يضع العناصر. أول keep عناصر تبقى معاً في الصفحة نفسها (يمنع عنواناً وحيداً آخر الصفحة)."""
        need = sum(i["h"] for i in items[:keep])
        if self.y - need < self.MARGIN_BOTTOM and self.pages[-1]:
            self._new_page()
        for it in items:
            if self.y - it["h"] < self.MARGIN_BOTTOM and self.pages[-1]:
                self._new_page()
            self.y -= it["h"]
            self.pages[-1].append(self._place(it))

    def _new_page(self):
        self.pages.append([])
        self.y = self.PAGE_H - self.MARGIN_TOP

    def _place(self, it):
        baseline = self.y + it["size"] * 0.28
        cmd = {"y": baseline, "font": it["font"], "size": it["size"], "color": it["color"], "rule": it["rule"]}
        if it["rule"]:
            cmd.update(x1=self.left, x2=self.right, y=self.y + it["h"] * 0.35)
            return cmd
        visual, order = cv_text.layout(it["text"], self.rtl, self.avail)
        width = self.pm.stringWidth(visual, it["font"], it["size"])
        marker = it.get("marker_space", 11.0 if it["bullet"] else 0.0)
        if it["center"]:
            x = (self.PAGE_W - width) / 2
        elif self.rtl:
            x = self.right - it["indent"] - (marker if not it["bullet"] else 0) - width
            if it["bullet"]:
                x = self.right - it["indent"] - marker - width
        else:
            x = self.left + it["indent"] + (marker if it["bullet"] or it.get("marker_space") else 0)
        cmd.update(x=x, text=visual, logical=it["text"].replace("\u200e", "").replace("\u200f", ""))
        if it["bullet"]:
            cmd["bullet_x"] = (self.right - it["indent"] - 4) if self.rtl else (self.left + it["indent"])
        return cmd

    def build(self):
        m, accent = self.m, "#" + self.m.accent.lstrip("#")
        name_size = 25 if m.template_id == "experience" else 23
        head = self.paragraph(m.name, "CVSans-Bold", name_size, INK)
        head += self.paragraph(m.job_title, "CVSans", 13, accent, before=2)
        for line in self.wrap(m.sep.join(m.contact), "CVSans", 9.5, self.width) if m.contact else []:
            head.append(self.item(line, "CVSans", 9.5, MUTED))
        head.append(self.item("", "CVSans", 5, accent, rule=True, before=5))
        self.emit(head, keep=len(head))
        for s in m.sections:
            title = [self.item(s.title, "CVSans-Bold", 12.5, accent, before=12), self.item("", "CVSans", 3, accent if m.template_id != "experience" else RULE, rule=True)]
            if s.kind == "para":
                body = self.paragraph(s.text, before=3)
                self.emit(title + body, keep=len(title) + min(2, len(body)))
            elif s.kind == "tags":
                body = self.paragraph(m.dot.join(s.items), before=3)
                self.emit(title + body, keep=len(title) + min(2, len(body)))
            else:
                first = True
                for e in s.entries:
                    items = self.paragraph(e.title, "CVSans-Bold", 11, INK, before=8 if not first else 4)
                    if e.meta:
                        items += self.paragraph(e.meta, "CVSans", 9.5, MUTED)
                    for label, lines in e.groups:
                        if label:
                            items += self.paragraph(label, "CVSans-Bold", 9, accent, indent=0, before=2)
                        for line in lines:
                            items += self.paragraph(line, size=10, bullet=True, indent=6)
                    keep = min(len(items), len(self.paragraph(e.title, "CVSans-Bold", 11, INK)) + (len(self.paragraph(e.meta, "CVSans", 9.5, MUTED)) if e.meta else 0) + 2)
                    self.emit((title if first else []) + items, keep=(len(title) if first else 0) + keep)
                    first = False
        return self.pages


def _hex16(text):
    return "FEFF" + text.encode("utf-16-be").hex().upper()


def render_pdf(export, spec=None):
    model = build_model(export, spec)
    canvas, pdfmetrics, HexColor = _load_reportlab()
    pages = _Layout(model, pdfmetrics).build()
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(_Layout.PAGE_W, _Layout.PAGE_H), pageCompression=1, invariant=1)
    pdf.setTitle(f"{model.name} — CV")
    pdf.setAuthor(model.name)
    pdf.setSubject("Resume")
    pdf.setCreator("Techno Pay")
    total = len(pages)
    rtl = model.lang == "ar"
    for number, page in enumerate(pages, 1):
        for cmd in page:
            if cmd["rule"]:
                pdf.setStrokeColor(HexColor(cmd["color"]))
                pdf.setLineWidth(0.8)
                pdf.line(cmd["x1"], cmd["y"], cmd["x2"], cmd["y"])
                continue
            if not cmd["text"]:
                continue
            pdf.setFillColor(HexColor(cmd["color"]))
            pdf.setFont(cmd["font"], cmd["size"])
            pdf.drawString(cmd["x"], cmd["y"], cmd["text"])
            if "bullet_x" in cmd:
                pdf.drawString(cmd["bullet_x"], cmd["y"], "•")
        if total > 1:
            pdf.setFillColor(HexColor(MUTED))
            pdf.setFont("CVSans", 8)
            label = f"{model.name} · {LABELS[model.lang]['page']} {number}/{total}"
            visual = cv_text.visual(label, rtl, set(pdfmetrics.getFont("CVSans").face.charToGlyph))
            pdf.drawString((_Layout.PAGE_W - pdfmetrics.stringWidth(visual, "CVSans", 8)) / 2, 28, visual)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


# ───────────────────────── DOCX ─────────────────────────

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def _runs(text, size, bold=False, color=None, rtl_lang=False):
    """يقسّم النص إلى مقاطع عربية (rtl) وأخرى لاتينية/أرقام (ltr) كي يتصرف Word بشكل صحيح."""
    parts, cur, cur_rtl = [], "", None
    for ch in text:
        if _ARABIC.match(ch):
            kind = True
        elif ch.isalnum():
            kind = False
        else:
            kind = cur_rtl if cur_rtl is not None else rtl_lang      # المحارف المحايدة تتبع ما قبلها
        if cur and kind != cur_rtl:
            parts.append((cur, cur_rtl))
            cur = ""
        cur += ch
        cur_rtl = kind
    if cur:
        parts.append((cur, cur_rtl))
    xml = ""
    for chunk, is_rtl in parts:
        props = f'<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Arial"/>{"<w:b/><w:bCs/>" if bold else ""}'
        props += f'<w:color w:val="{color}"/>' if color else ""
        props += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
        props += '<w:rtl/>' if is_rtl else ""
        props += f'<w:lang w:val="en-US" w:bidi="ar-SA"/>'
        xml += f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(chunk)}</w:t></w:r>'
    return xml


def _para(text, rtl, size=21, bold=False, color=None, style=None, numbered=False, before=0, after=40, keep_next=False, border=False):
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:keepNext/>" if keep_next else "")
    if numbered:
        ppr += '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
    if border:
        ppr += '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="2" w:color="C9C9C9"/></w:pBdr>'
    ppr += f'<w:spacing w:before="{before}" w:after="{after}"/>'
    ppr += "<w:bidi/>" if rtl else ""
    return f'<w:p><w:pPr>{ppr}</w:pPr>{_runs(text, size, bold, color, rtl)}</w:p>'


def render_docx(export, spec=None):
    model = build_model(export, spec)
    rtl, accent = model.lang == "ar", model.accent.lstrip("#").upper()
    body = [_para(model.name, rtl, 50 if model.template_id == "experience" else 46, True, "1B1B1B", style="Title", after=36),
            _para(model.job_title, rtl, 26, False, accent, after=60)]
    if model.contact:
        body.append(_para(model.sep.join(model.contact), rtl, 19, False, "555555", after=120))
    for s in model.sections:
        body.append(_para(s.title, rtl, 25, True, accent, style="Heading1", before=240, after=80, keep_next=True, border=True))
        if s.kind == "para":
            body.append(_para(s.text, rtl))
        elif s.kind == "tags":
            body.append(_para(model.dot.join(s.items), rtl))
        else:
            for e in s.entries:
                body.append(_para(e.title, rtl, 22, True, style="Heading2", before=130, after=22, keep_next=True))
                if e.meta:
                    body.append(_para(e.meta, rtl, 19, False, "555555", after=30, keep_next=bool(e.groups)))
                for label, lines in e.groups:
                    if label:
                        body.append(_para(label, rtl, 18, True, accent, after=10, keep_next=True))
                    for line in lines:
                        body.append(_para(line, rtl, 20, numbered=True, style="ListParagraph", after=20))
    sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1000" w:right="1000" w:bottom="1000" w:left="1000" '
            'w:header="500" w:footer="500" w:gutter="0"/>' + ("<w:bidi/>" if rtl else "") + '</w:sectPr>')
    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>{"".join(body)}{sect}</w:body></w:document>'
    heading = lambda sid, name, size: (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/>'
                                       f'<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:outlineLvl w:val="{0 if sid == "Heading1" else 1}"/></w:pPr>'
                                       f'<w:rPr><w:b/><w:bCs/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr></w:style>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr>'
              '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Arial" w:eastAsia="Calibri"/><w:sz w:val="21"/><w:szCs w:val="21"/>'
              '<w:lang w:val="en-US" w:bidi="ar-SA"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="40" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/></w:style>'
              + heading("Heading1", "heading 1", 23) + heading("Heading2", "heading 2", 21) +
              '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/></w:style></w:styles>')
    numbering = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {W}><w:abstractNum w:abstractNumId="0">'
                 '<w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/>'
                 '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="260"/></w:pPr></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
    settings = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {W}><w:defaultTabStop w:val="720"/><w:themeFontLang w:val="en-US" w:bidi="ar-SA"/></w:settings>'
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{escape(model.name)} — CV</dc:title><dc:creator>{escape(model.name)}</dc:creator></cp:coreProperties>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
             '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
             '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
             '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
                '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/></Relationships>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", types), ("_rels/.rels", rels), ("word/document.xml", document),
                           ("word/styles.xml", styles), ("word/numbering.xml", numbering), ("word/settings.xml", settings),
                           ("word/_rels/document.xml.rels", doc_rels), ("docProps/core.xml", core)):
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


def render_all(export, spec=None):
    """PDF وWord من نموذج واحد. يرمي RenderError بكود قصير عند الفشل."""
    return {"pdf": render_pdf(export, spec), "docx": render_docx(export, spec), "stem": file_stem(export)}
