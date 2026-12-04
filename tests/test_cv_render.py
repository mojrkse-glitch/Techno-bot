import copy
import io
import json
import re
import resource
import shutil
import subprocess
import tempfile
import time
import unicodedata
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import cv_render
import cv_rules
import cv_samples
import cv_text


def pdf_text_pdftotext(data):
    with tempfile.NamedTemporaryFile(suffix=".pdf") as handle:
        handle.write(data)
        handle.flush()
        out = subprocess.run(["pdftotext", handle.name, "-"], capture_output=True, text=True, check=True).stdout
    return "".join(c for c in unicodedata.normalize("NFKC", out) if unicodedata.category(c) != "Cf")


def pdf_text_miner(data):
    from pdfminer.high_level import extract_text
    return extract_text(io.BytesIO(data))


def docx_parts(data):
    zf = zipfile.ZipFile(io.BytesIO(data))
    return {name: zf.read(name) for name in zf.namelist()}


class TextShapingTest(unittest.TestCase):
    def test_arabic_letters_take_contextual_forms(self):
        shaped = cv_text.shape("محمد")
        names = [unicodedata.name(c) for c in shaped]
        self.assertEqual(names, ["ARABIC LETTER MEEM INITIAL FORM", "ARABIC LETTER HAH MEDIAL FORM",
                                 "ARABIC LETTER MEEM MEDIAL FORM", "ARABIC LETTER DAL FINAL FORM"])
        self.assertEqual(unicodedata.name(cv_text.shape("لا")[0]), "ARABIC LIGATURE LAM WITH ALEF ISOLATED FORM")
        self.assertEqual(cv_text.shape("abc 123"), "abc 123")

    def test_diacritics_are_dropped_from_drawing_but_letters_stay(self):
        self.assertEqual(len(cv_text.shape("مُحَمَّد")), 4)

    def test_mixed_direction_follows_reading_order(self):
        visual = cv_text.reorder("هاتف 123 و Excel", True)[0]
        self.assertTrue(visual.startswith("Excel") and "123" in visual)
        self.assertEqual(cv_text.reorder("Name سارة end", False)[0].split()[0], "Name")
        # أرقام الهاتف لا تنقلب وعلامة + تبقى في أولها داخل نص عربي
        self.assertIn("+963 944 123", cv_text.visual("+963 944 123", True))
        # الفقرة العربية: العنصر الأول منطقياً (الهاتف) يقع يميناً، وكل عنصر لاتيني يبقى سليماً
        self.assertEqual(cv_text.visual("+963944123456 \u200f|\u200f a@b.co", True), "a@b.co | +963944123456")
        self.assertEqual(cv_text.reorder("(سارة)", True)[0][0], "(")


class RenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ar = cv_render.render_all(cv_samples.arabic_export())
        cls.en = cv_render.render_all(cv_samples.english_export())
        cls.long = cv_render.render_all(cv_samples.long_cv("en"))
        cls.long_ar = cv_render.render_all(cv_samples.long_cv("ar"))

    def pages(self, data):
        from pypdf import PdfReader
        return len(PdfReader(io.BytesIO(data)).pages)

    def test_pdf_basics_fonts_embedded_and_small(self):
        for files in (self.ar, self.en):
            self.assertTrue(files["pdf"].startswith(b"%PDF-"))
            self.assertIn(b"/FontFile2", files["pdf"])
            self.assertLess(len(files["pdf"]), 150_000)
            self.assertEqual(self.pages(files["pdf"]), 1)
        self.assertTrue(self.ar["stem"].endswith("_CV_AR") and self.en["stem"] == "Daniel_Carter_CV_EN")

    def test_long_resume_flows_to_more_pages_without_losing_text(self):
        pages = self.pages(self.long["pdf"])
        self.assertGreaterEqual(pages, 3)
        text = pdf_text_miner(self.long["pdf"])
        self.assertEqual(len(re.findall(r"Responsibility 10:", text)), 6)
        self.assertEqual(len(re.findall(r"Achievement 3 ", text)), 6)
        self.assertIn(f"1/{pages}", text)
        self.assertGreaterEqual(self.pages(self.long_ar["pdf"]), 3)

    def test_no_section_heading_is_left_alone_at_the_end_of_a_page(self):
        for export in (cv_samples.long_cv("en"), cv_samples.long_cv("ar"), cv_samples.education_cv()):
            model = cv_render.build_model(export)
            canvas, pdfmetrics, _ = cv_render._load_reportlab()
            pages = cv_render._Layout(model, pdfmetrics).build()
            titles = {s.title for s in model.sections}
            for page in pages:
                texts = [c for c in page if not c["rule"] and c["text"] and c["size"] != 8]
                last = texts[-1]
                self.assertFalse(last["size"] == 11.5 and last["logical"] in titles, f"orphan heading {last['logical']}")

    def test_single_column_inside_margins_and_lines_never_overlap(self):
        model = cv_render.build_model(cv_samples.long_cv("ar"))
        _, pdfmetrics, _ = cv_render._load_reportlab()
        layout = cv_render._Layout(model, pdfmetrics)
        pages = layout.build()
        for page in pages:
            ys = [c["y"] for c in page if not c["rule"] and c["text"] and c["size"] != 8]
            self.assertEqual(ys, sorted(ys, reverse=True), "reading order is top to bottom")
            for c in page:
                if c["rule"] or not c["text"]:
                    continue
                width = pdfmetrics.stringWidth(c["text"], c["font"], c["size"])
                self.assertGreaterEqual(c["x"] + 0.5, layout.left - 8)
                self.assertLessEqual(c["x"] + width, layout.right + 0.5)

    def test_english_text_extracts_cleanly(self):
        text = pdf_text_miner(self.en["pdf"])
        for needle in ("Daniel Carter", "Software Engineer", "+971501234567", "daniel.carter@example.com",
                       "Cut API response time by 40% after caching redesign", "BSc in Computer Science"):
            self.assertIn(needle, text)

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler not installed")
    def test_arabic_text_extracts_in_reading_order_with_poppler(self):
        text = pdf_text_pdftotext(self.ar["pdf"])
        for needle in ("سارة أحمد", "محاسبة مالية", "+963944123456", "sara.ahmed@example.com", "حتى الآن",
                       "مطابقة الحسابات البنكية وتسوية الفروقات", "جامعة دمشق", "03/2021", "الخبرة العملية"):
            self.assertIn(needle, text)
        self.assertLess(text.index("الملخص المهني"), text.index("الخبرة العملية"))
        self.assertLess(text.index("الخبرة العملية"), text.index("المهارات"))

    def test_docx_is_valid_ooxml_with_real_paragraphs_headings_and_bullets(self):
        for files in (self.ar, self.en, self.long):
            parts = docx_parts(files["docx"])
            self.assertEqual(zipfile.ZipFile(io.BytesIO(files["docx"])).testzip(), None)
            for name, data in parts.items():
                ElementTree.fromstring(data)                    # كل جزء XML سليم
            self.assertIn("word/numbering.xml", parts)
        ar, en = docx_parts(self.ar["docx"])["word/document.xml"].decode(), docx_parts(self.en["docx"])["word/document.xml"].decode()
        self.assertIn("<w:bidi/>", ar)
        self.assertNotIn("<w:bidi/>", en)
        self.assertIn('w:pgSz w:w="11906" w:h="16838"', ar)     # A4
        self.assertIn("<w:numPr>", ar)
        self.assertIn("w:rtl", ar)

    def test_docx_opens_and_can_be_edited_with_python_docx(self):
        try:
            import docx as python_docx
        except ImportError:
            self.skipTest("python-docx not installed")
        document = python_docx.Document(io.BytesIO(self.ar["docx"]))
        headings = [p.text for p in document.paragraphs if p.style.name.lower().startswith("heading 1")]
        self.assertEqual(headings, ["الملخص المهني", "الخبرة العملية", "المهارات", "التعليم", "اللغات"])
        document.paragraphs[0].runs[0].text = "سارة أحمد (معدل)"
        out = io.BytesIO()
        document.save(out)
        self.assertIn("معدل", python_docx.Document(io.BytesIO(out.getvalue())).paragraphs[0].text)

    @unittest.skipUnless(shutil.which("soffice"), "LibreOffice not installed")
    def test_word_file_opens_in_libreoffice_and_keeps_text(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "cv.docx").write_bytes(self.ar["docx"])
            subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", folder, str(Path(folder, "cv.docx"))],
                           capture_output=True, timeout=180, check=True)
            data = Path(folder, "cv.pdf").read_bytes()
        text = pdf_text_pdftotext(data) if shutil.which("pdftotext") else pdf_text_miner(data)
        self.assertIn("سارة أحمد", text)
        self.assertIn("sara.ahmed@example.com", text)

    def test_pdf_and_word_have_the_same_sections_in_the_same_order(self):
        for export in (cv_samples.english_export(), cv_samples.education_cv(), cv_samples.projects_cv("en")):
            files = cv_render.render_all(export)
            model = cv_render.build_model(export)
            expected = [s.title for s in model.sections]
            docx_xml = docx_parts(files["docx"])["word/document.xml"].decode()
            in_docx = re.findall(r'<w:pStyle w:val="Heading1"/>.*?<w:t xml:space="preserve">(.*?)</w:t>', docx_xml)
            self.assertEqual(in_docx, expected)
            if export["resume_language"] == "en":
                text = pdf_text_miner(files["pdf"])
                positions = [text.index(title) for title in expected]
                self.assertEqual(positions, sorted(positions))

    def test_template_changes_section_order_fields_and_drops_empty_sections(self):
        spec = cv_rules.load_spec()
        full = copy.deepcopy(cv_samples.EN)
        full["certifications"] = [{"name": "PMP", "issuer": "PMI", "year": "2022"}]
        full["projects"] = [{"name": "Inventory", "role": "Lead", "tools": ["Python"], "outcomes": ["Launched"], "link": ""}]
        full["skills"] = {"items": ["Python", "SQL", "Git", "Docker", "Linux"]}
        orders = {}
        for template in ("experience", "education", "skills_projects"):
            result = cv_rules.validate_answers(spec, template, "en", full, cv_samples.NOW)
            self.assertTrue(result["ok"], (template, result["errors"]))
            export = cv_rules.build_export(spec, 1, template, "en", result["clean"], cv_samples.NOW)
            orders[template] = [s.id for s in cv_render.build_model(export).sections]
        self.assertEqual(orders["experience"], ["summary", "experience", "skills", "education", "languages"])
        self.assertEqual(orders["education"], ["summary", "education", "certifications", "skills", "experience", "languages"])
        self.assertEqual(orders["skills_projects"], ["summary", "skills", "projects", "experience", "education", "languages"])
        self.assertNotIn("projects", orders["experience"])
        self.assertNotIn("certifications", orders["skills_projects"])

    def test_missing_optional_sections_leave_no_empty_headings(self):
        export = cv_samples.education_cv()
        export["answers"].pop("certifications")
        export["answers"].pop("summary", None)
        titles = [s.title for s in cv_render.build_model(export).sections]
        self.assertNotIn("الشهادات والدورات", titles)
        self.assertNotIn("الملخص المهني", titles)

    def test_legacy_v1_export_renders_and_unknown_template_is_refused(self):
        v1 = {"schema_version": 1, "order_id": 3, "resume_language": "en",
              "cvData": {"personal_info": {"full_name": "Example Person", "job_title": "Analyst", "location": "City", "phone": "+12025550100",
                                           "email": "e@example.test"}, "professional_summary": "Reviewed",
                         "work_experience": [{"job_title": "Analyst", "company": "Firm", "start_date": "2020", "end_date": "2024",
                                              "responsibilities": ["Wrote reports"]}], "education": [], "skills": ["Excel"], "languages": []}}
        files = cv_render.render_all(v1)
        self.assertIn("2020 – 2024", pdf_text_miner(files["pdf"]))
        self.assertIn("Example Person", pdf_text_miner(files["pdf"]))
        bad = copy.deepcopy(cv_samples.english_export())
        bad["template"]["id"] = "retired"
        with self.assertRaises(cv_render.RenderError) as caught:
            cv_render.render_pdf(bad)
        self.assertEqual(caught.exception.code, "template_unknown")
        with self.assertRaises(cv_render.RenderError):
            cv_render.render_docx({"resume_language": "xx"})

    def test_a_fourth_template_needs_no_code_change(self):
        spec = copy.deepcopy(cv_rules.load_spec())
        spec["templates"].append({"id": "compact", "version": 1, "enabled": True, "order": 4, "accent": "#8a2be2",
                                  "name": {"ar": "مختصر", "en": "Compact"}, "tagline": {"ar": "", "en": ""}, "for": {"ar": "", "en": ""},
                                  "priority": {"ar": [], "en": []}, "preview": "previews/experience.webp",
                                  "sections": [{"id": "personal", "required": True}, {"id": "skills", "required": True, "min": 3},
                                               {"id": "experience", "required": True, "min": 1}]})
        answers = cv_samples.EN
        result = cv_rules.validate_answers(spec, "compact", "en", answers, cv_samples.NOW)
        self.assertTrue(result["ok"], result["errors"])
        export = cv_rules.build_export(spec, 9, "compact", "en", result["clean"], cv_samples.NOW)
        self.assertEqual([s.id for s in cv_render.build_model(export, spec).sections], ["skills", "experience"])
        self.assertTrue(cv_render.render_all(export, spec)["pdf"].startswith(b"%PDF"))

    def test_rendering_is_fast_in_memory_and_leaves_no_temp_files(self):
        before = set(Path(tempfile.gettempdir()).iterdir())
        started = time.perf_counter()
        for _ in range(3):
            cv_render.render_all(cv_samples.long_cv("ar"))
        self.assertLess((time.perf_counter() - started) / 3, 3.0)
        self.assertEqual(set(Path(tempfile.gettempdir()).iterdir()) - before, set())
        self.assertLess(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 200)    # حد الاستضافة 256MB للعملية كلها


if __name__ == "__main__":
    unittest.main()
