"""اختبارات المحرك: كل قيمة متوقعة محسوبة يدويًا/بصيغة مستقلة عن كود المشروع."""
import io
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from openpyxl import Workbook

from drainage import hydraulics as hx
from drainage import hydrology as hyd
from drainage.config import parse_idf_csv, prepare_config
from drainage.design import NodeIn, PipeIn, design_network, validate_network
from drainage.excel_in import build_template, read_workbook
from drainage.quantities import compute_quantities


def P(over=None):
    cfg, p, errs = prepare_config(over or {})
    assert not errs, errs
    return p


# ---------------- مانينج ----------------
def test_full_flow_hand_calc():
    # D=0.6, S=0.005, n=0.013 → Q = (1/n)·A·R^(2/3)·√S
    Q, V, A = hx.full_flow(0.6, 0.005, 0.013)
    A_ = math.pi * 0.36 / 4
    R = 0.15
    assert A == pytest.approx(A_)
    assert Q == pytest.approx(A_ * R ** (2 / 3) * math.sqrt(0.005) / 0.013, rel=1e-12)
    assert Q == pytest.approx(0.4342, rel=1e-3)  # ≈ 434 ل/ث (0.28274 × 0.15^(2/3) × √0.005 ÷ 0.013)


def test_partial_flow_known_ratios():
    # عند y/D = 0.5 المساحة = نصف الممتلئة و R = نفس الممتلئة ← Q = 0.5·Qfull
    Qf, Vf, _ = hx.full_flow(0.8, 0.004, 0.013)
    Q, V, _ = hx.partial(0.8, 0.004, 0.013, 0.5)
    assert Q == pytest.approx(0.5 * Qf, rel=1e-9)
    assert V == pytest.approx(Vf, rel=1e-9)


def test_fill_ratio_roundtrip():
    for r in (0.1, 0.3, 0.5, 0.75, 0.8):
        Q = hx.partial(0.5, 0.01, 0.013, r)[0]
        assert hx.fill_ratio(Q, 0.5, 0.01, 0.013) == pytest.approx(r, abs=1e-6)
    # فوق y/D≈0.82 يتجاوز التصريف سعة المقطع الممتلئ (أقصى تصريف عند 0.938) فيُعامل كجريان ممتلئ (متحفظ)
    Q90 = hx.partial(0.5, 0.01, 0.013, 0.9)[0]
    assert Q90 > hx.full_flow(0.5, 0.01, 0.013)[0]
    assert hx.fill_ratio(Q90, 0.5, 0.01, 0.013) == 1.0


def test_surcharge_flagged():
    st = hx.design_state(1.0, 0.3, 0.005, 0.013)
    assert st["surcharged"] and st["ratio"] == 1.0


# ---------------- الطريقة العقلانية و IDF ----------------
def test_rational_formula():
    # C·A = 0.8×2 = 1.6 هكتار ، i = 100 مم/س → Q = 1.6×100/360
    assert hyd.rational_q_m3s(1.6, 100) == pytest.approx(0.44444, rel=1e-4)


def test_idf_formula():
    p = P()
    hy = p["hy"]
    expect = hy["idf_K"] * 10 ** hy["idf_m"] / (15 + hy["idf_b"]) ** hy["idf_n"]
    assert hyd.intensity_mm_hr(hy, 15) == pytest.approx(expect)


