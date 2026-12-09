# JM virtual sensor test setup

A temporary, server-only setup that feeds the JM digital twin with generated sensor values while the
field Pi is offline (it went quiet 2026-11-25). Built 2026-12-02; this directory records it, with the
2026-12-09 fixes. **Generated values are not measurements.** The real DynamoDB records, real API and
`/live` dashboard are untouched, and the real deployment (`JM_assimilation_3cell` + `jm-sensor-bridge-3cell`)
is preserved separately.

## Pieces and where they run

| File here | Runs on | Path / port | Role |
|---|---|---|---|
| `build.py` | landing server `54.213.147.59` | `/home/ubuntu/jm-temporary-test-view/` | hourly: real history up to the cutoff (2026-11-24 05:00 UTC) + Open-Meteo weather → generated outage-gap series in `data.json` |
| `server.py` | landing server | same dir, `127.0.0.1:5001`, reached at `http://54.213.147.59/test-view-api` | serves real rows plus generated rows for gaps; `virtual_*` ids exist only here |
| `test_sensor_bridge.py` | twin server `52.42.223.42` | `/home/ubuntu/jm_sensor_bridge_test/`, `127.0.0.1:8199` | turns the feed into the twin's observation CSV (`--api http://54.213.147.59/test-view-api`) |
| `JM_assimilation_test.config.json`, `VIRTUAL_SENSOR_ROLES.json` | twin server | `.../deployments/JM_assimilation_test/` | the test deployment (3-day poll, GA calibration, `truth_csv_url` = the test bridge) |
| `dashboard-config.json` | landing server | `/home/ubuntu/dashboard/config.json` | temporary dashboard (`/SensorDashboard.html`) |
| `CUTOVER_NOTES_2026-12-02.txt` | — | — | roles and the real-sensor cutover steps |
| `build_original_2026-12-02.py` | — | — | `build.py` as first installed, for the record |
| `fit_generator_response.py` | any machine | — | reproduces the tuned response numbers in `build.py` |

Roles: the pressure channel is assimilated as "Pond 1 water depth"; the MaxBotix is a cross-check
only (both read surface ponding above the soil). Shallow moisture index (A0/A2) and the weir flow
diagnostic are the other two assimilated observations.

## 2026-12-09 fixes to `build.py`

1. **Gap after the cutoff.** The weather request used a fixed `past_days=7`, so generated values
   started 2026-12-02 although the cutoff is 2026-11-24, and the gap grew daily. It now reaches back
   to the cutoff.
2. **Non-physical floors.** The generator carried over the real sensors' unsurveyed offsets as
   baselines (MaxBotix 0.095 in → a constant 2.4 mm "ponding"; weir head 3.6 in → a constant 74 m³/day
   flow). Ponding and head now start from zero in dry weather; flow below the weir minimum is withheld,
   as in the real design.
3. **Response tuned to the model.** The original rain response made storm ponding about 7× the
   model's. Coefficients were fitted (hourly, Nov 10–Dec 16) to the twin's forward model:
   ponding `h = 0.3·h + 0.07·max(0, rain − 5 mm/h)` (NSE 0.77); weir head `h = 0.4·h + 0.5·√rain`
   (flow NSE 0.56); moisture `+8.0·rain − 8.0·ET + 0.06·(base − m)` (NSE 0.54 for the fit, 0.59 for the generated A0/A2 mean).
   Run `python3 fit_generator_response.py <selected_output.csv>` to reproduce.

4. **Timestamps.** Values were stamped at the start of the hour they respond to, which put them about 45 minutes
   earlier than the model's own output (it saves at :45). Against the model's actual output times, ponding skill was
   0.25 stamped at the hour start but 0.78 to 0.86 stamped at the hour end. Values are now stamped at the end of the hour
   (the accumulation is complete then), and the ponding response was refit: `h = 0.1·max(0, rain − 5 mm/h)` (NSE 0.86); the
   weir head became `h = 0.3·h + 0.5·√rain` (flow NSE 0.52, event correlations 0.76–0.90 on the three big storms). A linear
   (p = 1) flow response fit worse, so the square-root form stays.
5. **Hourly feed.** `server.py` used to expand every generated series to one value per minute, which gave ponding and flow
   about 10,080 points a week against 672 for moisture. Ponding, head and flow are now hourly (the twin's save interval);
   only the moisture voltages stay at minute resolution, because the bridge needs at least 5 samples per 15-minute bin.

Backups on the landing server (`jm-temporary-test-view/backups/`): `build.py.before-20261209-fixes` (original),
`build.py.v1-zero-baselines-20261209` (fixes 1–2 only) and `build.py.v2-fitted-20261209` (fitted ponding/head, first moisture fit), `build.py.v3-moisture-refit-20261209`, and
`server.py.before-hourly-20261209`.

## What this can and can't tell you

Because the response is fitted to the model itself, a good match here validates the **plumbing**
(bridge → observations → calibration → viewer), not the model against reality. It is a clean baseline
for **sensitivity experiments** that inform sensors and the real twin, e.g. add a known zero offset to
the ponding or head series, add noise or dropouts, or make a sensor lag, then see how calibration and
the twin respond. Findings from those runs are what carry over to the real sensors.

## Sensor sensitivity study

`sensor_sensitivity.py` damages the virtual sensors in known ways (offset, scale, noise, lag, dropout, resolution,
spikes) and measures how much a refit drifts. Findings are in `RESULTS_sensor_sensitivity.md`: the soil-surface zero,
timestamp alignment and the weir head zero matter most; noise and dropouts matter least.

## Known limits

- Past generated values are regenerated hourly from the weather API's current "past" data, so history
  can shift. The record is not reproducible day to day.
- The Open-Meteo forecast and archive APIs disagree on some past days (e.g. 2026-12-05: 0.4 vs
  31.9 mm). The twin and this generator both use the forecast API.
- The restart/scheduling of the hourly rebuild is outside this repo.
