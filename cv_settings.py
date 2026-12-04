"""إعدادات CV 3.0 القابلة للتبديل من الأدمن بلا إعادة نشر.

الأولوية: إعداد الأدمن (checkout_settings) ثم متغير البيئة ثم الافتراضي.
- cv:generator  (CV_GENERATOR)      local | canva   الافتراضي canva حتى تُجرَّب الاستضافة (رجوع فوري بتغيير القيمة).
- cv:auto_deliver (CV_AUTO_DELIVER) 1 | 0           إرسال الملفين تلقائياً بعد التوليد، أو حجزهما لموافقة الأدمن.
- cv:mode       (CV_MINIAPP_MODE)   inline | legacy  inline = زر يفتح التطبيق مباشرة، legacy = الإطلاق القديم بلوحة الأزرار.
- cvtpl:<id>                        1 | 0           تفعيل قالب أو إيقافه للعملاء الجدد.
"""
import os
from urllib.parse import urlsplit

import commerce_db as store
import cv_rules

CHOICES = {"cv:generator": ("canva", "local"), "cv:auto_deliver": ("1", "0"), "cv:mode": ("inline", "legacy"), "cv:retention": ("0", "30", "90", "180")}
ENV = {"cv:generator": "CV_GENERATOR", "cv:auto_deliver": "CV_AUTO_DELIVER", "cv:mode": "CV_MINIAPP_MODE", "cv:retention": "CV_RETENTION_DAYS"}
DEFAULT = {"cv:generator": "canva", "cv:auto_deliver": "0", "cv:mode": "inline", "cv:retention": "0"}


def get(key):
    value = str(store.settings().get(key) or "").strip().lower()
    if value not in CHOICES[key]:
        value = os.getenv(ENV[key], "").strip().lower()
    return value if value in CHOICES[key] else DEFAULT[key]


def generator():
    return get("cv:generator")


def auto_deliver():
    return get("cv:auto_deliver") == "1"


def mode():
    return get("cv:mode")


def template_enabled(template_id, spec=None):
    spec = spec or cv_rules.load_spec()
    template = cv_rules.find_template(spec, template_id)
    if not template or template.get("enabled") is False:
        return False
    return str(store.settings().get(f"cvtpl:{template_id}", "1")) != "0"


def enabled_templates(spec=None):
    spec = spec or cv_rules.load_spec()
    return [t["id"] for t in sorted(spec["templates"], key=lambda x: x["order"]) if template_enabled(t["id"], spec)]


def retention_days():
    return int(get("cv:retention"))


def set_value(key, value, actor):
    if key == "cv:mode" and value == "legacy":
        parts = urlsplit(os.getenv("CV_LEGACY_WEBAPP_URL", ""))
        if parts.scheme != "https" or not parts.netloc or parts.fragment or os.getenv("CV_LEGACY_WEBAPP_URL","").rstrip("/") == os.getenv("CV_WEBAPP_URL","").rstrip("/"):
            return False
    if key in CHOICES and value in CHOICES[key]:
        store.set_setting(key, value, actor)
        return True
    if key.startswith("cvtpl:") and value in ("0", "1") and cv_rules.find_template(cv_rules.load_spec(), key[6:]):
        # لا يُسمح بإيقاف آخر قالب مفعّل
        if value == "0" and enabled_templates() == [key[6:]]:
            return False
        store.set_setting(key, value, actor)
        return True
    return False