def test_idf_table_exact_and_interp_and_range():
    csv = "المدة,10,60\n2,100,40\n10,200,80"
    p = P({"hydrology": {"idf_mode": "table", "idf_table_csv": csv, "return_period_years": 10}})
    hy = p["hy"]
    assert hyd.intensity_mm_hr(hy, 10) == pytest.approx(200)
    assert hyd.intensity_mm_hr(hy, 60) == pytest.approx(80)
    # استكمال لوغاريتمي على المدة: t=√(10×60)
    assert hyd.intensity_mm_hr(hy, math.sqrt(600)) == pytest.approx(math.sqrt(200 * 80), rel=1e-9)
    # استكمال لوغاريتمي على فترة العودة: T=5 بين 2 و10 → وزن (ln5-ln2)/(ln10-ln2)
    hy5 = P({"hydrology": {"idf_mode": "table", "idf_table_csv": csv, "return_period_years": 5}})["hy"]
    w = (math.log(5) - math.log(2)) / (math.log(10) - math.log(2))
    assert hyd.intensity_mm_hr(hy5, 10) == pytest.approx(100 * 2 ** w, rel=1e-9)
    hy20 = P({"hydrology": {"idf_mode": "table", "idf_table_csv": csv, "return_period_years": math.sqrt(20)}})["hy"]
    assert hyd.intensity_mm_hr(hy20, 10) == pytest.approx(math.sqrt(100 * 200), rel=1e-9)
    hy50 = P({"hydrology": {"idf_mode": "table", "idf_table_csv": csv, "return_period_years": 50}})["hy"]
    with pytest.raises(ValueError):
        hyd.intensity_mm_hr(hy50, 10)


def test_bad_idf_table_rejected():
    with pytest.raises(ValueError):
        parse_idf_csv("المدة,10,60\n2,100")


# ---------------- التصميم ----------------
def simple_net(area=1.0, length=100, g_up=100.0, g_dn=99.0, **pipe_kw):
    nodes = [NodeIn("A", g_up), NodeIn("B", g_dn)]
    pipes = [PipeIn("P1", "A", "B", length, area, **pipe_kw)]
    return nodes, pipes


def test_single_pipe_design_checks():
    p = P()
    d = design_network(*simple_net(area=1.0), p)
    r = d["pipes"][0]
    i = hyd.intensity_mm_hr(p["hy"], 10)
    assert r["q_m3s"] == pytest.approx(0.8 * 1.0 * i / 360, rel=1e-9)
    assert r["dn_mm"] >= 300
    assert p["hd"]["min_velocity_mps"] - 1e-6 <= r["v"] <= p["hd"]["max_velocity_mps"] + 1e-6
    assert r["fill_ratio"] <= 1.0
    assert r["cover_up"] >= p["dp"]["min_cover_m"] - 1e-6
    assert r["cover_down"] >= p["dp"]["min_cover_m"] - 1e-6
    # اختيار أصغر قطر ممكن: القطر الأصغر منه (إن وُجد) لا يكفي عند نفس الميل
    smaller = [x for x in p["hd"]["diameters"] if x < r["dn_mm"] and x >= p["hd"]["min_diameter_mm"]]
    for dn in smaller:
        assert not (hx.capacity_ok(r["q_m3s"], dn / 1000, r["slope"], 0.013, 1.0)
                    and p["hd"]["min_velocity_mps"] <= hx.design_state(r["q_m3s"], dn / 1000, r["slope"], 0.013)["v"] <= p["hd"]["max_velocity_mps"])


def test_confluence_cumulates_area_and_tc():
    p = P()
    nodes = [NodeIn("A", 101), NodeIn("B", 101), NodeIn("C", 100), NodeIn("D", 99)]
    pipes = [PipeIn("P1", "A", "C", 60, 1.0, c=0.8), PipeIn("P2", "B", "C", 200, 0.5, c=0.6),
             PipeIn("P3", "C", "D", 80, 0.2, c=0.9)]
    d = design_network(nodes, pipes, p)
    r = {x["id"]: x for x in d["pipes"]}
    assert r["P3"]["area_cum"] == pytest.approx(1.7)
    assert r["P3"]["ca_cum"] == pytest.approx(0.8 + 0.3 + 0.18)
    expect_tc = max(10, r["P1"]["tc_min"] + r["P1"]["travel_min"], r["P2"]["tc_min"] + r["P2"]["travel_min"])
    assert r["P3"]["tc_min"] == pytest.approx(expect_tc)
    assert r["P3"]["dn_mm"] >= max(r["P1"]["dn_mm"], r["P2"]["dn_mm"])


