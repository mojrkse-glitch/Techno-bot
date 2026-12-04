// Techno Pay CV 3.0 · ربط الواجهة: Telegram WebApp + واجهة الخادم (Supabase Edge Function) + حفظ المسودة تلقائياً.
import * as core from "./cv_core.js";
import { API_URL } from "./config.js";
import * as ui from "./ui.js";

const spec = await (await fetch("cv_spec.json")).json();
const tg = window.Telegram?.WebApp;
const root = document.getElementById("app");
const statusEl = document.getElementById("status");
const orderId = Number(new URLSearchParams(location.search).get("o"));
const initData = tg?.initData ?? "";
const guess = (tg?.initDataUnsafe?.user?.language_code ?? "ar").startsWith("en") ? "en" : "ar";

const state = {
  spec, lang: guess, view: "boot", template: null, answers: {}, step: 0, revision: 0, notes: [], errCounts: {}, reviewed: {},
  serverDate: new Date().toISOString(), enabled: null, approved: false, result: null, auditDone: false, sending: false, aiMessage: "", errors: [],
};
const T = () => ui.UI[state.lang];

function paint(html) {
  document.documentElement.lang = state.lang;
  document.documentElement.dir = state.lang === "ar" ? "rtl" : "ltr";
  root.innerHTML = html;
}
const say = (text) => { statusEl.textContent = text ?? ""; };

// ───────── الشبكة ─────────
async function api(action, extra = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 25000);
  try {
    const res = await fetch(API_URL, {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: ctl.signal,
      body: JSON.stringify({ initData, order_id: orderId, action, template_id: state.template, language: state.lang,
        answers: state.answers, base_revision: state.revision, step: state.step, ...extra }),
    });
    const data = await res.json().catch(() => ({ ok: false, error: "generic" }));
    return { status: res.status, ...data };
  } catch {
    return { ok: false, error: "network", status: 0 };
  } finally { clearTimeout(timer); }
}
const fatal = { order_not_found: "sessionMissing", order_closed: "orderClosed", already_submitted: "already", init_invalid: "expired", init_expired: "expired", init_missing: "openInTelegram", network: "networkError", server_not_configured: "generic" };

// ───────── الحفظ التلقائي ─────────
let saveTimer = null, saveChain = Promise.resolve(true), conflict = null, busy = false, finished = false;
let dirty = false, editVersion = 0;
function markDirty() {
  dirty = true; editVersion++;
  tg?.enableClosingConfirmation?.();
}
function scheduleSave() {
  if (finished) return;
  markDirty(); clearTimeout(saveTimer); saveTimer = setTimeout(save, 1200); say(T().saving);
}
function finish() {
  finished = true; dirty = false; clearTimeout(saveTimer);
  tg?.disableClosingConfirmation?.(); state.view = "done"; render();
  setTimeout(() => tg?.close(), 3500);
}
function save() {
  clearTimeout(saveTimer);
  if (finished || !state.template) return Promise.resolve(true);
  saveChain = saveChain.catch(() => false).then(async () => {
    if (finished || conflict) return false;
    const version = editVersion;
    const r = await api("save");
    if (r.ok) {
      state.revision = r.revision;
      if (version === editVersion) { dirty = false; tg?.disableClosingConfirmation?.(); say(T().savedAt); }
      return true;
    }
    if (r.error === "already_submitted") { finish(); return false; }
    if (r.error === "revision_conflict") {
      const latest = await api("load");
      if (latest.ok && latest.draft?.status === "draft") {
        conflict = latest.draft;
        state.approved = false;
        render();
      }
      say(T().conflict);
    } else {
      say(T().saveFail);
      if (!finished && dirty) saveTimer = setTimeout(save, 5000);
    }
    return false;
  });
  return saveChain;
}
function resolveConflict(useLocal) {
  if (!conflict) return;
  const d = conflict; conflict = null;
  state.revision = d.revision; state.approved = false; state.errors = [];
  state.result = null; state.notes = []; state.reviewed = {};
  if (!useLocal) {
    Object.assign(state, { answers: d.answers ?? {}, lang: d.language ?? state.lang,
      template: d.template_id ?? state.template, step: d.meta?.step ?? 0 });
    dirty = false; tg?.disableClosingConfirmation?.();
  } else { markDirty(); }
  state.step = Math.min(state.step, ui.stepsOf(spec,state.template).length - 1);
  state.view = "form"; render();
  if (useLocal) save();
}

