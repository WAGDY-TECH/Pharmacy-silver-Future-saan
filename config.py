"""المعاملات الافتراضية، ومخطط الواجهة، والتحقق منها.

تنبيه مهم
---------
كل القيم الافتراضية هنا *قيم تمهيدية عامة للتجربة فقط*، وليست مأخوذة من كود أو دليل
سعودي معتمد (المعايير الوطنية للمياه، اشتراطات البلديات، هيئة كفاءة الإنفاق EXPRO ...).
على المستخدم استبدالها من مصدرها الرسمي، وتوثيق المرجع في حقل «المصدر» لكل مجموعة،
ثم تأشير «تمت المراجعة» ليظهر ذلك في التقرير.

بنية الملف
----------
- DEFAULT_CONFIG : القيم الافتراضية (قاموس بسيط يُحفظ ويُحمَّل كـ JSON).
- SCHEMA         : وصف الحقول (التسمية/الوحدة/النوع/الحدود) تستخدمه الواجهة والتحقق.
- prepare_config : دمج إعدادات المستخدم + تحقق + تحويل النصوص المركّبة إلى قوائم.
"""
from __future__ import annotations

import copy
import re

# ----------------------------------------------------------------------------
# أدوات تحويل الأرقام والنصوص
# ----------------------------------------------------------------------------
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def to_ascii_digits(s) -> str:
    return str(s).translate(_AR_DIGITS).replace("٫", ".").replace("٬", "").replace("،", ",")


def to_float(v) -> float:
    """يحوّل رقمًا أو نصًا (بأرقام عربية/هندية أو فاصلة عشرية) إلى float."""
    if isinstance(v, bool):
        raise ValueError("قيمة منطقية بدل رقم")
    if isinstance(v, (int, float)):
        return float(v)
    s = to_ascii_digits(v).strip().replace(" ", "")
    if s == "":
        raise ValueError("قيمة فارغة")
    if s.count(",") == 1 and "." not in s:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        raise ValueError(f"«{v}» ليست رقمًا صحيحًا") from None


def _split(text) -> list[str]:
    return [t.strip() for t in re.split(r"[,\n;؛]+", to_ascii_digits(text)) if t.strip()]


def parse_number_list(text) -> list[float]:
    items = [to_float(t) for t in _split(text)]
    if not items:
        raise ValueError("القائمة فارغة")
    return items


def parse_pairs(text) -> list[tuple[float, float]]:
    """«300:40, 400:45» → [(300,40),(400,45)] مرتبة تصاعديًا بالمفتاح."""
    out = []
    for tok in _split(text):
        m = re.match(r"^\s*([\d.]+)\s*[:=]\s*([\d.]+)\s*$", tok)
        if not m:
            raise ValueError(f"الصيغة المطلوبة «مفتاح:قيمة» وجاء «{tok}»")
        out.append((float(m.group(1)), float(m.group(2))))
    if not out:
        raise ValueError("القائمة فارغة")
    return sorted(out)


def parse_ranges(text) -> list[tuple[float, float]]:
    """«0-2, 2-4, 4-99» → [(0,2),(2,4),(4,99)]."""
    out = []
    for tok in _split(text):
        m = re.match(r"^\s*([\d.]+)\s*[-–]\s*([\d.]+)\s*$", tok)
        if not m:
            raise ValueError(f"الصيغة المطلوبة «من-إلى» وجاء «{tok}»")
        lo, hi = float(m.group(1)), float(m.group(2))
        if hi <= lo:
            raise ValueError(f"النطاق «{tok}» غير صحيح (النهاية يجب أن تكون أكبر من البداية)")
        out.append((lo, hi))
    if not out:
        raise ValueError("القائمة فارغة")
    return sorted(out)


