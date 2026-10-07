# МКР — пояснювальна записка

The thesis text, written as Markdown, built into `МКР_записка.docx` (the
working copy of the department template,
`../templates/Шаблон_магістерської_роботи_2026.dotm`). Structure and decisions:
`PLAN.md`. Bibliography: `REFERENCES_SOURCE.md`.

## Files

| file | what | state |
|---|---|---|
| `00_вступ.md` | ВСТУП | draft |
| `01_розділ_1.md` | РОЗДІЛ 1 | draft |
| `02_розділ_2.md` | РОЗДІЛ 2 | draft, numbers being verified against the episode logs |
| `03_розділ_3.md` | РОЗДІЛ 3 (3.5 partly waits on the gate-ablation models) | draft, numbers being verified against the episode logs |
| `04_висновки.md` | ВИСНОВКИ, one per task | draft |
| `05_додатки.md` | Додатки А (code, pulled verbatim from the source by the build), Б (certificate), В (slides) | draft |
| `06_анотація.md` | АНОТАЦІЯ and ABSTRACT, replaced into the template's own pages | draft |
| `NN_*_NOTES.md` | per chapter: every number and factual claim, its source, its status | with the drafts |
| `figures/` | figure PNGs and the scripts that draw them; `FIGURES.md` lists them | in progress |
| `build/build.py` | Markdown → `МКР_записка.docx` in the template | `python3 docs/academic/thesis/build/build.py [--pages N]` |

The build also fills the cover and the task sheet (`FRONT` in `build.py`) and
states the figure, table and reference counts in ВСТУП and АНОТАЦІЯ. The page
count comes from a rendered build: pass it with `--pages`.

Language of the text: Ukrainian. Working notes: English.

## Markup the build script understands

The build maps Markdown onto the template's own named styles. Write only these
constructs.

| Markdown | style in the template | note |
|---|---|---|
| `# 1. НАЗВА РОЗДІЛУ` | `Header_Level_1` | capitals, number typed |
| `## 1.1. Назва підрозділу.` | `Header_Level_2` | number typed, ends with a full stop as in the template |
| `### 1.2.1. Назва.` | `Header_Level_3` | use sparingly |
| plain paragraph | `Main_Text` | one paragraph = one block, no hard line breaks inside meaning |
| `- item` | `Marked_List` | |
| `1. item` | `Numbered_List` | |
| `**Мета роботи** — …` | bold run inside `Main_Text` | bold-lead paragraphs in ВСТУП |
| `Таблиця 2.1. Назва` line, then a Markdown table | `Table_Title` + table | title **above** the table |
| `[[РИСУНОК: що на ньому; джерело: шлях до файлу або «створити»]]` then `Рис. 2.1. Назва.` | image + `Figure_Title` | caption **below** |
| `[[КОД: path::Class.method]]` or `[[КОД: path:12-40]]` | code listing, copied verbatim from the source | appendices |
| `$$ LaTeX $$ (2.1)` on its own line | two-cell formula table | number on the right; explain every symbol in the paragraph after, starting «де …» |
| `` `identifier` `` | Courier run | first use of a code identifier, next to the Ukrainian term |

**Placeholders**, all of which must be gone before a reviewer sees the text:
`[[ОЧІКУЄ: …]]` — waits on an experiment not yet run (the gate-ablation
series); `[[ВЛАСНИК: …]]` — a fact only the owner has; `[[ЗБІРКА: …]]` — filled
by the build (page, figure, table, reference counts).

**Numbering.** Figures, tables and formulas are numbered within the chapter:
`Рис. 2.3`, `Таблиця 2.3`, `(2.3)`. Every figure and table is referred to in
the text before it appears: «(рис. 2.3)», «у табл. 2.1».

## Citations

Cite by key, never by number: `[@pearce2022]`, several as
`[@ross2011; @kelly2019]`. The build sorts the list alphabetically (the
template requires it), numbers it, and turns every key into a `REF`
cross-reference to its entry. **Every entry must be cited at least once**,
and only keys from this table exist.

