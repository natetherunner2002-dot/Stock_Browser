# Agent Towers live server

Lets anyone with the link watch your agents' towers live in a browser. Your agents send trades to the server; viewers open the server's page.

```
agents ──POST /events (write key)──▶ server ──live stream──▶ browsers (link, optional view key)
```

No dependencies: Node.js 18 or newer.

## Run it

```
cd server
WRITE_KEY=pick-a-long-random-secret VIEW_KEY=optional-link-password node server.js
```

- `WRITE_KEY` (required, 16+ characters): agents must send it, so nobody else can post trades.
- `VIEW_KEY` (optional): if set, the viewing link must end in `?key=VIEW_KEY`. Leave it unset for a link anyone can open.
- `PORT`: defaults to 8080.

Open `http://localhost:8080/` (plus `?key=...` if you set `VIEW_KEY`).

## What the page shows

The page is laid out for the team: Cameron and Dillon (research), Patrick, Matthew and Clayton (predict and vote) and Taylor (the big tower that places trades). Research and predictions light blue and amber windows and send signals between rooftops; Taylor's trades light white, then green or red. Pick a trade to see how it turned out, who voted yes or no and why, and which research prompted it. A practice trade and the Alpaca paper order that followed it are shown as one trade, and the paper order's result is the one that counts. The event format is on the page and in `src/events.js`.

