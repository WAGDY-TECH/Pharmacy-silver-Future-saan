"""الهيدروليكا: معادلة مانينج للمقطع الدائري (ممتلئ وجزئي) واختيار القطر والميل."""
from __future__ import annotations

import math

# نسبة الامتلاء y/D التي يبلغ عندها التصريف أقصاه في مقطع دائري (≈ 1.076 × التصريف الممتلئ).
# أقل منها يكون التصريف دالة تزايدية في العمق، فيصح الحل بالتنصيف.
_MAX_Q_RATIO = 0.9382


def full_flow(D: float, s: float, n: float) -> tuple[float, float, float]:
    """(Qfull م³/ث ، Vfull م/ث ، A م²) لماسورة ممتلئة قطرها D (م) وميلها s (م/م)."""
    A = math.pi * D * D / 4.0
    R = D / 4.0
    Q = A * R ** (2.0 / 3.0) * math.sqrt(s) / n
    return Q, Q / A, A


def partial(D: float, s: float, n: float, ratio: float) -> tuple[float, float, float]:
    """(Q, V, A) عند نسبة امتلاء y/D."""
    r = min(max(ratio, 0.0), 1.0)
    if r <= 0:
        return 0.0, 0.0, 0.0
    theta = 2.0 * math.acos(1.0 - 2.0 * r)
    A = D * D / 8.0 * (theta - math.sin(theta))
    P = D * theta / 2.0
    R = A / P
    V = R ** (2.0 / 3.0) * math.sqrt(s) / n
    return A * V, V, A


def fill_ratio(Q: float, D: float, s: float, n: float) -> float:
    """نسبة الامتلاء y/D لتصريف Q (إذا Q ≥ Qfull تُعاد 1.0)."""
    Qf = full_flow(D, s, n)[0]
    if Q >= Qf:
        return 1.0
    lo, hi = 0.0, _MAX_Q_RATIO
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if partial(D, s, n, mid)[0] < Q:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def design_state(Q: float, D: float, s: float, n: float) -> dict:
    """حالة الجريان عند التصريف التصميمي Q."""
    Qf, Vf, Af = full_flow(D, s, n)
    if Q <= 1e-12:
        return dict(ratio=0.0, v=0.0, Qf=Qf, Vf=Vf, surcharged=False)
    if Q >= Qf:
        return dict(ratio=1.0, v=Q / Af, Qf=Qf, Vf=Vf, surcharged=Q > Qf * (1 + 1e-9))
    r = fill_ratio(Q, D, s, n)
    _, V, _ = partial(D, s, n, r)
    return dict(ratio=r, v=V, Qf=Qf, Vf=Vf, surcharged=False)


def capacity_ok(Q: float, D: float, s: float, n: float, max_ratio: float) -> bool:
    """هل تتسع الماسورة للتصريف Q دون تجاوز أقصى نسبة امتلاء؟"""
    if max_ratio >= 0.94:
        return Q <= full_flow(D, s, n)[0] * (1 + 1e-9)
    return Q <= partial(D, s, n, max_ratio)[0] * (1 + 1e-9)


# --- بحث عن الميل بالتنصيف (السرعة عند Q ثابت دالة غير متناقصة في الميل) -----------
def _v(Q, D, s, n):
    return design_state(Q, D, s, n)["v"]


def max_slope_for_vmax(Q, D, n, vmax, lo, hi):
    """أكبر ميل في [lo,hi] لا تتجاوز عنده السرعة vmax (وإلا lo)."""
    if _v(Q, D, hi, n) <= vmax:
        return hi
    if _v(Q, D, lo, n) >= vmax:
        return lo
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _v(Q, D, mid, n) <= vmax:
            lo = mid
        else:
            hi = mid
    return lo


def min_slope_for_vmin(Q, D, n, vmin, lo, hi):
    """أصغر ميل في [lo,hi] تبلغ عنده السرعة vmin (أو None إن لم يكفِ hi)."""
    if _v(Q, D, lo, n) >= vmin:
        return lo
    if _v(Q, D, hi, n) < vmin:
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _v(Q, D, mid, n) >= vmin:
            hi = mid
        else:
            lo = mid
    return hi


def min_slope_for_capacity(Q, D, n, max_ratio, lo, hi):
    """أصغر ميل في [lo,hi] تكفي عنده السعة."""
    if capacity_ok(Q, D, lo, n, max_ratio):
        return lo
    if not capacity_ok(Q, D, hi, n, max_ratio):
        return hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if capacity_ok(Q, D, mid, n, max_ratio):
            hi = mid
        else:
            lo = mid
    return hi


def size_pipe(Q, s0, candidates_mm, n, vmin, vmax, smin, smax, max_ratio, slope_fixed=False) -> dict:
    """يختار أصغر قطر (من المرشّحين مرتبين تصاعديًا) يحقق السعة والسرعة.

    s0 = الميل المبدئي (ميل الأرض عادةً). عند عدم تثبيت الميل:
      - إذا كانت السرعة أقل من الدنيا يُرفع الميل (حتى smax)،
      - وإذا تجاوزت القصوى يُخفَّض الميل (حتى smin مع بقاء السعة كافية)،
      - وإذا تعذّر ذلك يُجرَّب القطر الأكبر.
    في حال عدم تحقق السرعة لأي قطر يُعاد أول قطر يحقق السعة مع v_ok=False،
    وإن لم تتحقق السعة لأي قطر يُعاد أكبر قطر مع cap_ok=False.
    """
    fallback = None
    for dn in candidates_mm:
        D = dn / 1000.0
        s = s0 if slope_fixed else min(max(s0, smin), smax)
        if not capacity_ok(Q, D, s, n, max_ratio):
            continue
        st = design_state(Q, D, s, n)
        if Q > 1e-9 and not slope_fixed:
            if st["v"] < vmin:
                s2 = min_slope_for_vmin(Q, D, n, vmin, s, smax)
                s = s2 if s2 is not None else smax
                st = design_state(Q, D, s, n)
            elif st["v"] > vmax:
                s2 = max_slope_for_vmax(Q, D, n, vmax, smin, s)
                s = max(s2, min_slope_for_capacity(Q, D, n, max_ratio, smin, s))
                st = design_state(Q, D, s, n)
        v_ok = Q <= 1e-9 or (vmin - 1e-6 <= st["v"] <= vmax + 1e-6)
        out = dict(dn_mm=dn, slope=s, state=st, cap_ok=True, v_ok=v_ok)
        if v_ok:
            return out
        if fallback is None:
            fallback = out
    if fallback:
        return fallback
    dn = candidates_mm[-1]
    D = dn / 1000.0
    s = s0 if slope_fixed else min(max(s0, smin), smax)
    return dict(dn_mm=dn, slope=s, state=design_state(Q, D, s, n), cap_ok=False, v_ok=False)
