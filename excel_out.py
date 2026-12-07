"""تصدير جدول الكميات ونتائج التصميم إلى Excel (RTL)."""
from __future__ import annotations

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import schema_for_ui

STATUS_AR = {"OK": "مقبول", "WARN": "تنبيه", "FAIL": "مخالفة"}
_HDR = PatternFill("solid", fgColor="0B4F6C")
_SEC = PatternFill("solid", fgColor="DCE8EE")
_WARN = PatternFill("solid", fgColor="FFF3CD")
_FAIL = PatternFill("solid", fgColor="F8D7DA")
_THIN = Side(style="thin", color="999999")
_BORDER = Border(_THIN, _THIN, _THIN, _THIN)
_FONT = "Arial"


def _hdr(ws, row, headers):
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row, c, h)
        cell.font = Font(bold=True, color="FFFFFF", name=_FONT)
        cell.fill = _HDR
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[row].height = 32


def _put(ws, row, values, fmts=None, fill=None, bold=False):
    for c, v in enumerate(values, 1):
        cell = ws.cell(row, c, v)
        cell.font = Font(name=_FONT, bold=bold)
        cell.border = _BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if fmts and fmts[c - 1]:
            cell.number_format = fmts[c - 1]
        if fill:
            cell.fill = fill


def _widths(ws, widths):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _banner(ws, project, cfg, ncols):
    reviewed = cfg["meta"].get("reviewed")
    ws.cell(1, 1, f"{project.get('name') or 'مشروع بدون اسم'} — {ws.title}").font = Font(name=_FONT, bold=True, size=14)
    note = ("معاملات التصميم مُراجَعة" if reviewed else
            "⚠ أُعدّ بمعاملات افتراضية تمهيدية غير معتمدة — لا يُعتد به قبل مراجعة المعاملات واعتماد مهندس مرخّص")
    c = ws.cell(2, 1, note)
    c.font = Font(name=_FONT, bold=True, color="7A5B00" if not reviewed else "1B6B3A")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    ws.sheet_view.rightToLeft = True


