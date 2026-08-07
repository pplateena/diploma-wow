#!/usr/bin/env python3
"""Record a human demonstration episode (PROJECT.md §6 Phase 1).

Wires together: capture backend -> strip decode -> human input sample ->
Tick -> EpisodeWriter, running at whatever real rate the capture backend
sustains (~48-53fps measured on this machine in Phase 0 — comfortably above
the 30fps exit-criterion floor).

The strip's fixed top row-band (`fields.BLOCK_PX` rows, full width) is
cropped out before storage — Frame.image is documented as "strip already
cropped out" (PROJECT.md §4), and a fixed-height crop keeps every frame the
same shape, which `frames.bin`'s flat memmap layout requires.

    python scripts/record.py --course crystalsong --mount "Windborne Velocity" \\
        --fov 90 --seconds 90 --out data/episodes/run1
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from time import perf_counter, sleep

from mountnav import fields as F
from mountnav.capture.factory import make_grabber
from mountnav.recorder.input_capture import InputReader
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Tick
from mountnav.telemetry.decoder import decode_strip

REPO_ROOT = Path(__file__).resolve().parent.parent


def _addon_version() -> str:
    toc = REPO_ROOT / "addon/MountNavTelemetry/MountNavTelemetry.toc"
    for line in toc.read_text().splitlines():
        if line.startswith("## Version:"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT
        ).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"

# .venv/bin/python scripts/record.py --course sundapple_copse_circuit_advanced --mount Bronze_courier --fov 90 --seconds 60 --out data/episodes/run1
# .venv/bin/python scripts/record.py --course wild_preserve_stalom_advanced --mount Bronze_courier --fov 90 --seconds 60 --out data/episodes/run2
# .venv/bin/python scripts/record.py --course wingrest_roundabout_advanced --mount Bronze_courier --fov 90 --seconds 60 --out data/episodes/run3
# .venv/bin/python scripts/record.py --course caverns_criss_cross_advanced --mount Bronze_courier --fov 90 --seconds 60 --out data/episodes/run4
# .venv/bin/python scripts/record.py --course frostland_flyover_advanced --mount Bronze_courier --fov 90 --seconds 60 --out data/episodes/run5

def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--course", required=True)
    ap.add_argument("--mount", required=True)
    ap.add_argument("--fov", type=float, required=True,
                     help="camera FOV from WoW's Camera options (not queryable via API)")
    ap.add_argument("--seconds", type=float, default=90.0)
    ap.add_argument("--out", required=True, help="episode output directory")
    ap.add_argument("--backend", choices=["portal", "mss"], default="portal")
    args = ap.parse_args()

    out_dir = Path(args.out)
    if out_dir.exists() and any(out_dir.iterdir()):
        sys.exit(f"{out_dir} already exists and is not empty — refusing to overwrite")

    grabber = make_grabber(args.backend, None)
    try:
        input_reader = InputReader()
    except RuntimeError as e:
        grabber.close()
        sys.exit(str(e))

    # Mutter only emits a new PipeWire frame when the captured content visibly
    # changes (see docs/devlog.md, "Frame-rate ceiling investigation") - if WoW
    # is still backgrounded behind this terminal when the loop starts, capture
    # nearly freezes until you tab back. Same grace period as capture_probe.py.
    print("switch to WoW now - recording starts in 3s ...")
    sleep(3)

    writer: EpisodeWriter | None = None
    last_t = None
    n_written = 0
    t_start = perf_counter()
    t_end = t_start + args.seconds

    print(f"recording for {args.seconds:.0f}s -> {out_dir}  (ctrl-c to stop early)")
    try:
        while perf_counter() < t_end:
            image, t_capture = grabber.grab()
            if t_capture == last_t:
                sleep(0.001)  # no new frame yet, don't busy-spin
                continue
            last_t = t_capture

            decoded = decode_strip(image)
            telem = decoded.telem if decoded is not None else None
            seq = decoded.seq if decoded is not None else -1

            cropped = image[F.BLOCK_PX:]

            sample = input_reader.sample()
            action = Action(
                dyaw=sample.dyaw, dpitch=sample.dpitch, ability=sample.ability,
                source="human",
                # No D4 state machine runs during human recording (that's
                # Phase 3) - a human demonstrator is presumed to always have
                # the target in view, so VISIBLE is the honest default here.
                state="VISIBLE",
                mouse_left=sample.mouse_left, mouse_right=sample.mouse_right,
                keys_held=sample.keys_held,
            )
            tick = Tick(
                seq=seq, t_tick=t_capture, telem=telem,
                perception=None, target=None, action=action,
                stage_latency_ms={},
            )

            if writer is None:
                writer = EpisodeWriter(
                    out_dir, cropped.shape,
                    manifest={
                        "course": args.course,
                        "mount": args.mount,
                        "fov": args.fov,
                        "resolution": [cropped.shape[1], cropped.shape[0]],
                        "addon_version": _addon_version(),
                        "git_sha": _git_sha(),
                        "backend": args.backend,
                    },
                )
            writer.write(cropped, tick)
            n_written += 1
    except KeyboardInterrupt:
        print("\nstopped early")
    finally:
        input_reader.close()
        grabber.close()

    if writer is None:
        sys.exit("no frames captured")

    manifest = writer.close()
    dt = perf_counter() - t_start
    print(f"wrote {n_written} ticks over {dt:.1f}s ({n_written / dt:.1f} fps sustained) "
          f"to {out_dir}")
    print(f"decode failures: {manifest['decode_failures']}  "
          f"dropped fraction: {manifest['dropped_tick_fraction']:.2%}  "
          f"(addon-render seq gaps, expected/benign: "
          f"{len(manifest['addon_seq_gaps'])} events, "
          f"{manifest['addon_seq_gaps_missed_total']} frames not sampled)")


if __name__ == "__main__":
    main()
