"""تقرير PDF عربي: قالب HTML ← LibreOffice (يشكّل الحروف العربية ويدعم RTL بشكل صحيح).

لماذا LibreOffice؟ جرّبنا wkhtmltopdf فوجدنا أنه يكسر رسم النص العربي المختلط بالأرقام،
بينما LibreOffice يرسمه سليمًا. يمكن لاحقًا استبداله بمتصفح headless دون تغيير القالب.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import __version__
from .config import schema_for_ui

_TEMPLATES = Path(__file__).parent / "templates"
_LO_LOCK = threading.Lock()
STATUS_AR = {"OK": "مقبول", "WARN": "تنبيه", "FAIL": "مخالفة"}


def _fmt(x, d=2):
    try:
        return f"{float(x):,.{d}f}"
    except (TypeError, ValueError):
        return "" if x is None else str(x)


def _display_value(fld: dict, val):
    if isinstance(val, bool):
        return "نعم" if val else "لا"
    if fld["type"] == "select":
        return next((o["label"] for o in fld["options"] if o["value"] == val), val)
    return val


def render_html(design: dict, qty: dict, cfg: dict, project: dict) -> str:
    env = Environment(loader=FileSystemLoader(str(_TEMPLATES)), autoescape=select_autoescape(["html", "j2"]))
    env.filters["n"] = _fmt
    env.filters["st"] = lambda s: STATUS_AR.get(s, s)
    groups = []
    for g in schema_for_ui():
        rows = []
        for fld in g["fields"]:
            if fld["key"] == "source":
                continue
            if g["id"] == "meta" and fld["key"] in ("source_reference",):
                continue
            if fld["key"] == "idf_table_csv" and cfg["hydrology"]["idf_mode"] != "table":
                continue
            val = _display_value(fld, cfg[g["id"]][fld["key"]])
            rows.append(dict(label=fld["label"], unit=fld.get("unit", ""), value=val,
                             ltr=bool(re.fullmatch(r"[\d\s,.:\-–+\n]+", str(val)))))
        groups.append(dict(title=g["title"], note=g.get("note", ""), rows=rows,
                           source=cfg[g["id"]].get("source", "") if g["id"] != "meta" else ""))
    tpl = env.get_template("report.html.j2")
    return tpl.render(
        d=design, q=qty, cfg=cfg, project=project, groups=groups, version=__version__,
        today=date.today().isoformat(), font=os.environ.get("REPORT_FONT", "DejaVu Sans"),
        reviewed=bool(cfg["meta"].get("reviewed")),
    )


def html_to_pdf(html: str) -> bytes:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("LibreOffice غير مثبّت على الخادم — مطلوب لتوليد تقرير PDF العربي.")
    profile = Path(tempfile.gettempdir()) / "drainage_lo_profile"
    with _LO_LOCK, tempfile.TemporaryDirectory() as td:
        src = Path(td) / "report.html"
        src.write_text(html, encoding="utf-8")
        cmd = [soffice, "--headless", "--norestore", "--nolockcheck",
               f"-env:UserInstallation={profile.as_uri()}",
               "--infilter=HTML (StarWriter)", "--convert-to", "pdf:writer_pdf_Export",
               "--outdir", td, str(src)]
        try:
            subprocess.run(cmd, check=True, timeout=240, capture_output=True)
        except subprocess.TimeoutExpired:
            raise RuntimeError("انتهت مهلة تحويل التقرير إلى PDF.") from None
        except subprocess.CalledProcessError as e:
            raise RuntimeError("فشل تحويل التقرير إلى PDF: " + e.stderr.decode("utf-8", "ignore")[:300]) from None
        out = Path(td) / "report.pdf"
        if not out.exists():
            raise RuntimeError("لم يُنتج LibreOffice ملف PDF.")
        return out.read_bytes()


def build_pdf(design: dict, qty: dict, cfg: dict, project: dict) -> bytes:
    return html_to_pdf(render_html(design, qty, cfg, project))
