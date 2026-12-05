"""Run Clayton's walk-forward tuning test on a history file from fetch_history.py. Free, offline.

    python3 examples/tune_clayton.py runs/history.json.gz --out runs/clayton-tuning.md
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors import clayton_tuning as ct  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("history")
    ap.add_argument("--stride", type=int, default=5, help="use every Nth decision day per stock (default 5)")
    ap.add_argument("--out", default="runs/clayton-tuning.md")
    ap.add_argument("--save-model", metavar="PATH",
                    help="write the fitted model (e.g. predictors/data/clayton_model.json) for Clayton to use")
    a = ap.parse_args()
    t0 = time.time()
    closes, feed = ct.load(a.history)
    samples = ct.build_samples(closes, stride=a.stride)
    print(f"Built {len(samples)} samples in {time.time() - t0:.0f}s", file=sys.stderr)
    res = ct.run(samples, log=lambda m: print(m, file=sys.stderr))
    text = ct.report(res, feed)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        f.write(text + "\n")
    with open(os.path.splitext(a.out)[0] + ".json", "w") as f:
        json.dump(res, f, indent=1)
    if a.save_model:
        with open(a.save_model, "w") as f:
            json.dump(res["model"], f, indent=1)
            f.write("\n")
        print(f"Saved the model to {a.save_model}", file=sys.stderr)
    print(text)


if __name__ == "__main__":
    main()
