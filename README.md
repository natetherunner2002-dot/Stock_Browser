# Agent Towers

A desktop app that shows each trading AI agent as its own tower. Every trade adds a light:

- **White (pulsing)**: the agent is attempting the trade
- **Green**: the trade made money
- **Red**: the trade lost money

Each tower's base shows wins, losses, open trades, win rate and total P&L. Hover a light to see its symbol, side and P&L.

## Run it

Needs [Node.js](https://nodejs.org) 18 or newer.

```
cd agent-towers
npm install
npm start
```

Click **Start demo** to watch five simulated agents trade.

## Send trades from your agents

While the app is open it listens on `http://127.0.0.1:7777/events` (this computer only).
Send one JSON message when a trade starts and another when it closes, using the same `id`:

```json
{"agent": "Agent Alpha", "id": "trade-123", "status": "open", "symbol": "AAPL", "side": "BUY"}
{"agent": "Agent Alpha", "id": "trade-123", "status": "closed", "pnl": 42.10}
```

| Field    | Required | Meaning |
|----------|----------|---------|
| `agent`  | yes | Agent name. A new name creates a new tower. |
| `id`     | yes | Trade id, unique per agent. The closing message must reuse it. |
| `status` | no  | `open` (white), `win` (green), `loss` (red), `canceled` (removes the light, for orders that never went through), or `closed` (green if `pnl` >= 0, red if below). Defaults to `open`, or `closed` when `pnl` is given. |
| `pnl`    | for `closed` | Profit or loss in dollars. |
| `symbol`, `side` | no | Shown in the hover text. |

The body can be one object, a JSON array, or JSON lines (one object per line) for batches.

### Python

Copy `examples/towers_client.py` next to your agent code:

```python
from towers_client import trade_opened, trade_closed

trade_opened("Agent Alpha", order_id, symbol="AAPL", side="BUY")
# ... later, when the position closes
trade_closed("Agent Alpha", order_id, pnl=realized_pnl)
```

It uses only the standard library. Calls never slow your agent down: events are queued and sent in batches from a background thread, and if the app is closed they are dropped quietly so training keeps running.
Run `python examples/towers_client.py` to send 20 test trades.

### Frameworks

Copy the `examples` folder's `.py` files next to your code (they import each other).

**Gymnasium, Stable-Baselines3, FinRL, RLlib** (`towers_gym.py`): wrap your trading env and train as usual.

```python
from towers_gym import TowersWrapper, finrl_positions

env = TowersWrapper(StockTradingEnv(df=train, **env_kwargs), agent="PPO run 1",
                    positions=finrl_positions, every_n_episodes=1)
model = PPO("MlpPolicy", env).learn(100_000)
```

After each step the wrapper compares the env's share holdings with the step before; a change counts as a buy or sell at the pre-step price. Positions still open at the end of an episode are closed at the last price. `finrl_positions` reads FinRL's stock envs; for your own env, pass a function that returns `{symbol: (shares, price)}` (see `simple_positions`). Raise `every_n_episodes` to show only some episodes in long runs. Transaction costs are not included in the tower's P&L.

**Backtrader** (`towers_backtrader.py`):

```python
from towers_backtrader import TowersAnalyzer
cerebro.addanalyzer(TowersAnalyzer, agent="My strategy", delay=0.05)  # delay slows the replay so you can watch
```

Each Backtrader trade is one light, using Backtrader's profit after commission.

### Alpaca

`examples/alpaca_bridge.py` watches your Alpaca account's order updates and lights the towers for you, so your agents only need to tag their orders.

1. `pip install alpaca-py` and set `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` (paper keys from alpaca.markets).
2. In each agent, start every `client_order_id` with the agent's name and a dash, for example `client_order_id=f"alpha-{uuid.uuid4().hex[:12]}"`. Agent names can't contain a dash.
3. With the app open, run `python examples/alpaca_bridge.py` (add `--live` for a live account; paper is the default).

One light is one position in one symbol, from the opening order until the agent is back to zero shares. It turns green or red by the realized profit or loss. Alpaca holds one combined position per symbol for the whole account, so if two agents trade the same symbol at once, the account's real position and the towers can differ; giving each agent its own paper account avoids that.

### Anything else

```
curl -X POST http://127.0.0.1:7777/events -d '{"agent":"Test","id":"1","status":"open"}'
```

`npm run demo-feed` sends simulated trades over HTTP to test the real input path.

## Share it live

`server/` is a small server your agents can also send to, so a friend can watch the towers live in a browser from a link. See [server/README.md](server/README.md) for running it and putting it online for free.

`web/` holds the browser page (built by `node web/build.js` from `web/template.html` and `src/events.js`). It is laid out for the research, prediction and trading team and shows why each trade was placed.

## Settings

- `TOWERS_PORT=8888 npm start` changes the port (also change `TOWERS_URL` in the Python client).
- Each tower keeps its newest 400 lights.
