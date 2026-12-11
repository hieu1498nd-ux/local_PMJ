"""Pure-Python exact statistical distribution functions (Normal, t, F, Chi-Square)."""

import math


def normal_cdf(z: float) -> float:
    """Return standard normal cumulative distribution P(Z <= z)."""
    if math.isnan(z):
        return float("nan")
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def normal_ppf(p: float) -> float:
    """Return inverse standard normal CDF (Acklam's rational approximation)."""
    if math.isnan(p) or p <= 0.0 or p >= 1.0:
        if p == 0.0:
            return float("-inf")
        if p == 1.0:
            return float("inf")
        return float("nan")

    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )

    p_low = 0.02425
    p_high = 1.0 - p_low

    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        num = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        return num / den
    if p <= p_high:
        q = p - 0.5
        r = q * q
        num = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        den = (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        return num / den

    q = math.sqrt(-2.0 * math.log(1.0 - p))
    num = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
    den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    return num / den


def _gamma_series(a: float, x: float) -> float:
    """Lower incomplete gamma P(a, x) via power series."""
    if x <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    ap = a
    summ = 1.0 / a
    delta = summ
    for _ in range(300):
        ap += 1.0
        delta *= x / ap
        summ += delta
        if abs(delta) < abs(summ) * 1e-14:
            break
    return summ * math.exp(-x + a * math.log(x) - gln)


def _gamma_cf(a: float, x: float) -> float:
    """Upper incomplete gamma Q(a, x) via modified Lentz continued fraction."""
    gln = math.lgamma(a)
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / (b if abs(b) > tiny else tiny)
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def gamma_p(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x)."""
    if a <= 0.0 or math.isnan(a) or math.isnan(x):
        return float("nan")
    if x <= 0.0:
        return 0.0
    if x < a + 1.0:
        return min(1.0, max(0.0, _gamma_series(a, x)))
    return min(1.0, max(0.0, 1.0 - _gamma_cf(a, x)))


def gamma_q(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x) = 1 - P(a, x)."""
    if a <= 0.0 or math.isnan(a) or math.isnan(x):
        return float("nan")
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        return min(1.0, max(0.0, 1.0 - _gamma_series(a, x)))
    return min(1.0, max(0.0, _gamma_cf(a, x)))


def chi2_sf(x: float, df: float) -> float:
    """Upper tail probability P(Chi^2 >= x) for given degrees of freedom."""
    if df <= 0.0 or math.isnan(x) or math.isnan(df):
        return float("nan")
    if x <= 0.0:
        return 1.0
    return gamma_q(0.5 * df, 0.5 * x)


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for regularized incomplete beta I_x(a, b)."""
    tiny = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if a <= 0.0 or b <= 0.0 or math.isnan(a) or math.isnan(b) or math.isnan(x):
        return float("nan")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    bt = math.exp(a * math.log(x) + b * math.log(1.0 - x) - lbeta)
    if x < (a + 1.0) / (a + b + 2.0):
        return min(1.0, max(0.0, bt * _betacf(a, b, x) / a))
    return min(1.0, max(0.0, 1.0 - bt * _betacf(b, a, 1.0 - x) / b))


def t_sf(t_val: float, df: float) -> float:
    """Two-sided p-value P(|T| >= |t_val|) for Student's t distribution."""
    if df <= 0.0 or math.isnan(t_val) or math.isnan(df):
        return float("nan")
    if t_val == 0.0:
        return 1.0
    x = df / (df + t_val * t_val)
    return min(1.0, max(0.0, betainc(0.5 * df, 0.5, x)))


def t_ppf(p: float, df: float) -> float:
    """Inverse Student's t CDF for two-tailed or one-tailed quantile p in (0, 1)."""
    if df <= 0.0 or math.isnan(p) or p <= 0.0 or p >= 1.0:
        return float("nan")
    if p == 0.5:
        return 0.0
    sign = 1.0 if p > 0.5 else -1.0
    target_two_tail = 2.0 * (1.0 - p) if p > 0.5 else 2.0 * p

    # Bracket [lo, hi] using normal_ppf as starting hint
    hi = max(1.0, abs(normal_ppf(1.0 - target_two_tail * 0.5)) * 1.5)
    while t_sf(hi, df) > target_two_tail:
        hi *= 2.0
        if hi > 1e8:
            break
    lo = 0.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if t_sf(mid, df) > target_two_tail:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-11:
            break
    return sign * 0.5 * (lo + hi)


def f_sf(f_val: float, df1: float, df2: float) -> float:
    """Upper tail probability P(F >= f_val) for F(df1, df2) distribution."""
    if df1 <= 0.0 or df2 <= 0.0 or math.isnan(f_val) or math.isnan(df1) or math.isnan(df2):
        return float("nan")
    if f_val <= 0.0:
        return 1.0
    x = df2 / (df2 + df1 * f_val)
    return min(1.0, max(0.0, betainc(0.5 * df2, 0.5 * df1, x)))
