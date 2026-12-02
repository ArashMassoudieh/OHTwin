# Field observations for calibration

The bridge reads the real sensor API by default. Select the ponding instrument with
`--ponding-source maxbotix` (existing default) or `--ponding-source pressure`.

Before selecting pressure, install and calibrate the field transducer, verify that
`staging_pressure_loop_current` supplies **depth in inches**, and establish zero
at the Cell 1 soil surface. Its historical name is retained for API compatibility;
`staging_pressure_loop_current_raw` remains electrical current in mA and is never
used as ponding depth. Do not reuse a lab calibration without field verification.

Pressure mode maps calibrated depth to `Pond 1 water depth` in metres and retains
MaxBotix as a surface-ponding cross-check. The perforated pipe measures water above
the soil surface, not groundwater. Only one ponding series enters the objective.

The other selected observations are the fixed A0/A2 shallow moisture index and
HC-derived inlet flow (L/s converted to m³/day). Moisture is a relative index,
not measured volumetric water content. HC head is a dependent diagnostic; flow
is an observation of modelled inflow, not an extra external load. Missing readings
remain gaps. Cells 2 and 3 share parameters but have no direct observations.

Keep existing calibration archives when switching instruments. Record the source
and zero/calibration change with its effective timestamp; use a calibration window
containing only readings valid under that reference. Changing bridge source does
not itself start a calibration cycle or recalibrate the instrument.
