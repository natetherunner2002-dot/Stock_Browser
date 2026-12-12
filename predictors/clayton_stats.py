"""Clayton as plain Python statistics: no model needed, so his runs are free.

Version 2 (2026-12-05). Clayton forecasts the next close from price history alone, with a
small model fitted once on years of real closes and checked on a later year it never saw
(predictors/clayton_tuning.py, settings in predictors/data/clayton_model.json):

    expected return  a weighted sum of: yesterday's move, the 5-, 20-, 60- and 250-day average
                     moves, the 20-day trend line, and the S&P 500's (SPY) last 1 and 5 days, each
                     measured in units of the stock's own 60-day volatility. The weights were fitted
                     to minimise the average price-target miss, so they are small: on a single day
                     prices alone barely beat "no change", and the target stays close to the last close.
    range            50% and 80% ranges from a volatility that blends the last year with a fast
                     moving average (recent days count more). Most of the miss is ordinary noise.
    a call           buy or sell only when the expected return is at least Z_CALL volatilities from
                     zero (about 1 day in 16). Otherwise he abstains.

Version 1 (momentum, trend and drift averaged per stock, see clayton_v1.py) called directions that
were right 48% of the time on real data, worse than a coin, so it was replaced.

His probability is what a normal distribution with his expected return and volatility gives for
the chosen direction band (the same +/-0.25% "flat" band the rounds score with), so it is honest
about noise and rarely far above 50%.

ClaytonStatsProvider answers predict, vote and review requests with these
numbers, through the same interface (and the same validation) as a model.
An optional explainer (see ClaudeExplainer) can add a short plain-language note
to his tower; it is off by default and is the only part that costs anything.
"""
import json
import math
import os

from .providers import ModelProvider

FLAT_BAND = 0.25          # % move counted as "flat"; the same band round.score() uses
TREND_WINDOW = 20         # days in the regression line
YEAR = 250                # trading days in the long average; calls need this much history
MODEL_FILE = os.path.join(os.path.dirname(__file__), "data", "clayton_model.json")


def _load_model(path=MODEL_FILE):
    with open(path) as f:
        return json.load(f)


MODEL = _load_model()
Z_CALL = MODEL["z_call"]  # |expected return| / volatility needed to call buy or sell


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _sd(xs):
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def daily_returns(closes):
    """Daily log returns in percent."""
    return [math.log(b / a) * 100 for a, b in zip(closes, closes[1:])]


def trend(closes, window=TREND_WINDOW):
    """Least-squares slope of log price over the last `window` closes: (% a day, t-statistic)."""
    ys = [math.log(c) * 100 for c in closes[-window:]]
    n = len(ys)
    if n < 3:
        return 0.0, 0.0
    xs = list(range(n))
    mx, my = _mean(xs), _mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    resid = [y - (my + slope * (x - mx)) for x, y in zip(xs, ys)]
    se = math.sqrt(sum(e * e for e in resid) / (n - 2) / sxx) if n > 2 else 0.0
    return slope, (slope / se if se > 0 else 0.0)


def ewma_sd(r, lam=0.94):
    """Exponentially weighted volatility (recent days count more), started from the first 20 days."""
    if not r:
        return 0.0
    v = _mean([x * x for x in r[:20]])
    for x in r[20:]:
        v = lam * v + (1 - lam) * x * x
    return math.sqrt(v)


def model_features(closes, bench=None):
    """The inputs of Clayton's model, from closes up to the decision day only (oldest first).
    bench: SPY closes up to the same day (optional; treated as flat when missing).
    The tuning test computes its features with this same function."""
    r = daily_returns(closes)
    br = daily_returns(bench) if bench and len(bench) > 1 else [0.0]
    slope, t = trend(closes)
    return {
        "r1": r[-1] if r else 0.0, "m5": _mean(r[-5:]), "m20": _mean(r[-20:]), "m60": _mean(r[-60:]),
        "m250": _mean(r[-YEAR:]), "trend": slope * t * t / (t * t + 4),
        "spy_r1": br[-1], "spy_m5": _mean(br[-5:]),
        "sd20": _sd(r[-20:]), "sd60": _sd(r[-60:]), "sd250": _sd(r[-YEAR:]), "ewma": ewma_sd(r[-YEAR:]),
    }


