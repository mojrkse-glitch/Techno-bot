"""بيانات وهمية للعينات والاختبارات (لا تحوي أي بيانات حقيقية)."""
import copy

import cv_rules

NOW = "2026-12-02T10:00:00Z"


def _export(template, lang, answers, order_id=1):
    spec = cv_rules.load_spec()
    result = cv_rules.validate_answers(spec, template, lang, answers, NOW)
    assert result["ok"], result["errors"]
    return cv_rules.build_export(spec, order_id, template, lang, result["clean"], NOW)


AR = {
    "personal": {"full_name": "سارة أحمد", "job_title": "محاسبة مالية", "location": "دمشق، سوريا", "phone": "+963 944 123 456",
                 "email": "sara.ahmed@example.com", "link": "https://www.linkedin.com/in/sara-example"},
    "summary": {"text": "محاسبة مالية بخبرة خمس سنوات في إعداد التقارير الشهرية والتسويات البنكية وإدارة حسابات الموردين."},
    "experience": [
        {"job_title": "محاسبة أولى", "company": "شركة النور للتجارة", "start": "03/2021", "end": "", "current": True,
         "duties": ["إعداد التقارير المالية الشهرية للإدارة", "مطابقة الحسابات البنكية وتسوية الفروقات", "متابعة فواتير الموردين وجداول الدفع"],
         "achievements": ["خفضت وقت إغلاق الشهر من 7 إلى 5 أيام", "طبّقت نموذجاً موحداً للتقارير يستخدمه 4 أقسام"]},
        {"job_title": "مساعد محاسب", "company": "مؤسسة الأمل", "start": "09/2019", "end": "02/2021", "current": False,
         "duties": ["إدخال القيود اليومية على نظام ERP", "تجهيز كشوف الرواتب"], "achievements": []},
    ],
    "skills": {"items": ["Excel", "SAP", "التقارير المالية", "التسويات البنكية", "تحليل الفروقات"]},
    "education": [{"degree": "إجازة في المحاسبة", "institution": "جامعة دمشق", "status": "completed", "year": "2019"}],
    "languages": [{"language": "العربية", "level": "native"}, {"language": "الإنجليزية", "level": "good"}],
}
EN = {
    "personal": {"full_name": "Daniel Carter", "job_title": "Software Engineer", "location": "Dubai, UAE", "phone": "+971 50 123 4567",
                 "email": "daniel.carter@example.com", "link": ""},
    "summary": {"text": "Software engineer with six years of experience building web services and internal tools."},
    "experience": [
        {"job_title": "Senior Software Engineer", "company": "Gulf Systems", "start": "01/2022", "end": "", "current": True,
         "duties": ["Design and maintain REST services in Python", "Review code and mentor three junior engineers"],
         "achievements": ["Cut API response time by 40% after caching redesign"]},
        {"job_title": "Software Engineer", "company": "BrightApps", "start": "06/2019", "end": "12/2021", "current": False,
         "duties": ["Built customer dashboards in React", "Wrote integration tests for payment flows"], "achievements": []},
    ],
    "skills": {"items": ["Python", "SQL", "Docker", "React", "Git"]},
    "education": [{"degree": "BSc in Computer Science", "institution": "American University of Sharjah", "status": "completed", "year": "2019"}],
    "languages": [{"language": "English", "level": "native"}, {"language": "Arabic", "level": "good"}],
}


def long_cv(lang="ar"):
    """سيرة طويلة تتجاوز صفحة: ست خبرات بعشرة بنود لكل منها."""
    base = copy.deepcopy(AR if lang == "ar" else EN)
    jobs = []
    for i in range(6):
        jobs.append({"job_title": (f"محاسب مشروع {i + 1}" if lang == "ar" else f"Project Engineer {i + 1}"),
                     "company": (f"شركة المثال {i + 1}" if lang == "ar" else f"Example Company {i + 1}"),
                     "start": f"0{i + 1}/20{10 + i}", "end": f"0{i + 1}/20{11 + i}", "current": False,
                     "duties": [(f"مسؤولية رقم {j + 1} تتضمن متابعة تفاصيل العمل اليومي مع الفريق والإدارة وإعداد ما يلزم من تقارير" if lang == "ar"
                                 else f"Responsibility {j + 1}: coordinated daily delivery with the team and management and prepared the required reports")
                                for j in range(10)],
                     "achievements": [(f"إنجاز {k + 1} موثّق بنتيجة واضحة للفريق" if lang == "ar" else f"Achievement {k + 1} with a clear result for the team")
                                      for k in range(3)]})
    base["experience"] = jobs
    base["skills"] = {"items": [f"Skill {n}" for n in range(1, 15)]}
    return _export("experience", lang, base)


def education_cv():
    answers = {k: v for k, v in AR.items() if k != "experience"}
    answers["education"] = [{"degree": "إجازة في الهندسة المعلوماتية", "institution": "جامعة دمشق", "status": "expected", "year": "2027", "gpa": "3.4/4"},
                            {"degree": "دبلوم في اللغة الإنجليزية", "institution": "المعهد البريطاني", "status": "completed", "year": "2023"}]
    answers["certifications"] = [{"name": "دورة تحليل البيانات", "issuer": "منصة تعلم", "year": "2025"}]
    return _export("education", "ar", answers)


def projects_cv(lang="en"):
    if lang == "ar":
        answers = {k: v for k, v in AR.items() if k != "experience"}
        answers["personal"] = {**AR["personal"], "job_title": "مطوّرة برمجيات", "full_name": "ليلى حسن"}
        answers["skills"] = {"items": ["Python", "FastAPI", "PostgreSQL", "Docker", "Figma", "Git"]}
        answers["projects"] = [{"name": "نظام مخزون للمتجر", "role": "مطوّرة رئيسية", "tools": ["Python", "PostgreSQL"],
                                "outcomes": ["أُطلق النظام في 3 فروع", "استبدل جداول البيانات بجرد مباشر للمخزون"], "link": "https://example.com/inventory"},
                               {"name": "بوابة حجوزات", "role": "مطوّرة واجهات", "tools": ["React"], "outcomes": ["قلّصت خطوات الحجز من 6 إلى 3"], "link": ""}]
        return _export("skills_projects", "ar", answers)
    answers = {k: v for k, v in EN.items() if k != "experience"}
    answers["skills"] = {"items": ["Python", "FastAPI", "PostgreSQL", "Docker", "Figma", "Git"]}
    answers["projects"] = [{"name": "Store inventory system", "role": "Lead developer", "tools": ["Python", "PostgreSQL"],
                            "outcomes": ["Launched in 3 branches", "Replaced spreadsheets with live stock counts"], "link": "https://example.com/inventory"},
                           {"name": "Booking portal", "role": "Frontend developer", "tools": ["React"], "outcomes": ["Reduced booking steps from 6 to 3"], "link": ""}]
    return _export("skills_projects", "en", answers)


def arabic_export():
    return _export("experience", "ar", AR)


def english_export():
    return _export("experience", "en", EN)
