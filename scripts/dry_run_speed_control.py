#!/usr/bin/env python3
"""Replay recorded episodes through `SpeedController` without pressing anything.

A rule that fires 500 times a race is wrong, and that is cheap to find out
before wiring it to a uinput device — which cannot press keys yet anyway
(`UInputActuator.send` injects only REL_X/REL_Y and ignores `action.ability`).

    .venv/bin/python -u scripts/dry_run_speed_control.py --clean
    .venv/bin/python -u scripts/dry_run_speed_control.py g3_pass_split_wild

Reports presses per race against what the human did in the same episode.
That comparison is a SANITY CHECK, not a target: measured 2026-08-26, low
press count is best flying (run21-run31: 0-7/race) while the runs with heavy
use are the ones that did not know the route (run1-run9: 19-39).

**Caveat on old episodes.** Anything recorded before the 2026-08-26 field-spec
change has `glide_speed` clamped at 0 for the whole negative stall regime, so
`falling` states read 0.0 rather than -14..-8. The `FALLING` rule keys on the
`is_falling` flag and is unaffected; the `SLOW` rule sees 0.0 and fires, which
is the right call either way. An episode whose manifest lacks `fields_sha`
predates the fix.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from mountnav.actuation.speed_control import SpeedController, SpeedControlConfig


def run(ep: Path, ctl: SpeedController) -> dict:
    ctl.reset()
    fired, human, n, why = Counter(), Counter(), 0, Counter()
    for line in (ep / "ticks.jsonl").open():
        r = json.loads(line)
        telem, act = r.get("telem"), r.get("action") or {}
        t = r.get("t_tick")
        if telem is None or t is None:
            continue
        if not telem.get("in_race"):
            continue
        n += 1
        got = ctl.decide(float(t), telem)
        if got:
            fired[got] += 1
            why[ctl.state.reason.split(" (")[0]] += 1
        ab = act.get("ability")
        if ab and ab != "none":
            human[ab] += 1
    man = ep / "manifest.json"
    legacy = True
    if man.exists():
        try:
            legacy = "fields_sha" not in json.loads(man.read_text())
        except Exception:
            pass
    return {"ticks": n, "fired": fired, "human": human, "why": why,
            "legacy_speed": legacy}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--clean", action="store_true",
                    help="the run*/run_control demonstrations")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--slow-speed", type=float, default=None)
    args = ap.parse_args()

    names = list(args.episodes)
    if args.clean:
        names += sorted(p.name for p in args.episodes_root.iterdir()
                        if re.fullmatch(r"run\d+|run_control", p.name)
                        and (p / "ticks.jsonl").exists())
    if not names:
        raise SystemExit("no episodes given")

    cfg = SpeedControlConfig()
    if args.slow_speed is not None:
        cfg.slow_speed = args.slow_speed
    ctl = SpeedController(cfg)

    tot_f, tot_h, races, why = Counter(), Counter(), 0, Counter()
    print(f"slow_speed={cfg.slow_speed}  cooldown={cfg.cooldown_s}s  "
          f"impact_hold={cfg.impact_hold_s}s\n")
    print(f"{'episode':24s}{'ticks':>7s}{'RULE presses':>14s}{'human':>18s}{'':>3s}")
    for name in names:
        ep = args.episodes_root / name
        if not (ep / "ticks.jsonl").exists():
            continue
        info = run(ep, ctl)
        if info["ticks"] < 300:
            continue
        races += 1
        tot_f += info["fired"]; tot_h += info["human"]; why += info["why"]
        f = " ".join(f"{k}:{v}" for k, v in sorted(info["fired"].items())) or "-"
        h = " ".join(f"{k}:{v}" for k, v in sorted(info["human"].items())) or "-"
        print(f"{name:24s}{info['ticks']:7d}{f:>14s}{h:>18s}"
              + ("  *" if info["legacy_speed"] else ""))
    if not races:
        raise SystemExit("no episodes with enough in-race ticks")
    print(f"\n  {races} races")
    print(f"  rule  per race: {sum(tot_f.values())/races:5.1f}   {dict(tot_f)}")
    print(f"  human per race: {sum(tot_h.values())/races:5.1f}   {dict(tot_h)}")
    print(f"  fired because : {dict(why)}")
    print("\n  * = recorded before the 2026-08-26 field fix; negative stall "
          "speeds were clamped to 0")


if __name__ == "__main__":
    main()
