// Techno Pay CV 3.0 · منطق مشترك بلا DOM: يعمل في المتصفح (Mini App) وفي Supabase Edge Function وفي Node.
// المصدر الوحيد للقواعد القطعية. نسخة بايثون في cv_rules.py تُختبر بنفس المتجهات (cv_spec/rule_vectors.json).
// كل مدخل من العميل غير موثوق. الرسائل بالعربية والإنجليزية، والمثال الصحيح يُرفق عند الخطأ.

const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹";
export const CONTROL = /[\u0000-\u001f\u007f\u2028\u2029]/;
const EMAIL = /^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$/;
const PHONE = /^\+[1-9]\d{6,14}$/;
const PHONE_LIKE = /\+?\d[\d\s().\-]{6,}\d/;
export const LEVEL_LABELS = {
  ar: { native: "اللغة الأم", excellent: "ممتاز", very_good: "جيد جداً", good: "جيد", intermediate: "متوسط", beginner: "مبتدئ" },
  en: { native: "Native", excellent: "Excellent", very_good: "Very Good", good: "Good", intermediate: "Intermediate", beginner: "Beginner" },
};

export function normDigits(value) {
  let out = "";
  for (const ch of String(value ?? "")) {
    const i = AR_DIGITS.indexOf(ch);
    out += i < 0 ? ch : String(i % 10);
  }
  return out;
}

