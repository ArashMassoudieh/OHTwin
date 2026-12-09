#!/usr/bin/env python3
"""Sensor-defect sensitivity study on the virtual-sensor baseline (offline, nothing on the servers touched).

Truth = the twin's own hourly forward-model output (selected_output.csv), driven by Open-Meteo rain/ET.
For each sensor we damage the "observation" in a known way, refit the same simple response the
generator uses (see fit_generator_response.py), and report:
  * how far the recovered response parameters move from the undamaged fit, and
  * predictive skill (NSE) of the recovered response against the UNDAMAGED truth.

This is a surrogate for the full GA recalibration (which takes ~2.5 h per run), so it measures how
sensor defects distort what a fit can recover, not the exact twin response. Circular by design.

Usage: python3 sensor_sensitivity.py path/to/selected_output.csv > results.md
"""
import datetime, json, math, sys, urllib.request
import numpy as np
from fit_generator_response import (OHQ_EPOCH, load_pairs, hourly, threshold_response,
                                    head_to_flow_m3d, COEF, THRESH)

MM = 1 / 25.4            # mm -> inches
RNG = np.random.default_rng(42)

def nse(x, y, m):
    xx, yy = x[m], y[m]
    return 1 - ((xx - yy) ** 2).sum() / ((yy - yy.mean()) ** 2).sum()

# ---------------------------------------------------------------- ponding depth (pressure / MaxBotix)
A_GRID = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7)
F_GRID = tuple(np.arange(1, 12.1, 0.5))
K_GRID = tuple(np.arange(0.02, 0.31, 0.02))
SEEDS = 5

def fit_pond(rain, obs):
    ok = ~np.isnan(obs); best = None
    for a in A_GRID:
        for f in F_GRID:
            for k in K_GRID:
                x = threshold_response(rain, a, k, f)
                sse = ((x[ok] - obs[ok]) ** 2).sum()
                if best is None or sse < best[0]: best = (sse, a, float(f), float(k))
    return best[1:]

def pond_cases(truth, rain, rng):
    """Returns (name, builder(rng) -> obs, stochastic?)."""
    t = truth.copy(); wet = rain > 0
    def lag(L):
        o = np.full_like(t, np.nan); o[L:] = t[:len(t) - L]; return o
    def drop(p, only_wet=False):
        o = t.copy(); m = rng.random(len(t)) < p
        if only_wet: m &= wet
        o[m] = np.nan; return o
    def spikes(frac, val_in):
        o = t.copy(); m = (rng.random(len(t)) < frac) & ~np.isnan(t); o[m] = val_in; return o
    c = [("undamaged", lambda: t, False)]
    for d in (-5, -2.4, 2.4, 5, 10): c.append((f"zero offset {d:+g} mm", lambda d=d: np.maximum(t + d * MM, 0), False))
    for s_ in (-0.2, -0.1, 0.1, 0.2): c.append((f"scale error {s_:+.0%}", lambda s_=s_: t * (1 + s_), False))
    for sd in (0.5, 1, 2, 5): c.append((f"noise sd {sd:g} mm", lambda sd=sd: np.maximum(t + rng.normal(0, sd * MM, len(t)), 0), True))
    for L in (1, 3, 6): c.append((f"lag {L} h", lambda L=L: lag(L), False))
    for p_ in (0.1, 0.3, 0.5): c.append((f"random dropout {p_:.0%}", lambda p_=p_: drop(p_), True))
    c.append(("dropout of 50% of wet hours", lambda: drop(0.5, True), True))
    for q in (1, 5, 10): c.append((f"resolution {q} mm", lambda q=q: np.round(t / (q * MM)) * (q * MM), False))
    c.append(("0.5% spikes to 1.0 m", lambda: spikes(0.005, 39.4), True))
    return c

def edge(val, grid):
    return "*" if val in (min(grid), max(grid)) else ""

def run_ponding(rain, truth):
    ok = ~np.isnan(truth)
    a0, f0, k0 = fit_pond(rain, truth)
    print("## 1. Ponding depth (pressure transducer / MaxBotix)\n")
    print(f"Undamaged fit: a={a0:.1f}, infiltration threshold={f0:.1f} mm/h, k={k0:.2f} in per mm of excess rain. "
          f"Random cases use {SEEDS} draws (median, with the range of skill in brackets). "
          "A * marks a result at the edge of the search range. "
          "Shifts in k smaller than about 20% are within the search step and should be ignored.\n")
    print("| Defect | threshold (mm/h) | k | shift in k | skill vs truth, NSE [range] |\n|---|---|---|---|---|")
    for name, build, stoch in pond_cases(truth, rain, np.random.default_rng(42)):
        res = []
        for i in range(SEEDS if stoch else 1):
            obs = build(); a, f, k = fit_pond(rain, obs)
            res.append((f, k, nse(threshold_response(rain, a, k, f), truth, ok)))
        f = float(np.median([r[0] for r in res])); k = float(np.median([r[1] for r in res])); sk = [r[2] for r in res]
        rng_txt = f" [{min(sk):.2f} to {max(sk):.2f}]" if stoch else ""
        print(f"| {name} | {f:.1f}{edge(f, F_GRID)} | {k:.2f}{edge(k, K_GRID)} | {100 * (k - k0) / k0:+.0f}% | {float(np.median(sk)):.2f}{rng_txt} |")
    print()

