// مراجعة Gemini: يُرسَل أقل ما يلزم، ويُتحقق من الرد وفق schema، ولا يُطبَّق شيء تلقائياً.
import { SYSTEM_GUIDANCE } from "./prompts.ts";

export type Note = { field: string; kind: "clarify" | "suggest"; message: string; suggestion?: string; original?: string; substantive?: boolean };
type Fetch = typeof fetch;

const CONTROL = /[\u0000-\u001f\u007f\u2028\u2029]/;
const digitsOf = (s: string) => (s.match(/\d+/g) ?? []).join(",");
const tokens = (s: string) => new Set(s.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []);

// المسارات النصية القابلة للمراجعة (بلا الاسم والهاتف والبريد والروابط والموقع).
export function reviewPaths(clean: Record<string, any>, scope: string, section?: string): { paths: Record<string, string>; context: Record<string, string> } {
  const paths: Record<string, string> = {};
  const context: Record<string, string> = {};
  const want = (id: string) => scope === "full" || section === id;
  if (want("summary") && clean.summary?.text) paths["summary.text"] = clean.summary.text;
  if (want("experience")) (clean.experience ?? []).forEach((e: any, i: number) => {
    context[`experience[${i}]`] = e.job_title ?? "";
    (e.duties ?? []).forEach((v: string, j: number) => { paths[`experience[${i}].duties[${j}]`] = v; });
    (e.achievements ?? []).forEach((v: string, j: number) => { paths[`experience[${i}].achievements[${j}]`] = v; });
  });
  if (want("projects")) (clean.projects ?? []).forEach((p: any, i: number) => {
    context[`projects[${i}]`] = p.role ?? "";
    (p.outcomes ?? []).forEach((v: string, j: number) => { paths[`projects[${i}].outcomes[${j}]`] = v; });
  });
  if (want("skills")) (clean.skills?.items ?? []).forEach((v: string, j: number) => { paths[`skills.items[${j}]`] = v; });
  return { paths, context };
}

export function buildRequest(model: string, input: { language: string; template: string; jobTitle: string; scope: string; paths: Record<string, string>; context: Record<string, string> }, withMime = true) {
  const generationConfig: Record<string, unknown> = { temperature: 0.2, maxOutputTokens: 1500 };
  if (withMime) generationConfig.responseMimeType = "application/json";
  return {
    systemInstruction: { parts: [{ text: SYSTEM_GUIDANCE }] },
    contents: [{ role: "user", parts: [{ text: JSON.stringify({
      language: input.language, template: input.template, target_job_title: input.jobTitle, scope: input.scope,
      context: input.context, paths: input.paths,
    }) }] }],
    generationConfig,
    model,
  };
}

export function parseNotes(raw: string, paths: Record<string, string>): Note[] | null {
  const fenced = /^```(?:json)?\s*([\s\S]*?)\s*```$/.exec(raw.trim());
  let data: any;
  try { data = JSON.parse(fenced ? fenced[1] : raw); } catch { return null; }
  if (!data || typeof data !== "object" || !Array.isArray(data.notes)) return null;
  const out: Note[] = [];
  const seen = new Set<string>();
  for (const n of data.notes.slice(0, 12)) {
    if (!n || typeof n.field !== "string" || !(n.field in paths) || seen.has(n.field)) continue;
    if (n.kind !== "clarify" && n.kind !== "suggest") continue;
    if (typeof n.message !== "string" || !n.message.trim() || n.message.length > 200 || CONTROL.test(n.message)) continue;
    const note: Note = { field: n.field, kind: n.kind, message: n.message.trim() };
    if (n.kind === "suggest") {
      const s = typeof n.suggestion === "string" ? n.suggestion.trim() : "";
      const original = paths[n.field];
      // قواعد منع الاختلاق: نفس الأرقام تماماً، لا توسّع كبير، لا تغيير فارغ.
      if (!s || s.length > 400 || CONTROL.test(s) || s === original || digitsOf(s) !== digitsOf(original) || s.length > original.length * 1.6 + 30) continue;
      const a = tokens(original), b = tokens(s);
      const common = [...a].filter((t) => b.has(t)).length;
      const union = new Set([...a, ...b]).size || 1;
      note.suggestion = s;
      note.original = original;
      note.substantive = common / union < 0.5;
    }
    seen.add(n.field);
    out.push(note);
  }
  return out;
}

export type ReviewResult = { ok: true; notes: Note[] } | { ok: false; reason: string };

export async function callGemini(
  fetchFn: Fetch, apiKey: string, model: string,
  input: Parameters<typeof buildRequest>[1], timeoutMs = 12000,
): Promise<ReviewResult> {
  if (!/^[A-Za-z0-9_.-]+$/.test(model)) return { ok: false, reason: "model_invalid" };
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`;
  for (const withMime of [true, false]) {
    const { model: _m, ...body } = buildRequest(model, input, withMime);
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
      const res = await fetchFn(url, { method: "POST", headers: { "content-type": "application/json", "x-goog-api-key": apiKey }, body: JSON.stringify(body), signal: ctl.signal });
      if (res.status === 400 && withMime) continue; // بعض الموديلات ترفض responseMimeType
      if (!res.ok) return { ok: false, reason: `http_${res.status}` };
      const data: any = await res.json();
      if (data?.promptFeedback?.blockReason) return { ok: false, reason: "blocked" };
      const parts = data?.candidates?.[0]?.content?.parts;
      if (!Array.isArray(parts)) return { ok: false, reason: "bad_response" };
      const text = parts.filter((p: any) => !p?.thought).map((p: any) => p?.text ?? "").join("");
      const notes = parseNotes(text, input.paths);
      return notes ? { ok: true, notes } : { ok: false, reason: "bad_response" };
    } catch (e) {
      return { ok: false, reason: (e as Error)?.name === "AbortError" ? "timeout" : "network" };
    } finally {
      clearTimeout(timer);
    }
  }
  return { ok: false, reason: "http_400" };
}