def model_volatility(f):
    """Range volatility: half last year's, half the fast moving average (best log score in the tuning test)."""
    return math.sqrt(0.5 * f["ewma"] ** 2 + 0.5 * f["sd250"] ** 2)


def model_contributions(f, model=MODEL):
    """Each input's share of the expected return, in % (they add up to the forecast)."""
    scale = max(f["sd60"], 0.05)
    out = {"base": model["weights"]["intercept"] * scale}
    for k in model["features"]:
        out[k] = model["weights"][k] * f[k]   # fitted on f / scale, predicting return / scale
    return out


def model_forecast(f, model=MODEL):
    return sum(model_contributions(f, model).values())


def band_probabilities(mu, sd):
    sd = max(sd, 0.05)
    up = 1 - _phi((FLAT_BAND - mu) / sd)
    down = _phi((-FLAT_BAND - mu) / sd)
    return {"up": up, "down": down, "flat": max(0.0, 1 - up - down)}


FEATURE_NAMES = {"base": "long-run market drift", "r1": "yesterday's move", "m5": "5-day average move",
                 "m20": "20-day average move", "m60": "60-day average move", "m250": "1-year average move",
                 "trend": "20-day trend line", "spy_r1": "S&P 500 yesterday", "spy_m5": "S&P 500 last 5 days"}


def analyze(closes, bench=None, z_call=None):
    """Everything Clayton knows about one price series (and optionally SPY's closes to the same day).

    z_call overrides the model file's call threshold (the lessons memory re-tunes it on his live record)."""
    z_call = Z_CALL if z_call is None else z_call
    closes = [float(c) for c in closes]
    last = closes[-1]
    if len(closes) < 3:
        f = model_features(closes + [last] * (3 - len(closes)), bench)
    else:
        f = model_features(closes, bench)
    enough = len(closes) > YEAR
    vol = model_volatility(f) if len(closes) > 20 else (f["sd60"] or 1.0)
    vol = max(vol, 0.05)
    contrib = model_contributions(f) if len(closes) > 20 else {}
    mu = sum(contrib.values())
    z = mu / vol
    call = enough and abs(z) >= z_call
    probs = band_probabilities(mu, vol)
    if mu == 0:
        direction = "flat"
    else:
        direction = max(probs, key=probs.get)
        if (direction == "up" and mu <= 0) or (direction == "down" and mu >= 0):
            direction = "flat"
    if call and direction == "flat":
        direction = "up" if mu > 0 else "down"   # a call names a side even when "flat" is the likeliest band
    sma5, sma20 = _mean(closes[-5:]), _mean(closes[-20:])
    slope, t = trend(closes)
    rec = MODEL["holdout"]

    def price(x):
        return round(last * (1 + x / 100), 2)

    return {
        "days": len(closes), "last_usd": last, "volatility_pct": round(vol, 3),
        "signals_pct": {k: round(v, 3) for k, v in contrib.items()},
        "z": round(z, 3), "call": call, "enough_history": enough,
        "trend_slope_pct": round(slope, 3), "trend_t": round(t, 2),
        "sma5_usd": round(sma5, 2), "sma20_usd": round(sma20, 2),
        "above_sma20_pct": round((last / sma20 - 1) * 100, 2) if sma20 else 0.0,
        "return_5d_pct": round((last / closes[-6] - 1) * 100, 2) if len(closes) > 5 else None,
        "return_20d_pct": round((last / closes[-21] - 1) * 100, 2) if len(closes) > 20 else None,
        "return_1y_pct": round((last / closes[-YEAR - 1] - 1) * 100, 2) if enough else None,
        "range50_usd": [price(mu - 0.674 * vol), price(mu + 0.674 * vol)],
        "range80_usd": [price(mu - 1.2816 * vol), price(mu + 1.2816 * vol)],
        # the model's walk-forward record on the holdout year (same shape version 1 used for its own test)
        "backtest": {"days": rec["stock_days"], "mae_model_pct": rec["mae_pct"], "mae_baseline_pct": rec["no_change_mae_pct"],
                     "improvement": rec["vs_no_change_pct"] / 100, "hit_rate": rec["call_hit_rate"]},
        "trust": 1.0 if call else 0.0, "expected_return_pct": round(mu, 3),
        "probabilities": {k: round(v, 3) for k, v in probs.items()}, "direction": direction,
        "model_version": MODEL["version"], "z_call": z_call,
    }