The strip at the top says whether the agents are still running. On every day the US market opens, the team (not counting Chase, Quinn or Patrick's nightly rating sheet) should post by 10:30 AM New York time and again after the close. The page turns red when the morning posts are missing and shows a yellow warning when only the after-close posts are. Weekends and market holidays are never counted as missed. The rules are in `src/status.js`.

The scoreboard compares the agents' paper profit with the S&P 500. The server reads `scoreboard/latest.json` from the `daily-rounds` branch (saved by the "Paper scoreboard vs SPY" workflow) with the history token below, and sends the page only the profit, the percentages and the share held in the S&P 500 fund. Balances, positions and orders stay behind the paper key.

The agent report reads each agent's graded calls from the `signal-book` branch and the spend logs on `daily-rounds`, `signal-book`, `live-reps` and `chase-watch`. It gives no verdict until the call book marks a track ready.

The page is built: edit `web/template.html`, then run `node web/build.js`. Do not edit `server/public/index.html` directly, because the next build overwrites it.

## Send trades to it

Same events as the desktop app. With the Python client (`research()`, `prediction()`, `trade_opened(..., reason=, research=, predictions=, winner=)`, `trade_closed(..., feedback=)`), set two environment variables before starting your agents:

```
TOWERS_URL=http://127.0.0.1:7777/events,https://YOUR-SERVER/events   # desktop app and server
TOWERS_KEY=your-WRITE_KEY
```

The framework plug-ins and Alpaca bridge use the same client, so they send to the server too.
From anything else, POST JSON to `/events` with the header `Authorization: Bearer YOUR_WRITE_KEY`.

## Ask an agent on the website

Open **Ask an agent**, choose an agent, and send a message. Each agent has a separate
conversation for the current page session. An uppercase ticker or a symbol prefixed with
`$` narrows the activity report when that symbol appears in the agent's records.

Activity reports work with the existing Towers history. For model-written replies, set
these optional environment variables on the web service:

- `TOWERS_CHAT_OPENAI_KEY` and `TOWERS_CHAT_OPENAI_MODEL` for OpenAI replies.
  `TOWERS_CHAT_MATTHEW_MODEL` can override the model for Matthew.
- `TOWERS_CHAT_ANTHROPIC_KEY` and `TOWERS_CHAT_PATRICK_MODEL` for Patrick's Claude replies.
- `TOWERS_CHAT_KEY` for a separate chat passcode, or use the existing
  `TOWERS_OPERATOR_KEY` as the passcode. The passcode needs at least 24 characters.

Set the provider keys on Render, where the chat requests run.
Model calls are limited to 20 per hour per server process and 500 output tokens per call.
Chat uses recent agent records and the last few messages for context. It has no tools for
placing orders, running the council, or updating lessons. It does not require Discord.

## Discord agent reports

For one Discord app that reports in all six agent channels, set `DISCORD_REPORT_BOTS` to a JSON
array with its `applicationId`, `guildId`, and Discord `publicKey`. Reports route by channel name
within that guild. To bind an app to only one agent and channel, also include `agent` and
`channelId`. Set each application's
interactions URL to `https://YOUR-TOWERS-SERVER/discord/reports/APPLICATION_ID`. Install it in
the intended guild, then run `node examples/register_discord_reports.mjs APPLICATION_ID GUILD_ID`
with that application's bot token in the local `DISCORD_REPORT_TOKEN` variable. Tokens are
needed only to register commands. Reports are private replies in the configured agent channel,
use existing tower records, and cannot place orders or read private broker balances.

For conversational reports, run `npm ci` in `server/`, then start `node server/discord-chat.js`
from the repository root with `DISCORD_TAYLOR_BOT_TOKEN` set for that session. This reads the
hosted tower stream and answers mentions such as `@Taylor what are you doing?` in the six agent
channels. For an always-on listener, set that token in Render instead. Run only one listener per
bot. The optional `DISCORD_CHAT_PLAIN_NAMES=true` also supports `Taylor, what are you doing?`
after you enable **Message Content Intent** for the app in Discord. Slash commands work independently.

## Private Alpaca Paper panel

Open **Paper account** in the standalone demo to see labeled sample data without a key. A hosted
instance without private paper configuration shows the same demo panel. Neither sends requests to Alpaca.

Set a distinct, random `PAPER_VIEW_KEY` (24 characters or more) in Render to show the paper panel.
Share the viewing key privately with operators. Enter it inside the panel, which keeps it in browser
memory until locked or closed. The public event stream and dashboard HTML never contain the broker snapshot.

Alpaca credentials stay in GitHub Actions. The `Refresh private Alpaca Paper panel` workflow reads the
paper account using the existing Alpaca and Towers secrets and sends a private snapshot to Render.
Run it manually after deployment or set the repository variable `TOWERS_PAPER_VIEW=true` to enable
periodic refresh. The panel shows the last refresh time and flags stale data. A Render restart clears
the snapshot until the next refresh. The workflow never submits orders.

## Operator run controls

The animation-only demo runs in the browser. Hosted paper controls require a distinct random
`TOWERS_OPERATOR_KEY` of at least 24 characters and a Render-only `TOWERS_GITHUB_TOKEN`. Use a
fine-grained token scoped to this repository with Actions and Variables write access. Give the
operator passcode only to people allowed to spend AI credits or control the paper schedule.

Deploy the three paper workflows to the default branch. Only after a supervised paper round trip,
set the repository variable `TAYLOR_PAPER_VERIFIED=true` to unlock order-enabled controls.
`TAYLOR_PAPER_AUTO` starts or pauses new scheduled entries. When paused, scheduled jobs still
settle prior decisions and manage open orders. A confirmed, on-demand paper test can run during
an open market session even when scheduled entries are paused. It evaluates one candidate and
shares the one-entry-per-day limit with the scheduled runner. Live-market controls stay disabled.
`POST /clear` (with the same header) empties every viewer's towers, e.g. before a new training run.

## Agent logs and keeping history

Every event is kept (the newest 800 per agent), and the page has a log tab per agent showing everything it posted: research with sources and uncertainty, predictions with evidence, assumptions and vote reasons, trades, and notes such as post-trade reviews (`type: "note"`).

A free Render server forgets everything when it sleeps. To keep the history, let the server save it to your GitHub repo:

1. On GitHub, create a fine-grained token (Settings > Developer settings > Fine-grained tokens) with access to **only this repository** and the permission **Contents: Read and write**.
2. In Render, under the service's **Environment**, add `HISTORY_GITHUB_TOKEN` (the token) and `HISTORY_GITHUB_REPO` (e.g. `natetherunner2002-dot/Stock_Browser`).

The server then saves `history.json` on a separate `towers-history` branch (at most once a minute, and when it shuts down) and loads it on start. Saves never touch `main`, so they don't trigger redeploys. `/health` shows whether saving is on.

## Put it online (Render, free plan)

1. Put this project in a GitHub repository.
2. On render.com, choose **New > Blueprint** and pick the repository. It reads `render.yaml`, creates the service and generates a `WRITE_KEY` (find it under the service's **Environment** tab). Set `VIEW_KEY` there too if you want a private link.
3. Your link is `https://<service-name>.onrender.com/`.

Free Render services go to sleep after about 15 minutes without traffic and take up to a minute to wake on the next request. Sleeping or redeploying wipes the towers, since trades are only kept in memory. A paid instance stays awake.

Any other host that runs Node or Docker works too (`server/Dockerfile`). Use HTTPS so the write key is not sent in the clear.

## Limits

Keeps the latest 400 trades per agent and up to 100 agents, so a viewer who joins late sees the current towers; win/loss counts cover those trades. Up to 200 viewers at once.
