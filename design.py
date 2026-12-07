"""تصميم الشبكة: التحقق من الطوبولوجيا، ثم الحساب من المنبع إلى المصب.

نموذج الشبكة (شجري): كل غرفة يخرج منها خط واحد على الأكثر، والغرفة التي لا يخرج منها
خط هي المصب. المساحة المخدومة المكتوبة على الخط تدخل الشبكة عند غرفته العليا (from).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import hydraulics as hx
from . import hydrology as hyd
from .config import wall_thickness_m

TOL = 1e-6


@dataclass
class NodeIn:
    id: str
    ground: float
    outfall_invert: float | None = None
    row: int | None = None


@dataclass
class PipeIn:
    id: str
    frm: str
    to: str
    length: float
    area_ha: float
    c: float | None = None
    inlet_time: float | None = None
    invert_up: float | None = None
    invert_down: float | None = None
    fixed_dn: float | None = None
    material: str | None = None
    note: str = ""
    row: int | None = None


def issue(level: str, code: str, message: str, **extra) -> dict:
    return {"level": level, "code": code, "message": message, **extra}


# ----------------------------------------------------------------------------
# التحقق من الطوبولوجيا
# ----------------------------------------------------------------------------
def validate_network(nodes: list[NodeIn], pipes: list[PipeIn]) -> list[dict]:
    issues: list[dict] = []
    ids = {}
    for n in nodes:
        if n.id in ids:
            issues.append(issue("error", "DUP_NODE", f"رقم الغرفة «{n.id}» مكرر", sheet="الغرف", row=n.row))
        ids[n.id] = n
    seen = set()
    for p in pipes:
        loc = dict(sheet="الخطوط", row=p.row)
        if p.id in seen:
            issues.append(issue("error", "DUP_PIPE", f"رقم الخط «{p.id}» مكرر", **loc))
        seen.add(p.id)
        if p.frm == p.to:
            issues.append(issue("error", "SELF_LOOP", f"الخط «{p.id}» يبدأ وينتهي في نفس الغرفة", **loc))
        for ref, lbl in ((p.frm, "من"), (p.to, "إلى")):
            if ref not in ids:
                issues.append(issue("error", "UNKNOWN_NODE", f"الخط «{p.id}»: الغرفة «{ref}» ({lbl}) غير موجودة في ورقة الغرف", **loc))
        if not (p.length > 0):
            issues.append(issue("error", "BAD_LENGTH", f"الخط «{p.id}»: الطول يجب أن يكون أكبر من صفر", **loc))
        if p.area_ha < 0:
            issues.append(issue("error", "BAD_AREA", f"الخط «{p.id}»: المساحة لا يمكن أن تكون سالبة", **loc))
        if p.c is not None and not (0 < p.c <= 1):
            issues.append(issue("error", "BAD_C", f"الخط «{p.id}»: معامل الجريان C يجب أن يكون بين 0 و1", **loc))
    out: dict[str, list[str]] = {}
    for p in pipes:
        out.setdefault(p.frm, []).append(p.id)
    for nid, lst in out.items():
        if len(lst) > 1:
            issues.append(issue(
                "error", "BRANCHING",
                f"الغرفة «{nid}» يخرج منها أكثر من خط ({'، '.join(lst)}). "
                "النسخة الحالية تدعم الشبكات الشجرية فقط (خط واحد يخرج من كل غرفة).",
                sheet="الخطوط"))
    used = {p.frm for p in pipes} | {p.to for p in pipes}
    for n in nodes:
        if n.id not in used:
            issues.append(issue("warn", "UNUSED_NODE", f"الغرفة «{n.id}» غير موصولة بأي خط", sheet="الغرف", row=n.row))
    return issues


def topo_order(pipes: list[PipeIn]) -> tuple[list[PipeIn], list[str]]:
    """ترتيب الخطوط من المنبع إلى المصب. تُعاد (order, ids_in_cycle)."""
    by_to: dict[str, list[PipeIn]] = {}
    by_frm: dict[str, PipeIn] = {}
    for p in pipes:
        by_to.setdefault(p.to, []).append(p)
        by_frm[p.frm] = p
    indeg = {p.id: len(by_to.get(p.frm, [])) for p in pipes}
    ready = [p for p in pipes if indeg[p.id] == 0]
    order: list[PipeIn] = []
    while ready:
        p = ready.pop(0)
        order.append(p)
        nxt = by_frm.get(p.to)
        if nxt is not None:
            indeg[nxt.id] -= 1
            if indeg[nxt.id] == 0:
                ready.append(nxt)
    done = {p.id for p in order}
    return order, [p.id for p in pipes if p.id not in done]


# ----------------------------------------------------------------------------
# التصميم
# ----------------------------------------------------------------------------
def design_network(nodes: list[NodeIn], pipes: list[PipeIn], P: dict) -> dict:
    hy, hd, dp, q = P["hy"], P["hd"], P["dp"], P["q"]
    n_man = hd["manning_n"]
    vmin, vmax = hd["min_velocity_mps"], hd["max_velocity_mps"]
    smin, smax = hd["min_slope"], hd["max_slope"]
    max_ratio = hd["max_fill_ratio"]
    cmin = dp["min_cover_m"]
    nodes_by_id = {n.id: n for n in nodes}

    order, cyc = topo_order(pipes)
    if cyc:
        raise ValueError("الشبكة تحتوي دورة مغلقة (حلقة) تشمل الخطوط: " + "، ".join(cyc))

    incoming: dict[str, list[str]] = {}
    outgoing: dict[str, str] = {}
    for p in pipes:
        incoming.setdefault(p.to, []).append(p.id)
        outgoing[p.frm] = p.id

    res: dict[str, dict] = {}
    for p in order:
        ups = [res[i] for i in incoming.get(p.frm, [])]
        iss: list[dict] = []

        # --- الهيدرولوجيا -------------------------------------------------
        c_loc = p.c if p.c is not None else hy["default_c"]
        c_eff = min(1.0, c_loc * hy["c_return_period_factor"])
        ca_cum = c_eff * p.area_ha + sum(u["ca_cum"] for u in ups)
        area_cum = p.area_ha + sum(u["area_cum"] for u in ups)
        t_in = p.inlet_time if p.inlet_time is not None else hy["default_inlet_time_min"]
        tc = max([t_in] + [u["tc_min"] + u["travel_min"] for u in ups])
        i_mm = hyd.intensity_mm_hr(hy, tc)
        Q = hyd.rational_q_m3s(ca_cum, i_mm)
        if area_cum <= 0:
            iss.append(issue("warn", "NO_AREA", "لا توجد مساحة مخدومة لهذا الخط (التصريف = 0)؛ صُمّم بأصغر قطر."))

        g_up, g_dn = nodes_by_id[p.frm].ground, nodes_by_id[p.to].ground
        g_slope = (g_up - g_dn) / p.length

        # --- اختيار القطر والميل ---------------------------------------------
        slope_fixed = p.invert_up is not None and p.invert_down is not None
        if slope_fixed:
            s0 = (p.invert_up - p.invert_down) / p.length
            if s0 <= 0:
                iss.append(issue("error", "NEG_SLOPE", "المناسيب المدخلة تعطي ميلًا صفريًا أو معاكسًا للجريان."))
                s0 = smin
        else:
            s0 = g_slope

        up_max = max((u["dn_mm"] for u in ups), default=0)
        floor_dn = max(hd["min_diameter_mm"], up_max if hd["no_decrease_downstream"] else 0)
        if p.fixed_dn:
            cands = [int(round(p.fixed_dn))]
            if hd["no_decrease_downstream"] and cands[0] < up_max:
                iss.append(issue("warn", "DN_DECREASE", f"القطر الثابت {cands[0]} مم أصغر من قطر الخط الداخل ({up_max} مم)."))
        else:
            cands = [d for d in hd["diameters"] if d >= floor_dn] or [hd["diameters"][-1]]

        sz = hx.size_pipe(Q, s0, cands, n_man, vmin, vmax, smin, smax, max_ratio, slope_fixed=slope_fixed)
        dn, s, st = sz["dn_mm"], sz["slope"], sz["state"]
        D = dn / 1000.0
        wall = wall_thickness_m(P, dn)

        if not sz["cap_ok"]:
            iss.append(issue("error", "CAPACITY",
                             f"التصريف التصميمي {Q*1000:.0f} ل/ث يتجاوز سعة أكبر قطر متاح ({dn} مم) عند الميل المستخدم. "
                             "يلزم قطر أكبر أو مقطع صندوقي/مجرى."))
        if Q > 1e-9:
            if st["v"] > vmax + 1e-6:
                iss.append(issue("error", "VMAX", f"السرعة {st['v']:.2f} م/ث تتجاوز الحد الأقصى ({vmax:g} م/ث)."))
            if st["v"] < vmin - 1e-6:
                iss.append(issue("warn", "VMIN", f"السرعة {st['v']:.2f} م/ث أقل من الحد الأدنى ({vmin:g} م/ث) — احتمال ترسيب."))
        if slope_fixed and s < smin - 1e-9:
            iss.append(issue("warn", "SLOPE_MIN", f"الميل {s*1000:.2f}‰ أقل من الحد الأدنى ({smin*1000:g}‰)."))
        if s > smax + 1e-9:
            iss.append(issue("warn", "SLOPE_MAX", f"الميل {s*1000:.1f}‰ أكبر من الحد الأقصى ({smax*1000:g}‰)."))
        if st["surcharged"]:
            iss.append(issue("error", "SURCHARGE", "الخط يعمل تحت ضغط (التصريف أكبر من سعة المقطع الممتلئ)."))

        # --- المناسيب -------------------------------------------------------
        if slope_fixed:
            inv_up, inv_dn = p.invert_up, p.invert_down
        else:
            lim = [
                g_up - cmin - D - wall,                          # غطاء كافٍ عند المنبع
                g_dn - cmin - D - wall + s * p.length,           # غطاء كافٍ عند المصب
            ]
            if ups:
                drop = hd["manhole_drop_m"]
                if hd["invert_match"] == "crown":
                    lim.append(min(u["inv_down"] + u["dn_mm"] / 1000.0 for u in ups) - D - drop)
                else:
                    lim.append(min(u["inv_down"] for u in ups) - drop)
            inv_up = min(lim)
            inv_dn = inv_up - s * p.length
            if p.invert_up is not None:
                inv_up, inv_dn = p.invert_up, p.invert_up - s * p.length
            elif p.invert_down is not None:
                inv_dn, inv_up = p.invert_down, p.invert_down + s * p.length

        cover_up = g_up - (inv_up + D + wall)
        cover_dn = g_dn - (inv_dn + D + wall)
        depth_up, depth_dn = g_up - inv_up, g_dn - inv_dn
        if min(cover_up, cover_dn) < cmin - TOL:
            iss.append(issue("error", "COVER",
                             f"الغطاء {min(cover_up, cover_dn):.2f} م أقل من الحد الأدنى ({cmin:g} م)."))
        if max(depth_up, depth_dn) > dp["max_depth_warn_m"] + TOL:
            iss.append(issue("warn", "DEPTH",
                             f"عمق القاع {max(depth_up, depth_dn):.2f} م يتجاوز حد التنبيه ({dp['max_depth_warn_m']:g} م)."))
        for u in ups:
            if inv_up + D > u["inv_down"] + u["dn_mm"] / 1000.0 + TOL:
                iss.append(issue("warn", "CROWN",
                                 f"قمة الخط أعلى من قمة الخط الداخل «{u['id']}» عند الغرفة «{p.frm}» (احتمال ارتداد)."))
                break
        if p.to not in outgoing:
            out_inv = nodes_by_id[p.to].outfall_invert
            if out_inv is not None and inv_dn < out_inv - TOL:
                iss.append(issue("error", "OUTFALL",
                                 f"قاع الخط عند المصب ({inv_dn:.2f}) أدنى من منسوب قاع المصب ({out_inv:.2f}) — لا تصريف بالانحدار."))

        status = "FAIL" if any(x["level"] == "error" for x in iss) else ("WARN" if iss else "OK")
        v = st["v"]
        travel = (p.length / v / 60.0) if v > 1e-6 else (p.length / max(st["Vf"], 1e-6) / 60.0)

        res[p.id] = dict(
            id=p.id, frm=p.frm, to=p.to, length=p.length, material=p.material, note=p.note,
            area_local=p.area_ha, area_cum=area_cum, c_local=c_eff, ca_cum=ca_cum,
            c_weighted=(ca_cum / area_cum) if area_cum > 0 else 0.0,
            tc_min=tc, intensity=i_mm, q_m3s=Q, q_ls=Q * 1000.0,
            dn_mm=dn, wall_m=wall, slope=s, slope_permille=s * 1000.0,
            qfull_ls=st["Qf"] * 1000.0, vfull=st["Vf"], fill_ratio=st["ratio"], v=v, travel_min=travel,
            ground_up=g_up, ground_down=g_dn, inv_up=inv_up, inv_down=inv_dn,
            cover_up=cover_up, cover_down=cover_dn, depth_up=depth_up, depth_down=depth_dn,
            status=status, issues=iss, fixed_inverts=slope_fixed,
        )

    pipe_results = [res[p.id] for p in pipes]

    # --- الغرف ------------------------------------------------------------------
    node_results = []
    for n in nodes:
        conn_in = [res[i] for i in incoming.get(n.id, [])]
        out_p = res.get(outgoing[n.id]) if n.id in outgoing else None
        if not conn_in and out_p is None:
            continue
        inverts = [r["inv_down"] for r in conn_in] + ([out_p["inv_up"]] if out_p else [])
        lowest = min(inverts)
        depth = n.ground - lowest
        max_dn = max([r["dn_mm"] for r in conn_in] + ([out_p["dn_mm"]] if out_p else []))
        kind = "مصب" if out_p is None else ("بداية" if not conn_in else "وصلة")
        niss = []
        if depth > dp["max_depth_warn_m"] + TOL:
            niss.append(issue("warn", "MH_DEPTH", f"عمق الغرفة {depth:.2f} م يتجاوز حد التنبيه ({dp['max_depth_warn_m']:g} م)."))
        node_results.append(dict(
            id=n.id, kind=kind, ground=n.ground, lowest_invert=lowest, depth=depth, max_dn=max_dn,
            pipes_in=[r["id"] for r in conn_in], pipe_out=out_p["id"] if out_p else None,
            outfall_invert=n.outfall_invert, issues=niss,
            status="WARN" if niss else "OK",
        ))

    # --- الملخص -----------------------------------------------------------------
    cnt = {"OK": 0, "WARN": 0, "FAIL": 0}
    for r in pipe_results:
        cnt[r["status"]] += 1
    outfall_q = sum(r["q_ls"] for r in pipe_results if r["to"] not in outgoing)
    summary = dict(
        pipes=len(pipe_results), nodes=len(node_results),
        ok=cnt["OK"], warn=cnt["WARN"], fail=cnt["FAIL"],
        total_length=sum(r["length"] for r in pipe_results),
        total_area=sum(p.area_ha for p in pipes),
        outfall_q_ls=outfall_q,
        max_dn=max((r["dn_mm"] for r in pipe_results), default=0),
        outfalls=[n["id"] for n in node_results if n["kind"] == "مصب"],
    )
    all_issues = [dict(i, pipe=r["id"]) for r in pipe_results for i in r["issues"]]
    all_issues += [dict(i, node=n["id"]) for n in node_results for i in n["issues"]]
    return dict(pipes=pipe_results, nodes=node_results, summary=summary, issues=all_issues)
