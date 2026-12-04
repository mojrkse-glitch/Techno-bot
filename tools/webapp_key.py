#!/usr/bin/env python3
"""يطبع المفتاح المشتق للتحقق من initData (TEC_WEBAPP_SECRET) دون كشف توكن البوت لـ Supabase.

secret_key = HMAC_SHA256(key="WebAppData", message=BOT_TOKEN). يُقرأ التوكن من BOT_TOKEN في البيئة أو من config.py.
شغّله محلياً أو على الاستضافة ثم انسخ الناتج إلى أسرار Supabase. لا تلصق التوكن في أي مكان آخر.
"""
import hashlib
import hmac
import os
import sys

token = os.getenv("BOT_TOKEN", "").strip()
if not token:
    try:
        import config
        token = str(getattr(config, "BOT_TOKEN", "")).strip()
    except ImportError:
        pass
if not token:
    sys.exit("BOT_TOKEN غير موجود في البيئة أو config.py")
print(hmac.new(b"WebAppData", token.encode(), hashlib.sha256).hexdigest())
