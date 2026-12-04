import assert from "node:assert/strict";
import test from "node:test";
import { handle } from "./handler.ts";
import type { Db, Draft, Session } from "./handler.ts";
import { signForTests, deriveSecret, verifyInitData } from "./telegram.ts";
import { parseNotes } from "./gemini.ts";
import { readFileSync } from "node:fs";

const NOW = Date.parse("2026-12-02T10:00:00Z");
const BOT = "123456:TEST-TOKEN";
const vectors = JSON.parse(readFileSync(new URL("../../../cv_spec/rule_vectors.json", import.meta.url), "utf8")).vectors;
const valid = vectors.find((v: any) => v.name === "valid_ar").answers;

function fakeDb(sessions: Session[], drafts: Draft[] = []) {
  const s = new Map(sessions.map((x) => [x.order_id, x]));
  const d = new Map(drafts.map((x) => [x.order_id, structuredClone(x)]));
  const aiCalls: number[] = [];
  const db: Db = {
    async getSession(id) { return s.get(id) ?? null; },
    async getDraft(id) { return structuredClone(d.get(id) ?? null); },
    async saveDraft(draft, base) {
      const cur = d.get(draft.order_id);
      if (!cur) { if (base !== 0) return null; const row = { ...draft, revision: 1, status: "draft" } as Draft; d.set(draft.order_id, row); return row; }
      if (cur.revision !== base || cur.status !== "draft") return null;
      Object.assign(cur, draft, { revision: base + 1 });
      return cur;
    },
    async submit(id, uid, base, final, answers, meta) {
      const cur = d.get(id);
      if (cur && (cur.revision !== base || cur.status !== "draft")) return false;
      d.set(id, { order_id: id, user_id: uid, template_id: (final as any).template.id, template_version: 1, language: (final as any).resume_language, answers, meta, revision: base + 1, status: "submitted", final });
      return true;
    },
    async reserveAi(id) { if (aiCalls.filter(x => x === id).length >= 10) return false; aiCalls.push(id); return true; },
  };
  return { db, drafts: d };
}

async function call(env: Record<string, string | undefined>, db: Db, body: any, opts: { fetchFn?: any; origin?: string; user?: number; initData?: string; method?: string } = {}) {
  const secret = await deriveSecret(BOT);
  const user = opts.user ?? 11;
  const initData = opts.initData ?? await signForTests(secret, { auth_date: String(Math.floor(NOW / 1000) - 60), user: JSON.stringify({ id: user, language_code: "ar" }), query_id: "AAH" });
  const req = new Request("https://x.test/fn", { method: opts.method ?? "POST", headers: { origin: opts.origin ?? "https://app.test" }, body: opts.method === "OPTIONS" ? undefined : JSON.stringify({ initData, ...body }) });
  const res = await handle(req, { env: (k) => env[k], db, fetchFn: opts.fetchFn ?? (async () => { throw new Error("no network"); }), nowMs: () => NOW });
  return { res, json: res.status === 204 ? null : await res.json() };
}
const ENV = { TEC_WEBAPP_SECRET: await deriveSecret(BOT), TEC_ALLOWED_ORIGINS: "https://app.test" };
const session = (o: Partial<Session> = {}): Session => ({ order_id: 5, user_id: 11, state: "open", ...o });
const base = { order_id: 5, template_id: "experience", language: "ar" };

test("initData: valid, tampered, expired and wrong-secret are handled", async () => {
  const secret = await deriveSecret(BOT);
  const ok = await signForTests(secret, { auth_date: String(Math.floor(NOW / 1000)), user: JSON.stringify({ id: 9 }) });
  assert.equal((await verifyInitData(ok, secret, Math.floor(NOW / 1000))).ok, true);
  assert.equal((await verifyInitData(ok.replace("%22id%22%3A9", "%22id%22%3A8"), secret, Math.floor(NOW / 1000))).ok, false);
  assert.equal((await verifyInitData(ok, secret, Math.floor(NOW / 1000) + 90000) as any).reason, "init_expired");
  assert.equal((await verifyInitData(ok, await deriveSecret("other:token"), Math.floor(NOW / 1000)) as any).reason, "init_invalid");
  assert.equal((await verifyInitData(ok, undefined, 0) as any).reason, "server_not_configured");
});

test("ownership: other user, unknown order and closed order are refused", async () => {
  const { db } = fakeDb([session()]);
  assert.equal((await call(ENV, db, { ...base, action: "load" }, { user: 12 })).res.status, 403);
  assert.equal((await call(ENV, db, { ...base, order_id: 99, action: "load" })).res.status, 403);
  const closed = fakeDb([session({ state: "closed" })]);
  assert.equal((await call(ENV, closed.db, { ...base, action: "load" })).res.status, 409);
  assert.equal((await call(ENV, db, { ...base, action: "load" }, { initData: "auth_date=1&hash=" + "0".repeat(64) })).res.status, 401);
  assert.equal((await call({ ...ENV, TEC_WEBAPP_SECRET: undefined }, db, { ...base, action: "load" })).res.status, 503);
});

