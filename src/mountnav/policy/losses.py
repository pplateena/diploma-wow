"""Extra loss terms for chunk training.

The chunk target is a SEQUENCE — `horizon` future (dyaw, dpitch) steps — so a
property of the sequence itself can be asked for in the loss, without touching
the data. Today that is smoothness, because instability is what grew as the
DAgger share grew: yaw reversals per second went from 0.65–0.75 on the
clean-only baseline to 1.05–1.43 at 30% DAgger, and the operator's reviews call
`g6_clean_dag_w50` "very aggressive … very unstable".
"""
from __future__ import annotations

import torch


def chunk_jerk(pred: torch.Tensor) -> torch.Tensor:
    """Mean squared SECOND difference along the horizon.

    The first difference would penalise turning at all, which is not the
    complaint — a steady hard turn is exactly what the course needs. The second
    difference penalises *changing* the turn, which is what a reversal is and
    what the reviews call weaving. A straight line through the chunk, however
    steep, costs nothing.

    Computed on the prediction alone: the recorded human chunks keep whatever
    smoothness they have, and nothing is asked of the target.

    `pred` is `(batch, horizon, 2)`. A horizon under 3 has no second difference
    and scores 0.
    """
    if pred.shape[1] < 3:
        return pred.new_zeros(())
    return (pred[:, 2:] - 2 * pred[:, 1:-1] + pred[:, :-2]).pow(2).mean()