def _pct(x):
    return f"{x:+.2f}%"


def _usd(r):
    return f"${r[0]:g} to ${r[1]:g}"


def prediction_from(stats, ctx):
    """A PREDICTION_SCHEMA reply from analyze() output."""
    mu = round(stats["expected_return_pct"], 2)
    direction = stats["direction"]
    if direction == "up" and mu <= 0 or direction == "down" and mu >= 0:
        direction = "flat"
    p = round(stats["probabilities"][direction], 2)
    bt, sig, vol = stats["backtest"], stats["signals_pct"], stats["volatility_pct"]
    action = "abstain"
    if stats["call"] and direction != "flat":
        action = "buy" if direction == "up" else "sell"
    bench = ctx.get("benchmark_expected_return_pct", 0.0)
    last = stats["last_usd"]

    supporting, contradicting = [], []
    for name, v in sorted(sig.items(), key=lambda kv: -abs(kv[1])):
        if abs(v) < 0.005:
            continue
        line = f"{FEATURE_NAMES.get(name, name).capitalize()} adds {_pct(v)}."
        (supporting if (v > 0) == (mu > 0) and mu != 0 else contradicting).append(line)
    supporting.append(f"Likely range for the next close: 50% {_usd(stats['range50_usd'])}, "
                      f"80% {_usd(stats['range80_usd'])}.")
    supporting.append(f"Method tested on a later year it never saw ({bt['days']} stock-days): average miss "
                      f"{bt['mae_model_pct']:.2f}% vs {bt['mae_baseline_pct']:.2f}% for no change; its buy/sell "
                      f"calls were right {bt['hit_rate'] * 100:.0f}% of the time.")
    if not stats["enough_history"]:
        contradicting.append(f"Only {stats['days']} closes: a call needs a year ({YEAR + 1}), so this is a lean, not a call.")
    elif not stats["call"]:
        contradicting.append(f"Expected move is {abs(stats['z']):.3f} volatilities, under the {stats.get('z_call', Z_CALL):g} needed to call "
                             "a side, so Clayton abstains.")
    contradicting.append(f"Daily volatility is {vol:.2f}%, so a one-day move of that size is ordinary noise.")
    if stats["return_20d_pct"] is not None:
        supporting.append(f"Price {stats['above_sma20_pct']:+.2f}% vs its 20-day average; "
                          f"{stats['return_20d_pct']:+.2f}% over 20 days, {stats['return_5d_pct']:+.2f}% over 5"
                          + (f", {stats['return_1y_pct']:+.2f}% over a year." if stats["return_1y_pct"] is not None else "."))

    return {
        "ticker": ctx["ticker"], "horizon": ctx["horizon"], "direction": direction,
        # Price target = the last close. On 4 years of closes (holdout 26k stock-days) no fitted target beat
        # "no change" (1.709% vs 1.709% average miss), and the small up-drift tilt only adds error in down weeks.
        # expected_return_pct still carries the model's lean, which drives the direction and the call.
        "forecast_usd": round(last, 2), "expected_return_pct": mu, "probability": p,
        "expected_excess_return_pct": round(mu - bench, 2),
        "supporting_evidence": supporting[:8] or ["No signal stands out from the noise."],
        "contradicting_evidence": contradicting[:8],
        "assumptions": ["Tomorrow's return comes from the same distribution as recent daily returns.",
                        "News and research are not used; only prices."],
        "invalidation_conditions": [f"A close outside {_usd(stats['range80_usd'])} (the 80% range) would show the "
                                    "volatility estimate is too low.",
                                    "The trend line breaks: price closes back through its 20-day average."],
        "action": action,
        "summary": (f"{ctx['ticker']} leans {_pct(mu)} ({direction}, p={p:.2f}), target ${round(last, 2):g} (no change), 50% range "
                    f"{_usd(stats['range50_usd'])}; vol {vol:.2f}%/day; "
                    + (f"{action} ({abs(stats['z']):.3f} vols)." if action != "abstain"
                       else f"abstain ({abs(stats['z']):.3f} vols, needs {stats.get('z_call', Z_CALL):g})."))[:300],
    }