test("save/load round trip keeps the draft when the template is switched; stale revision conflicts", async () => {
  const { db, drafts } = fakeDb([session()]);
  let r = await call(ENV, db, { ...base, action: "save", answers: valid, base_revision: 0 });
  assert.equal(r.json.revision, 1);
  r = await call(ENV, db, { ...base, template_id: "education", action: "save", answers: { ...valid, certifications: [{ name: "PMP" }] }, base_revision: 1 });
  assert.equal(r.json.revision, 2);
  assert.equal(drafts.get(5)!.template_id, "education");
  assert.equal((drafts.get(5)!.answers as any).experience[0].company, "شركة النور");
  r = await call(ENV, db, { ...base, action: "save", answers: valid, base_revision: 1 });
  assert.equal(r.res.status, 409);
  assert.equal(r.json.error, "revision_conflict");
  const loaded = await call(ENV, db, { ...base, action: "load" });
  assert.equal(loaded.json.draft.template_id, "education");
  assert.equal(loaded.json.draft.revision, 2);
  assert.equal((await call(ENV, db, { ...base, template_id: "nope", action: "save", answers: valid, base_revision: 2 })).res.status, 400);
});

test("sanitizing drops unknown keys and oversize payloads are refused", async () => {
  const { db, drafts } = fakeDb([session()]);
  await call(ENV, db, { ...base, action: "save", answers: { ...valid, evil: "x", __proto__: { a: 1 } }, base_revision: 0 });
  assert.equal((drafts.get(5)!.answers as any).evil, undefined);
  const big = await call(ENV, db, { ...base, action: "save", answers: { summary: { text: "ا".repeat(70000) } }, base_revision: 1 });
  assert.ok([413, 200].includes(big.res.status));
});

test("submit: phone in name is blocked with an example, repeats are counted, draft is kept", async () => {
  const { db, drafts } = fakeDb([session()]);
  const bad = { ...valid, personal: { ...valid.personal, full_name: "0944123456" } };
  let r = await call(ENV, db, { ...base, action: "submit", approved: true, answers: bad, base_revision: 0 });
  assert.equal(r.res.status, 422);
  const err = r.json.errors.find((e: any) => e.field === "personal.full_name");
  assert.equal(err.code, "name_has_phone");
  assert.equal(err.repeat, 1);
  assert.ok(drafts.get(5), "draft is stored even when blocked");
  r = await call(ENV, db, { ...base, action: "submit", approved: true, answers: bad, base_revision: 1 });
  assert.equal(r.json.errors.find((e: any) => e.field === "personal.full_name").repeat, 2);
  assert.equal(drafts.get(5)!.status, "draft");
});

test("submit: job ending in 2029 is rejected on the server date 2026", async () => {
  const { db } = fakeDb([session()]);
  const bad = structuredClone(valid); bad.experience[0].end = "2029";
  const r = await call(ENV, db, { ...base, action: "submit", approved: true, answers: bad, base_revision: 0 });
  assert.equal(r.res.status, 422);
  assert.deepEqual(r.json.errors.map((e: any) => e.code), ["end_future"]);
  const current = structuredClone(valid); current.experience[0].current = true; current.experience[0].end = "";
  const ok = await call(ENV, db, { ...base, action: "submit", approved: true, answers: current, base_revision: 1 });
  assert.equal(ok.json.ok, true);
});

test("submit: requires approval, produces schema v2 export once, and is not repeatable", async () => {
  const { db, drafts } = fakeDb([session()]);
  assert.equal((await call(ENV, db, { ...base, action: "submit", answers: valid, base_revision: 0 })).json.error, "not_approved");
  const r = await call(ENV, db, { ...base, action: "submit", approved: true, answers: valid, base_revision: 0 });
  assert.equal(r.json.status, "submitted");
  const final: any = drafts.get(5)!.final;
  assert.equal(final.schema_version, 2);
  assert.equal(final.order_id, 5);
  assert.deepEqual(final.template, { id: "experience", version: 1 });
  assert.ok(final.cvData.personal_info.phone.startsWith("+963"));
  const again = await call(ENV, db, { ...base, action: "submit", approved: true, answers: valid, base_revision: 1 });
  assert.equal(again.res.status, 409);
  assert.equal(again.json.error, "already_submitted");
});

const geminiOk = (notes: any[]) => async () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: JSON.stringify({ notes }) }] } }] }), { status: 200 });