def test_crown_matching_at_junction():
    p = P()
    nodes = [NodeIn("A", 101), NodeIn("B", 101), NodeIn("C", 100), NodeIn("D", 99)]
    pipes = [PipeIn("P1", "A", "C", 60, 1.0), PipeIn("P2", "B", "C", 60, 0.5), PipeIn("P3", "C", "D", 80, 0.2)]
    d = design_network(nodes, pipes, p)
    r = {x["id"]: x for x in d["pipes"]}
    up_crown = min(r[i]["inv_down"] + r[i]["dn_mm"] / 1000 for i in ("P1", "P2"))
    assert r["P3"]["inv_up"] + r["P3"]["dn_mm"] / 1000 <= up_crown - p["hd"]["manhole_drop_m"] + 1e-9


def test_user_limits_change_results():
    base = design_network(*simple_net(area=0.3), P())["pipes"][0]
    rough = design_network(*simple_net(area=0.3), P({"hydraulics": {"manning_n": 0.025}}))["pipes"][0]
    # خشونة أعلى = سعة أقل لنفس القطر والميل ← يلزم قطر أكبر أو ميل أكبر
    assert rough["dn_mm"] > base["dn_mm"] or rough["slope"] > base["slope"]
    strict = design_network(*simple_net(area=0.3), P({"hydraulics": {"max_velocity_mps": 1.0}}))["pipes"][0]
    assert strict["v"] <= 1.0 + 1e-6 or strict["status"] == "FAIL"


def test_capacity_failure_reported_not_hidden():
    d = design_network(*simple_net(area=500, g_dn=99.9), P())
    r = d["pipes"][0]
    assert r["status"] == "FAIL" and any(i["code"] == "CAPACITY" for i in r["issues"])


def test_flat_ground_gets_min_slope_and_flags_depth():
    d = design_network(*simple_net(area=0.5, g_dn=100.0), P())
    r = d["pipes"][0]
    assert r["slope"] >= P()["hd"]["min_slope"] - 1e-12  # الأرض مسطحة لكن الميل يُرفع للحد الأدنى
    assert r["inv_down"] < r["inv_up"]


def test_fixed_inverts_are_checked_not_changed():
    d = design_network(*simple_net(area=1.0, invert_up=98.0, invert_down=97.9), P())
    r = d["pipes"][0]
    assert r["inv_up"] == 98.0 and r["inv_down"] == 97.9
    assert any(i["code"] in ("SLOPE_MIN", "VMIN", "CAPACITY", "VMAX") for i in r["issues"])


def test_outfall_level_check():
    nodes = [NodeIn("A", 100), NodeIn("B", 99, outfall_invert=98.5)]
    d = design_network(nodes, [PipeIn("P1", "A", "B", 100, 1.0)], P())
    assert any(i["code"] == "OUTFALL" for i in d["pipes"][0]["issues"])


def test_topology_validation():
    nodes = [NodeIn("A", 10), NodeIn("B", 9), NodeIn("C", 8)]
    codes = {i["code"] for i in validate_network(nodes, [PipeIn("P1", "A", "B", 10, 1), PipeIn("P2", "A", "C", 10, 1)])}
    assert "BRANCHING" in codes
    codes = {i["code"] for i in validate_network(nodes, [PipeIn("P1", "A", "Z", 10, 1)])}
    assert "UNKNOWN_NODE" in codes
    codes = {i["code"] for i in validate_network(nodes, [PipeIn("P1", "A", "B", 0, 1)])}
    assert "BAD_LENGTH" in codes


def test_cycle_rejected():
    nodes = [NodeIn("A", 10), NodeIn("B", 9)]
    with pytest.raises(ValueError):
        design_network(nodes, [PipeIn("P1", "A", "B", 10, 1), PipeIn("P2", "B", "A", 10, 1)], P())