def parse_idf_csv(text):
    """جدول IDF: السطر الأول = المدد بالدقائق، وكل سطر لاحق = فترة العودة ثم الشدّات (مم/ساعة).

    المخرج: (durations, rows) حيث rows = [(T, [i1, i2, ...]), ...] مرتبة بفترة العودة.
    """
    lines = [ln for ln in to_ascii_digits(text).replace("\t", ",").splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValueError("الجدول يحتاج سطر المدد وسطرًا واحدًا على الأقل لفترة عودة")
    head = [c.strip() for c in re.split(r"[,;]", lines[0])]
    try:
        durs = [float(c) for c in head[1:] if c != ""]
    except ValueError:
        raise ValueError("السطر الأول: بعد الخلية الأولى يجب أن تكون المدد بالدقائق أرقامًا") from None
    if len(durs) < 2 or any(d <= 0 for d in durs) or durs != sorted(durs):
        raise ValueError("المدد يجب أن تكون موجبة ومرتبة تصاعديًا (اثنتان على الأقل)")
    rows = []
    for ln in lines[1:]:
        cells = [c.strip() for c in re.split(r"[,;]", ln) if c.strip() != ""]
        try:
            vals = [float(c) for c in cells]
        except ValueError:
            raise ValueError(f"سطر غير رقمي: «{ln}»") from None
        if len(vals) != len(durs) + 1:
            raise ValueError(f"عدد الخلايا في «{ln}» لا يطابق عدد المدد ({len(durs)})")
        if vals[0] <= 0 or any(v <= 0 for v in vals[1:]):
            raise ValueError(f"القيم يجب أن تكون موجبة في «{ln}»")
        rows.append((vals[0], vals[1:]))
    return durs, sorted(rows)


# ----------------------------------------------------------------------------
# القيم الافتراضية (تمهيدية — غير معتمدة)
# ----------------------------------------------------------------------------
def _default_idf_csv() -> str:
    K, m, b, n = 700.0, 0.25, 8.0, 0.75
    durs = [5, 10, 15, 30, 60, 120]
    lines = ["المدة (دقيقة)," + ",".join(str(d) for d in durs)]
    for T in (2, 5, 10, 25, 50):
        lines.append(f"{T}," + ",".join(str(round(K * T**m / (d + b) ** n, 1)) for d in durs))
    return "\n".join(lines)


DEFAULT_CONFIG: dict = {
    "meta": {
        "profile_name": "افتراضي تجريبي (غير معتمد)",
        "reviewed": False,
        "reviewed_by": "",
        "source_reference": "",
    },
    "hydrology": {
        "source": "",
        "return_period_years": 10.0,
        "default_c": 0.80,
        "c_return_period_factor": 1.0,
        "default_inlet_time_min": 10.0,
        "min_tc_min": 5.0,
        "idf_mode": "formula",
        "idf_K": 700.0,
        "idf_m": 0.25,
        "idf_b": 8.0,
        "idf_n": 0.75,
        "idf_table_csv": _default_idf_csv(),
    },
    "hydraulics": {
        "source": "",
        "manning_n": 0.013,
        "min_velocity_mps": 0.75,
        "max_velocity_mps": 4.0,
        "min_slope": 0.002,
        "max_slope": 0.10,
        "max_fill_ratio": 1.0,
        "min_diameter_mm": 300,
        "diameters_mm": "300, 400, 500, 600, 800, 1000, 1200, 1500, 1800, 2000",
        "no_decrease_downstream": True,
        "invert_match": "crown",
        "manhole_drop_m": 0.03,
        "wall_thickness_mm": "300:40, 400:45, 500:50, 600:60, 800:75, 1000:90, 1200:100, 1500:125, 1800:150, 2000:170",
        "default_wall_ratio": 0.10,
    },
    "depth": {
        "source": "",
        "min_cover_m": 1.0,
        "max_depth_warn_m": 6.0,
    },
    "quantities": {
        "source": "",
        "default_material": "خرسانة مسلحة (مثال)",
        "trench_clearance_m": 0.30,
        "min_trench_width_m": 0.80,
        "bedding_below_m": 0.15,
        "surround_above_m": 0.15,
        "excavation_depth_classes": "0-2, 2-4, 4-6, 6-99",
        "mh_wall_m": 0.15,
        "mh_clearance_m": 0.30,
        "mh_base_m": 0.25,
        "mh_diameter_rules": "600:1.2, 1000:1.5, 1500:1.8, 9999:2.4",
        "mh_depth_classes": "0-1.5, 1.5-2.5, 2.5-3.5, 3.5-99",
    },
}


def _num(key, label, unit="", lo=None, hi=None, step=None, help=""):
    return dict(key=key, label=label, unit=unit, type="number", min=lo, max=hi, step=step, help=help)


def _int(key, label, unit="", lo=None, hi=None, help=""):
    return dict(key=key, label=label, unit=unit, type="int", min=lo, max=hi, step=1, help=help)


def _txt(key, label, help="", area=False):
    return dict(key=key, label=label, unit="", type="textarea" if area else "text", help=help)


def _bool(key, label, help=""):
    return dict(key=key, label=label, unit="", type="bool", help=help)


def _sel(key, label, options, help=""):
    return dict(key=key, label=label, unit="", type="select", options=options, help=help)


_SOURCE_FIELD = _txt(
    "source",
    "المصدر الرسمي لهذه المعاملات",
    "اسم الكود/الدليل ورقم الإصدار والبند. يظهر في التقرير.",
    area=True,
)

SCHEMA: list[dict] = [
    {
        "id": "meta",
        "title": "ملف المعاملات والمراجعة",
        "note": "كل القيم الافتراضية تمهيدية. بعد مراجعتها من المصادر الرسمية أشّر «تمت المراجعة» وسجّل المرجع.",
        "fields": [
            _txt("profile_name", "اسم ملف المعاملات"),
            _bool("reviewed", "تمت مراجعة المعاملات من مصدرها الرسمي بواسطة مهندس مرخّص",
                  "إذا لم يُؤشَّر يظهر في التقرير تنبيه بأن المعاملات غير معتمدة."),
            _txt("reviewed_by", "اسم المراجع ورقم الترخيص"),
            _txt("source_reference", "المراجع المعتمدة (الكود/الدليل/الإصدار/التاريخ)", area=True),
        ],
    },
    {
        "id": "hydrology",
        "title": "الهيدرولوجيا — الطريقة العقلانية",
        "note": "التصريف (م³/ث) = معامل الجريان × الشدة (مم/ساعة) × المساحة (هكتار) ÷ 360",
        "fields": [
            _num("return_period_years", "فترة العودة", "سنة", 1, 1000, 1, "تُحدَّد حسب فئة الشبكة واشتراطات الجهة."),
            _num("default_c", "معامل الجريان الافتراضي C", "", 0.05, 1.0, 0.05, "يُستخدم عند ترك C فارغًا في ملف Excel."),
            _num("c_return_period_factor", "معامل تصحيح C لفترة العودة", "", 1.0, 1.5, 0.05, "1.0 = بدون تصحيح. يُقيَّد ناتج C بحد أقصى 1.0."),
            _num("default_inlet_time_min", "زمن الدخول الافتراضي", "دقيقة", 1, 120, 1),
            _num("min_tc_min", "الحد الأدنى لزمن التركيز", "دقيقة", 1, 30, 1),
            _sel("idf_mode", "طريقة تحديد شدة المطر",
                 [{"value": "formula", "label": "معادلة  i = K·Tᵐ / (t+b)ⁿ"},
                  {"value": "table", "label": "جدول IDF"}]),
            _num("idf_K", "K  (معادلة IDF)", "", 0.001, 100000, None),
            _num("idf_m", "m  (أس فترة العودة)", "", 0, 2, 0.01),
            _num("idf_b", "b  (ثابت المدة)", "دقيقة", 0, 100, 0.5),
            _num("idf_n", "n  (أس المدة)", "", 0.1, 2, 0.01),
            _txt("idf_table_csv", "جدول IDF (CSV)",
                 "السطر الأول: عنوان ثم المدد بالدقائق. كل سطر: فترة العودة ثم الشدّات (مم/ساعة).", area=True),
        ],
    },
    {
        "id": "hydraulics",
        "title": "الهيدروليكا — معادلة مانينج وحدود التصميم",
        "note": "السرعة (م/ث) = (1 ÷ n) × نصف القطر الهيدروليكي أس ⅔ × الميل أس ½",
        "fields": [
            _num("manning_n", "معامل الخشونة n", "", 0.008, 0.04, 0.001),
            _num("min_velocity_mps", "السرعة الدنيا", "م/ث", 0.1, 3, 0.05, "تُفحص عند التصريف التصميمي (جريان جزئي)."),
            _num("max_velocity_mps", "السرعة القصوى", "م/ث", 1, 10, 0.1),
            _num("min_slope", "الميل الأدنى", "م/م", 0.0001, 0.05, 0.0005),
            _num("max_slope", "الميل الأقصى", "م/م", 0.005, 0.5, 0.005),
            _num("max_fill_ratio", "أقصى نسبة امتلاء d/D", "", 0.3, 1.0, 0.05, "1.0 = يُسمح بالجريان الممتلئ."),
            _int("min_diameter_mm", "أصغر قطر", "مم", 100, 1000),
            _txt("diameters_mm", "الأقطار المتاحة (مم)", "أرقام مفصولة بفواصل."),
            _bool("no_decrease_downstream", "منع تصغير القطر في اتجاه المصب"),
            _sel("invert_match", "طريقة التوفيق عند الغرف",
                 [{"value": "crown", "label": "تطابق القمم (Crown)"},
                  {"value": "invert", "label": "تطابق القيعان (Invert)"}]),
            _num("manhole_drop_m", "فرق المنسوب داخل الغرفة", "م", 0, 0.5, 0.01),
            _txt("wall_thickness_mm", "سماكة جدار الماسورة حسب القطر", "الصيغة «قطر:سماكة» بالمليمتر — راجع كتالوج المصنّع."),
            _num("default_wall_ratio", "نسبة السماكة للقطر (لأقطار خارج الجدول)", "", 0.02, 0.3, 0.01),
        ],
    },
    {
        "id": "depth",
        "title": "الغطاء والأعماق",
        "fields": [
            _num("min_cover_m", "أقل غطاء فوق الماسورة", "م", 0, 5, 0.1, "من سطح الأرض إلى القمة الخارجية للماسورة."),
            _num("max_depth_warn_m", "عمق الحفر الذي يستدعي تنبيهًا", "م", 1, 30, 0.5),
        ],
    },
    {
        "id": "quantities",
        "title": "حساب الكميات",
        "fields": [
            _txt("default_material", "مادة الماسورة الافتراضية"),
            _num("trench_clearance_m", "فراغ العمل على كل جانب من الماسورة", "م", 0, 2, 0.05),
            _num("min_trench_width_m", "أدنى عرض للخندق", "م", 0.3, 5, 0.05),
            _num("bedding_below_m", "سماكة الفرشة تحت الماسورة", "م", 0, 1, 0.05),
            _num("surround_above_m", "سماكة الردم المختار فوق الماسورة", "م", 0, 1, 0.05),
            _txt("excavation_depth_classes", "فئات عمق الحفر (م)", "الصيغة «من-إلى»، مثال: 0-2, 2-4, 4-99"),
            _num("mh_wall_m", "سماكة جدار غرفة التفتيش", "م", 0.05, 0.5, 0.01),
            _num("mh_clearance_m", "فراغ الحفر حول غرفة التفتيش", "م", 0, 2, 0.05),
            _num("mh_base_m", "سماكة قاعدة الغرفة", "م", 0.05, 1, 0.05),
            _txt("mh_diameter_rules", "قطر الغرفة حسب أكبر ماسورة", "الصيغة «أكبر قطر ماسورة مم : قطر الغرفة م»"),
            _txt("mh_depth_classes", "فئات عمق الغرف (م)", "الصيغة «من-إلى»"),
        ],
    },
]


def _fields(group: dict) -> list[dict]:
    return group["fields"] if group["id"] == "meta" else group["fields"] + [_SOURCE_FIELD]


def schema_for_ui() -> list[dict]:
    """المخطط مع حقل «المصدر» مضافًا لكل مجموعة (عدا meta)."""
    out = []
    for g in SCHEMA:
        gg = dict(g)
        gg["fields"] = _fields(g)
        out.append(gg)
    return out


# ----------------------------------------------------------------------------
# الدمج والتحقق
# ----------------------------------------------------------------------------
def _coerce(f: dict, v):
    t = f["type"]
    if t in ("number", "int"):
        x = to_float(v)
        if t == "int":
            if abs(x - round(x)) > 1e-9:
                raise ValueError("يجب أن تكون القيمة عددًا صحيحًا")
            x = int(round(x))
        lo, hi = f.get("min"), f.get("max")
        if (lo is not None and x < lo) or (hi is not None and x > hi):
            raise ValueError(f"القيمة {x:g} خارج النطاق المسموح ({lo:g} إلى {hi:g})")
        return x
    if t == "bool":
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "yes", "on", "نعم")
        return bool(v)
    if t == "select":
        allowed = [o["value"] for o in f["options"]]
        if v not in allowed:
            raise ValueError(f"القيمة «{v}» غير مسموحة")
        return v
    return str(v if v is not None else "").strip()


