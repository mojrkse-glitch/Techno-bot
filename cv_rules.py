"""قواعد CV 3.0 في بايثون: نسخة مطابقة لـ cv_spec/cv_core.js وتُختبر بنفس المتجهات (cv_spec/rule_vectors.json).

يستعملها البوت عند استلام التقديم من Supabase (لا يثق بما وصله) وعند قراءة الطلبات القديمة وإسقاطها إلى الصيغة v1.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

SPEC_PATH = Path(__file__).with_name("cv_spec") / "cv_spec.json"
AR_DIGITS = "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
PHONE = re.compile(r"^\+[1-9]\d{6,14}$")
PHONE_LIKE = re.compile(r"\+?\d[\d\s().\-]{6,}\d")
LEVEL_LABELS = {
    "ar": {"native": "اللغة الأم", "excellent": "ممتاز", "very_good": "جيد جداً", "good": "جيد",
           "intermediate": "متوسط", "beginner": "مبتدئ"},
    "en": {"native": "Native", "excellent": "Excellent", "very_good": "Very Good", "good": "Good",
           "intermediate": "Intermediate", "beginner": "Beginner"},
}
_PRECISION = {"year": 1, "month": 2, "day": 3}
_spec_cache = {}


def load_spec():
    """المواصفة المشتركة. تُخزَّن مؤقتاً حسب وقت تعديل الملف."""
    stamp = SPEC_PATH.stat().st_mtime
    if _spec_cache.get("stamp") != stamp:
        _spec_cache.update(stamp=stamp, spec=json.loads(SPEC_PATH.read_text(encoding="utf-8")))
    return _spec_cache["spec"]


def norm_digits(value):
    return "".join(str(AR_DIGITS.index(ch) % 10) if ch in AR_DIGITS else ch for ch in str(value or ""))


def parse_date(raw):
    s = norm_digits(raw).strip()
    year = month = day = None
    if m := re.fullmatch(r"(\d{4})", s):
        year, precision = int(m[1]), "year"
    elif m := re.fullmatch(r"(\d{4})[-/](\d{1,2})", s):
        year, month, precision = int(m[1]), int(m[2]), "month"
    elif m := re.fullmatch(r"(\d{1,2})[-/](\d{4})", s):
        year, month, precision = int(m[2]), int(m[1]), "month"
    elif m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        year, month, day, precision = int(m[1]), int(m[2]), int(m[3]), "day"
    elif m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s):
        year, month, day, precision = int(m[3]), int(m[2]), int(m[1]), "day"
    else:
        return None
    if not 1940 <= year <= 2100 or (month is not None and not 1 <= month <= 12):
        return None
    if day is not None:
        import calendar
        if not 1 <= day <= calendar.monthrange(year, month)[1]:
            return None
    iso = {"year": f"{year}", "month": f"{year}-{month:02d}" if month else "", "day": ""}[precision] if precision != "day" \
        else f"{year}-{month:02d}-{day:02d}"
    return {"y": year, "m": month, "d": day, "p": precision, "iso": iso}


def compare_dates(a, b):
    level = min(_PRECISION[a["p"]], _PRECISION[b["p"]])
    ka = (a["y"], a["m"] if level > 1 else 0, a["d"] if level > 2 else 0)
    kb = (b["y"], b["m"] if level > 1 else 0, b["d"] if level > 2 else 0)
    return (ka > kb) - (ka < kb)


def today_parts(now_iso=None):
    now = datetime.fromisoformat(now_iso.replace("Z", "+00:00")) if now_iso else datetime.now(timezone.utc)
    now = now.astimezone(timezone.utc)
    return {"y": now.year, "m": now.month, "d": now.day, "p": "day"}


def format_date(iso, lang="ar"):
    d = parse_date(iso)
    if not d:
        return str(iso or "")
    if d["p"] == "year":
        return str(d["y"])
    if d["p"] == "month":
        return f"{d['m']:02d}/{d['y']}"
    return f"{d['d']:02d}/{d['m']:02d}/{d['y']}"


def find_template(spec, template_id):
    return next((t for t in spec["templates"] if t["id"] == template_id), None)


def effective_fields(spec, template, section_id):
    base = spec["sections"][section_id]
    ref = next((s for s in template["sections"] if s["id"] == section_id), {})
    over = ref.get("fields", {})
    fields = []
    for field in base["fields"]:
        o = over.get(field["id"], {})
        hidden = o.get("hidden", field.get("hidden_by_default", False))
        if hidden:
            continue
        fields.append({**field, "required": o.get("required", field["required"]),
                       "items": o.get("max_items", field.get("items"))})
    return fields


def section_rule(spec, template, section_id):
    ref = next((s for s in template["sections"] if s["id"] == section_id), {})
    base = spec["sections"][section_id]
    return {"required": bool(ref.get("required")),
            "min": ref.get("min", 1 if ref.get("required") and base["repeat"] else 0),
            "max": ref.get("max", base.get("max", 1))}


def split_lines(value):
    return [line.strip() for line in re.split(r"\r?\n", str(value or "")) if line.strip()]


def normalize_phone(value):
    v = re.sub(r"[\s\-().]", "", norm_digits(value))
    return "+" + v[2:] if v.startswith("00") else v


def looks_like_phone(value):
    digits = re.sub(r"\D", "", norm_digits(value))
    return len(digits) >= 7 and (bool(PHONE_LIKE.search(norm_digits(value))) or len(digits) >= 9)


def validate_answers(spec, template_id, lang, answers, now_iso=None):
    """يرجع {ok, errors:[{field,code,severity}], clean, unused}. الرسائل نصية تُبنى في الواجهة من code."""
    template = find_template(spec, template_id)
    if not template:
        return {"ok": False, "errors": [{"field": "template", "code": "option_invalid", "severity": "block"}],
                "clean": {}, "unused": []}
    now = today_parts(now_iso)
    errors, clean = [], {}

    def add(field, code, severity="block"):
        errors.append({"field": field, "code": code, "severity": severity})

    def text(field, value, f, required=None, multiline=False):
        required = f["required"] if required is None else required
        if value is not None and not isinstance(value, str):
            add(field, "control_chars")
            return ""
        v = (value or "").strip()
        if multiline:
            v = re.sub(r"\s*\r?\n\s*", " ", v)
        if CONTROL.search(v):
            add(field, "control_chars")
            return ""
        if len(v) > f["max"]:
            add(field, "too_long")
            return v[:f["max"]]
        if not v and required:
            add(field, "required")
        return v

    def guard(field, v, kind):
        if not v:
            return
        if "@" in v:
            add(field, "has_email")
        elif re.search(r"https?://|www\.", v, re.I):
            add(field, "has_url")
        elif looks_like_phone(v):
            add(field, "name_has_phone" if kind == "name" else "field_has_phone")
        elif kind == "name" and re.search(r"\d", norm_digits(v)):
            add(field, "name_has_digits")

    def link(field, value, f):
        v = text(field, value, f, required=False)
        if v:
            from urllib.parse import urlsplit
            parts = urlsplit(v)
            if parts.scheme != "https" or "." not in (parts.hostname or ""):
                add(field, "link_invalid")
        return v

    def lines(field, value, f, max_items):
        raw = value if isinstance(value, list) else split_lines(value)
        out, seen = [], set()
        for i, line in enumerate(raw):
            v = line.strip() if isinstance(line, str) else ""
            if not v:
                continue
            if CONTROL.search(v):
                add(f"{field}[{i}]", "control_chars")
                continue
            if len(v) > f["max"]:
                add(f"{field}[{i}]", "too_long")
                continue
            if v.lower() in seen:
                continue
            seen.add(v.lower())
            out.append(v)
        if len(out) > max_items:
            add(field, "too_many")
            return out[:max_items]
        return out

    def date_field(field, value, required):
        v = (value or "").strip() if isinstance(value, str) else ""
        if not v:
            if required:
                add(field, "required")
            return None
        d = parse_date(v)
        if not d:
            add(field, "date_invalid")
        return d

    for ref in template["sections"]:
        sid = ref["id"]
        fields = effective_fields(spec, template, sid)
        fmap = {f["id"]: f for f in fields}
        rule = section_rule(spec, template, sid)
        data = (answers or {}).get(sid)
        if sid == "personal":
            p = data if isinstance(data, dict) else {}
            out = {}
            for key in ("full_name", "job_title", "location"):
                out[key] = text(f"personal.{key}", p.get(key), fmap[key])
                guard(f"personal.{key}", out[key], "name" if key == "full_name" else "other")
            out["phone"] = normalize_phone(text("personal.phone", p.get("phone"), fmap["phone"]))
            if out["phone"] and not PHONE.match(out["phone"]):
                add("personal.phone", "phone_invalid")
            out["email"] = text("personal.email", p.get("email"), fmap["email"])
            if out["email"] and not EMAIL.match(out["email"]):
                add("personal.email", "email_invalid")
            out["link"] = link("personal.link", p.get("link"), fmap["link"])
            clean["personal"] = out
        elif sid == "summary":
            v = text("summary.text", (data or {}).get("text") if isinstance(data, dict) else None, fmap["text"],
                     required=rule["required"], multiline=True)
            if v:
                clean["summary"] = {"text": v}
        elif sid == "skills":
            items = lines("skills.items", (data or {}).get("items") if isinstance(data, dict) else None,
                          fmap["items"], fmap["items"]["items"])
            if len(items) < rule["min"]:
                add("skills.items", "min_items")
            if items:
                clean["skills"] = {"items": items}
        else:
            out = []
            for i, item in enumerate(data if isinstance(data, list) else []):
                if not isinstance(item, dict):
                    continue
                p = f"{sid}[{i}]"

                def blank(f):
                    v = item.get(f["id"])
                    if f["type"] == "bool":
                        return not v
                    if f["type"] == "select":
                        return not (v or "").strip() or (sid == "education" and f["id"] == "status")
                    if isinstance(v, list):
                        return not v
                    return not (v or "").strip() if isinstance(v, str) or v is None else False
                if all(blank(f) for f in fields):
                    continue
                if len(out) >= rule["max"]:
                    add(sid, "too_many")
                    continue
                e = {}
                if sid == "experience":
                    e["job_title"] = text(f"{p}.job_title", item.get("job_title"), fmap["job_title"])
                    guard(f"{p}.job_title", e["job_title"], "other")
                    e["company"] = text(f"{p}.company", item.get("company"), fmap["company"])
                    guard(f"{p}.company", e["company"], "other")
                    e["current"] = item.get("current") is True
                    start = date_field(f"{p}.start", item.get("start"), True)
                    end = None if e["current"] else date_field(f"{p}.end", item.get("end"), True)
                    e["start"] = start["iso"] if start else ""
                    e["end"] = "" if e["current"] else (end["iso"] if end else "")
                    if start and compare_dates(start, now) > 0:
                        add(f"{p}.start", "start_future")
                    if end and compare_dates(end, now) > 0:
                        add(f"{p}.end", "end_future")
                    if start and end and compare_dates(end, start) < 0:
                        add(f"{p}.end", "end_before_start")
                    e["duties"] = lines(f"{p}.duties", item.get("duties"), fmap["duties"], fmap["duties"]["items"]) if "duties" in fmap else []
                    e["achievements"] = lines(f"{p}.achievements", item.get("achievements"), fmap["achievements"],
                                              fmap["achievements"]["items"]) if "achievements" in fmap else []
                    if fmap.get("duties", {}).get("required") and not e["duties"]:
                        add(f"{p}.duties", "required")
                elif sid == "education":
                    e["degree"] = text(f"{p}.degree", item.get("degree"), fmap["degree"])
                    e["institution"] = text(f"{p}.institution", item.get("institution"), fmap["institution"])
                    status = (item.get("status") or "").strip() or "completed"
                    if status not in {o["id"] for o in fmap["status"]["options"]}:
                        add(f"{p}.status", "option_invalid")
                    e["status"] = status
                    year = date_field(f"{p}.year", item.get("year"), status == "expected")
                    e["year"] = year["iso"] if year else ""
                    if year and status == "completed" and compare_dates(year, now) > 0:
                        add(f"{p}.year", "year_future")
                    if year and status == "expected":
                        if year["y"] > now["y"] + 8:
                            add(f"{p}.year", "expected_too_far")
                        elif year["y"] < now["y"]:
                            add(f"{p}.year", "expected_in_past", "clarify")
                    e["gpa"] = text(f"{p}.gpa", item.get("gpa"), fmap["gpa"], required=False) if "gpa" in fmap else ""
                elif sid == "certifications":
                    e["name"] = text(f"{p}.name", item.get("name"), fmap["name"])
                    e["issuer"] = text(f"{p}.issuer", item.get("issuer"), fmap["issuer"], required=False)
                    year = date_field(f"{p}.year", item.get("year"), False)
                    e["year"] = year["iso"] if year else ""
                    if year and compare_dates(year, now) > 0:
                        add(f"{p}.year", "year_future")
                elif sid == "projects":
                    e["name"] = text(f"{p}.name", item.get("name"), fmap["name"])
                    e["role"] = text(f"{p}.role", item.get("role"), fmap["role"])
                    e["tools"] = lines(f"{p}.tools", item.get("tools"), fmap["tools"], fmap["tools"]["items"])
                    e["outcomes"] = lines(f"{p}.outcomes", item.get("outcomes"), fmap["outcomes"], fmap["outcomes"]["items"])
                    if not e["outcomes"]:
                        add(f"{p}.outcomes", "required")
                    e["link"] = link(f"{p}.link", item.get("link"), fmap["link"])
                elif sid == "languages":
                    e["language"] = text(f"{p}.language", item.get("language"), fmap["language"])
                    level = (item.get("level") or "").strip() if isinstance(item.get("level"), str) else ""
                    if level not in {o["id"] for o in fmap["level"]["options"]}:
                        add(f"{p}.level", "level_invalid" if level else "required")
                    e["level"] = level
                out.append(e)
            if len(out) < rule["min"]:
                add(sid, "min_items")
            if out:
                clean[sid] = out
    used = {s["id"] for s in template["sections"]}
    unused = [k for k in (answers or {}) if k not in used and has_content((answers or {})[k])]
    return {"ok": not any(e["severity"] == "block" for e in errors), "errors": errors, "clean": clean, "unused": unused}


def has_content(value):
    if isinstance(value, list):
        return any(has_content(v) for v in value)
    if isinstance(value, dict):
        return any(has_content(v) for v in value.values())
    return value is True or (isinstance(value, str) and value.strip() != "")


def build_sections(spec, template_id, lang, clean):
    template = find_template(spec, template_id)
    return [{"id": s["id"], "title": spec["sections"][s["id"]]["title"][lang], "content": clean[s["id"]]}
            for s in template["sections"] if s["id"] != "personal" and s["id"] in clean]


def to_legacy_cv_data(spec, lang, clean):
    present, label, p = spec["present"][lang], spec["output_labels"], clean["personal"]
    experience = [{"job_title": e["job_title"], "company": e["company"], "start_date": format_date(e["start"], lang),
                   "end_date": present if e["current"] else format_date(e["end"], lang),
                   "responsibilities": [*e.get("duties", []), *e.get("achievements", [])][:10]}
                  for e in clean.get("experience", [])]
    projects = [{"job_title": x["role"], "company": x["name"], "start_date": "—", "end_date": "—",
                 "responsibilities": x["outcomes"][:10]} for x in clean.get("projects", [])]
    education = []
    for e in clean.get("education", []):
        if e["status"] == "expected":
            status = f"{label['expected'][lang]} {format_date(e['year'], lang)}".strip()
        elif e["status"] == "ongoing":
            status = label["ongoing"][lang]
        else:
            status = format_date(e["year"], lang)
        education.append({"degree": e["degree"], "institution": e["institution"], "year_or_status": status})
    certs = [{"degree": c["name"], "institution": c["issuer"] or "—",
              "year_or_status": format_date(c["year"], lang) if c["year"] else ""} for c in clean.get("certifications", [])]
    return {"personal_info": {k: p[k] for k in ("full_name", "job_title", "location", "phone", "email")},
            "professional_summary": clean.get("summary", {}).get("text", ""),
            "work_experience": [*experience, *projects][:6], "education": [*education, *certs][:5],
            "skills": clean.get("skills", {}).get("items", []),
            "languages": [{"language": l["language"], "level": LEVEL_LABELS[lang][l["level"]]}
                          for l in clean.get("languages", [])]}


def build_export(spec, order_id, template_id, lang, clean, submitted_at):
    template = find_template(spec, template_id)
    return {"schema_version": 2, "order_id": order_id, "resume_language": lang, "submitted_at": submitted_at,
            "template": {"id": template["id"], "version": template["version"]},
            "answers": {s["id"]: clean[s["id"]] for s in template["sections"] if s["id"] in clean},
            "sections": build_sections(spec, template_id, lang, clean),
            "cvData": to_legacy_cv_data(spec, lang, clean)}
