"""Clayton as plain Python statistics: no model needed, so his runs are free.

Clayton forecasts the next close from price history alone:

    returns     daily % changes (log returns)
    drift       the average daily return, shrunk toward zero because averages of
                noisy returns are unreliable
    momentum    the average of the last 5 daily returns, cut to a quarter (short averages are noisier)
    regression  a least-squares trend line through the last 20 log prices, kept
                only in proportion to how clearly it stands out from the noise
    volatility  the standard deviation of daily returns, which sets how sure he can be

The three signals are averaged into one expected return. Before trusting it,
Clayton replays the same method over his own history (walk-forward: each day is
forecast using only the days before it) and compares it with the no-change
baseline that always predicts 0%. If his method has not beaten that baseline,
he shrinks his forecast to it and abstains. His probability is what a normal
distribution with his expected return and the measured volatility gives for the
chosen direction band, so it is honest about noise and rarely far above 50%.

ClaytonStatsProvider answers predict, vote and review requests with these
numbers, through the same interface (and the same validation) as a model.
An optional explainer (see ClaudeExplainer) can add a short plain-language note
to his tower; it is off by default and is the only part that costs anything.
"""
import json
import math

from .providers import ModelProvider

FLAT_BAND = 0.25          # % move counted as "flat"; the same band round.score() uses
TREND_WINDOW = 20         # days in the regression line
MOMENTUM_WINDOW = 5       # days in the momentum average
SHRINK_DAYS = 60          # a mean of n returns is trusted n / (n + SHRINK_DAYS)
MOMENTUM_WEIGHT = 0.25    # the 5-day average is kept at a quarter of its size
MIN_BACKTEST = 10         # fewest replayed days before the method can be trusted at all
MIN_HISTORY = TREND_WINDOW + 1
TRADE_PROBABILITY = 0.55  # below this, abstain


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


def signals(closes):
    """The three forecasts of tomorrow's % return, each already shrunk for noise."""
    r = daily_returns(closes)
    n = len(r)
    drift = _mean(r) * n / (n + SHRINK_DAYS) if n else 0.0
    recent = r[-MOMENTUM_WINDOW:]
    momentum = _mean(recent) * MOMENTUM_WEIGHT
    slope, t = trend(closes)
    regression = slope * t * t / (t * t + 4)  # a slope with |t| = 2 keeps half its weight
    return {"drift": drift, "momentum": momentum, "regression": regression}


def raw_forecast(closes):
    return _mean(list(signals(closes).values()))


def backtest(closes, min_history=MIN_HISTORY):
    """Walk-forward: forecast each day from the days before it; compare with always predicting 0%."""
    r = daily_returns(closes)
    errs_model, errs_base, hits = [], [], 0
    for i in range(min_history, len(closes)):
        f = raw_forecast(closes[:i])
        actual = r[i - 1]
        errs_model.append(abs(actual - f))
        errs_base.append(abs(actual))
        hits += (f > 0) == (actual > 0)
    days = len(errs_model)
    mae_model, mae_base = _mean(errs_model), _mean(errs_base)
    improvement = (mae_base - mae_model) / mae_base if days and mae_base > 0 else 0.0
    return {"days": days, "mae_model_pct": round(mae_model, 3), "mae_baseline_pct": round(mae_base, 3),
            "improvement": round(improvement, 4), "hit_rate": round(hits / days, 3) if days else None}


def trust(bt):
    """0 (use the no-change baseline) to 1 (use the method in full). 5% lower error earns full trust."""
    if bt["days"] < MIN_BACKTEST:
        return 0.0
    return max(0.0, min(1.0, bt["improvement"] / 0.05))


def band_probabilities(mu, sd):
    sd = max(sd, 0.05)
    up = 1 - _phi((FLAT_BAND - mu) / sd)
    down = _phi((-FLAT_BAND - mu) / sd)
    return {"up": up, "down": down, "flat": max(0.0, 1 - up - down)}


def analyze(closes):
    """Everything Clayton knows about one price series."""
    closes = [float(c) for c in closes]
    r = daily_returns(closes)
    sd = _sd(r)
    sig = signals(closes)
    raw = _mean(list(sig.values()))
    bt = backtest(closes)
    w = trust(bt)
    mu = raw * w
    probs = band_probabilities(mu, sd if sd > 0 else 1.0)
    if mu == 0:
        direction = "flat"
    else:
        direction = max(probs, key=probs.get)
        if (direction == "up" and mu <= 0) or (direction == "down" and mu >= 0):
            direction = "flat"
    sma5 = _mean(closes[-5:])
    sma20 = _mean(closes[-20:])
    slope, t = trend(closes)
    return {
        "days": len(closes), "last_usd": closes[-1], "volatility_pct": round(sd, 3),
        "signals_pct": {k: round(v, 3) for k, v in sig.items()}, "raw_forecast_pct": round(raw, 3),
        "trend_slope_pct": round(slope, 3), "trend_t": round(t, 2),
        "sma5_usd": round(sma5, 2), "sma20_usd": round(sma20, 2),
        "above_sma20_pct": round((closes[-1] / sma20 - 1) * 100, 2) if sma20 else 0.0,
        "return_5d_pct": round((closes[-1] / closes[-6] - 1) * 100, 2) if len(closes) > 5 else None,
        "return_20d_pct": round((closes[-1] / closes[-21] - 1) * 100, 2) if len(closes) > 20 else None,
        "backtest": bt, "trust": round(w, 2), "expected_return_pct": round(mu, 3),
        "probabilities": {k: round(v, 3) for k, v in probs.items()}, "direction": direction,
    }


