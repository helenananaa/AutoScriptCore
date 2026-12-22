"""0/1 knapsack. One request on stdin, optional progress, one result on stdout."""

import json
import sys


def plan(params, plots):
    budget = params["hours"]
    skip = params["exclude"]
    if type(budget) is not int or not 1 <= budget <= 48 or type(skip) is not list:
        raise ValueError
    best = [(0, []) for _ in range(budget + 1)]
    for i, plot in enumerate(plots):
        if i in skip:
            continue
        cost = plot["cost"]
        for hour in range(budget, cost - 1, -1):
            kg, chosen = best[hour - cost]
            candidate = kg + plot["yieldKg"]
            if candidate > best[hour][0]:
                best[hour] = candidate, chosen + [i]
        print(json.dumps({"progress": (i + 1) * 100 // len(plots)}), flush=True)
    kg, chosen = best[-1]
    return dict(kg=kg, plots=chosen, hours=sum(plots[i]["cost"] for i in chosen))


if __name__ == "__main__":
    request = json.load(sys.stdin)
    if request["method"] != "harvest.plan":
        raise ValueError
    print(json.dumps({"result": plan(request["params"], request["snapshot"]["plots"])}))
