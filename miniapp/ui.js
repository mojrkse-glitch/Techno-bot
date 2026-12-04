// Techno Pay CV 3.0 · عرض الواجهة كنصوص HTML نقية (بلا DOM) كي تُختبر في Node.
import * as core from "./cv_core.js";

export const UI = {
  ar: {
    title: "السيرة الذاتية", choose: "اختر قالب سيرتك", chooseHint: "ستستلم السيرة بصيغتين: PDF جاهز وWord قابل للتعديل، باللغة التي تختارها. يمكنك تغيير القالب لاحقاً دون خسارة إجاباتك.",
    language: "لغة السيرة", forWho: "لمن يناسب", priority: "أولوية الأقسام", select: "اختر هذا القالب", selected: "القالب المختار",
    resumeTitle: "تابع من حيث توقفت", resumeBody: "وجدنا مسودتك المحفوظة بقالب", resumeContinue: "متابعة المسودة", resumeChange: "تغيير القالب",
    next: "التالي", back: "السابق", review: "مراجعة", step: "الخطوة", of: "من", add: "إضافة", remove: "حذف", optional: "(اختياري)",
    example: "مثال", still: "ما زلت أعمل هنا", checking: "جارٍ فحص الإجابات…", aiOff: "المراجعة الذكية غير متاحة الآن. يمكنك المتابعة، وسنطبّق القواعد الأساسية.",
    accept: "اعتماد الاقتراح", dismiss: "تجاهل", substantive: "تغيير جوهري: راجعه بعناية", question: "سؤال", suggestion: "اقتراح",
    reviewTitle: "راجع بياناتك", edit: "تعديل", unusedTitle: "إجابات محفوظة ولن تُستخدم في هذا القالب", unusedBody: "لن تظهر في الملف، وتبقى في مسودتك إن عدت لقالب آخر.",
    approve: "راجعت بياناتي وأعتمدها", send: "إرسال واستلام الملفات", sending: "جارٍ الإرسال…", fixFirst: "صحّح الأخطاء التالية قبل الإرسال",
    goto: "اذهب للخانة", auditBtn: "تدقيق شامل قبل الإرسال", done: "تم استلام بياناتك", doneBody: "سنجهّز ملفي PDF وWord ونرسلهما لك هنا في تيليغرام خلال دقائق.",
    savedAt: "حُفظت المسودة", saving: "جارٍ الحفظ…", saveFail: "تعذّر الحفظ الآن. سنعيد المحاولة.", retry: "إعادة المحاولة",
    openInTelegram: "افتح النموذج من بطاقة الطلب داخل تيليغرام.", sessionMissing: "جلسة الطلب غير جاهزة بعد. انتظر لحظات ثم أعد المحاولة.",
    orderClosed: "هذا الطلب لم يعد يقبل تعديل البيانات.", already: "أُرسلت بيانات هذا الطلب سابقاً.", conflict: "تم تحديث المسودة من مكان آخر. حمّلنا آخر نسخة.",
    networkError: "تعذّر الاتصال. تحقق من الإنترنت وأعد المحاولة.", expired: "انتهت جلسة الفتح. أغلق النموذج وافتحه من جديد من بطاقة الطلب.",
    generic: "حدث خطأ غير متوقع. أعد المحاولة.", notes: "ملاحظات المراجعة", noNotes: "لا ملاحظات. تبدو إجاباتك واضحة.", skillsHint: "سطر لكل عنصر",
    year_expected: "سنة التخرج المتوقعة", year_completed: "سنة التخرج", present: "حتى الآن", used: "يُستخدم", empty: "فارغ",
  },
  en: {
    title: "Résumé", choose: "Choose your résumé template", chooseHint: "You will receive two files: a ready PDF and an editable Word file, in the language you choose. You can change the template later without losing your answers.",
    language: "Résumé language", forWho: "Best for", priority: "Section priority", select: "Choose this template", selected: "Selected template",
    resumeTitle: "Continue where you stopped", resumeBody: "We found your saved draft with the template", resumeContinue: "Continue draft", resumeChange: "Change template",
    next: "Next", back: "Back", review: "Review", step: "Step", of: "of", add: "Add", remove: "Remove", optional: "(optional)",
    example: "Example", still: "I still work here", checking: "Checking your answers…", aiOff: "Smart review is unavailable now. You can continue; the basic rules still apply.",
    accept: "Use suggestion", dismiss: "Dismiss", substantive: "Substantial change: review carefully", question: "Question", suggestion: "Suggestion",
    reviewTitle: "Review your details", edit: "Edit", unusedTitle: "Saved answers not used in this template", unusedBody: "They will not appear in the file and stay in your draft if you return to another template.",
    approve: "I reviewed my details and approve them", send: "Send and receive my files", sending: "Sending…", fixFirst: "Fix these issues before sending",
    goto: "Go to field", auditBtn: "Full check before sending", done: "Your details were received", doneBody: "We will prepare your PDF and Word files and send them here in Telegram within minutes.",
    savedAt: "Draft saved", saving: "Saving…", saveFail: "Could not save now. We will retry.", retry: "Retry",
    openInTelegram: "Open the form from the order card inside Telegram.", sessionMissing: "The order session is not ready yet. Wait a moment and retry.",
    orderClosed: "This order no longer accepts changes.", already: "This order's details were already submitted.", conflict: "The draft was updated elsewhere. We loaded the latest copy.",
    networkError: "Connection failed. Check your internet and retry.", expired: "The launch session expired. Close the form and open it again from the order card.",
    generic: "Unexpected error. Please retry.", notes: "Review notes", noNotes: "No notes. Your answers look clear.", skillsHint: "One item per line",
    year_expected: "Expected graduation year", year_completed: "Graduation year", present: "Present", used: "Used", empty: "Empty",
  },
};

