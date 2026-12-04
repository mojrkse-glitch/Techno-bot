"""قوائم الأدمن لكل المنتجات بسعر التكلفة وبسعر البيع. التكلفة تظهر في واجهة الأدمن فقط.

- التكلفة: price في الكتالوج المدموج (suppliers.merge يختار أرخص عرض متاح للمنتجات المرتبطة).
- سعر البيع: api.calc_price نفسها التي يستخدمها الشراء (shop_ui.checkout_prices) بما فيها الهامش العام
  والتسعير الخاص والعرض الفلاش الساري. خصومات الولاء والكوبونات تخص كل عميل فلا تدخل هنا.
- الليرة تُعرض بالسعر المضبوط عند تفعيل المحفظة فقط، كما تُعرض للعميل.
"""
from decimal import Decimal
from html import escape

import api
import checkout
import wallet

PAGE = 10
KINDS = {"c": "بسعر التكلفة", "s": "بسعر البيع"}
SUPPLIERS = {"jrk": "JRK", "gs": "المورد الثاني"}


def products(query=""):
    items = api.get_products("ar", include_unavailable=True)
    text = query.strip().casefold()
    if text:
        items = [p for p in items if text in p["name"].casefold() or text == p["id"].casefold()]
    return sorted(items, key=lambda p: (p["name"].casefold(), p["id"]))


def cost_of(product):
    return checkout.money(product.get("price"))


def sell_of(product, pricing=None):
    """نفس حساب الشراء: api.calc_price لكمية 1. None إذا كانت التكلفة غير معروفة أو البيع متوقفاً."""
    cost = cost_of(product)
    if cost is None:
        return None
    return api.calc_price(cost, product["id"], 1, pricing=pricing)


def availability(product):
    if product.get("availability") == "unavailable":
        return "🔴 غير متوفر"
    count = product.get("stock_count")
    if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
        return f"🟢 متوفر ({count})"
    return "🟢 متوفر"


def line(number, product, kind, pricing, rate):
    name = escape(product["name"][:48])
    source = SUPPLIERS.get(product.get("supplier") or "jrk", "المورد")
    cost = cost_of(product)
    if kind == "c":
        price = f"{cost:.2f} USD" if cost is not None else "غير متاحة"
        return f"{number}. {product.get('icon', '📦')} <b>{name}</b>\n    التكلفة: <b>{price}</b> · {source} · {availability(product)}"
    sell = sell_of(product, pricing)
    if sell is None:
        price = "غير متاح (التكلفة غير معروفة)" if cost is None else "البيع متوقف (التكلفة أعلى من السعر المحدد)"
    else:
        price = f"{sell:.2f} USD"
        if rate:
            price += f" ({wallet.syp_label(sell, rate, 'ar')})"
    return f"{number}. {product.get('icon', '📦')} <b>{name}</b>\n    البيع للوحدة: <b>{price}</b> · {availability(product)}"


def show(panel, bot, chat, msg, kind, page, query=""):
    kind = kind if kind in KINDS else "c"
    items = products(query)
    page = max(0, min(page, max(0, (len(items) - 1) // PAGE)))
    chunk = items[page * PAGE:(page + 1) * PAGE]
    pricing = api.pricing_snapshot()
    rate = wallet.rate_for("SYP") if wallet.enabled() else None
    other = "s" if kind == "c" else "c"
    text = f"💲 <b>كل المنتجات {KINDS[kind]}</b> · سعر الوحدة بالدولار (USD)"
    if kind == "s" and rate:
        text += f"\nالليرة بسعر الصرف المضبوط: 1 USD = {rate:,} SYP"
    text += f"\nالعدد: {len(items)}" + (f" · البحث: {escape(query)}" if query else "") + f" · صفحة {page + 1}\n"
    if not chunk:
        text += "\nلا توجد منتجات مطابقة." if query else "\nالكتالوج فارغ أو تعذّر جلبه الآن. جرّب «تحديث»."
    for index, product in enumerate(chunk, start=page * PAGE + 1):
        text += "\n" + line(index, product, kind, pricing, rate)
    keys = panel.menu()
    panel.add_pages(keys, page, len(items) > (page + 1) * PAGE, f"pl|{kind}")
    keys.row(panel.button("🔎 بحث", f"ask|pl_search|{kind}"),
             panel.button("✖️ مسح البحث", f"pl_clear|{kind}") if query else panel.button("🔄 تحديث", f"pl|{kind}|{page}"))
    keys.add(panel.button(f"↔️ عرض {KINDS[other]}", f"pl|{other}|0"))
    keys.add(panel.button("⬅️ التسعير والكتالوج", "hub|pricing"))
    panel.screen(bot, chat, msg, text, keys)

