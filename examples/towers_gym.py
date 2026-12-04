"""Show a Gymnasium trading environment's trades on the Agent Towers app.

Works with anything that trains on a Gymnasium env: Stable-Baselines3, FinRL,
RLlib, CleanRL, or your own loop. Wrap the env and train as usual:

    from towers_gym import TowersWrapper, finrl_positions
    env = TowersWrapper(StockTradingEnv(df=train, **env_kwargs),
                        agent="PPO run 1", positions=finrl_positions)

Stable-Baselines3 with several envs: wrap each one before vectorizing, e.g.
    make_vec_env(lambda: TowersWrapper(make_env(), agent="PPO"), n_envs=4)
(the towers then combine all copies under one name; use different names to split them).

How it sees trades: after every step it compares the env's holdings with the
step before. A change in shares counts as a buy or sell at the price from
before the step (when the env executed it). Positions still open when an
episode ends are closed at the last price. Transaction costs are not included.

positions: a function env -> {symbol: (shares, price)}. Use finrl_positions for
FinRL's stock envs, or write one for your env (a few lines; see simple_positions).
"""
import uuid

import gymnasium as gym

from towers_tracking import PositionTracker


def finrl_positions(env):
    """FinRL StockTradingEnv: state = [cash, prices x n, shares x n, indicators...]."""
    e = env.unwrapped
    n = e.stock_dim
    symbols = getattr(e, "_towers_symbols", None)
    if symbols is None:
        try:
            symbols = list(e.df.tic.unique())
        except Exception:
            symbols = [f"stock{i}" for i in range(n)]
        e._towers_symbols = symbols
    s = e.state
    return {symbols[i]: (float(s[1 + n + i]), float(s[1 + i])) for i in range(n)}


def simple_positions(env):
    """Example for a custom env that keeps env.shares and env.prices as {symbol: value} dicts."""
    e = env.unwrapped
    return {sym: (e.shares[sym], e.prices[sym]) for sym in e.shares}


class TowersWrapper(gym.Wrapper):
    def __init__(self, env, agent, positions=finrl_positions, every_n_episodes=1, tracker=None):
        """every_n_episodes: show only every Nth episode, to keep long trainings light."""
        super().__init__(env)
        self.agent = str(agent)
        self.positions = positions
        self.every = max(1, int(every_n_episodes))
        self.tracker = tracker or PositionTracker()
        self.uid = uuid.uuid4().hex[:6]  # keeps trade ids unique across env copies and runs
        self.episode = -1
        self.t = 0
        self._last = None

    def _showing(self):
        return self.episode % self.every == 0

    def reset(self, **kwargs):
        if self._last is not None and self._showing():
            self.tracker.close_all(self.agent, {s: p for s, (_, p) in self._last.items()})
        obs, info = self.env.reset(**kwargs)
        self.episode += 1
        self.t = 0
        self._last = self.positions(self.env) if self._showing() else None
        return obs, info

    def step(self, action):
        before = self._last
        obs, reward, terminated, truncated, info = self.env.step(action)
        self.t += 1
        if before is not None:
            after = self.positions(self.env)
            for sym, (shares, _) in after.items():
                prev_shares, prev_price = before.get(sym, (0.0, 0.0))
                delta = shares - prev_shares
                if abs(delta) > 1e-9:
                    oid = f"{self.uid}-ep{self.episode}-t{self.t}-{sym}"
                    self.tracker.fill(self.agent, sym, oid, "buy" if delta > 0 else "sell", abs(delta), prev_price)
            self._last = after
            if terminated or truncated:
                self.tracker.close_all(self.agent, {s: p for s, (_, p) in after.items()})
                self._last = None
        return obs, reward, terminated, truncated, info