def vote_from(stats, ctx):
    """Vote for the other call most plausible under Clayton's own distribution of tomorrow's return."""
    mu, sd = stats["expected_return_pct"], max(stats["volatility_pct"], 0.05)

    def judge(p):
        z = (p["expected_return_pct"] - mu) / sd
        supported = band_probabilities(mu, sd)[p["direction"]]
        overclaim = max(0.0, p["probability"] - supported)
        return -abs(z) - 2 * overclaim, z, supported

    name, best = max(ctx["candidates"].items(), key=lambda kv: judge(kv[1])[0])
    _, z, supported = judge(best)
    return {"candidate": name,
            "reason": (f"{name}'s {best['direction']} {best['expected_return_pct']:+.2f}% is {abs(z):.1f} standard "
                       f"deviations from my {mu:+.2f}% (vol {sd:.2f}%/day), and the price data support "
                       f"{supported:.0%} for that direction against the {best['probability']:.0%} claimed.")[:600]}


def review_from(stats, ctx):
    """Grade the call by how surprising the outcome was under Clayton's distribution."""
    p, o = ctx["prediction"], ctx["outcome"]
    sd = max(stats["volatility_pct"], 0.05) if stats else 1.0
    z = (o["return_pct"] - p["expected_return_pct"]) / sd
    right = o["direction_correct"]
    shrunk = stats is not None and not stats["call"]
    if right:
        category = "lucky_outcome" if shrunk or abs(z) > 2 else "sound_reasoning"
    elif p["probability"] >= 0.7:
        category = "overconfidence"
    elif abs(z) <= 2:
        category = "normal_uncertainty"
    else:
        category = "undetermined"
    return {
        "category": category,
        "assumptions_held": [p["assumptions"][0]] if abs(z) <= 2 else [],
        "assumptions_failed": [] if abs(z) <= 2 else [p["assumptions"][0]],
        "what_was_missed": "" if abs(z) <= 2 else
        f"The move was {z:+.1f} standard deviations from the forecast; prices alone did not foresee it.",
        "confidence_justified": abs(z) <= 2 and p["probability"] <= 0.65,
        "improvement_hypothesis": (f"Outcome was {z:+.1f} sd from the forecast. If the fitted model carries skill, "
                                   "its average miss will stay at or below the no-change baseline and its calls "
                                   "will be right more than half the time over the next 20 cases.")[:600],
        "proposed_experiment": ("Re-run the Clayton tuning workflow monthly; if the newest months' calls fall "
                                "under 50% right, raise the call threshold or refit the model."),
        "diagnosis_confidence": 0.6 if abs(z) <= 2 else 0.3,
    }


def closes_for(ctx):
    return ctx.get("price_history_usd") or ctx["prior_closes_usd"]


def bench_for(ctx):
    return ctx.get("benchmark_history_usd")


def forecast(public_case, z_call=None):
    """Clayton's prediction for a public case (no outcome), as a PREDICTION_SCHEMA dict. Free.

    Uses public_case["price_history_usd"] when present, else prior_closes_usd, and
    public_case["benchmark_history_usd"] (SPY closes) when present.
    """
    return prediction_from(analyze(closes_for(public_case), bench_for(public_case), z_call=z_call), public_case)


def stats_note(stats):
    s, p = stats["signals_pct"], stats["probabilities"]
    parts = ", ".join(f"{k} {v:+.2f}%" for k, v in s.items() if abs(v) >= 0.005) or "none"
    verdict = (f"call {'buy' if stats['expected_return_pct'] > 0 else 'sell'}" if stats["call"] else
               "abstain" + ("" if stats["enough_history"] else f" (needs {YEAR + 1} closes)"))
    return (f"Numbers ({stats['days']} closes, model v{stats['model_version']}): vol {stats['volatility_pct']:.2f}%/day; "
            f"inputs {parts} -> expected {stats['expected_return_pct']:+.2f}% ({abs(stats['z']):.3f} vols, "
            f"call needs {stats.get('z_call', Z_CALL):g}): {verdict}. 50% range ${stats['range50_usd'][0]:g}-${stats['range50_usd'][1]:g}, "
            f"80% ${stats['range80_usd'][0]:g}-${stats['range80_usd'][1]:g}; "
            f"P(up/flat/down) {p['up']:.2f}/{p['flat']:.2f}/{p['down']:.2f}; 20-day trend "
            f"{stats['trend_slope_pct']:+.2f}%/day (t={stats['trend_t']:.1f}).")


