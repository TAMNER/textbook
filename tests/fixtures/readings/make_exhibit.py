"""Draw jars-drift.png, the invented chart the arithmetic reading exhibits.

matplotlib only, no data from anywhere. Run from this directory:
``../../../../.venv/bin/python make_exhibit.py``.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib.figure import Figure  # noqa: E402

HERE = Path(__file__).parent


def main() -> None:
    weights, w = [], 0.70
    for _ in range(11):
        weights.append(w)
        w = w * 1.2 / (1 + w * 0.2)
    fig = Figure(figsize=(5, 3), dpi=100)
    ax = fig.add_subplot()
    ax.plot(range(11), [x * 100 for x in weights], marker="o", color="#3b6ea5")
    ax.set_xlabel("Year")
    ax.set_ylabel("Growth jar weight, %")
    ax.set_title("Drift with 20% returns and no rebalancing")
    ax.set_ylim(60, 100)
    fig.tight_layout()
    fig.savefig(HERE / "jars-drift.png")


if __name__ == "__main__":
    main()
