// نقطة تشغيل Deno لدالة Supabase Edge Function: techno-cv-app.
// تُنشر بـ: supabase functions deploy techno-cv-app --no-verify-jwt   (المصادقة بواسطة initData من Telegram)
import { createClient } from "npm:@supabase/supabase-js@2.89.0";
import { handle } from "./handler.ts";
import type { Db, Draft } from "./handler.ts";

const supabase = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false },
});

const db: Db = {
  async getSession(orderId) {
    const { data, error } = await supabase.from("techno_cv_sessions").select("order_id,user_id,state,templates,language").eq("order_id", orderId).maybeSingle();
    if (error) throw error;
    return data;
  },
  async getDraft(orderId) {
    const { data, error } = await supabase.from("techno_cv_drafts").select("order_id,user_id,template_id,template_version,language,answers,meta,revision,status").eq("order_id", orderId).maybeSingle();
    if (error) throw error;
    return data as Draft | null;
  },
  async saveDraft(draft, baseRevision) {
    if (baseRevision === 0) {
      const { data, error } = await supabase.from("techno_cv_drafts").insert({ ...draft, revision: 1, status: "draft" }).select("order_id,revision").maybeSingle();
      if (error) { if (error.code === "23505") return null; throw error; }
      return data as Draft | null;
    }
    const { data, error } = await supabase.from("techno_cv_drafts").update({ ...draft, revision: baseRevision + 1, updated_at: new Date().toISOString() })
      .eq("order_id", draft.order_id).eq("revision", baseRevision).eq("status", "draft").select("order_id,revision").maybeSingle();
    if (error) throw error;
    return data as Draft | null;
  },
  async submit(orderId, userId, baseRevision, final, answers, meta) {
    const now = new Date().toISOString();
    if (baseRevision === 0) {
      const { error } = await supabase.from("techno_cv_drafts").insert({ order_id: orderId, user_id: userId, answers, meta, final, revision: 1, status: "submitted", template_id: (final as any).template.id, template_version: (final as any).template.version, language: (final as any).resume_language, submitted_at: now });
      return !error;
    }
    const { data, error } = await supabase.from("techno_cv_drafts").update({ final, answers, meta, status: "submitted", submitted_at: now, updated_at: now, revision: baseRevision + 1,
      template_id: (final as any).template.id, template_version: (final as any).template.version, language: (final as any).resume_language })
      .eq("order_id", orderId).eq("revision", baseRevision).eq("status", "draft").select("order_id").maybeSingle();
    if (error) throw error;
    return !!data;
  },
  async reserveAi(orderId, userId, userHour, userDay, globalDay) {
    const { data, error } = await supabase.rpc("techno_cv_reserve_ai", {
      p_order: orderId, p_user: userId, p_user_hour: userHour, p_user_day: userDay, p_global_day: globalDay,
    });
    if (error) throw error;
    return data === true;
  },
};

Deno.serve((req) => handle(req, { env: (k) => Deno.env.get(k), db, fetchFn: fetch, nowMs: () => Date.now() }));
