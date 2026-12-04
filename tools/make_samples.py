#!/usr/bin/env python3
"""يولّد عينات PDF وWord ببيانات وهمية ويكتب تقرير تحقق (صفحات، استخراج نص، فتح Word). للمراجعة فقط."""
import io
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import cv_render  # noqa: E402
import cv_samples  # noqa: E402

OUT = ROOT / "samples"
CASES = {
    "01_arabic_experience": (cv_samples.arabic_export, ["سارة أحمد", "+963944123456", "sara.ahmed@example.com", "حتى الآن", "جامعة دمشق"]),
    "02_english_experience": (cv_samples.english_export, ["Daniel Carter", "+971501234567", "Senior Software Engineer", "BSc in Computer Science"]),
    "03_long_arabic_3pages": (lambda: cv_samples.long_cv("ar"), ["مسؤولية رقم", "إنجاز", "شركة المثال"]),
    "04_long_english_3pages": (lambda: cv_samples.long_cv("en"), ["Responsibility 10:", "Achievement 3"]),
    "05_arabic_education_template": (cv_samples.education_cv, ["دورة تحليل البيانات", "تخرج متوقع", "2027", "3.4/4"]),
    "06_english_projects_template": (lambda: cv_samples.projects_cv("en"), ["Store inventory system", "Lead developer", "Launched in 3 branches"]),
}


def norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")


def main():
    OUT.mkdir(exist_ok=True)
    lines = ["Techno Pay CV 3.1 sample report (synthetic data)", ""]
    import pypdfium2
    for name, (maker, needles) in CASES.items():
        files = cv_render.render_all(maker())
        (OUT / f"{name}.pdf").write_bytes(files["pdf"])
        (OUT / f"{name}.docx").write_bytes(files["docx"])
        doc = pypdfium2.PdfDocument(files["pdf"])
        for index in range(len(doc)):
            doc[index].render(scale=1.1).to_pil().save(OUT / f"{name}_p{index + 1}.png")
        text = ""
        tool = "pdftotext"
        if shutil.which("pdftotext"):
            with tempfile.NamedTemporaryFile(suffix=".pdf") as handle:
                handle.write(files["pdf"]); handle.flush()
                text = norm(subprocess.run(["pdftotext", handle.name, "-"], capture_output=True, text=True).stdout)
        else:
            from pdfminer.high_level import extract_text
            text, tool = extract_text(io.BytesIO(files["pdf"])), "pdfminer"
        missing = [n for n in needles if n not in text]
        zipfile.ZipFile(io.BytesIO(files["docx"])).testzip()
        lines.append(f"{name}: pages={len(doc)} pdf={len(files['pdf'])}B docx={len(files['docx'])}B extract[{tool}] missing={missing or 'none'}")
    (OUT / "REPORT.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