// ───────── التنقل ─────────
function render() {
  if (conflict) {
    paint(state.lang === "ar"
      ? '<section class="card"><h2>تعارض في حفظ المسودة</h2><p>لم تُحذف تعديلاتك. اختر النسخة التي تريد الاحتفاظ بها. اختيار نسختك سيستبدل نسخة الخادم بعد موافقتك.</p><button data-act="conflict-local">الاحتفاظ بتعديلاتي</button><button data-act="conflict-server">تحميل نسخة الخادم</button></section>'
      : '<section class="card"><h2>Draft conflict</h2><p>Your edits are still here. Choose which version to keep. Keeping your edits replaces the server draft.</p><button data-act="conflict-local">Keep my edits</button><button data-act="conflict-server">Load server draft</button></section>');
    return;
  }
  if (state.view === "templates") paint(ui.templatesHtml(state));
  else if (state.view === "resume") paint(ui.resumeHtml(state));
  else if (state.view === "form") paint(ui.formHtml(state, state.errors));
  else if (state.view === "review") paint(ui.reviewHtml(state));
  else if (state.view === "done") paint(ui.doneHtml(state));
  syncBack();
}
function syncBack() {
  if (!tg?.BackButton) return;
  if (["form", "review"].includes(state.view)) tg.BackButton.show(); else tg.BackButton.hide();
}
tg?.BackButton?.onClick(() => { if (!busy && !state.sending && !conflict) prev(); });
function prev() {
  if (state.view === "review") { state.view = "form"; state.step = ui.stepsOf(spec, state.template).length - 1; }
  else if (state.view === "form") { if (state.step > 0) state.step--; else state.view = "templates"; }
  state.errors = []; render(); window.scrollTo(0, 0); if (state.template) scheduleSave();
}

function validate() {
  state.result = core.validateAnswers(spec, state.template, state.lang, state.answers, state.serverDate);
  return state.result;
}
function noteBlocks(errors) { errors.filter((e) => e.severity === "block").forEach((e) => { state.errCounts[e.field] = (state.errCounts[e.field] ?? 0) + 1; }); }

async function next() {
  const steps = ui.stepsOf(spec, state.template);
  const sid = steps[state.step];
  const result = validate();
  const errs = ui.errorsForSection(result, sid);
  const blocks = errs.filter((e) => e.severity === "block");
  state.errors = errs;
  if (blocks.length) {
    noteBlocks(blocks); render();
    document.querySelector(".err")?.scrollIntoView({ block: "center", behavior: "smooth" });
    return;
  }
  if (!await save()) return;
  if (!state.reviewed[sid] && ["summary", "experience", "projects", "skills"].includes(sid)) {
    state.reviewed[sid] = true;
    say(T().checking);
    const r = await api("review", { scope: "section", section: sid });
    say("");
    if (r.ok && r.ai?.available) {
      state.notes = [...state.notes.filter((n) => !n.field.startsWith(sid)), ...r.notes];
      if (r.notes.length) { state.aiMessage = ""; render(); return; }       // يرى العميل الملاحظات ثم يضغط التالي
    } else if (r.ok) state.aiMessage = T().aiOff;
  }
  if (state.step < steps.length - 1) { state.step++; state.errors = []; render(); window.scrollTo(0, 0); }
  else { state.view = "review"; state.approved = false; state.auditDone = false; render(); window.scrollTo(0, 0); await audit(true); }
  scheduleSave();
}

async function audit(silent = false) {
  say(T().checking);
  const r = await api("review", { scope: "full" });
  say("");
  state.auditDone = true;
  if (r.ok && r.ai?.available) { state.notes = r.notes; state.aiMessage = ""; }
  else { state.notes = []; state.aiMessage = T().aiOff; }
  if (state.view === "review") render();
}

async function send() {
  if (finished || !state.approved || state.sending || conflict) return;
  const result = validate();
  if (result.errors.some((e) => e.severity === "block")) { render(); return; }
  state.sending = true; render();
  if (!await save()) { state.sending = false; render(); return; }
  if (!state.approved) { state.sending = false; render(); return; }
  const r = await api("submit", { approved: true });
  state.sending = false;
  if (r.ok || r.error === "already_submitted") { finish(); return; }
  if (r.error === "validation") { noteBlocks([]); state.result = { ...state.result, errors: r.errors, unused: state.result?.unused ?? [] }; state.revision = r.revision ?? state.revision; render(); return; }
  if (r.error === "revision_conflict") { state.approved = false; await save(); render(); return; }
  state.approved = false; render(); say(T().saveFail);
}

