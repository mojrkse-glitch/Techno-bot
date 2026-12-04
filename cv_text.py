"""تشكيل العربية وترتيب الاتجاه (bidi) لمولّد PDF بلا مكتبات إضافية.

لماذا: reportlab لا يشكّل الحروف العربية ولا يرتّب النص ثنائي الاتجاه. نبني جداول أشكال الحروف من قاعدة بيانات
Unicode نفسها (unicodedata) ونطبّق نسخة مبسّطة من UAX#9 (بلا تضمينات صريحة) تكفي لنصوص السير الذاتية:
عربي + لاتيني + أرقام + علامات ترقيم.
- العلامات (التشكيل) تُحذف من الرسم لأن reportlab لا يضعها فوق الحرف. النص المنطقي الأصلي يبقى في ActualText.
- الأشكال المتاحة تُفلتر بحسب ما يملكه الخط فعلاً (available)، فإن غابت صيغة نستعمل الحرف الأساسي.
"""
import unicodedata

_FORMS = {}       # حرف أساسي -> {isolated, final, initial, medial}
_LAMALEF = {}     # ألف -> {isolated, final}
LAM = "\u0644"
TATWEEL = "\u0640"


def _build():
    for cp in (*range(0xFB50, 0xFDFF), *range(0xFE70, 0xFEFD)):
        decomposition = unicodedata.decomposition(chr(cp))
        if not decomposition.startswith("<"):
            continue
        tag, *rest = decomposition.split()
        tag = tag.strip("<>")
        if tag not in {"isolated", "final", "initial", "medial"}:
            continue
        if len(rest) == 1:
            _FORMS.setdefault(chr(int(rest[0], 16)), {})[tag] = chr(cp)
        elif len(rest) == 2 and rest[0] == "0644":
            _LAMALEF.setdefault(chr(int(rest[1], 16)), {})[tag] = chr(cp)


_build()


def _is_mark(ch):
    return unicodedata.category(ch) == "Mn"


def _dual(ch):
    forms = _FORMS.get(ch)
    return ch == TATWEEL or bool(forms and "initial" in forms and "medial" in forms)


def _right(ch):
    forms = _FORMS.get(ch)
    return bool(forms and "final" in forms and "initial" not in forms)


def shape(text, available=None):
    """يحوّل نصاً عربياً منطقياً إلى أشكال العرض (ما يزال بترتيب منطقي). المحارف غير العربية كما هي."""
    chars = [c for c in text if not _is_mark(c) or c in "\u0640"]
    out = []
    ok = (lambda c: True) if available is None else (lambda c: ord(c) in available)
    i = 0
    while i < len(chars):
        ch = chars[i]
        prev = chars[i - 1] if i else ""
        joins_prev = bool(prev) and _dual(prev)
        if ch == LAM and i + 1 < len(chars) and chars[i + 1] in _LAMALEF:
            forms = _LAMALEF[chars[i + 1]]
            pick = forms.get("final") if joins_prev else forms.get("isolated")
            if pick and ok(pick):
                out.append(pick)
                i += 2
                continue
        forms = _FORMS.get(ch)
        if not forms and ch != TATWEEL:
            out.append(ch)
            i += 1
            continue
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        joins_prev = joins_prev and "final" in (forms or {})
        joins_next = _dual(ch) and bool(nxt) and (_dual(nxt) or _right(nxt))
        form = "medial" if joins_prev and joins_next else "final" if joins_prev else "initial" if joins_next else "isolated"
        pick = (forms or {}).get(form) or (forms or {}).get("isolated")
        out.append(pick if pick and ok(pick) else ch)
        i += 1
    return "".join(out)


# ───────── bidi مبسّط ─────────
_MIRROR = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "<": ">", ">": "<", "«": "»", "»": "«"}