def fit_pond_log(rain, obs, eps=0.004):
    """Same response, but fitted with a multiplicative-noise objective like the twin's (log ratio, eps = 0.1 mm)."""
    ok = ~np.isnan(obs); lo = np.log(obs[ok] + eps); best = None
    for a in A_GRID:
        for f in F_GRID:
            for k in K_GRID:
                x = threshold_response(rain, a, k, f)
                sse = ((np.log(x[ok] + eps) - lo) ** 2).sum()
                if best is None or sse < best[0]: best = (sse, a, float(f), float(k))
    return best[1:]

def run_ponding_log(rain, truth):
    ok = ~np.isnan(truth)
    print("## 1b. Ponding depth fitted with a multiplicative-noise objective (like the twin's)\n")
    print("The twin scores log ratios of observation to model, so errors at near-zero values count heavily. "
          "Same defects, fitted this way (skill is still NSE against the undamaged truth). The least-squares column here is a single random draw, "
          "so it can differ from section 1's median of five. With this objective even the undamaged fit is poorly pinned down (k sits at the "
          "lower edge of the search), which matches the flat objective seen in the twin's own calibration.\n")
    print("| Defect | least-squares skill | multiplicative-noise skill [range] | threshold (mm/h) | k |\n|---|---|---|---|---|")
    keep = ("undamaged", "zero offset -2.4 mm", "zero offset +2.4 mm", "zero offset +5 mm", "noise sd 2 mm",
            "lag 1 h", "0.5% spikes to 1.0 m", "dropout of 50% of wet hours")
    ls_rng = np.random.default_rng(42); lg_rng = np.random.default_rng(42)
    ls = {n: (b, st) for n, b, st in pond_cases(truth, rain, ls_rng)}
    lg = {n: (b, st) for n, b, st in pond_cases(truth, rain, lg_rng)}
    for name in keep:
        b, stoch = lg[name]; res = []
        for i in range(3 if stoch else 1):
            obs = b(); a, f, k = fit_pond_log(rain, obs)
            res.append((f, k, nse(threshold_response(rain, a, k, f), truth, ok)))
        a, f, k = fit_pond(rain, ls[name][0]())
        ls_sk = nse(threshold_response(rain, a, k, f), truth, ok)
        sk = [r[2] for r in res]; rng_txt = f" [{min(sk):.2f} to {max(sk):.2f}]" if stoch else ""
        print(f"| {name} | {ls_sk:.2f} | {float(np.median(sk)):.2f}{rng_txt} | {float(np.median([r[0] for r in res])):.1f} | {float(np.median([r[1] for r in res])):.2f} |")
    print()

# ---------------------------------------------------------------- weir head / flow (analytic)
def run_weir():
    h_thr = (THRESH / COEF) ** 0.4 / 0.0254
    print("## 2. Weir head and flow (HC-SR04 on the V-notch)\n")
    print("Flow goes as head^2.5, so a head zero error becomes a large flow error. The generator withholds "
          f"flow below {THRESH:.3f} L/s, which is a head of {h_thr:.2f} in.\n")
    print("| Head zero offset | flow on a dry day (m3/day) | flow error at a true 0.5 in head | at a true 1 in head | at a true 2 in head |\n|---|---|---|---|---|")
    def q(h): return float(head_to_flow_m3d(np.array([h]))[0])
    for off in (0.05, 0.1, 0.25, 0.5, 1.0, 3.6):
        row = [f"{off:g} in", f"{q(off):.1f}"]
        for h in (0.5, 1.0, 2.0):
            t = COEF * (h * .0254) ** 2.5 * 86.4; m = COEF * ((h + off) * .0254) ** 2.5 * 86.4
            row.append(f"{100 * (m - t) / t:+.0f}%")
        print("| " + " | ".join(row) + " |")
    tol = []
    for h in (0.5, 1.0, 2.0):
        tol.append(f"{h:g} in head: {((1.10) ** 0.4 - 1) * h:.3f} in")
    print("\nHead zero accuracy needed to keep flow within 10% (a 10% flow error is about 4% in head): "
          + "; ".join(tol) + ".\n")

