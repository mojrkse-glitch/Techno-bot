// معالج Techno CV App: كل الطلبات تمر بالتحقق من initData، ثم ملكية الطلب وحالته، ثم القواعد القطعية.
// الاعتماديات تُحقن (قاعدة البيانات، fetch، الوقت) فيُختبر المعالج في Node دون Deno.
import { verifyInitData } from "./telegram.ts";
import { callGemini, reviewPaths } from "./gemini.ts";
import * as coreModule from "../_shared/cv_core.js";
import specJson from "../_shared/cv_spec.json" with { type: "json" };

export type Session = { order_id: number; user_id: number; state: string; templates?: string[] | null; language?: string | null };
export type Draft = {
  order_id: number; user_id: number; template_id: string | null; template_version: number | null; language: string | null;
  answers: Record<string, unknown>; meta: Record<string, any>; revision: number; status: string; final?: unknown;
};
export interface Db {
  getSession(orderId: number): Promise<Session | null>;
  getDraft(orderId: number): Promise<Draft | null>;
  saveDraft(draft: Omit<Draft, "revision" | "status" | "final">, baseRevision: number): Promise<Draft | null>;
  submit(orderId: number, userId: number, baseRevision: number, final: unknown, answers: Record<string, unknown>, meta: Record<string, any>): Promise<boolean>;
  reserveAi(orderId: number, userId: number, userHour: number, userDay: number, globalDay: number): Promise<boolean>;
}
export type Deps = {
  env: (name: string) => string | undefined; db: Db; fetchFn: typeof fetch; nowMs: () => number;
  spec?: any; core?: any;
};

const MAX_BODY = 131072;
const quota = (raw: string | undefined, fallback: number) => { const n = Number(raw); return Number.isSafeInteger(n) && n > 0 ? n : fallback; };

const json = (body: unknown, status: number, headers: Record<string, string>) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers } });

export function corsHeaders(origin: string | null, allowed: string | undefined): Record<string, string> {
  const list = (allowed ?? "").split(",").map((s) => s.trim()).filter(Boolean);
  const ok = origin && list.includes(origin);
  return { ...(ok ? { "access-control-allow-origin": origin! } : {}), vary: "Origin", "access-control-allow-headers": "content-type", "access-control-allow-methods": "POST, OPTIONS", "access-control-max-age": "600" };
}

// يترك المفاتيح المعروفة فقط ويحدّ الأنواع والأطوال: المسودة قد تكون ناقصة لكنها لا تكون عشوائية.
export function sanitizeAnswers(spec: any, input: unknown): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (!input || typeof input !== "object" || Array.isArray(input)) return out;
  const clip = (v: any, depth: number): any => {
    if (typeof v === "string") return v.length > 2000 ? v.slice(0, 2000) : v;
    if (typeof v === "boolean") return v;
    if (depth > 4) return undefined;
    if (Array.isArray(v)) return v.slice(0, 40).map((x) => clip(x, depth + 1)).filter((x) => x !== undefined);
    if (v && typeof v === "object") {
      return Object.fromEntries(Object.entries(v).slice(0, 30).map(([k, x]) => [k.slice(0, 40), clip(x, depth + 1)]).filter(([, x]) => x !== undefined));
    }
    return undefined;
  };
  for (const key of Object.keys(spec.sections)) {
    const v = (input as any)[key];
    if (v !== undefined) { const c = clip(v, 0); if (c !== undefined) out[key] = c; }
  }
  return out;
}

