"""خادم الويب (Flask): واجهة عربية RTL + واجهة برمجية JSON.

التشغيل:  python app.py   ثم افتح  http://127.0.0.1:5000
"""
from __future__ import annotations

import json
import threading
import uuid
from collections import OrderedDict

from flask import Flask, Response, jsonify, render_template, request

from drainage import __version__
from drainage.config import DEFAULT_CONFIG, prepare_config, schema_for_ui
from drainage.design import design_network, validate_network
from drainage.excel_in import build_template, read_workbook
from drainage.excel_out import build_boq_workbook
from drainage.quantities import compute_quantities
from drainage.report import build_pdf

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

_RUNS: "OrderedDict[str, dict]" = OrderedDict()
_LOCK = threading.Lock()
_MAX_RUNS = 30

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _fail(stage: str, errors: list, code: int = 400):
    return jsonify(ok=False, stage=stage, errors=errors), code


@app.get("/")
def index():
    return render_template("index.html", version=__version__)


@app.get("/api/defaults")
def defaults():
    return jsonify(config=DEFAULT_CONFIG, schema=schema_for_ui())


@app.get("/template.xlsx")
def template_file():
    return Response(build_template(False), mimetype=XLSX,
                    headers={"Content-Disposition": "attachment; filename=drainage-template.xlsx"})


@app.get("/sample.xlsx")
def sample_file():
    return Response(build_template(True), mimetype=XLSX,
                    headers={"Content-Disposition": "attachment; filename=drainage-sample.xlsx"})


@app.post("/api/analyze")
def analyze():
    f = request.files.get("file")
    if f is None or not f.filename:
        return _fail("input", [{"level": "error", "message": "اختر ملف Excel أولًا."}])
    if not f.filename.lower().endswith(".xlsx"):
        return _fail("input", [{"level": "error", "message": "الصيغة المدعومة هي .xlsx فقط."}])
    try:
        user_cfg = json.loads(request.form.get("config") or "{}")
        project = json.loads(request.form.get("project") or "{}")
    except json.JSONDecodeError:
        return _fail("config", [{"level": "error", "message": "ملف المعاملات غير صالح."}])

    cfg, P, cerrs = prepare_config(user_cfg)
    if cerrs:
        return _fail("config", [{"level": "error", "message": m} for m in cerrs])

    nodes, pipes, issues = read_workbook(f.read())
    if any(i["level"] == "error" for i in issues):
        return _fail("input", issues)
    issues += validate_network(nodes, pipes)
    if any(i["level"] == "error" for i in issues):
        return _fail("input", issues)

    try:
        design = design_network(nodes, pipes, P)
    except ValueError as e:
        return _fail("design", [{"level": "error", "message": str(e)}])
    qty = compute_quantities(design, P)

    run_id = uuid.uuid4().hex
    with _LOCK:
        _RUNS[run_id] = dict(design=design, qty=qty, cfg=cfg, project=project)
        while len(_RUNS) > _MAX_RUNS:
            _RUNS.popitem(last=False)
    return jsonify(ok=True, run_id=run_id, design=design, quantities=qty,
                   input_warnings=[i for i in issues if i["level"] == "warn"],
                   reviewed=bool(cfg["meta"]["reviewed"]))


def _run(run_id: str):
    with _LOCK:
        return _RUNS.get(run_id)


@app.get("/api/run/<run_id>/boq.xlsx")
def boq(run_id):
    r = _run(run_id)
    if not r:
        return Response("انتهت صلاحية النتيجة، أعد التحليل.", status=404)
    data = build_boq_workbook(r["design"], r["qty"], r["cfg"], r["project"])
    return Response(data, mimetype=XLSX, headers={"Content-Disposition": "attachment; filename=drainage-boq.xlsx"})


@app.get("/api/run/<run_id>/report.pdf")
def report(run_id):
    r = _run(run_id)
    if not r:
        return Response("انتهت صلاحية النتيجة، أعد التحليل.", status=404)
    try:
        data = build_pdf(r["design"], r["qty"], r["cfg"], r["project"])
    except RuntimeError as e:
        return Response(str(e), status=500)
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=drainage-report.pdf"})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