def merge_config(user) -> tuple[dict, list[str]]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    errs: list[str] = []
    user = user if isinstance(user, dict) else {}
    for g in SCHEMA:
        ug = user.get(g["id"]) or {}
        if not isinstance(ug, dict):
            continue
        for f in _fields(g):
            if f["key"] in ug:
                try:
                    cfg[g["id"]][f["key"]] = _coerce(f, ug[f["key"]])
                except ValueError as e:
                    errs.append(f"{g['title']} ← {f['label']}: {e}")
    return cfg, errs


def compile_config(cfg: dict) -> tuple[dict, list[str]]:
    """يحوّل الحقول النصية المركّبة إلى هياكل جاهزة للمحرك: P = {hy, hd, dp, q, meta}."""
    errs: list[str] = []
    hy, hd, dp, q = (dict(cfg[k]) for k in ("hydrology", "hydraulics", "depth", "quantities"))

    def _try(label, fn):
        try:
            return fn()
        except ValueError as e:
            errs.append(f"{label}: {e}")
            return None

    d = _try("الأقطار المتاحة", lambda: sorted({int(round(x)) for x in parse_number_list(hd["diameters_mm"])}))
    if d is not None and any(x <= 0 for x in d):
        errs.append("الأقطار المتاحة: يجب أن تكون كلها موجبة")
        d = None
    hd["diameters"] = d or []
    hd["wall_table"] = _try("سماكة الجدار", lambda: parse_pairs(hd["wall_thickness_mm"])) or []
    q["exc_classes"] = _try("فئات الحفر", lambda: parse_ranges(q["excavation_depth_classes"])) or [(0, 99)]
    q["mh_classes"] = _try("فئات عمق الغرف", lambda: parse_ranges(q["mh_depth_classes"])) or [(0, 99)]
    q["mh_rules"] = _try("أقطار الغرف", lambda: parse_pairs(q["mh_diameter_rules"])) or [(9999, 1.2)]
    hy["idf_table"] = None
    if hy["idf_mode"] == "table":
        hy["idf_table"] = _try("جدول IDF", lambda: parse_idf_csv(hy["idf_table_csv"]))

    if hd["min_velocity_mps"] >= hd["max_velocity_mps"]:
        errs.append("السرعة الدنيا يجب أن تكون أقل من القصوى")
    if hd["min_slope"] >= hd["max_slope"]:
        errs.append("الميل الأدنى يجب أن يكون أقل من الأقصى")
    if d and hd["min_diameter_mm"] > max(d):
        errs.append("أصغر قطر أكبر من كل الأقطار المتاحة")
    return {"hy": hy, "hd": hd, "dp": dp, "q": q, "meta": dict(cfg["meta"])}, errs


def prepare_config(user) -> tuple[dict, dict | None, list[str]]:
    """(cfg, P, errors). إذا وُجدت أخطاء تكون P = None."""
    cfg, errs = merge_config(user)
    if errs:
        return cfg, None, errs
    P, errs = compile_config(cfg)
    return cfg, (None if errs else P), errs


def wall_thickness_m(P: dict, dn_mm: float) -> float:
    """سماكة جدار الماسورة (م): من الجدول (مع استكمال خطي) وإلا نسبة من القطر."""
    table = P["hd"]["wall_table"]
    if table:
        if dn_mm < table[0][0] or dn_mm > table[-1][0]:
            return P["hd"]["default_wall_ratio"] * dn_mm / 1000.0
        for (k0, v0), (k1, v1) in zip(table, table[1:] + [table[-1]]):
            if abs(dn_mm - k0) < 1e-9:
                return v0 / 1000.0
            if k0 < dn_mm < k1:
                return (v0 + (v1 - v0) * (dn_mm - k0) / (k1 - k0)) / 1000.0
    return P["hd"]["default_wall_ratio"] * dn_mm / 1000.0