# ---------------------------------------------------------------- moisture index
KR_GRID = (0.2, 0.45, 0.8, 1.5, 3, 5, 8, 12, 20)
KE_GRID = (0.1, 0.25, 0.5, 1, 2, 4, 8, 16)
REL_GRID = (0.002, 0.01, 0.03, 0.06, 0.12, 0.25)

def sim_moist(rain, et, m0, kr, ke, rel, base=67.0):
    x = np.zeros(len(rain)); s = m0
    for i in range(len(rain)):
        s = max(0, min(100, s + kr * rain[i] - ke * et[i] + (base - s) * rel)); x[i] = s
    return x

def fit_moist(rain, et, obs, m0, sel):
    best = None
    for kr in KR_GRID:
        for ke in KE_GRID:
            for rel in REL_GRID:
                x = sim_moist(rain, et, m0, kr, ke, rel)
                sse = ((x[sel] - obs[sel]) ** 2).sum()
                if best is None or sse < best[0]: best = (sse, kr, ke, rel)
    return best[1:]

def run_moisture(rain, et, truth):
    sel = ~np.isnan(truth); sel[:24 * 14] = False; m0 = truth[np.where(sel)[0][0]]
    kr0, ke0, rel0 = fit_moist(rain, et, truth, m0, sel)
    print("## 3. Shallow moisture index (A0/A2 average)\n")
    print(f"Undamaged fit: rain gain kr={kr0:g}, ET loss ke={ke0:g}, relaxation={rel0:g}. "
          f"Noise cases use {SEEDS} draws (median [range]). * = edge of the search range.\n")
    print("| Defect | kr | ke | relaxation | skill vs truth, NSE [range] |\n|---|---|---|---|---|")
    rng = np.random.default_rng(7)
    cases = [("undamaged", lambda: truth, False)]
    for d in (-8, -3, 3, 8): cases.append((f"offset {d:+g} points", lambda d=d: np.clip(truth + d, 0, 100), False))
    for s_ in (-0.2, -0.1, 0.1, 0.2): cases.append((f"scale error {s_:+.0%}", lambda s_=s_: np.clip(truth * (1 + s_), 0, 100), False))
    for sd in (2, 5, 10): cases.append((f"noise sd {sd:g} points", lambda sd=sd: np.clip(truth + rng.normal(0, sd, len(truth)), 0, 100), True))
    for name, build, stoch in cases:
        res = []
        for i in range(SEEDS if stoch else 1):
            obs = build(); kr, ke, rel = fit_moist(rain, et, obs, m0, sel)
            res.append((kr, ke, rel, nse(sim_moist(rain, et, m0, kr, ke, rel), truth, sel)))
        kr, ke, rel = (float(np.median([r[i] for r in res])) for i in range(3)); sk = [r[3] for r in res]
        rng_txt = f" [{min(sk):.2f} to {max(sk):.2f}]" if stoch else ""
        print(f"| {name} | {kr:g}{edge(kr, KR_GRID)} | {ke:g}{edge(ke, KE_GRID)} | {rel:g}{edge(rel, REL_GRID)} | {float(np.median(sk)):.2f}{rng_txt} |")
    print()

def main():
    sel_csv = sys.argv[1]
    start, end = "2026-11-10", "2026-12-16"
    url = ("https://api.open-meteo.com/v1/forecast?latitude=38.91088&longitude=-76.98569"
           f"&hourly=precipitation,et0_fao_evapotranspiration&start_date={start}&end_date={end}&timezone=GMT")
    w = json.load(urllib.request.urlopen(url, timeout=40))["hourly"]
    rain = np.array([x or 0 for x in w["precipitation"]], float)
    et = np.array([x or 0 for x in w["et0_fao_evapotranspiration"]], float)
    base = (datetime.datetime.fromisoformat(w["time"][0]) - OHQ_EPOCH).total_seconds() / 86400
    M = load_pairs(sel_csv); n = len(rain)
    pond = hourly(M["Pond 1 water depth"], base, n, 1 / 0.0254)
    moist = hourly(M["Cell 1 shallow moisture index"], base, n)
    print("# Sensor-defect sensitivity on the virtual baseline\n")
    print("Generated by `sensor_sensitivity.py`. Truth is the twin's own forward model, so this measures how sensor "
          "defects distort what a fit can recover, not the real site. Offline surrogate: it does not rerun the full "
          "GA calibration.\n")
    run_ponding(rain, pond); run_ponding_log(rain, pond); run_weir(); run_moisture(rain, et, moist)

if __name__ == "__main__":
    main()