// ───────── التواريخ (الدقة تتبع ما أدخله العميل) ─────────
export function parseDate(raw) {
  const s = normDigits(String(raw ?? "")).trim();
  let m;
  let y, mo, d, p;
  if ((m = /^(\d{4})$/.exec(s))) [y, p] = [+m[1], "year"];
  else if ((m = /^(\d{4})[-/](\d{1,2})$/.exec(s))) [y, mo, p] = [+m[1], +m[2], "month"];
  else if ((m = /^(\d{1,2})[-/](\d{4})$/.exec(s))) [y, mo, p] = [+m[2], +m[1], "month"];
  else if ((m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s))) [y, mo, d, p] = [+m[1], +m[2], +m[3], "day"];
  else if ((m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(s))) [y, mo, d, p] = [+m[3], +m[2], +m[1], "day"];
  else return null;
  if (y < 1940 || y > 2100) return null;
  if (mo !== undefined && (mo < 1 || mo > 12)) return null;
  if (d !== undefined) {
    const last = new Date(Date.UTC(y, mo, 0)).getUTCDate();
    if (d < 1 || d > last) return null;
  }
  const iso = p === "year" ? String(y) : p === "month" ? `${y}-${String(mo).padStart(2, "0")}`
    : `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  return { y, m: mo, d, p, iso };
}

const PRECISION = { year: 1, month: 2, day: 3 };
export function compareDates(a, b) {
  const level = Math.min(PRECISION[a.p], PRECISION[b.p]);
  const ka = [a.y, level > 1 ? a.m : 0, level > 2 ? a.d : 0];
  const kb = [b.y, level > 1 ? b.m : 0, level > 2 ? b.d : 0];
  for (let i = 0; i < 3; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
  return 0;
}

export function todayParts(nowIso) {
  const t = new Date(nowIso ?? Date.now());
  return { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate(), p: "day" };
}
const isFuture = (date, now) => compareDates(date, now) > 0;

export function formatDate(iso, lang) {
  const d = parseDate(iso);
  if (!d) return String(iso ?? "");
  if (d.p === "year") return String(d.y);
  if (d.p === "month") return `${String(d.m).padStart(2, "0")}/${d.y}`;
  return `${String(d.d).padStart(2, "0")}/${String(d.m).padStart(2, "0")}/${d.y}`;
}

// ───────── الرسائل ─────────
const MSG = {
  required: ["هذه الخانة مطلوبة.", "This field is required."],
  too_long: ["النص أطول من الحد المسموح.", "The text is longer than allowed."],
  control_chars: ["النص يحتوي رموزاً غير مسموحة. أعد كتابته.", "The text has unsupported characters. Retype it."],
  name_has_phone: ["يبدو أنك كتبت رقم هاتف في هذه الخانة. اكتب هنا الاسم فقط، وانقل الرقم إلى خانة الهاتف.", "This looks like a phone number. Put only your name here and move the number to the phone field."],
  field_has_phone: ["يبدو أنك كتبت رقم هاتف في هذه الخانة. انقله إلى خانة الهاتف.", "This looks like a phone number. Move it to the phone field."],
  has_email: ["يبدو أنك كتبت بريداً إلكترونياً في هذه الخانة. انقله إلى خانة البريد.", "This looks like an email address. Move it to the email field."],
  name_has_digits: ["الاسم لا يحتوي أرقاماً. اكتب اسمك فقط.", "A name should not contain digits. Write your name only."],
  has_url: ["يبدو أنك كتبت رابطاً في هذه الخانة. ضعه في خانة الرابط.", "This looks like a link. Put it in the link field."],
  phone_invalid: ["اكتب الهاتف بصيغة دولية تبدأ بـ + ورمز الدولة.", "Write the phone in international format starting with + and the country code."],
  email_invalid: ["البريد الإلكتروني غير صالح.", "The email address is not valid."],
  link_invalid: ["الرابط يجب أن يبدأ بـ https://.", "The link must start with https://."],
  date_invalid: ["صيغة التاريخ غير مفهومة. استخدم شهر/سنة أو السنة فقط.", "The date format is not understood. Use month/year or year only."],
  start_future: ["تاريخ البداية يقع في المستقبل.", "The start date is in the future."],
  end_future: ["تاريخ النهاية يقع في المستقبل. إن كنت لا تزال تعمل هنا فعّل «ما زلت أعمل هنا».", "The end date is in the future. If you still work here, turn on “I still work here”."],
  end_before_start: ["تاريخ النهاية يسبق تاريخ البداية.", "The end date is before the start date."],
  year_future: ["سنة التخرج في المستقبل. اختر «تخرّج متوقع» إن لم تتخرج بعد.", "The graduation year is in the future. Choose “Expected graduation” if you have not graduated yet."],
  expected_year_required: ["اكتب سنة التخرج المتوقعة.", "Enter the expected graduation year."],
  expected_too_far: ["سنة التخرج المتوقعة بعيدة جداً.", "The expected graduation year is too far away."],
  expected_in_past: ["سنة التخرج المتوقعة مضت. هل تخرجت فعلاً؟ غيّر الحالة إلى «متخرّج» أو صحّح السنة.", "The expected year has passed. Did you graduate? Change the status to “Graduated” or fix the year."],
  min_items: ["أضف عدداً أكبر من العناصر لهذا القسم.", "Add more entries to this section."],
  level_invalid: ["اختر مستوى من القائمة.", "Choose a level from the list."],
  option_invalid: ["اختر قيمة من القائمة.", "Choose a value from the list."],
  too_many: ["عدد العناصر أكبر من الحد المسموح.", "There are more entries than allowed."],
  duplicate_item: ["العنصر مكرر وسيُستخدم مرة واحدة.", "Duplicate entry; it will be used once."],
};
export function message(code, lang, extra = {}) {
  const [ar, en] = MSG[code] ?? ["قيمة غير صالحة.", "Invalid value."];
  let text = lang === "ar" ? ar : en;
  if (code === "min_items" && extra.min) text = lang === "ar" ? `أضف ${extra.min} على الأقل.` : `Add at least ${extra.min}.`;
  if (code === "too_long" && extra.max) text = lang === "ar" ? `الحد الأقصى ${extra.max} حرفاً.` : `Maximum ${extra.max} characters.`;
  if (code === "too_many" && extra.max) text = lang === "ar" ? `الحد الأقصى ${extra.max} عنصراً.` : `Maximum ${extra.max} entries.`;
  return text;
}

// ───────── أدوات ─────────
const trim = (v) => (typeof v === "string" ? v.trim() : "");
export function normalizePhone(value) {
  let v = normDigits(value).replace(/[\s\-().]/g, "");
  if (v.startsWith("00")) v = "+" + v.slice(2);
  return v;
}
const looksLikePhone = (v) => {
  const digits = normDigits(v).replace(/\D/g, "");
  return digits.length >= 7 && (PHONE_LIKE.test(normDigits(v)) || digits.length >= 9);
};
export const splitLines = (value) => String(value ?? "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);

function fieldMap(section) {
  return Object.fromEntries(section.fields.map((f) => [f.id, f]));
}

export function findTemplate(spec, id) {
  return spec.templates.find((t) => t.id === id) ?? null;
}

// الحقل بعد تطبيق إعدادات القالب (الإلزام، الإخفاء، الحدود)
export function effectiveFields(spec, template, sectionId) {
  const base = spec.sections[sectionId];
  const ref = template.sections.find((s) => s.id === sectionId);
  const over = ref?.fields ?? {};
  return base.fields.map((f) => {
    const o = over[f.id] ?? {};
    const hidden = o.hidden ?? (f.hidden_by_default ?? false);
    return { ...f, required: o.required ?? f.required, hidden, items: o.max_items ?? f.items };
  }).filter((f) => !f.hidden);
}

export function sectionRule(spec, template, sectionId) {
  const ref = template.sections.find((s) => s.id === sectionId);
  const base = spec.sections[sectionId];
  return { required: !!ref?.required, min: ref?.min ?? (ref?.required && base.repeat ? 1 : 0), max: ref?.max ?? base.max ?? 1 };
}

// ───────── التحقق ─────────
export function validateAnswers(spec, templateId, lang, answers, nowIso) {
  const template = findTemplate(spec, templateId);
  if (!template) return { ok: false, errors: [{ field: "template", code: "option_invalid", severity: "block", message: message("option_invalid", lang) }], clean: {}, unused: [] };
  const now = todayParts(nowIso);
  const errors = [];
  const add = (field, code, severity = "block", extra = {}, example = null) =>
    errors.push({ field, code, severity, message: message(code, lang, extra), ...(example ? { example } : {}) });
  const clean = {};
  const exampleOf = (f) => f.example?.[lang];

  const text = (field, value, f, { required = f.required, multiline = false } = {}) => {
    if (value !== undefined && value !== null && typeof value !== "string") { add(field, "control_chars"); return ""; }
    let v = trim(value);
    if (multiline) v = v.replace(/\s*\r?\n\s*/g, " ");
    if (CONTROL.test(v)) { add(field, "control_chars"); return ""; }
    if (v.length > f.max) { add(field, "too_long", "block", { max: f.max }); return v.slice(0, f.max); }
    if (!v && required) add(field, "required", "block", {}, exampleOf(f));
    return v;
  };
  const guardMisplaced = (field, v, f, kind) => {
    if (!v) return;
    if (v.includes("@")) { add(field, "has_email"); return; }
    if (/https?:\/\/|www\./i.test(v)) { add(field, "has_url"); return; }
    if (looksLikePhone(v)) { add(field, kind === "name" ? "name_has_phone" : "field_has_phone", "block", {}, kind === "name" ? exampleOf(f) : undefined); return; }
    if (kind === "name" && /\d/.test(normDigits(v))) add(field, "name_has_digits", "block", {}, exampleOf(f));
  };
  const link = (field, value, f) => {
    const v = text(field, value, f, { required: false });
    if (!v) return "";
    try {
      const u = new URL(v);
      if (u.protocol !== "https:" || !u.hostname.includes(".")) throw new Error();
    } catch { add(field, "link_invalid", "block", {}, exampleOf(f)); }
    return v;
  };
  const lines = (field, value, f, maxItems) => {
    const raw = Array.isArray(value) ? value : splitLines(value);
    const out = [];
    const seen = new Set();
    raw.forEach((line, i) => {
      const v = trim(line);
      if (!v) return;
      if (CONTROL.test(v)) { add(`${field}[${i}]`, "control_chars"); return; }
      if (v.length > f.max) { add(`${field}[${i}]`, "too_long", "block", { max: f.max }); return; }
      if (seen.has(v.toLowerCase())) return;
      seen.add(v.toLowerCase());
      out.push(v);
    });
    if (out.length > maxItems) { add(field, "too_many", "block", { max: maxItems }); return out.slice(0, maxItems); }
    return out;
  };
  const dateField = (field, value, f, required) => {
    const v = trim(value);
    if (!v) { if (required) add(field, "required", "block", {}, exampleOf(f)); return null; }
    const d = parseDate(v);
    if (!d) { add(field, "date_invalid", "block", {}, exampleOf(f)); return null; }
    return d;
  };

  for (const ref of template.sections) {
    const sid = ref.id;
    const base = spec.sections[sid];
    const fields = effectiveFields(spec, template, sid);
    const fmap = Object.fromEntries(fields.map((f) => [f.id, f]));
    const rule = sectionRule(spec, template, sid);
    const input = answers?.[sid];

    if (sid === "personal") {
      const p = input ?? {};
      const out = {};
      for (const key of ["full_name", "job_title", "location"]) {
        const v = text(`personal.${key}`, p[key], fmap[key]);
        guardMisplaced(`personal.${key}`, v, fmap[key], key === "full_name" ? "name" : "other");
        out[key] = v;
      }
      const phone = normalizePhone(text("personal.phone", p.phone, fmap.phone));
      if (phone && !PHONE.test(phone)) add("personal.phone", "phone_invalid", "block", {}, exampleOf(fmap.phone));
      out.phone = phone;
      const email = text("personal.email", p.email, fmap.email);
      if (email && !EMAIL.test(email)) add("personal.email", "email_invalid", "block", {}, exampleOf(fmap.email));
      out.email = email;
      out.link = link("personal.link", p.link, fmap.link);
      clean.personal = out;
    } else if (sid === "summary") {
      const v = text("summary.text", input?.text, fmap.text, { required: rule.required, multiline: true });
      if (v) clean.summary = { text: v };
    } else if (sid === "skills") {
      const items = lines("skills.items", input?.items, fmap.items, fmap.items.items);
      if (items.length < rule.min) add("skills.items", "min_items", "block", { min: rule.min });
      if (items.length) clean.skills = { items };
    } else {
      const list = Array.isArray(input) ? input : [];
      const out = [];
      list.forEach((item, i) => {
        if (!item || typeof item !== "object") return;
        const p = `${sid}[${i}]`;
        const empty = fields.every((f) => {
          const v = item[f.id];
          return f.type === "bool" ? !v : f.type === "select" ? !trim(v) || (sid === "education" && f.id === "status") : Array.isArray(v) ? !v.length : !trim(v);
        });
        if (empty) return;
        if (out.length >= rule.max) { add(sid, "too_many", "block", { max: rule.max }); return; }
        const e = {};
        if (sid === "experience") {
          e.job_title = text(`${p}.job_title`, item.job_title, fmap.job_title);
          guardMisplaced(`${p}.job_title`, e.job_title, fmap.job_title, "other");
          e.company = text(`${p}.company`, item.company, fmap.company);
          guardMisplaced(`${p}.company`, e.company, fmap.company, "other");
          e.current = item.current === true;
          const start = dateField(`${p}.start`, item.start, fmap.start, true);
          const end = e.current ? null : dateField(`${p}.end`, item.end, fmap.end, true);
          e.start = start?.iso ?? "";
          e.end = e.current ? "" : end?.iso ?? "";
          if (start && isFuture(start, now)) add(`${p}.start`, "start_future");
          if (end && isFuture(end, now)) add(`${p}.end`, "end_future");
          if (start && end && compareDates(end, start) < 0) add(`${p}.end`, "end_before_start");
          e.duties = fmap.duties ? lines(`${p}.duties`, item.duties, fmap.duties, fmap.duties.items) : [];
          e.achievements = fmap.achievements ? lines(`${p}.achievements`, item.achievements, fmap.achievements, fmap.achievements.items) : [];
          if (fmap.duties?.required && !e.duties.length) add(`${p}.duties`, "required", "block", {}, exampleOf(fmap.duties));
        } else if (sid === "education") {
          e.degree = text(`${p}.degree`, item.degree, fmap.degree);
          e.institution = text(`${p}.institution`, item.institution, fmap.institution);
          const status = trim(item.status) || "completed";
          if (!fmap.status.options.some((o) => o.id === status)) add(`${p}.status`, "option_invalid");
          e.status = status;
          const year = dateField(`${p}.year`, item.year, fmap.year, status === "expected");
          e.year = year?.iso ?? "";
          if (year && status === "completed" && isFuture(year, now)) add(`${p}.year`, "year_future");
          if (year && status === "expected") {
            if (year.y > now.y + 8) add(`${p}.year`, "expected_too_far");
            else if (year.y < now.y) add(`${p}.year`, "expected_in_past", "clarify");
          }
          e.gpa = fmap.gpa ? text(`${p}.gpa`, item.gpa, fmap.gpa, { required: false }) : "";
        } else if (sid === "certifications") {
          e.name = text(`${p}.name`, item.name, fmap.name);
          e.issuer = text(`${p}.issuer`, item.issuer, fmap.issuer, { required: false });
          const year = dateField(`${p}.year`, item.year, fmap.year, false);
          e.year = year?.iso ?? "";
          if (year && isFuture(year, now)) add(`${p}.year`, "year_future");
        } else if (sid === "projects") {
          e.name = text(`${p}.name`, item.name, fmap.name);
          e.role = text(`${p}.role`, item.role, fmap.role);
          e.tools = lines(`${p}.tools`, item.tools, fmap.tools, fmap.tools.items);
          e.outcomes = lines(`${p}.outcomes`, item.outcomes, fmap.outcomes, fmap.outcomes.items);
          if (!e.outcomes.length) add(`${p}.outcomes`, "required", "block", {}, exampleOf(fmap.outcomes));
          e.link = link(`${p}.link`, item.link, fmap.link);
        } else if (sid === "languages") {
          e.language = text(`${p}.language`, item.language, fmap.language);
          const level = trim(item.level);
          if (!fmap.level.options.some((o) => o.id === level)) add(`${p}.level`, level ? "level_invalid" : "required");
          e.level = level;
        }
        out.push(e);
      });
      if (out.length < rule.min) add(sid, "min_items", "block", { min: rule.min });
      if (out.length) clean[sid] = out;
    }
  }
  const unused = Object.keys(answers ?? {}).filter((k) => !template.sections.some((s) => s.id === k) && hasContent(answers[k]));
  return { ok: !errors.some((e) => e.severity === "block"), errors, clean, unused };
}

export function hasContent(value) {
  if (Array.isArray(value)) return value.some(hasContent);
  if (value && typeof value === "object") return Object.values(value).some(hasContent);
  return typeof value === "string" ? value.trim() !== "" : value === true;
}

// ───────── الأقسام بترتيب القالب (للمراجعة وللملفين) ─────────
export function buildSections(spec, templateId, lang, clean) {
  const template = findTemplate(spec, templateId);
  return template.sections.filter((s) => s.id !== "personal" && clean[s.id] !== undefined)
    .map((s) => ({ id: s.id, title: spec.sections[s.id].title[lang], content: clean[s.id] }));
}

// ───────── الإسقاط إلى الصيغة القديمة (schema_version=1) لمسار Canva وقراءة الأدمن ─────────
export function toLegacyCvData(spec, lang, clean) {
  const present = spec.present[lang];
  const p = clean.personal;
  const experience = (clean.experience ?? []).map((e) => ({
    job_title: e.job_title, company: e.company, start_date: formatDate(e.start, lang),
    end_date: e.current ? present : formatDate(e.end, lang),
    responsibilities: [...(e.duties ?? []), ...(e.achievements ?? [])].slice(0, 10),
  }));
  const projects = (clean.projects ?? []).map((x) => ({
    job_title: x.role, company: x.name, start_date: "—", end_date: "—", responsibilities: x.outcomes.slice(0, 10),
  }));
  const label = spec.output_labels;
  const education = (clean.education ?? []).map((e) => ({
    degree: e.degree, institution: e.institution,
    year_or_status: e.status === "expected" ? `${label.expected[lang]} ${formatDate(e.year, lang)}`.trim()
      : e.status === "ongoing" ? label.ongoing[lang] : formatDate(e.year, lang),
  }));
  const certs = (clean.certifications ?? []).map((c) => ({ degree: c.name, institution: c.issuer || "—", year_or_status: c.year ? formatDate(c.year, lang) : "" }));
  return {
    personal_info: { full_name: p.full_name, job_title: p.job_title, location: p.location, phone: p.phone, email: p.email },
    professional_summary: clean.summary?.text ?? "",
    work_experience: [...experience, ...projects].slice(0, 6),
    education: [...education, ...certs].slice(0, 5),
    skills: clean.skills?.items ?? [],
    languages: (clean.languages ?? []).map((l) => ({ language: l.language, level: LEVEL_LABELS[lang][l.level] })),
  };
}

// ───────── التصدير المعتمد (schema_version=2) ─────────
export function buildExport(spec, { orderId, templateId, lang, clean, submittedAt }) {
  const template = findTemplate(spec, templateId);
  const answers = {};
  for (const ref of template.sections) if (clean[ref.id] !== undefined) answers[ref.id] = clean[ref.id];
  return {
    schema_version: 2, order_id: orderId, resume_language: lang,
    submitted_at: submittedAt,
    template: { id: template.id, version: template.version },
    answers,
    sections: buildSections(spec, templateId, lang, clean),
    cvData: toLegacyCvData(spec, lang, clean),
  };
}
