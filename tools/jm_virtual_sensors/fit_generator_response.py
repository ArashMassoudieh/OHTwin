#!/usr/bin/env python3
"""Fit the virtual-sensor generator's rain response (build.py) to the twin's own forward model.

Why: the generator turns hourly rain/ET into virtual ponding depth, weir head and moisture. Its
first rule-of-thumb coefficients made storm ponding ~7x bigger than the model's. This script
reproduces the tuned numbers now in build.py by grid-searching simple response forms against the
model's hourly output (selected_output.csv from the JM_assimilation_test deployment).

This tuning is circular by design: the virtual feed then validates the data pipeline and
calibration plumbing, NOT model accuracy against reality.

Usage: python3 fit_generator_response.py path/to/selected_output.csv [YYYY-MM-DD YYYY-MM-DD]
Needs numpy and network access (Open-Meteo forecast API, hourly precipitation and ET0).
"""
import csv, datetime, json, math, sys, urllib.request
import numpy as np

OHQ_EPOCH = datetime.datetime(1899, 12, 30)

def load_pairs(fn):
    r = list(csv.reader(open(fn))); h = [c.strip() for c in r[0]]; out = {}
    for j in range(0, len(h), 2):
        ts, vs = [], []
        for row in r[1:]:
            if j + 1 < len(row) and row[j].strip() and row[j + 1].strip():
                ts.append(float(row[j])); vs.append(float(row[j + 1]))
        out[h[j + 1]] = (np.array(ts), np.array(vs))
    return out

def hourly(series, base, n, scale=1.0):
    t, v = series; k = np.floor((t - base) * 24).astype(int); out = np.full(n, np.nan)
    for kk in np.unique(k):
        if 0 <= kk < n: out[kk] = v[k == kk].mean() * scale
    return out

def nse_corr(x, y, mask):
    xx, yy = x[mask], y[mask]
    return 1 - ((xx - yy) ** 2).sum() / ((yy - yy.mean()) ** 2).sum(), np.corrcoef(xx, yy)[0, 1]

def threshold_response(r, a, k, f, p=1.0):
    x = np.zeros(len(r)); h = 0.0
    for i in range(len(r)):
        h = max(0.0, a * h + k * max(0.0, r[i] - f) ** p); x[i] = h
    return x

# V-notch weir (59.4 deg), L/s per m^2.5, and the generator's minimum-flow withholding threshold
COEF = (8 / 15) * .25 * math.sqrt(2 * 9.80665) * math.tan(math.radians(59.4) / 2) * 1000
THRESH = .001 * 28.316846592

def head_to_flow_m3d(head_in):
    q = COEF * (np.maximum(head_in, 0) * .0254) ** 2.5
    return np.where(q >= THRESH, q, 0.0) * 86.4

def main():
    sel = sys.argv[1]
    start = sys.argv[2] if len(sys.argv) > 2 else "2026-11-10"
    end = sys.argv[3] if len(sys.argv) > 3 else "2026-12-16"
    url = ("https://api.open-meteo.com/v1/forecast?latitude=38.91088&longitude=-76.98569"
           f"&hourly=precipitation,et0_fao_evapotranspiration&start_date={start}&end_date={end}&timezone=GMT")
    w = json.load(urllib.request.urlopen(url, timeout=40))["hourly"]
    rain = np.array([x or 0 for x in w["precipitation"]], float)
    et = np.array([x or 0 for x in w["et0_fao_evapotranspiration"]], float)
    t0 = datetime.datetime.fromisoformat(w["time"][0]); base = (t0 - OHQ_EPOCH).total_seconds() / 86400
    M = load_pairs(sel); n = len(rain)
    pond = hourly(M["Pond 1 water depth"], base, n, 1 / 0.0254)      # inches
    flow = hourly(M["Cell 1 inlet flow diagnostic"], base, n)         # m3/day
    moist = hourly(M["Cell 1 shallow moisture index"], base, n)

    ok = ~np.isnan(pond)
    best = max(((*nse_corr(threshold_response(rain, a, k, f), pond, ok), a, f, k)
                for a in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5) for f in np.arange(3, 8.1, 0.5)
                for k in np.arange(0.02, 0.16, 0.01)))
    print("ponding  (in): NSE %.2f corr %.2f  a=%.1f threshold=%.1f mm/h k=%.2f   -> build.py idx 1" % best)

    okf = ~np.isnan(flow)
    bestf = max(((*nse_corr(head_to_flow_m3d(threshold_response(rain, a, k, f, p)), flow, okf), a, f, p, k)
                 for a in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8) for f in (0, 0.25, 0.5, 1, 1.5, 2, 3)
                 for p in (0.5, 0.75, 1.0, 1.5) for k in (0.03, 0.05, 0.08, 0.1, 0.15, 0.2, 0.3, 0.5, 0.8, 1.2, 2.0)))
    print("head->flow  : NSE %.2f corr %.2f  a=%.1f f=%.2f p=%.2f k=%.2f   -> build.py idx 0" % bestf)

    okm = ~np.isnan(moist); okm[:24 * 14] = False   # skip first two weeks (unexplained step in the model)
    m0 = moist[np.where(okm)[0][0]]
    def sim_m(kr, ke, rel, b):
        x = np.zeros(n); s = m0
        for i in range(n):
            s = max(0, min(100, s + kr * rain[i] - ke * et[i] + (b - s) * rel)); x[i] = s
        return x
    bestm = max(((*nse_corr(sim_m(kr, ke, rel, 67), moist, okm), kr, ke, rel)
                 for kr in (0.2, 0.45, 0.8, 1.5, 3, 5, 8, 12) for ke in (0.1, 0.25, 0.5, 1, 2, 4, 8)
                 for rel in (0.002, 0.01, 0.03, 0.06, 0.12, 0.25)))
    print("moisture (base 67, mean of A0/A2): NSE %.2f corr %.2f  kr=%.2f ke=%.2f rel=%.3f   -> build.py idx 2-4" % bestm)

if __name__ == "__main__":
    main()
