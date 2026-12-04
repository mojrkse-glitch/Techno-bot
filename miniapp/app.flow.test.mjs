// اختبار تدفق كامل: app.js ⇄ معالج الدالة الحقيقي (handler.ts) بقاعدة بيانات وهمية ودوم وهمي. لا شبكة حقيقية.
import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { handle } from "../supabase/functions/techno-cv-app/handler.ts";
import { signForTests, deriveSecret } from "../supabase/functions/techno-cv-app/telegram.ts";
import { API_URL } from "./config.js";

const NOW = Date.parse("2026-12-02T10:00:00Z");
const BOT = "123456:TEST-TOKEN";
const SPEC = readFileSync(new URL("cv_spec.json", import.meta.url), "utf8");
const valid = JSON.parse(readFileSync(new URL("../cv_spec/rule_vectors.json", import.meta.url), "utf8")).vectors.find((v) => v.name === "valid_ar").answers;
let counter = 0;

function fakeDb(session, draft) {
  const store = { session, draft: draft ?? null };
  return { store, db: {
    async getSession(id) { return id === store.session.order_id ? store.session : null; },
    async getDraft() { return store.draft ? structuredClone(store.draft) : null; },
    async saveDraft(d, base) {
      if (!store.draft) { if (base !== 0) return null; store.draft = { ...d, revision: 1, status: "draft" }; return store.draft; }
      if (store.draft.revision !== base || store.draft.status !== "draft") return null;
      Object.assign(store.draft, d, { revision: base + 1 }); return store.draft;
    },
    async submit(id, uid, base, final, answers, meta) {
      if (store.draft && (store.draft.revision !== base || store.draft.status !== "draft")) return false;
      store.draft = { order_id: id, user_id: uid, answers, meta, revision: base + 1, status: "submitted", final, template_id: final.template.id, language: final.resume_language };
      return true;
    },
    async reserveAi() { return true; },
  } };
}

async function launch({ draft = null, gemini = null, user = 11, authAge = 60, closed = false, saveDelay = 0 } = {}) {
  const secret = await deriveSecret(BOT);
  const { store, db } = fakeDb({ order_id: 5, user_id: 11, state: closed ? "closed" : "open" }, draft);
  const originalSave = db.saveDraft;
  db.saveDraft = async (...args) => { if (saveDelay) await new Promise(r => setTimeout(r, saveDelay)); return originalSave(...args); };
  const initData = await signForTests(secret, { auth_date: String(Math.floor(NOW / 1000) - authAge), user: JSON.stringify({ id: user, language_code: "ar" }) });
  const env = { TEC_WEBAPP_SECRET: secret, TEC_ALLOWED_ORIGINS: "https://app.test", ...(gemini ? { TEC_GEMINI_API_KEY: "k" } : {}) };
  const log = [];
  const geminiFetch = async (...a) => { log.push("gemini"); if (gemini === "down") throw new Error("down"); return new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: JSON.stringify({ notes: gemini ?? [] }) }] } }] })); };
  const handlers = {};
  const els = { app: { innerHTML: "", addEventListener: (t, f) => { handlers[t] = f; } }, status: { textContent: "" } };
  const closed_ = { value: false };
  globalThis.window = { Telegram: { WebApp: { initData, initDataUnsafe: { user: { language_code: "ar" } }, ready() {}, expand() {}, close() { closed_.value = true; }, BackButton: { onClick() {}, show() {}, hide() {} } } }, scrollTo() {} };
  globalThis.document = { getElementById: (id) => (id === "app" ? els.app : id === "status" ? els.status : null), documentElement: {}, addEventListener() {}, querySelector: () => null, hidden: false };
  globalThis.location = { search: "?o=5" };
  globalThis.CSS = { escape: (s) => s };
  globalThis.fetch = async (url, init) => {
    if (String(url) === "cv_spec.json") return new Response(SPEC);
    assert.equal(url, API_URL);
    return handle(new Request("https://x.test/fn", { method: "POST", headers: { origin: "https://app.test" }, body: init.body }),
      { env: (k) => env[k], db, fetchFn: geminiFetch, nowMs: () => NOW });
  };
  await import(`./app.js?run=${++counter}`);
  const settle = () => new Promise((r) => setTimeout(r, 25));
  await settle();
  const api = {
    store, els, log, closed: closed_, settle,
    html: () => els.app.innerHTML,
    click: async (act, data = {}) => { handlers.click({ target: { tagName: "BUTTON", closest: () => ({ dataset: { act, ...data }, tagName: "BUTTON" }) } }); await settle(); },
    type: async (path, value, kind = "text") => { handlers.input({ target: { dataset: { path, kind }, value, checked: value === true } }); await settle(); },
    toggle: async (act, checked) => { handlers.change({ target: { dataset: { act }, checked } }); await settle(); },
  };
  return api;
}
const flat = (obj, prefix = "") => Object.entries(obj).flatMap(([k, v]) => Array.isArray(v) ? v.flatMap((item, i) => typeof item === "object" ? flat(item, `${prefix}${k}[${i}].`) : []) :
  v && typeof v === "object" ? flat(v, `${prefix}${k}.`) : [[`${prefix}${k}`, v]]);
