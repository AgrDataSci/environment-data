# climatrends index definitions

The exact behaviour of each index in climatrends 1.3.0, written so an index can be reproduced where R is not available. climatrends is the reference. A reimplementation follows these definitions as written, not the general literature definition of an index with the same name, and passes the check at the end before any result is reported.

## Shared rules

- **Units.** Rain in mm per day, temperature in °C.
- **Window.** One daily series per point, from its first to its last day, with every day present and no missing value. Indices are not computed on a window with gaps. A missing day hides the weather of that day, so a spell or an event running across it is unknown, not shorter. climatrends 1.3.0 also handled gaps differently from one index to the next and could stop with an error in `crop_sensitive()`. Later versions end every spell at a missing day ([climatrends#27](https://github.com/AgrDataSci/climatrends/pull/27)). On complete windows both give the same values, so the reference values below hold for either.
- **Percentiles.** Computed from the window itself, all days included, never from a baseline climatology. The method is R's default `quantile()` (type 7, linear interpolation between order statistics), which is `numpy.quantile(x, q)` with its default `method="linear"`.
- **Runs.** "Longest run" is the largest number of consecutive days meeting the condition, 0 when no day meets it.
- **Strict and inclusive thresholds.** Each definition below says `>` or `>=`. They differ on purpose; a value sitting exactly on a threshold is in the reference series to catch a wrong choice.

## Rainfall, `rainfall()`

`r` is daily rain.

| Index | Definition | Unit |
|---|---|---|
| MLDS | longest run of days with r < 1 | days |
| MLWS | longest run of days with r >= 1 | days |
| R10mm | number of days with 10 <= r < 20; days of 20 mm or more count only in R20mm | days |
| R20mm | number of days with r >= 20 | days |
| Rx1day | largest r | mm |
| Rx5day | largest sum over 5 consecutive days, taken over every 5-day stretch of the window; 0 for a window shorter than 5 days | mm |
| R95p | q = 95th percentile of r over all days, dry days included; sum of r over days with r > q | mm |
| R99p | as R95p with the 99th percentile | mm |
| Rtotal | sum of r over days with r >= 1 | mm |
| SDII | Rtotal divided by the number of days with r >= 1; 0 when there is none | mm per day |

R95p and R99p are not the ETCCDI indices of the same name, which take the percentile of wet days over a 1961 to 1990 base period.

## Temperature, `temperature()`

| Index | Definition | Unit |
|---|---|---|
| maxDT | largest Tmax | °C |
| minDT | smallest Tmax | °C |
| maxNT | largest Tmin | °C |
| minNT | smallest Tmin | °C |
| DTR | mean of Tmax − Tmin | °C |
| SU | number of days with Tmax > 30 | days |
| TR | number of days with Tmin > 25 | days |
| CFD | longest run of days with Tmin <= 0 (a run length, not a count of frost days) | days |
| WSDI | q = 90th percentile of Tmax; longest run of days with Tmax >= q | days |
| CSDI | q = 10th percentile of Tmin; longest run of days with Tmin <= q | days |
| T10p | 10th percentile of Tmin | °C |
| T90p | 90th percentile of Tmax | °C |

## Growing degree-days, `GDD()`

Daily degree-days g from Tmax, Tmin and a base temperature `tbase` (default 10).

| Equation | Daily g |
|---|---|
| `default` | (Tmax + Tmin) / 2 − tbase |
| `a` | (Tmax + Tmin) / 2 − tbase |
| `b` | Tmin and Tmax each raised to tbase when below it, then (Tmax + Tmin) / 2 − tbase |
| `c` | Tmax lowered to `tbase_max` when above it, Tmin raised to tbase when below it, then (Tmax + Tmin) / 2 − tbase |

Every equation then sets negative g to 0. So `default` and `a` give the same values in 1.3.0, whatever older documentation says. Equation `c` has no default `tbase_max`; the user gives one.

- **gdd** is the sum of g over the window.
- **gdd_ndays** (when a target `degree_days` is given) is the number of days whose running total of g, counted from the first day and including that day, is at most `degree_days`. When gdd is below the target the window never reached it, and gdd_ndays equals the window length; report that as not reached, not as a number of days.

## Crop-sensitive indices, `crop_sensitive()`

Tmean is the daily (Tmax + Tmin) / 2. Each index is returned once per threshold, named `index_threshold` (for example `hts_max_36`, or `hse_30.5` for a decimal threshold).

| Index | Definition | Default thresholds |
|---|---|---|
| hts_mean | share of days (0 to 1) with Tmean > threshold | 32, 35, 38 |
| hts_max | share of days with Tmax > threshold | 36, 39, 42 |
| hse | mark days with Tmax >= threshold; sum the lengths of the runs of marked days lasting 2 days or more, divided by the number of days in the window | 31 |
| hse_ms | longest run of days with Tmax >= threshold, set to 0 when it is 1 | same as hse |
| cdi_mean | the larger of (mean of Tmean over the window − threshold) and 0 | 22, 23, 24 |
| cdi_max | the larger of (mean of Tmax over the window − threshold) and 0 | 27, 28, 29 |
| lethal | share of days with Tmean > threshold | 43, 46, 49 |

hts and lethal use a strict `>`; hse and hse_ms use `>=`. cdi takes the mean over the whole window before subtracting, not a daily excess. Columns come in the order hts_mean, hts_max, hse, hse_ms, cdi_mean, cdi_max, lethal.

## Reference evapotranspiration, `ETo()`

Blaney-Criddle, in mm per day, one value per window.

1. Tmean = (mean of Tmax + mean of Tmin) / 2 over the window.
2. ETo = p × (0.46 × Tmean + 8) × Kc, with the crop factor Kc defaulting to 1.
3. p is the mean daily share of annual daytime hours, read from [daylight.csv](daylight.csv). Round the latitude to the nearest 5 degrees, rounding a half to the even multiple as R does (12.5 becomes 10, 17.5 becomes 20), then take the column of the month of the window's first day (`m1` to `m12`). Without a latitude p = 0.27. The script takes latitude from `cell_lat`, the grid cell centre, or else `lat`.
4. The FAO table stops at 60 degrees, so a latitude beyond 60 degrees north or south is set to 60 before rounding. climatrends 1.3.0 returns NA beyond 72.5 degrees, where the table has no row, so the script caps the latitude itself and says so. Later climatrends versions do the same with a warning.

## Late spring frost, `late_frost()`

Defaults `tbase = 4`, `tfrost = -2`, equation `b`. One row per event, not per point.

1. Compute daily g with the GDD equation and tbase above, negative values set to 0.
2. A frost day has Tmin <= tfrost and g = 0.
3. Cut the window into runs of consecutive frost days and runs of consecutive other days.
4. For each run report `date` (its first day), `gdd` (sum of g over the run), `duration` (number of days) and `event`. A run of frost days is `frost`. A run of other days is `latent` when its gdd is 0 and `warming` otherwise.

## Growth stages

A stage is a slice of each point's window, counted in days from its own day 0, such as planting. The script takes it with `--from` and `--to`, both inclusive, on the `day` column the weather skills write with `--date-col`. Compute the index on the slice alone, as if it were the whole series: percentiles, runs and Rx5day do not look outside it.

## Check before reporting

[reference_series.csv](reference_series.csv) holds three 120-day series (`tropical`, `temperate`, `boundaries`) with `lat`, `date`, `day`, `tmax`, `tmin` and `precip`. `tropical` and `boundaries` are synthetic; `temperate` takes its temperatures from the `innlandet` example data of climatrends, with synthetic rain. The `boundaries` series puts values exactly on the thresholds and ties the 10th percentile of Tmin and the 90th percentile of Tmax, where a strict and an inclusive comparison give different spells. [reference_values.csv](reference_values.csv) holds what climatrends 1.3.0 returns for them, one row per case, series and index, with the script arguments of each case in `args`. [reference_late_frost.csv](reference_late_frost.csv) holds the frost events with the defaults.

A reimplementation runs every case and matches every value within an absolute difference of 1e-6 × max(1, |value|), and matches the frost events row for row. Report only after it passes, and say that the values follow climatrends 1.3.0 definitions but were not computed with climatrends. A value that does not match means the reimplementation is wrong; fix it, never adjust the reference.