export async function handle(req: Request, deps: Deps): Promise<Response> {
  const spec = deps.spec ?? specJson;
  const core = deps.core ?? coreModule;
  const cors = corsHeaders(req.headers.get("origin"), deps.env("TEC_ALLOWED_ORIGINS"));
  const reply = (body: unknown, status = 200) => json(body, status, cors);
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
  if (req.method !== "POST") return reply({ ok: false, error: "method" }, 405);
  const raw = await req.text();
  if (raw.length > MAX_BODY) return reply({ ok: false, error: "too_large" }, 413);
  let body: any;
  try { body = JSON.parse(raw); } catch { return reply({ ok: false, error: "bad_json" }, 400); }
  if (!body || typeof body !== "object") return reply({ ok: false, error: "bad_json" }, 400);

  const nowMs = deps.nowMs();
  const secret = deps.env("TEC_WEBAPP_SECRET") ?? (deps.env("TEC_BOT_TOKEN") ? await (await import("./telegram.ts")).deriveSecret(deps.env("TEC_BOT_TOKEN")!) : undefined);
  const init = await verifyInitData(body.initData, secret, Math.floor(nowMs / 1000), quota(deps.env("TEC_INITDATA_MAX_AGE"), 3600));
  if (!init.ok) return reply({ ok: false, error: init.reason }, init.reason === "server_not_configured" ? 503 : 401);

  const orderId = body.order_id;
  if (!Number.isSafeInteger(orderId) || orderId < 1) return reply({ ok: false, error: "bad_order" }, 400);
  const session = await deps.db.getSession(orderId);
  // لا نكشف الفرق بين طلب غير موجود وطلب لشخص آخر
  if (!session || session.user_id !== init.user.id) return reply({ ok: false, error: "order_not_found" }, 403);
  if (session.state !== "open") return reply({ ok: false, error: "order_closed" }, 409);

  const enabled = (id: string) => {
    const t = spec.templates.find((x: any) => x.id === id);
    return !!t && t.enabled !== false && (!session.templates || session.templates.includes(id));
  };
  const draft = await deps.db.getDraft(orderId);
  if (draft && draft.user_id !== init.user.id) return reply({ ok: false, error: "order_not_found" }, 403);
  const action = body.action;

  if (action === "load") {
    return reply({
      ok: true, spec_version: spec.spec_version, server_date: new Date(nowMs).toISOString(),
      templates: spec.templates.filter((t: any) => enabled(t.id)).map((t: any) => t.id),
      draft: draft ? { template_id: draft.template_id, template_version: draft.template_version, language: draft.language,
        answers: draft.answers, revision: draft.revision, status: draft.status, meta: { step: draft.meta?.step ?? null } } : null,
    });
  }
  if (draft?.status === "submitted") return reply({ ok: false, error: "already_submitted" }, 409);

  const lang = body.language === "en" ? "en" : body.language === "ar" ? "ar" : null;
  const templateId = typeof body.template_id === "string" ? body.template_id : null;
  if (!lang || !templateId || !enabled(templateId)) return reply({ ok: false, error: "bad_template" }, 400);
  const answers = sanitizeAnswers(spec, body.answers);
  if (JSON.stringify(answers).length > spec.max_answers_bytes) return reply({ ok: false, error: "too_large" }, 413);
  const base = Number.isInteger(body.base_revision) ? body.base_revision : -1;
  const current = draft?.revision ?? 0;
  const template = spec.templates.find((t: any) => t.id === templateId);

  if (action === "save") {
    if (base !== current) return reply({ ok: false, error: "revision_conflict", draft: draft && { template_id: draft.template_id, language: draft.language, answers: draft.answers, revision: draft.revision } }, 409);
    const meta = { ...(draft?.meta ?? {}), step: typeof body.step === "number" ? Math.max(0, Math.min(40, Math.trunc(body.step))) : (draft?.meta?.step ?? null) };
    const saved = await deps.db.saveDraft({ order_id: orderId, user_id: init.user.id, template_id: templateId, template_version: template.version, language: lang, answers, meta }, base);
    if (!saved) return reply({ ok: false, error: "revision_conflict" }, 409);
    return reply({ ok: true, revision: saved.revision });
  }

  if (action === "review") {
    const scope = body.scope === "full" ? "full" : "section";
    const section = typeof body.section === "string" && spec.sections[body.section] ? body.section : undefined;
    if (scope === "section" && !section) return reply({ ok: false, error: "bad_section" }, 400);
    const apiKey = deps.env("TEC_GEMINI_API_KEY");
    if (!apiKey) return reply({ ok: true, notes: [], ai: { available: false, reason: "not_configured" } });
    if (!draft) {
      // نحتاج صفاً لعدّاد الاستدعاءات: أنشئ مسودة فارغة قبل أول مراجعة
      await deps.db.saveDraft({ order_id: orderId, user_id: init.user.id, template_id: templateId, template_version: template.version, language: lang, answers, meta: {} }, 0);
    }
    const checked = core.validateAnswers(spec, templateId, lang, answers, new Date(nowMs).toISOString());
    const { paths, context } = reviewPaths(checked.clean, scope, section);
    if (!Object.keys(paths).length) return reply({ ok: true, notes: [], ai: { available: true } });
    const reserve = () => deps.db.reserveAi(orderId, init.user.id, quota(deps.env("TEC_AI_USER_HOUR"), 10),
      quota(deps.env("TEC_AI_USER_DAY"), 40), quota(deps.env("TEC_AI_GLOBAL_DAY"), 200));
    let reserved = false;
    try { reserved = await reserve(); }
    catch { return reply({ ok: true, notes: [], ai: { available: false, reason: "quota_unavailable" } }); }
    if (!reserved) return reply({ ok: true, notes: [], ai: { available: false, reason: "rate_limited" } });
    let first = true;
    const boundedFetch: typeof fetch = async (...args) => {
      if (first) first = false;
      else if (!await reserve()) return new Response("", {status:429});
      return deps.fetchFn(...args);
    };
    const result = await callGemini(boundedFetch, apiKey, deps.env("TEC_GEMINI_MODEL") ?? "gemini-2.5-flash", {
      language: lang, template: templateId, jobTitle: checked.clean.personal?.job_title ?? "", scope, paths, context,
    }, Number(deps.env("TEC_GEMINI_TIMEOUT_MS") ?? 12000));
    // تعطل Gemini لا يمنع التعبئة: يُحفظ كل شيء ويُعاد الرد بلا ملاحظات
    if (!result.ok) return reply({ ok: true, notes: [], ai: { available: false, reason: result.reason } });
    return reply({ ok: true, notes: result.notes, ai: { available: true } });
  }

  if (action === "submit") {
    if (body.approved !== true) return reply({ ok: false, error: "not_approved" }, 400);
    if (base !== current) return reply({ ok: false, error: "revision_conflict" }, 409);
    const result = core.validateAnswers(spec, templateId, lang, answers, new Date(nowMs).toISOString());
    const meta = { ...(draft?.meta ?? {}) };
    const counts: Record<string, number> = { ...(meta.block_counts ?? {}) };
    const blocks = result.errors.filter((e: any) => e.severity === "block");
    for (const e of blocks) counts[e.field] = (counts[e.field] ?? 0) + 1;
    if (blocks.length) {
      meta.block_counts = counts;
      const saved = await deps.db.saveDraft({ order_id: orderId, user_id: init.user.id, template_id: templateId, template_version: template.version, language: lang, answers, meta }, current);
      if (!saved) return reply({ ok: false, error: "revision_conflict" }, 409);
      // الأخطاء المتكررة في الخانة نفسها تعيد مثالاً صحيحاً ولا تُلغي الطلب أو المسودة
      return reply({ ok: false, error: "validation", errors: result.errors.map((e: any) => ({ ...e, repeat: counts[e.field] ?? 1 })), revision: current + 1 }, 422);
    }
    const final = core.buildExport(spec, { orderId, templateId, lang, clean: result.clean, submittedAt: new Date(nowMs).toISOString() });
    const done = await deps.db.submit(orderId, init.user.id, current, final, answers, meta);
    if (!done) return reply({ ok: false, error: "revision_conflict" }, 409);
    return reply({ ok: true, status: "submitted", clarify: result.errors.filter((e: any) => e.severity === "clarify") });
  }
  return reply({ ok: false, error: "bad_action" }, 400);
}
