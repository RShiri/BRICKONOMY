"""Price towers: a price drawn as a stack of LEGO bricks.

A LEGO brick is exactly three plates tall, so one plate stands for a round sum
of money and a brick for three of them. `brick_unit` picks that sum from the
dearest tower on the page; `brick_stack` turns a tower's parts into bricks.
static/towers.js mirrors both for pages that render in the browser.
"""
from math import floor, log10


def brick_unit(highest, most=60):
    """Money per plate: the smallest 1/2/5 step that keeps the tower within
    `most` plates."""
    if not highest or highest <= 0:
        return 1
    raw = highest / most
    ten = 10 ** floor(log10(raw))
    step = next(s for s in (1, 2, 5, 10) if s * ten >= raw * (1 - 1e-9))
    return round(step * ten, 6)


def brick_stack(parts, unit):
    """[(kind, amount), …] from the ground up → the same parts with `blocks`,
    the height of each piece in plates (3 = brick, 1 = plate).

    Heights are rounded on the running total, not part by part, so towers that
    reach the same price are the same height. A part that costs anything gets
    at least one plate.
    """
    out, total, level = [], 0.0, 0
    for kind, amount in parts:
        if not amount or amount <= 0:
            continue
        total += amount
        top = max(level + 1, floor(total / unit + 0.5))
        plates = top - level
        level = top
        out.append({"kind": kind, "amount": amount, "plates": plates,
                    "blocks": [3] * (plates // 3) + [1] * (plates % 3)})
    return out
