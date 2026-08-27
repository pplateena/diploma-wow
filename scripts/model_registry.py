"""One table of every policy checkpoint: what it is, how it scored, how it flew.

Provenance lives inside each checkpoint (`meta`) and flight history lives in
the episode manifests, so nothing here is hand-maintained — the registry is
derived and cannot drift from the artefacts it describes. That is the point:
by 2026-08-25 there were 24 active checkpoints and no single place said which
had been flown, which were superseded, or why the unflown ones were unflown.

    .venv/bin/python -u scripts/model_registry.py
    .venv/bin/python -u scripts/model_registry.py --archived   # include retired dirs
    .venv/bin/python -u scripts/model_registry.py --md         # markdown table

`knob` is reconstructed from the checkpoint's own architecture fields and
feature config, not from the filename — a model named for one thing and
trained as another has happened here (2026-08-25) and the name is not
evidence.

`gen` is the perception generation, decided the same way the live path
decides it (`policy.live_v2.perception_generation`): `feature_spec` present
means v2, `feature_config` means v1. Added 2026-08-26 along with a v2 branch
in `describe`, which until then read only `feature_config` and so reported
all 24 v2/gen2/gen3 checkpoints as `baseline` — the one failure mode a
derived registry is supposed to be immune to.

Retired checkpoints live in `policies/retired_*/` and `policies/archive_*/`
and only appear under `--archived`; the flight counts there are what makes
them worth keeping.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import torch

POLICY_DIR = Path("data/models/hybrid/policies")
EPISODES = Path("data/episodes")


def flights() -> dict[str, list[str]]:
    """model stem -> episodes flown with it, from the manifests."""
    out: dict[str, list[str]] = defaultdict(list)
    if not EPISODES.exists():
        return out
    for d in sorted(EPISODES.iterdir()):
        man = d / "manifest.json"
        if not man.exists():
            continue
        try:
            w = json.loads(man.read_text()).get("policy_weights")
        except Exception:
            continue
        if w:
            out[Path(w).stem].append(d.name)
    return out


def generation(meta: dict) -> str:
    """v1 or v2 perception, from the checkpoint's own meta.

    Same rule `policy.live_v2.perception_generation` dispatches on: a
    `feature_spec` means the v2 column vector, a `feature_config` means the
    v1 `FeatureConfig`. Reading it here rather than off the filename is the
    whole point of the module - `policy_fac_gateany_a01` is v1 and
    `g3_pass_split` is v2, and neither name says so.
    """
    if meta.get("feature_spec") is not None:
        return "v2"
    return "v1" if meta.get("feature_config") is not None else "?"


def _describe_v2(ck: dict, meta: dict) -> str:
    """The knob for a v2 checkpoint: gate profile, horizon, and whatever the
    column list carries beyond the base spec.

    v2 moved the vector into `meta["feature_spec"]["columns"]`, so the v1
    branch below (which reads `feature_config`) reported every one of these
    as `baseline` - fourteen `v2_*` and ten `g2_*`/`g3_*` checkpoints
    indistinguishable in the one table that exists to distinguish them.
    """
    cols = tuple((meta.get("feature_spec") or {}).get("columns") or ())
    bits = [f"{len(cols)}col"]
    gate = meta.get("gate")
    if gate:
        bits.append(f"gate-{gate} tau={meta.get('gate_tau')}")
    bits.append(f"alpha={ck.get('gate_alpha', 0.0)}")
    if (h := ck.get("horizon")) is not None:
        bits.append(f"h={h}")
    # the columns past the passage block are what the recent rounds vary
    for name in ("@glide_rate", "@glide_decel", "@boost"):
        if name in cols:
            bits.append(name)
    if not any(c.startswith("@cur.log_age") or c == "@cur.log_age" for c in cols):
        bits.append("no-passage")
    return " ".join(bits)


def describe(ck: dict) -> str:
    """The knob that distinguishes this checkpoint, from its own fields."""
    meta = ck.get("meta", {})
    if generation(meta) == "v2":
        return _describe_v2(ck, meta)
    fc = meta.get("feature_config", {}) or {}
    bits = []
    if ck.get("gate_cols"):
        bits.append("gate-any")
    elif ck.get("gate_col", -1) >= 0:
        bits.append("gate-cur")
    if ck.get("gate_alpha"):
        bits.append(f"alpha={ck['gate_alpha']}")
    if (v := ck.get("vec_embed")) and v != 64:
        bits.append(f"vec_embed={v}")
    if ck.get("img_embed"):
        bits.append(f"img_embed={ck['img_embed']}")
    if fc.get("use_facing_rate"):
        bits.append("facing")
    if fc.get("use_scale"):
        bits.append("scale/tau")
    if fc.get("lean_telemetry"):
        bits.append("lean")
    if names := meta.get("vec_drop_names"):
        bits.append(f"drop[{len(names)}]:{','.join(names[:3])}{'...' if len(names) > 3 else ''}")
    if sc := ck.get("vec_scale"):
        cols = {f for _, f in sc}
        bits.append(f"scale_cols x{sorted(cols)[0]}")
    return " ".join(bits) or "baseline"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archived", action="store_true", help="include retired/ and archive/ dirs")
    ap.add_argument("--md", action="store_true", help="markdown table")
    args = ap.parse_args()

    paths = sorted(POLICY_DIR.glob("*.pt"))
    if args.archived:
        paths += sorted(POLICY_DIR.glob("*/*.pt"))
    flown = flights()

    rows = []
    for p in paths:
        try:
            ck = torch.load(p, map_location="cpu", weights_only=False)
        except Exception as exc:  # noqa: BLE001
            rows.append((p.stem, "?", "?", "LOAD FAILED", str(exc)[:40], 0, "", ""))
            continue
        meta = ck.get("meta", {})
        eps = flown.get(p.stem, [])
        rows.append((
            p.stem,
            str(ck.get("input_dim", "-")),
            generation(meta),
            describe(ck),
            meta.get("trained_at", "?")[:16],
            len(eps),
            f"{meta.get('n_train_chunks', 0)}/{meta.get('n_holdout_chunks', 0)}",
            p.parent.name if p.parent != POLICY_DIR else "",
        ))

    rows.sort(key=lambda r: (-r[5], r[0]))
    hdr = ("model", "dim", "gen", "knob", "trained", "flights", "chunks", "dir")
    if args.md:
        print("| " + " | ".join(hdr) + " |")
        print("|" + "---|" * len(hdr))
        for r in rows:
            print("| " + " | ".join(str(x) for x in r) + " |")
    else:
        w = [max(len(str(r[i])) for r in rows + [hdr]) for i in range(len(hdr))]
        print("  ".join(h.ljust(w[i]) for i, h in enumerate(hdr)))
        print("  ".join("-" * w[i] for i in range(len(hdr))))
        for r in rows:
            print("  ".join(str(x).ljust(w[i]) for i, x in enumerate(r)))

    n_flown = sum(1 for r in rows if r[5])
    print(f"\n{len(rows)} checkpoints, {n_flown} flown, {len(rows) - n_flown} never flown")
    print("\nflights per model:")
    for r in rows:
        if r[5]:
            print(f"  {r[0]:28s} {r[5]:2d}  {', '.join(flown[r[0]])}")


if __name__ == "__main__":
    main()