def build_boq_workbook(design: dict, qty: dict, cfg: dict, project: dict) -> bytes:
    wb = Workbook()

    # ---------------- ملخص الكميات ----------------
    ws = wb.active
    ws.title = "ملخص الكميات"
    _banner(ws, project, cfg, 6)
    _hdr(ws, 4, ["م", "البند", "الوحدة", "الكمية", "سعر الوحدة (يُدخل)", "الإجمالي"])
    _widths(ws, [6, 62, 10, 14, 18, 18])
    r = 5
    seq = 0

    def section(title):
        nonlocal r
        for c in range(1, 7):
            ws.cell(r, c).fill = _SEC
            ws.cell(r, c).border = _BORDER
        ws.cell(r, 2, title).font = Font(name=_FONT, bold=True)
        r += 1

    def item(text, unit, quantity, priced=True):
        nonlocal r, seq
        seq += 1
        _put(ws, r, [seq, text, unit, round(quantity, 2), None, None], [None, None, None, "#,##0.00", "#,##0.00", "#,##0.00"])
        ws.cell(r, 2).alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
        if priced:
            ws.cell(r, 6, f'=IF(E{r}="","",D{r}*E{r})')
        else:
            ws.cell(r, 5).value = None
        r += 1

    section("أعمال الحفر")
    for cl in qty["excavation"]["classes"]:
        if cl["total_m3"] > 0:
            item(f"حفر خنادق وغرف تفتيش — عمق {cl['label']}", "م³", cl["total_m3"])
    section("الفرشة والردم")
    item("فرشة وردم مختار حول المواسير", "م³", qty["bedding_m3"])
    item("ردم من ناتج الحفر", "م³", qty["backfill_m3"])
    item("نقل ناتج الحفر الفائض (تقريبي)", "م³", qty["surplus_m3"])
    section("المواسير")
    for p in qty["pipes"]:
        item(f"توريد وتركيب ماسورة {p['material']} قطر {p['dn_mm']} مم", "م.ط", p["length"])
    section("غرف التفتيش")
    for g in qty["manhole_groups"]:
        item(f"غرفة تفتيش قطر {g['dia_m']:g} م — عمق {g['depth_class']}", "عدد", g["count"])
    last = r - 1
    _put(ws, r, ["", "إجمالي البنود المسعّرة", "", "", "", f"=SUM(F5:F{last})"], [None] * 5 + ["#,##0.00"], bold=True)
    ws.cell(r + 2, 2, "الكميات تقديرية من النموذج الحسابي (خنادق رأسية الجوانب)، وتُراجع وفق مستندات المشروع ومقاييس الجهة المالكة.").font = Font(name=_FONT, italic=True)
    ws.freeze_panes = "A5"

    # ---------------- نتائج الخطوط ----------------
    wp = wb.create_sheet("نتائج الخطوط")
    _banner(wp, project, cfg, 20)
    heads = ["الخط", "من", "إلى", "الطول (م)", "مساحة تراكمية (هكتار)", "C مرجّح", "زمن التركيز (د)", "الشدة (مم/س)",
             "التصريف (ل/ث)", "القطر (مم)", "الميل (‰)", "سعة الامتلاء (ل/ث)", "السرعة (م/ث)", "d/D",
             "قاع أعلى (م)", "قاع أسفل (م)", "غطاء أعلى (م)", "غطاء أسفل (م)", "الحالة", "الملاحظات"]
    _hdr(wp, 4, heads)
    _widths(wp, [8, 8, 8, 10, 12, 9, 10, 10, 12, 10, 10, 13, 10, 8, 11, 11, 11, 11, 10, 60])
    f = [None, None, None, "0.0", "0.00", "0.00", "0.0", "0.0", "0", "0", "0.00", "0", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", None, None]
    for k, x in enumerate(design["pipes"]):
        fill = _FAIL if x["status"] == "FAIL" else (_WARN if x["status"] == "WARN" else None)
        _put(wp, 5 + k, [x["id"], x["frm"], x["to"], x["length"], x["area_cum"], x["c_weighted"], x["tc_min"], x["intensity"],
                         x["q_ls"], x["dn_mm"], x["slope_permille"], x["qfull_ls"], x["v"], x["fill_ratio"],
                         x["inv_up"], x["inv_down"], x["cover_up"], x["cover_down"], STATUS_AR[x["status"]],
                         " | ".join(i["message"] for i in x["issues"])], f, fill)
    wp.freeze_panes = "B5"

    # ---------------- غرف التفتيش ----------------
    wn = wb.create_sheet("غرف التفتيش")
    _banner(wn, project, cfg, 9)
    _hdr(wn, 4, ["الغرفة", "النوع", "منسوب الأرض (م)", "أخفض قاع (م)", "العمق (م)", "أكبر قطر (مم)", "قطر الغرفة (م)", "فئة العمق", "حجم الحفر (م³)"])
    _widths(wn, [10, 10, 14, 14, 10, 12, 12, 16, 14])
    mh = {m["id"]: m for m in qty["per_manhole"]}
    for k, n in enumerate(design["nodes"]):
        m = mh[n["id"]]
        _put(wn, 5 + k, [n["id"], n["kind"], n["ground"], n["lowest_invert"], n["depth"], n["max_dn"], m["dia_m"], m["depth_class"], m["excavation"]],
             [None, None, "0.00", "0.00", "0.00", "0", "0.0", None, "0.00"], _WARN if n["status"] == "WARN" else None)
    wn.freeze_panes = "A5"

    # ---------------- تفاصيل الحفر ----------------
    wd = wb.create_sheet("تفاصيل الحفر")
    _banner(wd, project, cfg, 8)
    _hdr(wd, 4, ["الخط", "القطر (مم)", "الطول (م)", "عرض الخندق (م)", "متوسط العمق (م)", "الحفر (م³)", "الفرشة (م³)", "الردم (م³)"])
    _widths(wd, [10, 11, 11, 14, 14, 13, 13, 13])
    for k, x in enumerate(qty["per_pipe"]):
        _put(wd, 5 + k, [x["id"], x["dn_mm"], x["length"], x["trench_width"], x["avg_depth"], x["excavation"], x["bedding"], x["backfill"]],
             [None, "0", "0.0", "0.00", "0.00", "0.00", "0.00", "0.00"])
    base = 5 + len(qty["per_pipe"])
    _put(wd, base, ["الإجمالي", "", sum(x["length"] for x in qty["per_pipe"]), "", "",
                    f"=SUM(F5:F{base-1})", f"=SUM(G5:G{base-1})", f"=SUM(H5:H{base-1})"],
         [None, None, "0.0", None, None, "0.00", "0.00", "0.00"], bold=True)

    # ---------------- المعاملات ----------------
    wc = wb.create_sheet("المعاملات المستخدمة")
    _banner(wc, project, cfg, 4)
    _hdr(wc, 4, ["المجموعة", "المعامل", "القيمة", "الوحدة"])
    _widths(wc, [34, 52, 40, 12])
    row = 5
    for g in schema_for_ui():
        for fld in g["fields"]:
            val = cfg[g["id"]].get(fld["key"], "")
            if isinstance(val, bool):
                val = "نعم" if val else "لا"
            if fld["key"] == "idf_table_csv" and cfg["hydrology"]["idf_mode"] != "table":
                continue
            _put(wc, row, [g["title"], fld["label"], val, fld.get("unit", "")])
            wc.cell(row, 3).alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
            row += 1
    wc.cell(row + 1, 1, f"تاريخ الإصدار: {date.today().isoformat()}").font = Font(name=_FONT, italic=True)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