# ---------------- الكميات ----------------
def test_quantities_hand_check_flat_trench():
    p = P({"quantities": {"excavation_depth_classes": "0-99"}})
    nodes = [NodeIn("A", 100.0), NodeIn("B", 100.0)]
    d = design_network(nodes, [PipeIn("P1", "A", "B", 50, 0.2, invert_up=98.0, invert_down=97.5, fixed_dn=400)], p)
    q = compute_quantities(d, p)
    r = d["pipes"][0]
    wall = 0.045
    W = max(0.4 + 2 * wall + 0.6, 0.8)
    depth_up = 100 - (98.0 - wall - 0.15)
    depth_dn = 100 - (97.5 - wall - 0.15)
    expect = W * 50 * (depth_up + depth_dn) / 2
    assert q["per_pipe"][0]["excavation"] == pytest.approx(expect, rel=1e-3)
    assert q["pipes_total_length"] == pytest.approx(50)
    assert q["manhole_count"] == 2
    cls_total = sum(c["lines_m3"] for c in q["excavation"]["classes"])
    assert cls_total == pytest.approx(q["excavation"]["lines_m3"])


def test_quantities_class_split_sums():
    p = P()
    nodes, pipes, _ = read_workbook(build_template(sample=True))
    d = design_network(nodes, pipes, p)
    q = compute_quantities(d, p)
    assert sum(c["total_m3"] for c in q["excavation"]["classes"]) == pytest.approx(q["excavation"]["total_m3"])
    assert sum(g["count"] for g in q["manhole_groups"]) == len(d["nodes"])
    assert sum(x["length"] for x in q["pipes"]) == pytest.approx(sum(r["length"] for r in d["pipes"]))


# ---------------- Excel ----------------
def _wb(nodes_rows, pipes_rows, node_hdr=None, pipe_hdr=None, node_sheet="الغرف", pipe_sheet="الخطوط"):
    wb = Workbook()
    ws = wb.active
    ws.title = node_sheet
    ws.append(node_hdr or ["رقم الغرفة", "منسوب سطح الأرض"])
    for r in nodes_rows:
        ws.append(r)
    wp = wb.create_sheet(pipe_sheet)
    wp.append(pipe_hdr or ["رقم الخط", "من غرفة", "إلى غرفة", "الطول", "المساحة المخدومة"])
    for r in pipes_rows:
        wp.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def test_template_roundtrip():
    nodes, pipes, iss = read_workbook(build_template(sample=True))
    assert not [i for i in iss if i["level"] == "error"]
    assert len(nodes) == 8 and len(pipes) == 7
    assert validate_network(nodes, pipes) == []


def test_english_headers_and_arabic_digits():
    data = _wb([["N1", "٩٩٫٥"], ["N2", 98.5]], [["P1", "N1", "N2", "٥٠", 0.4]],
               ["node_id", "ground"], ["pipe_id", "from", "to", "length_m", "area_ha"], "Nodes", "Pipes")
    nodes, pipes, iss = read_workbook(data)
    assert not iss and nodes[0].ground == 99.5 and pipes[0].length == 50


def test_errors_carry_row_numbers():
    data = _wb([["N1", 99], ["N2", "abc"]], [["P1", "N1", "N2", "x", 0.4]])
    _, _, iss = read_workbook(data)
    rows = {(i.get("sheet"), i.get("row")) for i in iss if i["level"] == "error"}
    assert ("الغرف", 3) in rows and ("الخطوط", 2) in rows


def test_missing_sheet_and_bad_file():
    assert any(i["code"] == "BAD_FILE" for i in read_workbook(b"not an excel")[2])
    wb = Workbook()
    wb.active.title = "شيء آخر"
    b = io.BytesIO()
    wb.save(b)
    assert any(i["code"] == "NO_SHEET" for i in read_workbook(b.getvalue())[2])


# ---------------- المعاملات ----------------
def test_config_validation():
    _, p, errs = prepare_config({"hydraulics": {"manning_n": 5}})
    assert errs and p is None
    _, p, errs = prepare_config({"hydraulics": {"min_velocity_mps": 5, "max_velocity_mps": 2}})
    assert errs
    _, p, errs = prepare_config({"hydraulics": {"manning_n": "٠٫٠١٥"}})
    assert not errs and p["hd"]["manning_n"] == 0.015
    _, p, errs = prepare_config({"hydraulics": {"diameters_mm": "300, abc"}})
    assert errs