export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ───────── مسارات القيم ─────────
export function parsePath(path) {
  return path.match(/[^.[\]]+/g).map((p) => (/^\d+$/.test(p) ? Number(p) : p));
}
export function getPath(obj, path) {
  return parsePath(path).reduce((o, k) => (o == null ? undefined : o[k]), obj);
}
export function setPath(obj, path, value) {
  const keys = parsePath(path);
  let cur = obj;
  keys.forEach((k, i) => {
    if (i === keys.length - 1) { cur[k] = value; return; }
    if (cur[k] == null || typeof cur[k] !== "object") cur[k] = typeof keys[i + 1] === "number" ? [] : {};
    cur = cur[k];
  });
}
// يحوّل مسار ملاحظة سطر (experience[0].duties[1]) إلى حقل نصي متعدد الأسطر (experience[0].duties) ورقم السطر.
export function noteTarget(path) {
  const m = /^(.*)\[(\d+)\]$/.exec(path);
  return m && /(duties|achievements|outcomes|items)$/.test(m[1]) ? { field: m[1], line: Number(m[2]) } : { field: path, line: null };
}

export function stepsOf(spec, templateId) {
  return core.findTemplate(spec, templateId).sections.map((s) => s.id);
}

const T = (state) => UI[state.lang];

function noteHtml(state, note, i) {
  const t = T(state);
  const label = note.kind === "clarify" ? t.question : t.suggestion;
  let html = `<div class="note ${note.kind}" data-note="${i}"><b>${esc(label)}:</b> ${esc(note.message)}`;
  if (note.suggestion) {
    html += `<div class="diff"><s>${esc(note.original)}</s><br><span>${esc(note.suggestion)}</span></div>`;
    if (note.substantive) html += `<div class="warn">${esc(t.substantive)}</div>`;
    html += `<button type="button" data-act="accept" data-i="${i}">${esc(t.accept)}</button> `;
  }
  html += `<button type="button" class="ghost" data-act="dismiss" data-i="${i}">${esc(t.dismiss)}</button></div>`;
  return html;
}

export function notesFor(state, fieldPath) {
  return (state.notes ?? []).map((n, i) => ({ n, i })).filter(({ n }) => noteTarget(n.field).field === fieldPath)
    .map(({ n, i }) => noteHtml(state, n, i)).join("");
}

export function errorHtml(state, errors, fieldPath) {
  const t = T(state);
  return errors.filter((e) => e.field === fieldPath || e.field.startsWith(fieldPath + "[")).map((e) => {
    const strong = (state.errCounts?.[e.field] ?? 0) >= 2 && e.example;
    return `<div class="err">${esc(e.message)}${e.example ? ` <span class="ex${strong ? " strong" : ""}">${esc(t.example)}: ${esc(e.example)}</span>` : ""}</div>`;
  }).join("");
}