class ClaytonStatsProvider(ModelProvider):
    """Free. Answers Clayton's predict, vote and review requests from price statistics.

    emit: the towers sender; each prediction is preceded by a note with the numbers.
    explainer: optional (paid) object with explain(stats, ticker) -> str or None.
    """
    name = "stats"

    def __init__(self, emit=None, explainer=None):
        self.emit, self.explainer = emit, explainer
        self.stats = {}  # ticker -> analyze() output from the latest prediction
        self.calls = []

    def _note(self, agent, ticker, text):
        if self.emit:
            self.emit({"type": "note", "agent": agent, "kind": "thought", "symbol": ticker, "text": text[:1500]})

    def generate(self, request):
        ctx = request.context
        self.calls.append((request.agent, request.task))
        if request.task == "predict":
            stats = analyze(closes_for(ctx), bench_for(ctx))
            self.stats[ctx["ticker"]] = stats
            self._note(request.agent, ctx["ticker"], stats_note(stats))
            if self.explainer:
                text = self.explainer.explain(stats, ctx["ticker"])
                if text:
                    self._note(request.agent, ctx["ticker"], f"In plain words: {text}")
            return json.dumps(prediction_from(stats, ctx))
        if request.task == "vote":
            stats = self.stats.get(ctx["own"]["ticker"]) or analyze([ctx["own"]["forecast_usd"]] * 2)
            return json.dumps(vote_from(stats, ctx))
        if request.task == "review":
            return json.dumps(review_from(self.stats.get(ctx["prediction"]["ticker"]), ctx))
        raise ValueError(f"unknown task {request.task!r}")


# ---------------------------------------------------------------- optional plain-language explainer (paid, tiny)

EXPLAIN_MODEL = "claude-haiku-5-5"   # cheapest current Claude model: $0.10 / $0.50 per million tokens


class ClaudeExplainer:
    """Turns Clayton's numbers into 2-3 plain sentences with a cheap Claude model.

    Off unless constructed with allow_spend=True. It never changes the forecast;
    it only adds a note to Clayton's tower. Costs are logged to the same spend
    log and caps as Patrick (runs/claude_spend.jsonl). A failed call is skipped,
    so the round always finishes.
    """

    def __init__(self, cap, api_key=None, model=None, allow_spend=False, client=None, max_tokens=1200):
        import os
        self.api_key = (api_key or os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        self.model = model or EXPLAIN_MODEL
        self.cap, self.allow_spend, self.max_tokens = cap, allow_spend, max_tokens
        self._client = client
        self.calls = []
        self.errors = []

    @property
    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.api_key, max_retries=2, timeout=120)
        return self._client

    def worst_case(self, prompt_chars):
        from .claude_provider import price
        tin, tout = price(self.model)
        return (prompt_chars / 3 + 500) * tin / 1e6 + self.max_tokens * tout / 1e6

    def explain(self, stats, ticker):
        from .claude_provider import SpendCapError, estimate_cost
        if not self.allow_spend:
            return None
        if not self.api_key and self._client is None:
            self.errors.append("ANTHROPIC_API_KEY is not set")
            return None
        system = ("You explain a statistical stock forecast to a beginner in 2 or 3 short, plain sentences. "
                  "Use only the numbers given; do not add facts, predictions or advice. Say how sure the numbers "
                  "are, and whether the method beat the no-change baseline.")
        prompt = f"Ticker {ticker}. Clayton's numbers:\n{json.dumps(stats, indent=1)}"
        try:
            self.cap.check(self.worst_case(len(system) + len(prompt)))
            response = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens, system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": "low"},
            )
        except SpendCapError as e:
            self.errors.append(str(e))
            return None
        except Exception as e:  # noqa: BLE001 - an explanation is optional; the round goes on without it
            self.errors.append(f"{type(e).__name__}: {str(e)[:200]}")
            return None
        u = response.usage
        usage = {k: getattr(u, k, None) for k in
                 ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        served = getattr(response, "model", None) or self.model
        cost = estimate_cost(served, usage)
        self.cap.record(cost, agent="Clayton", task="explain", model=served,
                        input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"])
        self.calls.append({"model": served, "cost_usd": round(cost, 6), "stop_reason": response.stop_reason})
        if response.stop_reason != "end_turn":
            return None
        text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")
        return text.strip()[:1200] or None
