import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import * as core from "./cv_core.js";

const dir = new URL(".", import.meta.url);
const spec = JSON.parse(readFileSync(new URL("cv_spec.json", dir)));
const { vectors } = JSON.parse(readFileSync(new URL("rule_vectors.json", dir)));

for (const v of vectors) {
  test(`vector: ${v.name}`, () => {
    const r = core.validateAnswers(spec, v.template, v.lang, v.answers, v.now);
    const got = r.errors.map((e) => [e.field, e.code, e.severity]).sort();
    assert.deepEqual(got, [...v.expect].sort());
    assert.equal(r.ok, v.ok);
  });
}

test("messages exist in both languages and include examples for repeated-error fields", () => {
  const v = vectors.find((x) => x.name === "phone_in_name");
  const ar = core.validateAnswers(spec, v.template, "ar", v.answers, v.now).errors[0];
  const en = core.validateAnswers(spec, v.template, "en", v.answers, v.now).errors[0];
  assert.match(ar.message, /الهاتف/);
  assert.match(en.message, /phone/);
  assert.equal(ar.example, "سارة أحمد");
  assert.equal(en.example, "Sara Ahmed");
});

test("template switch keeps answers but excludes unused sections from the export", () => {
  const exp = vectors.find((x) => x.name === "valid_ar");
  const answers = { ...exp.answers, projects: [{ name: "x", role: "y", tools: [], outcomes: ["z"], link: "" }], certifications: [{ name: "PMP" }] };
  const r = core.validateAnswers(spec, "experience", "ar", answers, exp.now);
  assert.ok(r.ok);
  assert.deepEqual(r.unused.sort(), ["certifications", "projects"]);
  assert.equal(r.clean.projects, undefined);
  const out = core.buildExport(spec, { orderId: 7, templateId: "experience", lang: "ar", clean: r.clean, submittedAt: "2026-12-02T10:00:00Z" });
  assert.deepEqual(out.sections.map((s) => s.id), ["summary", "experience", "skills", "education", "languages"]);
  assert.equal(out.schema_version, 2);
  assert.deepEqual(out.template, { id: "experience", version: 1 });
});

test("section order follows the chosen template", () => {
  const order = (id) => spec.templates.find((t) => t.id === id).sections.map((s) => s.id);
  assert.deepEqual(order("experience").slice(0, 3), ["personal", "summary", "experience"]);
  assert.deepEqual(order("education").slice(0, 4), ["personal", "summary", "education", "certifications"]);
  assert.deepEqual(order("skills_projects").slice(0, 4), ["personal", "summary", "skills", "projects"]);
});

test("fields differ between templates", () => {
  const ids = (tpl, sec) => core.effectiveFields(spec, spec.templates.find((t) => t.id === tpl), sec).map((f) => f.id);
  assert.ok(ids("experience", "experience").includes("achievements"));
  assert.ok(!ids("education", "experience").includes("achievements"));
  assert.ok(!ids("experience", "education").includes("gpa"));
  assert.ok(ids("education", "education").includes("gpa"));
  const dutiesRequired = (tpl) => core.effectiveFields(spec, spec.templates.find((t) => t.id === tpl), "experience").find((f) => f.id === "duties").required;
  assert.equal(dutiesRequired("experience"), true);
  assert.equal(dutiesRequired("education"), false);
});

test("legacy projection keeps v1 limits and is stable", () => {
  const v = vectors.find((x) => x.name === "projects_template_valid");
  const r = core.validateAnswers(spec, v.template, v.lang, v.answers, v.now);
  const legacy = core.toLegacyCvData(spec, "ar", r.clean);
  assert.equal(legacy.work_experience[0].company, "نظام مخزون");
  assert.equal(legacy.languages[0].level, "جيد");
  assert.ok(legacy.skills.length <= 30);
});
