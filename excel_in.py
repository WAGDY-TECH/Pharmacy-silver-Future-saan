"""قراءة بيانات الشبكة من Excel + توليد القالب والمثال.

- ورقتان: «الغرف» و«الخطوط» (تُعرفان بالاسم العربي أو الإنجليزي).
- العناوين تقبل صيغًا متعددة (عربي/إنجليزي، مع/بدون وحدات).
- كل خطأ يُعاد برقم الصف واسم الورقة ليسهل تصحيحه.
"""
from __future__ import annotations

import io
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import to_float
from .design import NodeIn, PipeIn, issue

_AR = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})


def norm(s) -> str:
    s = str(s if s is not None else "").translate(_AR)
    s = re.sub(r"[ً-ْـ]", "", s).lower()
    return re.sub(r"[\s_\-\.\(\)\[\]/\\:،,؛;*]+", "", s)


NODE_COLS = {
    "id": (["رقم الغرفة", "الغرفة", "رقم المنهول", "منهول", "node", "node_id", "manhole", "id"], True, "رقم الغرفة"),
    "ground": (["منسوب سطح الارض", "منسوب الارض", "المنسوب الطبيعي", "ground", "ground_level", "gl", "el"], True, "منسوب سطح الأرض"),
    "outfall_invert": (["منسوب قاع المصب", "منسوب المصب", "outfall_invert", "outfall"], False, "منسوب قاع المصب"),
}
PIPE_COLS = {
    "id": (["رقم الخط", "الخط", "pipe", "pipe_id", "id"], True, "رقم الخط"),
    "frm": (["من غرفة", "من العقدة", "من المنهول", "من", "upstream", "from", "from_node", "us"], True, "من غرفة"),
    "to": (["الى غرفة", "الي غرفة", "الى", "الي", "to", "to_node", "downstream", "ds"], True, "إلى غرفة"),
    "length": (["الطول", "length", "length_m", "l"], True, "الطول"),
    "area": (["المساحه المخدومه", "المساحه", "area", "area_ha", "ha"], True, "المساحة المخدومة"),
    "c": (["معامل الجريان", "c", "runoff", "runoff_coefficient"], False, "معامل الجريان"),
    "tin": (["زمن الدخول", "inlet_time", "tin"], False, "زمن الدخول"),
    "inv_up": (["منسوب القاع اعلي", "invert_up", "inv_up"], False, "منسوب القاع أعلى"),
    "inv_down": (["منسوب القاع اسفل", "invert_down", "inv_down"], False, "منسوب القاع أسفل"),
    "fixed_dn": (["القطر الثابت", "القطر", "diameter", "dn", "fixed_dn"], False, "القطر الثابت"),
    "material": (["المادة", "material"], False, "المادة"),
    "note": (["ملاحظات", "ملاحظه", "note", "notes", "remarks"], False, "ملاحظات"),
}
NODE_SHEETS = ["الغرف", "غرف التفتيش", "المناهل", "العقد", "nodes", "manholes"]
PIPE_SHEETS = ["الخطوط", "المواسير", "الشبكه", "pipes", "network"]


def _match_header(h: str, spec: dict) -> str | None:
    hn = norm(h)
    if not hn:
        return None
    for key, (aliases, _req, _lbl) in spec.items():
        if hn in {norm(a) for a in aliases}:
            return key
    best, best_len = None, 0
    for key, (aliases, _req, _lbl) in spec.items():
        for a in aliases:
            an = norm(a)
            if len(an) >= 4 and hn.startswith(an) and len(an) > best_len:
                best, best_len = key, len(an)
    return best


def _find_sheet(wb, names: list[str]):
    wanted = {norm(n) for n in names}
    for ws in wb.worksheets:
        if norm(ws.title) in wanted:
            return ws
    return None


def _read_table(ws, spec: dict, issues: list[dict]):
    """يعيد (rows, colmap) حيث rows = [(row_number, {key: value})]."""
    header_row, colmap = None, {}
    for r in range(1, min(ws.max_row, 15) + 1):
        cur = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if v is None:
                continue
            k = _match_header(v, spec)
            if k and k not in cur.values():
                cur[c] = k
        if len(cur) >= 2 and len(cur) > len(colmap):
            header_row, colmap = r, cur
            if len(cur) >= sum(1 for s in spec.values() if s[1]):
                break
    if header_row is None:
        issues.append(issue("error", "NO_HEADER", f"ورقة «{ws.title}»: لم أجد صف العناوين. تأكد من أسماء الأعمدة (حمّل القالب للمثال).",
                            sheet=ws.title))
        return [], {}
    present = set(colmap.values())
    for key, (_a, required, label) in spec.items():
        if required and key not in present:
            issues.append(issue("error", "MISSING_COLUMN", f"ورقة «{ws.title}»: العمود المطلوب «{label}» غير موجود.", sheet=ws.title))
    rows = []
    for r in range(header_row + 1, ws.max_row + 1):
        vals = {k: ws.cell(r, c).value for c, k in colmap.items()}
        if all(v is None or str(v).strip() == "" for v in vals.values()):
            continue
        first = next((v for v in vals.values() if v is not None), "")
        if str(first).strip().startswith(("#", "*")):
            continue
        rows.append((r, vals))
    return rows, colmap