function fieldHtml(state, path, f, value, errors) {
  const t = T(state);
  const lang = state.lang;
  const label = f.type === "date" && f.id === "year" && path.startsWith("education")
    ? (getPath(state.answers, path.replace(/\.year$/, ".status")) === "expected" ? t.year_expected : t.year_completed)
    : f.label[lang];
  const mark = f.required ? `<i class="req">*</i>` : "";
  let input;
  const common = `id="f-${esc(path)}" data-path="${esc(path)}" data-kind="${f.type}"`;
  if (f.type === "textarea" || f.type === "lines") {
    const v = Array.isArray(value) ? value.join("\n") : (value ?? "");
    const rows = f.type === "lines" ? 4 : 5;
    input = `<textarea ${common} rows="${rows}" maxlength="${f.type === "lines" ? f.max * (f.items ?? 1) + (f.items ?? 1) : f.max}" dir="auto">${esc(v)}</textarea>`;
  } else if (f.type === "select") {
    const cur = value || (f.id === "status" ? "completed" : "");
    input = `<select ${common}>${f.id === "level" ? `<option value="">—</option>` : ""}${f.options.map((o) => `<option value="${o.id}"${o.id === cur ? " selected" : ""}>${esc(o.label[lang])}</option>`).join("")}</select>`;
  } else if (f.type === "bool") {
    input = `<label class="check"><input type="checkbox" ${common}${value === true ? " checked" : ""}> <span>${esc(t.still)}</span></label>`;
  } else {
    const type = f.type === "tel" ? "tel" : f.type === "email" ? "email" : f.type === "url" ? "url" : "text";
    const ph = f.type === "date" ? `placeholder="${esc(f.example?.[lang] ?? "MM/YYYY")}" inputmode="numeric"` : `placeholder="${esc(f.example?.[lang] ?? "")}"`;
    const dir = type === "email" || type === "tel" || type === "url" || f.type === "date" ? "ltr" : "auto";
    input = `<input ${common} type="${type}" value="${esc(value ?? "")}" maxlength="${f.max}" dir="${dir}" ${ph} autocomplete="off">`;
  }
  if (f.type === "bool") return `<div class="field" data-field="${esc(path)}">${input}</div>`;
  return `<div class="field" data-field="${esc(path)}"><label for="f-${esc(path)}">${esc(label)} ${mark}${f.required ? "" : `<small>${esc(t.optional)}</small>`}</label>`
    + (f.why ? `<small class="why">${esc(f.why[lang])}</small>` : "") + input
    + `<div class="errs" data-errs="${esc(path)}">${errorHtml(state, errors, path)}</div><div class="notes" data-notes="${esc(path)}">${notesFor(state, path)}</div></div>`;
}

export function sectionHtml(state, sid, errors = []) {
  const spec = state.spec;
  const template = core.findTemplate(spec, state.template);
  const base = spec.sections[sid];
  const fields = core.effectiveFields(spec, template, sid);
  const rule = core.sectionRule(spec, template, sid);
  const lang = state.lang;
  const t = T(state);
  const heading = `<h2>${esc(base.title[lang])}${rule.required ? "" : ` <small>${esc(t.optional)}</small>`}</h2>`;
  if (!base.repeat) {
    const data = state.answers[sid] ?? {};
    return heading + fields.filter((f) => f.id !== "current").map((f) => fieldHtml(state, `${sid}.${f.id}`, f, data[f.id], errors)).join("")
      + errorHtml(state, errors, sid);
  }
  const items = state.answers[sid]?.length ? state.answers[sid] : [{}];
  const cards = items.map((item, i) => {
    const current = sid === "experience" && item.current === true;
    const body = fields.filter((f) => !(current && f.id === "end")).map((f) => fieldHtml(state, `${sid}[${i}].${f.id}`, f, item[f.id], errors)).join("");
    const canRemove = items.length > 1 || !rule.required;
    return `<fieldset class="item"><legend>${esc(base.item_label[lang])} ${i + 1}</legend>${body}`
      + (canRemove ? `<button type="button" class="ghost" data-act="remove" data-sec="${sid}" data-i="${i}">${esc(t.remove)}</button>` : "") + `</fieldset>`;
  }).join("");
  const add = items.length < rule.max ? `<button type="button" class="add" data-act="add" data-sec="${sid}">+ ${esc(t.add)} ${esc(base.item_label[lang])}</button>` : "";
  return heading + cards + add + errorHtml(state, errors.filter((e) => e.field === sid), sid);
}