def _pct(x):
    return f"{x:+.2f}%"


def prediction_from(stats, ctx):
    """A PREDICTION_SCHEMA reply from analyze() output."""
    mu = round(stats["expected_return_pct"], 2)
    direction = stats["direction"]
    if direction == "up" and mu <= 0 or direction == "down" and mu >= 0:
        direction = "flat"
    p = round(stats["probabilities"][direction], 2)
    bt, sig, vol = stats["backtest"], stats["signals_pct"], stats["volatility_pct"]
    beats = bt["days"] >= MIN_BACKTEST and bt["improvement"] > 0
    action = "abstain"
    if direction != "flat" and p >= TRADE_PROBABILITY and beats:
        action = "buy" if direction == "up" else "sell"
    bench = ctx.get("benchmark_expected_return_pct", 0.0)
    last = stats["last_usd"]

    supporting, contradicting = [], []
    for name, v in sig.items():
        line = f"{name.capitalize()} signal {_pct(v)} a day."
        (supporting if (v > 0) == (mu > 0) and mu != 0 else contradicting).append(line)
    if bt["days"]:
        supporting.append(f"Walk-forward test over {bt['days']} days: average miss {bt['mae_model_pct']:.2f}% "
                          f"vs {bt['mae_baseline_pct']:.2f}% for the no-change baseline "
                          f"({bt['improvement'] * 100:+.1f}%), right direction {bt['hit_rate'] * 100:.0f}% of days.")
    else:
        contradicting.append(f"Only {stats['days']} closes: too few to test the method against the baseline.")
    if not beats and bt["days"]:
        contradicting.append("The method has not beaten the no-change baseline, so the forecast is shrunk to it.")
    contradicting.append(f"Daily volatility is {vol:.2f}%, so a one-day move of that size is ordinary noise.")
    if stats["return_20d_pct"] is not None:
        supporting.append(f"Price {stats['above_sma20_pct']:+.2f}% vs its 20-day average; "
                          f"{stats['return_20d_pct']:+.2f}% over 20 days, {stats['return_5d_pct']:+.2f}% over 5.")

    return {
        "ticker": ctx["ticker"], "horizon": ctx["horizon"], "direction": direction,
        "forecast_usd": round(last * (1 + mu / 100), 2), "expected_return_pct": mu, "probability": p,
        "expected_excess_return_pct": round(mu - bench, 2),
        "supporting_evidence": supporting[:8] or ["No signal stands out from the noise."],
        "contradicting_evidence": contradicting[:8],
        "assumptions": ["Tomorrow's return comes from the same distribution as recent daily returns.",
                        "News and research are not used; only prices."],
        "invalidation_conditions": [f"A move beyond {2 * vol:.1f}% (two standard deviations) would show the "
                                    "volatility estimate is too low.",
                                    "The trend line breaks: price closes back through its 20-day average."],
        "action": action,
        "summary": (f"{ctx['ticker']} {_pct(mu)} expected ({direction}, p={p:.2f}); vol {vol:.2f}%/day; "
                    f"method trust {stats['trust']:.0%} after {bt['days']} test days."
                    if stats["trust"] > 0 else
                    f"{ctx['ticker']}: prices show no edge over the no-change baseline "
                    f"({bt['days']} test days), so ~0% expected; vol {vol:.2f}%/day. Abstain.")[:300],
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
    shrunk = stats is not None and stats["trust"] == 0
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
        "improvement_hypothesis": (f"Outcome was {z:+.1f} sd from the forecast. If the momentum and trend signals "
                                   "carry skill, their walk-forward error will stay below the no-change baseline "
                                   "on the next 20 cases.")[:600],
        "proposed_experiment": ("Track Clayton's error against the no-change baseline over the next 20 rounds; if he "
                                "does not beat it, drop the signal with the weakest backtest."),
        "diagnosis_confidence": 0.6 if abs(z) <= 2 else 0.3,
    }


def closes_for(ctx):
    return ctx.get("price_history_usd") or ctx["prior_closes_usd"]


def forecast(public_case):
    """Clayton's prediction for a public case (no outcome), as a PREDICTION_SCHEMA dict. Free.

    Uses public_case["price_history_usd"] when present, else prior_closes_usd.
    """
    return prediction_from(analyze(closes_for(public_case)), public_case)


def stats_note(stats):
    bt, s = stats["backtest"], stats["signals_pct"]
    test = (f"walk-forward {bt['days']} days: miss {bt['mae_model_pct']:.2f}% vs baseline "
            f"{bt['mae_baseline_pct']:.2f}% ({bt['improvement'] * 100:+.1f}%), direction right "
            f"{bt['hit_rate'] * 100:.0f}%" if bt["days"] else "too little history to test")
    p = stats["probabilities"]
    return (f"Numbers ({stats['days']} closes): vol {stats['volatility_pct']:.2f}%/day; drift {s['drift']:+.2f}%, "
            f"momentum {s['momentum']:+.2f}%, trend {s['regression']:+.2f}% (slope {stats['trend_slope_pct']:+.2f}%/day, "
            f"t={stats['trend_t']:.1f}); 5/20-day avg ${stats['sma5_usd']:g}/${stats['sma20_usd']:g}; {test}; "
            f"trust {stats['trust']:.0%} -> expected {stats['expected_return_pct']:+.2f}%; "
            f"P(up/flat/down) {p['up']:.2f}/{p['flat']:.2f}/{p['down']:.2f}.")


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
            stats = analyze(closes_for(ctx))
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
