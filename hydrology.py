"""الهيدرولوجيا: شدة المطر (IDF) والطريقة العقلانية."""
from __future__ import annotations

import bisect
import math


def _interp_duration(durs: list[float], vals: list[float], t: float) -> float:
    """استكمال لوغاريتمي-لوغاريتمي على المدة. خارج الجدول تُقيَّد القيمة بأقرب طرف."""
    if t <= durs[0]:
        return vals[0]
    if t >= durs[-1]:
        return vals[-1]
    k = bisect.bisect_right(durs, t)
    t0, t1, v0, v1 = durs[k - 1], durs[k], vals[k - 1], vals[k]
    w = (math.log(t) - math.log(t0)) / (math.log(t1) - math.log(t0))
    return math.exp(math.log(v0) + w * (math.log(v1) - math.log(v0)))


def intensity_mm_hr(hy: dict, tc_min: float, return_period: float | None = None) -> float:
    """شدة المطر (مم/ساعة) عند زمن التركيز tc (دقيقة) وفترة العودة T (سنة)."""
    t = max(float(tc_min), hy["min_tc_min"])
    T = float(return_period if return_period else hy["return_period_years"])

    if hy["idf_mode"] == "formula":
        return hy["idf_K"] * T ** hy["idf_m"] / (t + hy["idf_b"]) ** hy["idf_n"]

    durs, rows = hy["idf_table"]
    rps = [r[0] for r in rows]
    if T < rps[0] - 1e-9 or T > rps[-1] + 1e-9:
        raise ValueError(
            f"فترة العودة {T:g} سنة خارج نطاق جدول IDF ({rps[0]:g} – {rps[-1]:g} سنة). أضف صفًا مناسبًا."
        )
    at = [(rp, _interp_duration(durs, vals, t)) for rp, vals in rows]
    for rp, i in at:
        if abs(rp - T) < 1e-9:
            return i
    k = bisect.bisect_right(rps, T)
    (r0, i0), (r1, i1) = at[k - 1], at[k]
    w = (math.log(T) - math.log(r0)) / (math.log(r1) - math.log(r0))
    return math.exp(math.log(i0) + w * (math.log(i1) - math.log(i0)))


def rational_q_m3s(ca_ha: float, i_mm_hr: float) -> float:
    """Q = C·i·A / 360   (A بالهكتار، i مم/ساعة، Q م³/ث). المدخل هو حاصل C·A."""
    return ca_ha * i_mm_hr / 360.0