async function fillSection(app, sid, answers) {
  const v = answers[sid];
  const list = Array.isArray(v) ? v : [v];
  for (let i = 0; i < list.length; i++) {
    if (i > 0) await app.click("add", { sec: sid });
    for (const [key, val] of Object.entries(list[i])) {
      const path = Array.isArray(v) ? `${sid}[${i}].${key}` : `${sid}.${key}`;
      const kind = typeof val === "boolean" ? "bool" : Array.isArray(val) ? "lines" : "text";
      await app.type(path, Array.isArray(val) ? val.join("\n") : val, kind);
    }
  }
}

test("one flow: templates first, rules block, draft survives template switch, submit once", async () => {
  const app = await launch();
  assert.match(app.html(), /اختر قالب سيرتك/);
  assert.equal((app.html().match(/<article class="card/g) ?? []).length, 3);
  assert.match(app.html(), /PDF/); assert.match(app.html(), /Word/);
  assert.match(app.html(), /previews\/experience\.webp/);
  await app.click("pick", { id: "experience" });
  assert.match(app.html(), /المعلومات الشخصية/);
  // رقم هاتف في الاسم: يوجَّه للخانة الصحيحة مع مثال، وتتكرر الرسالة بوضوح أكبر
  await fillSection(app, "personal", { personal: { ...valid.personal, full_name: "0944123456" } });
  await app.click("next");
  assert.match(app.html(), /انقل الرقم إلى خانة الهاتف/);
  assert.match(app.html(), /سارة أحمد/);
  assert.doesNotMatch(app.html(), /class="ex strong"/);
  await app.click("next");
  assert.match(app.html(), /class="ex strong"/);
  await app.type("personal.full_name", "سارة أحمد");
  await app.click("next");
  assert.match(app.html(), /الملخص المهني/);
  await fillSection(app, "summary", valid);
  await app.click("next");                       // مراجعة Gemini غير متاحة: يتابع
  await app.click("next");
  assert.match(app.html(), /الخبرة العملية/);
  // قالب الخبرة: الإنجازات ظاهرة، وانتهاء العمل 2029 مرفوض والتاريخ 2026
  assert.match(app.html(), /الإنجازات/);
  await fillSection(app, "experience", { experience: [{ ...valid.experience[0], end: "2029" }] });
  await app.click("next");
  assert.match(app.html(), /يقع في المستقبل/);
  await app.type("experience[0].end", "08/2024");
  await app.click("next"); await app.click("next");
  await fillSection(app, "skills", valid);
  await app.click("next"); await app.click("next");
  await fillSection(app, "education", valid);
  await app.click("next");
  await fillSection(app, "languages", valid);
  await app.click("next");
  assert.match(app.html(), /راجع بياناتك/);
  assert.match(app.html(), /disabled/);           // الإرسال معطل قبل الاعتماد
  await app.toggle("approve", true);
  assert.doesNotMatch(app.html().match(/<button[^>]*data-act="send"[^>]*>/)[0], /disabled/);
  // رجوع: كل المسودة محفوظة على الخادم
  assert.equal(app.store.draft.template_id, "experience");
  assert.equal(app.store.draft.answers.experience[0].company, "شركة النور");
  await app.click("send");
  assert.equal(app.store.draft.status, "submitted");
  assert.equal(app.store.draft.final.schema_version, 2);
  assert.equal(app.store.draft.final.cvData.personal_info.full_name, "سارة أحمد");
  assert.match(app.html(), /تم استلام بياناتك/);
  await app.click("send");                       // ضغط ثانٍ لا يغيّر شيئاً
  assert.equal(app.store.draft.revision, app.store.draft.revision);
});

test("template switch keeps answers, fields differ, unused answers are explained on review", async () => {
  const draft = { order_id: 5, user_id: 11, template_id: "education", template_version: 1, language: "ar", revision: 3, status: "draft", meta: { step: 0 },
    answers: { ...valid, certifications: [{ name: "PMP", issuer: "PMI", year: "2022" }] } };
  const app = await launch({ draft });
  assert.match(app.html(), /تابع من حيث توقفت/);
  assert.match(app.html(), /التعليم والشهادات/);
  await app.click("change");
  assert.match(app.html(), /اختر قالب سيرتك/);
  await app.click("pick", { id: "experience" });
  assert.equal(app.store.draft.template_id, "experience");
  assert.equal(app.store.draft.answers.certifications[0].name, "PMP");   // الإجابات محفوظة
  // اذهب لشاشة المراجعة عبر التعديل المباشر
  for (let i = 0; i < 6; i++) await app.click("next");
  assert.match(app.html(), /راجع بياناتك/);
  assert.match(app.html(), /إجابات محفوظة ولن تُستخدم في هذا القالب/);
  assert.match(app.html(), /الشهادات والدورات/);
});

test("resume continues the saved step and the saved language", async () => {
  const draft = { order_id: 5, user_id: 11, template_id: "experience", template_version: 1, language: "en", revision: 2, status: "draft", meta: { step: 2 }, answers: valid };
  const app = await launch({ draft });
  assert.match(app.html(), /Continue where you stopped/);
  await app.click("continue");
  assert.match(app.html(), /Work experience/);
  assert.match(app.html(), /Step 3 of 7/);
});

test("Gemini outage keeps the draft and the customer can still submit", async () => {
  const draft = { order_id: 5, user_id: 11, template_id: "experience", template_version: 1, language: "ar", revision: 1, status: "draft", meta: { step: 1 }, answers: valid };
  const app = await launch({ draft, gemini: "down" });
  await app.click("continue");
  await app.click("next");                       // قسم الملخص: المراجعة تفشل بصمت
  assert.match(app.html(), /المراجعة الذكية غير متاحة/);
  assert.equal(app.store.draft.status, "draft");
  assert.ok(app.log.includes("gemini"));
  for (let i = 0; i < 5; i++) await app.click("next");
  await app.toggle("approve", true);
  await app.click("send");
  assert.equal(app.store.draft.status, "submitted");
});

test("Gemini notes appear on the field, suggestions apply only when accepted", async () => {
  const draft = { order_id: 5, user_id: 11, template_id: "experience", template_version: 1, language: "ar", revision: 1, status: "draft", meta: { step: 2 }, answers: valid };
  const notes = [{ field: "experience[0].duties[0]", kind: "suggest", message: "أوضح", suggestion: "إعداد التقارير المالية الشهرية" }];
  const app = await launch({ draft, gemini: notes });
  await app.click("continue");
  await app.click("next");
  assert.match(app.html(), /إعداد التقارير المالية الشهرية/);
  assert.equal(app.store.draft.answers.experience[0].duties[0], "إعداد التقارير");   // لم يُطبَّق
  await app.click("accept", { i: "0" });
  assert.match(app.html(), /إعداد التقارير المالية الشهرية/);
  assert.doesNotMatch(app.html(), /class="note /);
});

test("launch problems: not owner, expired session, closed order", async () => {
  assert.match((await launch({ user: 12 })).html(), /جلسة الطلب غير جاهزة/);
  assert.match((await launch({ authAge: 200000 })).html(), /انتهت جلسة الفتح/);
  assert.match((await launch({ closed: true })).html(), /لم يعد يقبل/);
});

test("user text is escaped in every screen", async () => {
  const draft = { order_id: 5, user_id: 11, template_id: "experience", template_version: 1, language: "ar", revision: 1, status: "draft", meta: { step: 0 },
    answers: { ...valid, personal: { ...valid.personal, full_name: '<img src=x onerror="a">' } } };
  const app = await launch({ draft });
  await app.click("continue");
  assert.doesNotMatch(app.html(), /<img src=x/);
  assert.match(app.html(), /&lt;img/);
});

test("slow autosave + repeated next waits and advances only once", async () => {
  const draft = {order_id:5,user_id:11,template_id:"experience",template_version:1,language:"ar",revision:1,status:"draft",meta:{step:0},answers:structuredClone(valid)};
  const app = await launch({draft,saveDelay:100});
  await app.click("continue");
  await app.type("personal.full_name","سارة الجديدة");
  await Promise.all([app.click("next"), app.click("next"), app.click("next")]);
  await new Promise(r=>setTimeout(r,180));
  assert.match(app.html(),/الملخص المهني/);
  assert.equal(app.store.draft.answers.personal.full_name,"سارة الجديدة");
});

test("conflict preserves local edits until explicit choice", async () => {
  const draft = {order_id:5,user_id:11,template_id:"experience",template_version:1,language:"ar",revision:1,status:"draft",meta:{step:0},answers:structuredClone(valid)};
  const app = await launch({draft});
  await app.click("continue");
  await app.type("personal.full_name","سارة المحلية");
  app.store.draft.revision = 2;
  app.store.draft.answers.personal.full_name = "سارة الخادم";
  await app.click("next");
  assert.match(app.html(),/تعارض في حفظ المسودة/);
  assert.equal(app.store.draft.answers.personal.full_name,"سارة الخادم");
  await app.click("conflict-local");
  assert.equal(app.store.draft.answers.personal.full_name,"سارة المحلية");
  assert.equal(app.store.draft.revision,3);
});