// ───────── الأحداث ─────────
root.addEventListener("input", (e) => {
  if (busy || state.sending || finished || conflict) return;
  const el = e.target;
  const path = el.dataset?.path;
  if (!path) return;
  const kind = el.dataset.kind;
  ui.setPath(state.answers, path, kind === "bool" ? el.checked : el.value);
  state.result = null; state.approved = false;
  const sid = path.split(/[.[]/)[0];
  state.reviewed[sid] = false;
  const errs = document.querySelector(`[data-errs="${CSS.escape(path)}"]`);
  if (errs) errs.innerHTML = "";
  scheduleSave();
});
root.addEventListener("change", (e) => {
  if (busy || state.sending || finished || conflict) return;
  const el = e.target;
  if (el.dataset?.act === "approve") { state.approved = el.checked; render(); return; }
  if (el.dataset?.path && (el.dataset.kind === "bool" || el.dataset.path.endsWith(".status"))) render();
});
root.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act]");
  if (!el || el.tagName === "INPUT") return;
  const act = el.dataset.act;
  if (finished || busy || state.sending) return;
  if (conflict) { if (act === "conflict-local" || act === "conflict-server") resolveConflict(act === "conflict-local"); return; }
  if (act === "lang") { state.lang = el.dataset.v; render(); if (state.template) scheduleSave(); }
  else if (act === "pick") { state.template = el.dataset.id; state.step = 0; state.view = "form"; state.notes = []; state.reviewed = {}; state.errors = []; state.approved = false; render(); window.scrollTo(0, 0); markDirty(); clearTimeout(saveTimer); save(); }
  else if (act === "continue") { state.view = "form"; render(); }
  else if (act === "change") { state.view = "templates"; render(); }
  else if (act === "next") { busy = true; root.inert = true; try { await next(); } finally { root.inert = false; busy = false; } }
  else if (act === "prev") prev();
  else if (act === "add") { (state.answers[el.dataset.sec] ??= []).push({}); render(); scheduleSave(); }
  else if (act === "remove") { state.answers[el.dataset.sec].splice(Number(el.dataset.i), 1); state.reviewed[el.dataset.sec] = false; render(); scheduleSave(); }
  else if (act === "accept") { const n = state.notes[Number(el.dataset.i)]; if (n) { ui.applySuggestion(state.answers, n); state.notes.splice(Number(el.dataset.i), 1); state.result = null; state.approved = false; render(); scheduleSave(); } }
  else if (act === "dismiss") { state.notes.splice(Number(el.dataset.i), 1); render(); }
  else if (act === "edit") { state.step = Number(el.dataset.i); state.view = "form"; state.errors = []; state.approved = false; render(); window.scrollTo(0, 0); scheduleSave(); }
  else if (act === "goto") { const sid = el.dataset.f.split(/[.[]/)[0]; state.step = ui.stepsOf(spec, state.template).indexOf(sid); state.view = "form"; state.approved = false; state.errors = validate().errors; render(); scheduleSave(); document.getElementById(`f-${el.dataset.f}`)?.scrollIntoView({ block: "center" }); }
  else if (act === "audit") { busy = true; root.inert = true; try { await audit(); } finally { root.inert = false; busy = false; } }
  else if (act === "send") { busy = true; root.inert = true; try { await send(); } finally { root.inert = false; busy = false; } }
  else if (act === "reload") boot();
});
document.addEventListener("visibilitychange", () => { if (document.hidden && dirty && !finished) { clearTimeout(saveTimer); save(); } });

// ───────── البدء ─────────
async function boot() {
  tg?.ready(); tg?.expand();
  if (!initData || !Number.isSafeInteger(orderId) || orderId < 1) { paint(ui.errorScreenHtml(state, "openInTelegram", false)); return; }
  paint("<p>…</p>");
  const r = await api("load");
  if (!r.ok) { paint(ui.errorScreenHtml(state, fatal[r.error] ?? "generic", !["order_closed", "already_submitted"].includes(r.error))); return; }
  state.enabled = r.templates; state.serverDate = r.server_date;
  if (r.spec_version !== spec.spec_version) say("v" + r.spec_version);
  if (r.draft?.status === "submitted") { paint(ui.errorScreenHtml(state, "already", false)); return; }
  if (r.draft?.template_id && r.templates.includes(r.draft.template_id)) {
    Object.assign(state, { template: r.draft.template_id, lang: r.draft.language ?? state.lang, answers: r.draft.answers ?? {}, revision: r.draft.revision, step: Math.min(r.draft.meta?.step ?? 0, ui.stepsOf(spec, r.draft.template_id).length - 1) });
    state.view = "resume";
  } else { if (r.draft) { state.answers = r.draft.answers ?? {}; state.revision = r.draft.revision; state.lang = r.draft.language ?? state.lang; } state.view = "templates"; }
  render();
}
boot();
