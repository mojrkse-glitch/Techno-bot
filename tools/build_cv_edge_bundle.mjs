import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {stripTypeScriptTypes} from "node:module";
import {dirname,resolve} from "node:path";
import {fileURLToPath} from "node:url";
const root=resolve(dirname(fileURLToPath(import.meta.url)),"..");
const get=(p)=>readFileSync(resolve(root,p),"utf8");
const d="supabase/functions/techno-cv-app/";
function module(name,path,bindings="") {
  let src=get(path);
  if(path.endsWith(".ts")) src=stripTypeScriptTypes(src,{mode:"strip"});
  src=src.replace(/^\s*import\s+[^\n]+;\s*$/gm,"");
  src=src.replace('(await import("./telegram.ts")).deriveSecret','deriveSecret');
  if(/\bimport\s*\(/.test(src)) throw Error("Unexpected dynamic import in "+path);
  const names=[...src.matchAll(/^export\s+(?:async\s+)?(?:function|const|let|class)\s+([\w$]+)/gm)].map(m=>m[1]);
  src=src.replace(/^export\s+/gm,"");
  return `const ${name} = (()=>{\n${bindings}\n${src}\nreturn {${names.join(",")}};\n})();\n`;
}
let bundle='// TechnoPay 3.1: generated from the release source. No credentials.\nimport { createClient } from "npm:@supabase/supabase-js@2.89.0";\n';
bundle+='const specJson = '+JSON.stringify(JSON.parse(get("supabase/functions/_shared/cv_spec.json")))+";\n";
bundle+=module("coreModule","supabase/functions/_shared/cv_core.js");
bundle+=module("telegram",d+"telegram.ts");
bundle+=module("prompts",d+"prompts.ts");
bundle+=module("gemini",d+"gemini.ts","const {SYSTEM_GUIDANCE}=prompts;");
bundle+=module("app",d+"handler.ts","const {verifyInitData,deriveSecret}=telegram; const {callGemini,reviewPaths}=gemini;");
let entry=stripTypeScriptTypes(get(d+"index.ts"),{mode:"strip"}).replace(/^\s*import\s+[^\n]+;\s*$/gm,"");
bundle+="const {handle}=app;\n"+entry;
mkdirSync(resolve(root,"dist"),{recursive:true});writeFileSync(resolve(root,"dist/techno-cv-app.bundle.ts"),bundle);
console.log("Bundled",Buffer.byteLength(bundle),"bytes");