| key | entry | key | entry |
|---|---|---|---|
| `bain2000` | Bain, Sammut — A Framework for Behavioural Cloning | `kingma2015` | Kingma, Ba — Adam |
| `baker2022` | Baker et al. — VPT | `koval2021` | Koval — object search in images with CNN |
| `bojarski2016` | Bojarski et al. — End to End Learning for Self-Driving Cars | `lin2014` | Lin et al. — Microsoft COCO |
| `bradski2000` | Bradski — The OpenCV Library | `loquercio2020` | Loquercio et al. — Deep Drone Racing (T-RO) |
| `chi2023` | Chi et al. — Diffusion Policy | `loquercio2018` | Loquercio et al. — DroNet |
| `codevilla2018` | Codevilla et al. — Conditional Imitation Learning | `mnih2015` | Mnih et al. — Human-level control (DQN) |
| `codevilla2019` | Codevilla et al. — Limitations of Behavior Cloning | `muzychenko2024` | Muzychenko, Dunets — UAV navigation methods |
| `dehaan2019` | de Haan et al. — Causal Confusion | `oquab2024` | Oquab et al. — DINOv2 |
| `deng2009` | Deng et al. — ImageNet | `osa2018` | Osa et al. — Algorithmic Perspective on IL |
| `dosovitskiy2021` | Dosovitskiy et al. — ViT | `paszke2019` | Paszke et al. — PyTorch |
| `hanover2024` | Hanover et al. — Autonomous Drone Racing survey | `pearce2022` | Pearce, Zhu — CS:GO behavioural cloning |
| `he2016` | He et al. — ResNet | `pomerleau1988` | Pomerleau — ALVINN |
| `hussein2017` | Hussein et al. — Imitation Learning survey | `redmon2016` | Redmon et al. — YOLO |
| `jocher2024` | Jocher, Qiu — Ultralytics YOLO11 | `ross2011` | Ross et al. — DAgger |
| `kanervisto2020` | Kanervisto et al. — BC on video games | `schafer2025` | Schäfer et al. — Visual encoders for IL in games |
| `kaufmann2023` | Kaufmann et al. — Swift, champion-level drone racing | `sutton2018` | Sutton, Barto — RL: An Introduction |
| `kelly2019` | Kelly et al. — HG-DAgger | `wolf2020` | Wolf et al. — Transformers |
| | | `zhao2023` | Zhao et al. — ACT |

**Cite only for what the work is known to contain.** The citation details are
verified; the papers' contents mostly are not yet read in full. Attribute to a
paper only its title-level, widely known contribution (YOLO — single-stage
detection; DAgger — aggregating expert corrections against covariate shift;
ACT — predicting action chunks, temporal ensembling). Anything more specific
than that carries `[?]` until the paper is read.

## Facts and markers

Rules: `../../../.claude/rules/sources.md` and `writing.md`. In short:

- **Unmarked** = verified against the code or the artifacts on disk while
  writing. **`[?]`** = from a project document, not re-checked. Every `[?]` is
  resolved before a reviewer sees the text.
- Prefer, in order: the code (`src/`, `scripts/`), the artifacts (`data/`,
  `runs/`), the documents (`PROJECT.md`, `docs/*.md`, the devlog).
- **Name the generation of every number** (g6, gen2, …), every time.
- `data/episodes/*`: logs (manifests, ticks, policy logs) may be read, read-only (owner, 2026-10-07); frames are never opened.
- Terminology: `../practice/TERMINOLOGY.md`, including its list of claims
  **not** to make (no unaided course completion, no measured progress along the
  course, the API caveat, takeover share always with its source file, no
  measured advantage of the learned policy over the deterministic controller).
- Decimal comma in prose (`0,7258`), decimal point in code and in tables
  copied from output.
- Voice: impersonal academic Ukrainian — «у роботі запропоновано»,
  «встановлено», «розроблено». The human pilot is «оператор»; the author is
  not «owner». No English calques where a Ukrainian term exists.
