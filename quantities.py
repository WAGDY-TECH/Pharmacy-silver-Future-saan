"""جدول الكميات: الحفر (حسب فئات العمق) والفرشة والردم والمواسير وغرف التفتيش.

الحفر: خندق مستطيل المقطع (جوانب رأسية) عرضه = القطر الخارجي + فراغ العمل على الجانبين،
وعمقه من سطح الأرض إلى أسفل الفرشة. يُوزَّع الحجم على فئات العمق بالتقطيع العددي للخط
(شريحة كل 25 سم تقريبًا) فتكون الفئات دقيقة حتى لو تغيّر العمق على طول الخط.
"""
from __future__ import annotations

import math

from .config import wall_thickness_m


def _class_index(d: float, classes: list[tuple[float, float]]) -> int:
    for k, (lo, hi) in enumerate(classes):
        if lo <= d < hi:
            return k
    return len(classes) - 1 if d >= classes[-1][1] else 0


def _label(lo: float, hi: float) -> str:
    return f"أكثر من {lo:g} م" if hi >= 99 else f"{lo:g} – {hi:g} م"


def compute_quantities(design: dict, P: dict) -> dict:
    q = P["q"]
    exc_cls, mh_cls, mh_rules = q["exc_classes"], q["mh_classes"], q["mh_rules"]
    bed_bot, bed_top = q["bedding_below_m"], q["surround_above_m"]

    exc_lines = [0.0] * len(exc_cls)
    exc_mh = [0.0] * len(exc_cls)
    per_pipe, by_pipe_type = [], {}
    tot = dict(bedding=0.0, pipe=0.0, backfill=0.0, mh_cyl=0.0)
    total_exc_lines = 0.0

    for r in design["pipes"]:
        dn, L = r["dn_mm"], r["length"]
        wall = r["wall_m"]
        Do = dn / 1000.0 + 2 * wall
        W = max(Do + 2 * q["trench_clearance_m"], q["min_trench_width_m"])
        d_up = r["ground_up"] - (r["inv_up"] - wall - bed_bot)
        d_dn = r["ground_down"] - (r["inv_down"] - wall - bed_bot)
        N = max(10, int(math.ceil(L / 0.25)))
        vol = 0.0
        for k in range(N):
            d = max(d_up + (d_dn - d_up) * (k + 0.5) / N, 0.0)
            dv = W * (L / N) * d
            vol += dv
            exc_lines[_class_index(d, exc_cls)] += dv
        pipe_vol = math.pi / 4 * Do * Do * L
        bedding = max(W * (bed_bot + Do + bed_top) * L - pipe_vol, 0.0)
        backfill = max(vol - pipe_vol - bedding, 0.0)
        total_exc_lines += vol
        tot["bedding"] += bedding
        tot["pipe"] += pipe_vol
        tot["backfill"] += backfill
        per_pipe.append(dict(
            id=r["id"], dn_mm=dn, length=L, trench_width=W, avg_depth=(vol / (W * L)) if W * L else 0.0,
            excavation=vol, bedding=bedding, backfill=backfill,
        ))
        key = (r["material"] or q["default_material"], dn)
        agg = by_pipe_type.setdefault(key, dict(material=key[0], dn_mm=dn, length=0.0, count=0))
        agg["length"] += L
        agg["count"] += 1

    mh_groups, per_mh = {}, []
    total_exc_mh = 0.0
    for n in design["nodes"]:
        dia = next((d for lim, d in mh_rules if n["max_dn"] <= lim), mh_rules[-1][1])
        side = dia + 2 * (q["mh_wall_m"] + q["mh_clearance_m"])
        exc_depth = n["depth"] + q["mh_base_m"]
        vol = side * side * exc_depth
        cyl = math.pi / 4 * (dia + 2 * q["mh_wall_m"]) ** 2 * exc_depth
        total_exc_mh += vol
        exc_mh[_class_index(exc_depth, exc_cls)] += vol
        tot["mh_cyl"] += cyl
        tot["backfill"] += max(vol - cyl, 0.0)
        lo, hi = mh_cls[_class_index(n["depth"], mh_cls)]
        lbl = _label(lo, hi)
        g = mh_groups.setdefault((dia, lbl, lo), dict(dia_m=dia, depth_class=lbl, count=0, total_depth_m=0.0, _lo=lo))
        g["count"] += 1
        g["total_depth_m"] += n["depth"]
        per_mh.append(dict(id=n["id"], kind=n["kind"], dia_m=dia, depth=n["depth"],
                           depth_class=lbl, excavation=vol))

    classes = [
        dict(label=_label(lo, hi), lines_m3=exc_lines[k], manholes_m3=exc_mh[k], total_m3=exc_lines[k] + exc_mh[k])
        for k, (lo, hi) in enumerate(exc_cls)
    ]
    pipes_summary = sorted(by_pipe_type.values(), key=lambda x: (x["material"], x["dn_mm"]))
    groups = sorted(mh_groups.values(), key=lambda g: (g["dia_m"], g["_lo"]))
    for g in groups:
        g.pop("_lo", None)
    return dict(
        excavation=dict(classes=classes, lines_m3=total_exc_lines, manholes_m3=total_exc_mh,
                        total_m3=total_exc_lines + total_exc_mh),
        bedding_m3=tot["bedding"],
        pipe_displacement_m3=tot["pipe"],
        backfill_m3=tot["backfill"],
        surplus_m3=tot["pipe"] + tot["bedding"] + tot["mh_cyl"],
        pipes=pipes_summary,
        pipes_total_length=sum(p["length"] for p in pipes_summary),
        manhole_groups=groups,
        manhole_count=len(per_mh),
        per_pipe=per_pipe,
        per_manhole=per_mh,
    )
