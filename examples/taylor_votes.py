"""Tally the three prediction agents' votes for Taylor."""
import argparse
import json

AGENTS = ("Patrick", "Matthew", "Clayton")


def tally_votes(votes):
    if set(votes) != set(AGENTS):
        raise ValueError("Expected exactly one vote from each prediction agent.")
    counts = dict.fromkeys(AGENTS, 0)
    for voter, candidate in votes.items():
        if candidate not in AGENTS or candidate == voter:
            raise ValueError(f"Invalid vote from {voter}: {candidate}")
        counts[candidate] += 1
    leaders = [agent for agent in AGENTS if counts[agent] == max(counts.values())]
    winner = leaders[0] if len(leaders) == 1 else None
    return {"votes": dict(votes), "counts": counts, "winner": winner,
            "status": "selected" if winner else "decision_required"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tie", action="store_true", help="Run the three-way tie scenario")
    args = parser.parse_args()
    votes = {"Patrick": "Clayton", "Matthew": "Patrick",
             "Clayton": "Matthew" if args.tie else "Patrick"}
    print(json.dumps(tally_votes(votes), indent=2))