// ───────── الشاشات ─────────
export function templatesHtml(state) {
  const t = T(state);
  const lang = state.lang;
  const cards = state.spec.templates.filter((x) => (state.enabled ?? state.spec.templates.map((y) => y.id)).includes(x.id)).sort((a, b) => a.order - b.order).map((x) => `
    <article class="card${state.template === x.id ? " on" : ""}" style="--accent:${x.accent}">
      <img src="${esc(x.preview)}" alt="${esc(x.name[lang])}" width="360" height="509" loading="lazy" decoding="async">
      <h3>${esc(x.name[lang])}</h3><p class="tag">${esc(x.tagline[lang])}</p>
      <p><b>${esc(t.forWho)}:</b> ${esc(x.for[lang])}</p>
      <p><b>${esc(t.priority)}:</b> ${x.priority[lang].map((p, i) => `${i + 1}. ${esc(p)}`).join(" · ")}</p>
      <button type="button" data-act="pick" data-id="${x.id}">${esc(state.template === x.id ? t.selected : t.select)}</button>
    </article>`).join("");
  return `<h1>${esc(t.choose)}</h1><p class="hint">${esc(t.chooseHint)}</p>
    <div class="langbar"><span>${esc(t.language)}:</span>
      <button type="button" data-act="lang" data-v="ar" class="${lang === "ar" ? "on" : ""}">العربية</button>
      <button type="button" data-act="lang" data-v="en" class="${lang === "en" ? "on" : ""}">English</button></div>
    <div class="cards">${cards}</div>`;
}

export function resumeHtml(state) {
  const t = T(state);
  const tpl = core.findTemplate(state.spec, state.template);
  return `<h1>${esc(t.resumeTitle)}</h1><p>${esc(t.resumeBody)} <b>${esc(tpl.name[state.lang])}</b>.</p>
    <button type="button" data-act="continue">${esc(t.resumeContinue)}</button>
    <button type="button" class="ghost" data-act="change">${esc(t.resumeChange)}</button>`;
}

export function formHtml(state, errors = []) {
  const t = T(state);
  const steps = stepsOf(state.spec, state.template);
  const sid = steps[state.step];
  return `<div class="progress"><span>${esc(t.step)} ${state.step + 1} ${esc(t.of)} ${steps.length + 1}</span><i style="width:${Math.round(((state.step + 1) / (steps.length + 1)) * 100)}%"></i></div>`
    + sectionHtml(state, sid, errors)
    + `<div class="aistate" data-ai>${state.aiMessage ? esc(state.aiMessage) : ""}</div>`
    + `<div class="nav"><button type="button" class="ghost" data-act="prev">${esc(t.back)}</button>`
    + `<button type="button" data-act="next">${esc(state.step === steps.length - 1 ? t.review : t.next)}</button></div>`;
}

function summaryRows(state, sid) {
  const clean = state.result?.clean ?? {};
  const v = clean[sid];
  const lang = state.lang;
  if (v === undefined) return `<p class="empty">${esc(T(state).empty)}</p>`;
  if (sid === "summary") return `<p>${esc(v.text)}</p>`;
  if (sid === "skills") return `<p>${v.items.map(esc).join(" • ")}</p>`;
  if (sid === "personal") return `<p>${esc(v.full_name)}<br>${esc(v.job_title)} · ${esc(v.location)}<br><span dir="ltr">${esc(v.phone)} · ${esc(v.email)}</span></p>`;
  const label = (o) => o.label[lang];
  return v.map((e) => {
    if (sid === "experience") return `<p><b>${esc(e.job_title)}</b> · ${esc(e.company)}<br>${esc(core.formatDate(e.start, lang))} – ${esc(e.current ? state.spec.present[lang] : core.formatDate(e.end, lang))}<br>${[...e.duties, ...e.achievements].map((l) => "• " + esc(l)).join("<br>")}</p>`;
    if (sid === "education") return `<p><b>${esc(e.degree)}</b> · ${esc(e.institution)} ${esc(e.status === "expected" ? state.spec.output_labels.expected[lang] + " " : "")}${esc(core.formatDate(e.year, lang))}</p>`;
    if (sid === "certifications") return `<p><b>${esc(e.name)}</b> ${esc(e.issuer)} ${esc(core.formatDate(e.year, lang))}</p>`;
    if (sid === "projects") return `<p><b>${esc(e.name)}</b> · ${esc(e.role)}<br>${e.outcomes.map((l) => "• " + esc(l)).join("<br>")}</p>`;
    if (sid === "languages") return `<p>${esc(e.language)} · ${esc(label(state.spec.sections.languages.fields[1].options.find((o) => o.id === e.level)))}</p>`;
    return "";
  }).join("");
}

