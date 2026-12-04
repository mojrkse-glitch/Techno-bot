// التحقق من initData وفق وثائق Telegram Mini Apps:
// secret_key = HMAC_SHA256(key="WebAppData", message=bot_token) ثم hash = HMAC_SHA256(secret_key, data_check_string).
// يكفي حفظ المفتاح المشتق (TEC_WEBAPP_SECRET) بدل توكن البوت نفسه في Supabase.
const enc = new TextEncoder();

async function hmac(key: Uint8Array, message: Uint8Array): Promise<Uint8Array> {
  const k = await crypto.subtle.importKey("raw", key, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, message));
}
const hex = (bytes: Uint8Array) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
const fromHex = (value: string) => Uint8Array.from(value.match(/../g) ?? [], (h) => parseInt(h, 16));

export async function deriveSecret(botToken: string): Promise<string> {
  return hex(await hmac(enc.encode("WebAppData"), enc.encode(botToken)));
}

export type TelegramUser = { id: number; language_code?: string; first_name?: string };
export type InitResult = { ok: true; user: TelegramUser; authDate: number; queryId?: string } | { ok: false; reason: string };

export async function verifyInitData(
  initData: unknown, secretHex: string | undefined, nowSec: number, maxAgeSec = 86400,
): Promise<InitResult> {
  if (typeof initData !== "string" || initData.length < 20 || initData.length > 4096) return { ok: false, reason: "init_missing" };
  if (!secretHex || !/^[0-9a-f]{64}$/.test(secretHex)) return { ok: false, reason: "server_not_configured" };
  const params = new URLSearchParams(initData);
  const hash = params.get("hash");
  if (!hash || !/^[0-9a-f]{64}$/.test(hash)) return { ok: false, reason: "init_invalid" };
  params.delete("hash");
  const check = [...params.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([k, v]) => `${k}=${v}`).join("\n");
  const expected = hex(await hmac(fromHex(secretHex), enc.encode(check)));
  // مقارنة بزمن ثابت
  let diff = expected.length ^ hash.length;
  for (let i = 0; i < expected.length; i++) diff |= expected.charCodeAt(i) ^ (hash.charCodeAt(i) || 0);
  if (diff !== 0) return { ok: false, reason: "init_invalid" };
  const authDate = Number(params.get("auth_date"));
  if (!Number.isInteger(authDate) || authDate > nowSec + 60 || nowSec - authDate > maxAgeSec) return { ok: false, reason: "init_expired" };
  let user: TelegramUser;
  try { user = JSON.parse(params.get("user") ?? ""); } catch { return { ok: false, reason: "init_invalid" }; }
  if (!Number.isSafeInteger(user?.id) || user.id < 1) return { ok: false, reason: "init_invalid" };
  return { ok: true, user, authDate, queryId: params.get("query_id") ?? undefined };
}

// يبني initData موقّعة للاختبارات فقط.
export async function signForTests(secretHex: string, fields: Record<string, string>): Promise<string> {
  const check = Object.entries(fields).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => `${k}=${v}`).join("\n");
  const hash = hex(await hmac(fromHex(secretHex), enc.encode(check)));
  return new URLSearchParams({ ...fields, hash }).toString();
}
