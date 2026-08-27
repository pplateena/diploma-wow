# Spatial failure map — 2026-08-25

`scripts/takeover_map.py`. Takeovers carry world coordinates
(`Telemetry.x/y`), so clustering their **onsets** across flights separates
"spot that defeats every model" from "spot only this model fails at" — a
distinction no scalar metric can make.

Courses are grouped by trajectory centroid (live manifests record
`course: null`). Cluster radius is adaptive per course: `sqrt(extent_area /
n_onsets)`, the mean inter-point spacing.

## Why the radius had to be adaptive

A fixed 100 yd radius produced 8 sensible spots on vakthros (152 onsets over
1590x1155 yd) and collapsed **186 of 189 onsets into a single cluster** on
wild_preserve (189 onsets over 1099x705 yd). That is single-link chaining on a
denser course, and it would have been invisible without checking. The adaptive
rule reproduces the radius that worked by hand on both — 110 yd for vakthros,
64 yd for wild_preserve.

**Any conclusion drawn at a fixed radius across courses of different density
is unsafe.** This was very nearly a wrong result.

## The headline: failures are course properties, not model properties

Across every course with three or more flights, `own%` — the share of a
model's takeovers at spots no other model needed help with — is almost always
**0%**:

    course #6 vakthros    12 flights, 8 models   own% = 0% for 7 of 8 models
    course #7 wild        18 flights, 11 models  own% = 0% for 8 of 11
    course #5 river        5 flights, 5 models   own% = 0-6%
    course #8 sundapple    7 flights, 5 models   own% = 0% for 4 of 5

On vakthros the top four clusters are hit by **7-8 of the 8 models** and
absorb 125 of 152 onsets. On sundapple two clusters absorb 75 of 91.

**Most of what we have been trying to fix with training changes is not
reachable by training changes.** The same places defeat every generation from
`policy_hybrid_dag_mix` through `policy_fac_gateany`.

## `spots/flight` — the discriminator that survives

`own%` is confounded by flight count (a model flown once has fewer chances to
be the sole occupant of a spot; frostland showed 29-30% own with 2 flights
against vakthros's 0% with 12). `spots/flight` has no such dependence.

| course | training eps | `policy_r40_facing` | `policy_fac_gateany` |
|---|---|---|---|
| wild_preserve | 17 | **2.0** | not flown |
| sundapple | 4 | 5.0 | **3.0** |
| frostland | — | 4.0 | 4.0 |
| vakthros | 0 | 5.5 | **4.0** |

On vakthros `gateany`'s 4.0 is the **lowest of all eight models** flown there,
across twelve flights — including `facing` (5.5), `facing_vec512` (5.0),
`r40` (5.0), `r60` (6.0), `facbase` (6.0), `no_next` (6.0), `dag_mix` (8.0).

## Failure concentration, and the honest ambiguity in it

`gateany` needs **more** takeovers but in **fewer** places:

    course      facing onsets/spots        gateany onsets/spots
    sundapple    16.0 / 5.0  = 3.2          17.0 / 3.0  = 5.7
    frostland    10.0 / 4.0  = 2.5          14.0 / 4.0  = 3.5
    vakthros     11.8 / 5.5  = 2.1          15.0 / 4.0  = 3.8

Two readings, and the data does not settle between them:

- **Favourable** — the failures are systematic and localised rather than
  diffuse, so the model is consistent and its remaining problems are
  addressable with targeted data.
- **Unfavourable** — it simply needs more rescuing, and gets stuck repeatedly
  at the same place instead of getting through it.

The human verdicts ("best model that ever flew this course" on vakthros,
"felt generally better" on frostland) favour the first reading, and they are
independent of these numbers. But the count of interventions genuinely went
up, and that should not be written out of the record.

## The actionable output

The tool prints coordinates. On vakthros, four spots absorb most of every
model's failures:

    (-1992, -2712)   44 onsets, 7 models
    (-1981, -3203)   38 onsets, 8 models
    (-3108, -3516)   26 onsets, 8 models
    (-2762, -2650)   17 onsets, 7 models

On sundapple, two:

    ( 1861,    80)   52 onsets, 5 models
    ( 1922,   562)   23 onsets, 5 models

DAgger data collected standing at those coordinates is worth more than any
amount of general flying, because that is where the shared failure mass
actually is. That is the first concrete, targeted data-collection instruction
this project has produced.

## Limits

- Onsets, not frames — one long rescue counts once, which is the point, but it
  means a spot where the human held control for 20 s looks like one where they
  tapped in briefly.
- `own%` is not comparable across courses with different flight counts.
- Single flights for most model/course pairs; `facing` on vakthros (4 flights)
  is the only well-sampled cell.
- The clustering has no notion of the racing line — two failures at the same
  x/y but different altitude or heading merge. There is no altitude field
  (PROJECT.md §7 V9).