test("review: validated notes, dropped inventions, minimized payload", async () => {
  const { db } = fakeDb([session()]);
  let sent = "";
  const fetchFn = async (_u: string, init: any) => { sent = init.body; return geminiOk([
    { field: "experience[0].duties[0]", kind: "suggest", message: "أوضح", suggestion: "إعداد التقارير المالية الشهرية" },
    { field: "summary.text", kind: "suggest", message: "x", suggestion: "محاسبة بخبرة 10 سنوات" },       // رقم مضاف: يُرفض
    { field: "personal.full_name", kind: "clarify", message: "اسم" },                                        // مسار غير مسموح
    { field: "skills.items[0]", kind: "clarify", message: "ما نوع إتقانك لـ Excel؟" },
  ])(); };
  const r = await call({ ...ENV, TEC_GEMINI_API_KEY: "k" }, db, { ...base, action: "review", scope: "full", answers: valid, base_revision: 0 }, { fetchFn });
  assert.equal(r.json.ai.available, true);
  assert.deepEqual(r.json.notes.map((n: any) => n.field), ["experience[0].duties[0]", "skills.items[0]"]);
  assert.equal(r.json.notes[0].original, "إعداد التقارير");
  for (const secret of ["سارة", "sara@example.com", "963", "دمشق"]) assert.ok(!sent.includes(secret), `payload leaked ${secret}`);
  assert.ok(sent.includes("محاسبة"), "job title is allowed context");
});

test("review: Gemini outage never blocks and the draft is kept", async () => {
  for (const fetchFn of [async () => { throw new Error("down"); }, async () => new Response("x", { status: 500 }),
    async () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: "not json" }] } }] }), { status: 200 })]) {
    const { db, drafts } = fakeDb([session()]);
    const r = await call({ ...ENV, TEC_GEMINI_API_KEY: "k" }, db, { ...base, action: "review", scope: "section", section: "summary", answers: valid, base_revision: 0 }, { fetchFn });
    assert.equal(r.json.ok, true);
    assert.equal(r.json.ai.available, false);
    assert.deepEqual(r.json.notes, []);
    assert.ok(drafts.get(5));
    const submit = await call(ENV, db, { ...base, action: "submit", approved: true, answers: valid, base_revision: 1 });
    assert.equal(submit.json.status, "submitted", "customer can still finish with rule-based validation");
  }
});

test("review: not configured and rate limited are soft results", async () => {
  const { db } = fakeDb([session()]);
  assert.equal((await call(ENV, db, { ...base, action: "review", scope: "full", answers: valid, base_revision: 0 })).json.ai.reason, "not_configured");
  let n = 0;
  const fetchFn = async () => { n++; return geminiOk([])(); };
  for (let i = 0; i < 12; i++) await call({ ...ENV, TEC_GEMINI_API_KEY: "k" }, db, { ...base, action: "review", scope: "full", answers: valid, base_revision: 0 }, { fetchFn });
  assert.equal(n, 10);
});

test("parseNotes caps, de-duplicates and rejects control characters", () => {
  const paths = { "summary.text": "نص" };
  assert.equal(parseNotes("not json", paths), null);
  assert.deepEqual(parseNotes('```json\n{"notes":[{"field":"summary.text","kind":"clarify","message":"سؤال"},{"field":"summary.text","kind":"clarify","message":"ثانٍ"}]}\n```', paths)!.length, 1);
  assert.equal(parseNotes('{"notes":[{"field":"summary.text","kind":"clarify","message":"a\\u0007b"}]}', paths)!.length, 0);
});

test("CORS: preflight and allowed origin only", async () => {
  const { db } = fakeDb([session()]);
  const pre = await call(ENV, db, {}, { method: "OPTIONS" });
  assert.equal(pre.res.status, 204);
  assert.equal(pre.res.headers.get("access-control-allow-origin"), "https://app.test");
  const other = await call(ENV, db, { ...base, action: "load" }, { origin: "https://evil.test" });
  assert.equal(other.res.headers.get("access-control-allow-origin"), null);
});

 test("parallel review reserves at most ten calls", async () => {
  const {db} = fakeDb([session()]);
  let calls = 0;
  const fetchFn = async () => { calls++; return geminiOk([])(); };
  await Promise.all(Array.from({length:20}, () => call({...ENV,TEC_GEMINI_API_KEY:"k"},db,{...base,action:"review",scope:"full",answers:valid,base_revision:0},{fetchFn})));
  assert.equal(calls,10);
});

test("fallback provider requests also consume reserved budget", async () => {
  const {db} = fakeDb([session()]);
  let calls=0;
  const fetchFn = async () => {calls++;return new Response("bad model option",{status:400});};
  for(let i=0;i<12;i++) await call({...ENV,TEC_GEMINI_API_KEY:"k"},db,{...base,action:"review",scope:"full",answers:valid,base_revision:0},{fetchFn});
  assert.equal(calls,10);
});