def _id(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _num(vals, key, sheet, row, label, issues, required=True):
    v = vals.get(key)
    if v is None or str(v).strip() == "":
        if required:
            issues.append(issue("error", "EMPTY", f"«{label}» فارغ", sheet=sheet, row=row, field=label))
        return None
    try:
        return to_float(v)
    except ValueError:
        issues.append(issue("error", "NOT_NUMBER", f"«{label}»: القيمة «{v}» ليست رقمًا", sheet=sheet, row=row, field=label))
        return None


def read_workbook(data: bytes) -> tuple[list[NodeIn], list[PipeIn], list[dict]]:
    issues: list[dict] = []
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        return [], [], [issue("error", "BAD_FILE", "تعذّر فتح الملف. تأكد أنه Excel بصيغة .xlsx سليمة.")]

    ws_n, ws_p = _find_sheet(wb, NODE_SHEETS), _find_sheet(wb, PIPE_SHEETS)
    if ws_n is None:
        issues.append(issue("error", "NO_SHEET", "لم أجد ورقة «الغرف» (أو Nodes)."))
    if ws_p is None:
        issues.append(issue("error", "NO_SHEET", "لم أجد ورقة «الخطوط» (أو Pipes)."))
    if ws_n is None or ws_p is None:
        return [], [], issues

    nodes: list[NodeIn] = []
    rows, _ = _read_table(ws_n, NODE_COLS, issues)
    for r, v in rows:
        nid = _id(v.get("id"))
        if not nid:
            issues.append(issue("error", "EMPTY", "رقم الغرفة فارغ", sheet=ws_n.title, row=r))
            continue
        g = _num(v, "ground", ws_n.title, r, "منسوب سطح الأرض", issues)
        oi = _num(v, "outfall_invert", ws_n.title, r, "منسوب قاع المصب", issues, required=False)
        if g is not None:
            nodes.append(NodeIn(nid, g, oi, r))

    pipes: list[PipeIn] = []
    rows, _ = _read_table(ws_p, PIPE_COLS, issues)
    S = ws_p.title
    for r, v in rows:
        pid = _id(v.get("id"))
        if not pid:
            issues.append(issue("error", "EMPTY", "رقم الخط فارغ", sheet=S, row=r))
            continue
        frm, to = _id(v.get("frm")), _id(v.get("to"))
        if not frm or not to:
            issues.append(issue("error", "EMPTY", f"الخط «{pid}»: غرفة البداية أو النهاية فارغة", sheet=S, row=r))
            continue
        before = len(issues)
        L = _num(v, "length", S, r, "الطول", issues)
        A = _num(v, "area", S, r, "المساحة المخدومة", issues)
        c = _num(v, "c", S, r, "معامل الجريان", issues, required=False)
        tin = _num(v, "tin", S, r, "زمن الدخول", issues, required=False)
        iu = _num(v, "inv_up", S, r, "منسوب القاع أعلى", issues, required=False)
        idn = _num(v, "inv_down", S, r, "منسوب القاع أسفل", issues, required=False)
        fdn = _num(v, "fixed_dn", S, r, "القطر الثابت", issues, required=False)
        if len(issues) > before:
            continue
        mat = str(v.get("material")).strip() if v.get("material") not in (None, "") else None
        note = str(v.get("note")).strip() if v.get("note") not in (None, "") else ""
        pipes.append(PipeIn(pid, frm, to, L, A, c, tin, iu, idn, fdn, mat, note, r))

    if not nodes:
        issues.append(issue("error", "NO_DATA", "ورقة الغرف لا تحتوي بيانات صالحة."))
    if not pipes:
        issues.append(issue("error", "NO_DATA", "ورقة الخطوط لا تحتوي بيانات صالحة."))
    return nodes, pipes, issues


# ----------------------------------------------------------------------------
# القالب والمثال
# ----------------------------------------------------------------------------
SAMPLE_NODES = [
    ("N1", 100.50, None), ("N2", 100.30, None), ("N3", 99.80, None), ("N4", 100.00, None),
    ("N5", 99.40, None), ("N6", 99.60, None), ("N7", 98.90, None), ("N8", 98.30, None),
]
SAMPLE_PIPES = [
    ("P1", "N1", "N3", 80, 1.20, 0.85), ("P2", "N2", "N3", 70, 0.90, 0.80),
    ("P3", "N3", "N5", 90, 0.60, 0.80), ("P4", "N4", "N5", 60, 1.50, 0.75),
    ("P5", "N5", "N7", 100, 0.40, 0.90), ("P6", "N6", "N7", 75, 1.00, 0.70),
    ("P7", "N7", "N8", 110, 0.50, 0.85),
]

_HDR_FILL = PatternFill("solid", fgColor="0B4F6C")
_OPT_FILL = PatternFill("solid", fgColor="5F7F8F")
_THIN = Side(style="thin", color="999999")


def _style_header(ws, headers, optional_from):
    for c, h in enumerate(headers, 1):
        cell = ws.cell(1, c, h)
        cell.font = Font(bold=True, color="FFFFFF", name="Arial")
        cell.fill = _HDR_FILL if c <= optional_from else _OPT_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(_THIN, _THIN, _THIN, _THIN)
        ws.column_dimensions[get_column_letter(c)].width = max(14, min(34, len(h) + 4))
    ws.row_dimensions[1].height = 34
    ws.freeze_panes = "A2"
    ws.sheet_view.rightToLeft = True


def build_template(sample: bool = False) -> bytes:
    wb = Workbook()
    info = wb.active
    info.title = "تعليمات"
    info.sheet_view.rightToLeft = True
    info.column_dimensions["A"].width = 110
    lines = [
        ("قالب إدخال شبكة تصريف الأمطار", True),
        ("", False),
        ("• ورقة «الغرف»: كل غرفة تفتيش/نقطة (الأعمدة الأولى مطلوبة، الرمادية اختيارية).", False),
        ("• ورقة «الخطوط»: كل خط يصل غرفة بغرفة في اتجاه الجريان (من ← إلى).", False),
        ("• الغرفة التي لا يخرج منها أي خط تُعتبر المصب. الشبكة شجرية: يخرج من كل غرفة خط واحد فقط.", False),
        ("• «المساحة المخدومة» = مساحة الحوض الذي يصب مباشرة عند الغرفة العليا للخط (هكتار)، وليست التراكمية.", False),
        ("• الأطوال بالمتر، المناسيب بالمتر، المساحة بالهكتار، زمن الدخول بالدقيقة، القطر بالمليمتر.", False),
        ("• معامل الجريان وزمن الدخول اختياريان: إذا تُركا فارغين تُستخدم القيم الافتراضية من المعاملات.", False),
        ("• إذا أدخلت منسوبَي القاع (أعلى وأسفل) يُعتمدان كما هما ويُفحص التصميم عليهما؛ وإلا تُحسب المناسيب تلقائيًا.", False),
        ("• القطر الثابت اختياري: يفرض قطرًا معينًا على الخط ويُفحص بدل أن يُختار.", False),
        ("• أي صف يبدأ بالرمز # يُتجاهل (للتعليقات).", False),
    ]
    for r, (t, bold) in enumerate(lines, 1):
        cell = info.cell(r, 1, t)
        cell.font = Font(bold=bold, size=14 if bold else 11, name="Arial")
        cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="right")

    ws = wb.create_sheet("الغرف")
    _style_header(ws, ["رقم الغرفة", "منسوب سطح الأرض (م)", "منسوب قاع المصب (م) - اختياري", "ملاحظات"], 2)
    wp = wb.create_sheet("الخطوط")
    _style_header(wp, [
        "رقم الخط", "من غرفة", "إلى غرفة", "الطول (م)", "المساحة المخدومة (هكتار)",
        "معامل الجريان C - اختياري", "زمن الدخول (دقيقة) - اختياري", "منسوب القاع أعلى (م) - اختياري",
        "منسوب القاع أسفل (م) - اختياري", "القطر الثابت (مم) - اختياري", "المادة - اختياري", "ملاحظات"], 5)
    if sample:
        for i, (nid, g, oi) in enumerate(SAMPLE_NODES, 2):
            ws.cell(i, 1, nid)
            ws.cell(i, 2, g).number_format = "0.00"
        for i, (pid, a, b, L, area, c) in enumerate(SAMPLE_PIPES, 2):
            for col, val in enumerate((pid, a, b, L, area, c), 1):
                wp.cell(i, col, val)
    for sheet in (ws, wp):
        for row in sheet.iter_rows(min_row=2, max_row=max(sheet.max_row, 60)):
            for cell in row:
                cell.alignment = Alignment(horizontal="center")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