def _types(text):
    types = []
    for ch in text:
        t = unicodedata.bidirectional(ch)
        types.append("BN" if t in {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI", "BN"} else t)
    return types


def reorder(text, rtl):
    """يرجع (النص بالترتيب البصري من اليسار لليمين، قائمة المستويات). rtl هو اتجاه الفقرة الأساسي."""
    if not text:
        return "", []
    base = 1 if rtl else 0
    sos = "R" if rtl else "L"
    t = _types(text)
    n = len(t)
    # W1
    for i in range(n):
        if t[i] == "NSM":
            t[i] = t[i - 1] if i else sos
    # W2, W3
    last = sos
    for i in range(n):
        if t[i] in {"L", "R", "AL"}:
            last = t[i]
        elif t[i] == "EN" and last == "AL":
            t[i] = "AN"
    t = ["R" if x == "AL" else x for x in t]
    # W4
    for i in range(1, n - 1):
        if t[i] == "ES" and t[i - 1] == "EN" and t[i + 1] == "EN":
            t[i] = "EN"
        elif t[i] == "CS" and t[i - 1] == t[i + 1] and t[i - 1] in {"EN", "AN"}:
            t[i] = t[i - 1]
    # W5
    i = 0
    while i < n:
        if t[i] == "ET":
            j = i
            while j < n and t[j] == "ET":
                j += 1
            if (i > 0 and t[i - 1] == "EN") or (j < n and t[j] == "EN"):
                for k in range(i, j):
                    t[k] = "EN"
            i = j
        else:
            i += 1
    # W6, W7
    t = ["ON" if x in {"ES", "ET", "CS"} else x for x in t]
    last = sos
    for i in range(n):
        if t[i] in {"L", "R"}:
            last = t[i]
        elif t[i] == "EN" and last == "L":
            t[i] = "L"
    # N1, N2
    neutral = {"B", "S", "WS", "ON", "BN"}
    strong = lambda x: "R" if x in {"R", "EN", "AN"} else "L"
    i = 0
    while i < n:
        if t[i] in neutral:
            j = i
            while j < n and t[j] in neutral:
                j += 1
            before = strong(t[i - 1]) if i else sos
            after = strong(t[j]) if j < n else sos
            resolved = before if before == after else ("R" if base else "L")
            for k in range(i, j):
                t[k] = resolved
            i = j
        else:
            i += 1
    # I1, I2
    levels = []
    for x in t:
        if base == 0:
            levels.append(0 if x == "L" else 1 if x == "R" else 2)
        else:
            levels.append(2 if x in {"L", "EN", "AN"} else 1)
    chars = [(_MIRROR.get(c, c) if levels[i] % 2 else c) for i, c in enumerate(text)]
    # L2
    order = list(range(n))
    top = max(levels) if levels else 0
    low = min((l for l in levels if l % 2), default=top + 1)
    for level in range(top, low - 1, -1):
        i = 0
        while i < n:
            if levels[order[i]] >= level:
                j = i
                while j < n and levels[order[j]] >= level:
                    j += 1
                order[i:j] = reversed(order[i:j])
                i = j
            else:
                i += 1
    reorder.last_order = order
    return "".join(chars[k] for k in order), [levels[k] for k in order]


def isolate_numbers(text):
    """علامة + قبل رقم تبقى لاصقة به داخل نص عربي: نضع LRM قبلها (وهي تُحذف عند الرسم)."""
    import re
    return re.sub(r"(?<![\w\u200e])\+(?=\d)", "\u200e+", text)


def visual(text, rtl, available=None):
    """النص المنطقي -> سلسلة جاهزة للرسم من اليسار لليمين."""
    return reorder(shape(isolate_numbers(text), available), rtl)[0].replace("\u200e", "").replace("\u200f", "")


def layout(text, rtl, available=None):
    """يرجع (نص بصري، order) حيث order[i] هو موضع المحرف البصري i في النص المنطقي بعد التشكيل. علامات LRM/RLM تُحذف."""
    shaped = shape(isolate_numbers(text), available)
    visual_text, _ = reorder(shaped, rtl)
    order = reorder.last_order
    keep = [(ch, order[i]) for i, ch in enumerate(visual_text) if ch not in "\u200e\u200f"]
    return "".join(c for c, _ in keep), [o for _, o in keep]