export function reviewHtml(state) {
  const t = T(state);
  const spec = state.spec;
  const tpl = core.findTemplate(spec, state.template);
  const result = state.result ?? core.validateAnswers(spec, state.template, state.lang, state.answers, state.serverDate);
  state.result = result;
  const blocks = result.errors.filter((e) => e.severity === "block");
  const sections = tpl.sections.map((s) => `<section class="rev"><h3>${esc(spec.sections[s.id].title[state.lang] || "")}
      <button type="button" class="ghost" data-act="edit" data-i="${stepsOf(spec, state.template).indexOf(s.id)}">${esc(t.edit)}</button></h3>${summaryRows(state, s.id)}</section>`).join("");
  const unused = result.unused.length ? `<section class="unused"><h3>${esc(t.unusedTitle)}</h3><p>${esc(t.unusedBody)}</p><p>${result.unused.map((id) => esc(spec.sections[id].title[state.lang])).join(" · ")}</p></section>` : "";
  const errs = blocks.length ? `<section class="blocks"><h3>${esc(t.fixFirst)}</h3>${blocks.map((e) => `<div class="err">${esc(e.message)} <button type="button" class="ghost" data-act="goto" data-f="${esc(e.field)}">${esc(t.goto)}</button></div>`).join("")}</section>` : "";
  const notes = state.auditDone ? `<section class="auditnotes"><h3>${esc(t.notes)}</h3>${(state.notes ?? []).length ? state.notes.map((n, i) => noteHtml(state, n, i)).join("") : `<p>${esc(state.aiMessage || t.noNotes)}</p>`}</section>` : "";
  return `<h1>${esc(t.reviewTitle)}</h1>${errs}${sections}${unused}${notes}
    <button type="button" class="ghost" data-act="audit">${esc(t.auditBtn)}</button>
    <label class="check approve"><input type="checkbox" data-act="approve"${state.approved ? " checked" : ""}> <span>${esc(t.approve)}</span></label>
    <div class="nav"><button type="button" class="ghost" data-act="prev">${esc(t.back)}</button>
    <button type="button" data-act="send"${state.approved && !blocks.length && !state.sending ? "" : " disabled"}>${esc(state.sending ? t.sending : t.send)}</button></div>`;
}

export function doneHtml(state) {
  const t = T(state);
  return `<h1>✅ ${esc(t.done)}</h1><p>${esc(t.doneBody)}</p>`;
}

export function errorScreenHtml(state, key, canRetry = true) {
  const t = T(state);
  return `<h1>${esc(t.title)}</h1><p class="err">${esc(t[key] ?? t.generic)}</p>${canRetry ? `<button type="button" data-act="reload">${esc(t.retry)}</button>` : ""}`;
}

// يرجع أخطاء القواعد التي تخص قسماً واحداً (للتحقق قبل «التالي»).
export function errorsForSection(result, sid) {
  return result.errors.filter((e) => e.field === sid || e.field.startsWith(sid + ".") || e.field.startsWith(sid + "["));
}

// يطبّق اقتراحاً على سطر داخل حقل نصي متعدد الأسطر.
export function applySuggestion(answers, note) {
  const { field, line } = noteTarget(note.field);
  if (line === null) { setPath(answers, field, note.suggestion); return; }
  const cur = getPath(answers, field);
  const lines = Array.isArray(cur) ? [...cur] : core.splitLines(cur);
  // الفهرس المرسل للخادم يخص الأسطر بعد إزالة الفراغ؛ نبحث عن النص الأصلي للأمان
  const at = lines.findIndex((l) => l.trim() === note.original);
  if (at < 0) return false;
  lines[at] = note.suggestion;
  setPath(answers, field, lines.join("\n"));
  return true;
}
