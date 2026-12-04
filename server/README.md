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

The page is laid out for the team: Cameron and Dillon (research), Patrick, Matthew and Clayton (predict and vote) and Taylor (the big tower that places trades). Research and predictions light blue and amber windows and send signals between rooftops; Taylor's trades light white, then green or red. Click a trade to see why it was placed, which research prompted it, how each predictor called it and voted, and how much it made or lost. The event format is on the page and in `src/events.js`.

## Send trades to it

Same events as the desktop app. With the Python client (`research()`, `prediction()`, `trade_opened(..., reason=, research=, predictions=, winner=)`, `trade_closed(..., feedback=)`), set two environment variables before starting your agents:

```
TOWERS_URL=http://127.0.0.1:7777/events,https://YOUR-SERVER/events   # desktop app and server
TOWERS_KEY=your-WRITE_KEY
```

The framework plug-ins and Alpaca bridge use the same client, so they send to the server too.
From anything else, POST JSON to `/events` with the header `Authorization: Bearer YOUR_WRITE_KEY`.
`POST /clear` (with the same header) empties every viewer's towers, e.g. before a new training run.

## Put it online (Render, free plan)

1. Put this project in a GitHub repository.
2. On render.com, choose **New > Blueprint** and pick the repository. It reads `render.yaml`, creates the service and generates a `WRITE_KEY` (find it under the service's **Environment** tab). Set `VIEW_KEY` there too if you want a private link.
3. Your link is `https://<service-name>.onrender.com/`.

Free Render services go to sleep after about 15 minutes without traffic and take up to a minute to wake on the next request. Sleeping or redeploying wipes the towers, since trades are only kept in memory. A paid instance stays awake.

Any other host that runs Node or Docker works too (`server/Dockerfile`). Use HTTPS so the write key is not sent in the clear.

## Limits

Keeps the latest 400 trades per agent and up to 100 agents, so a viewer who joins late sees the current towers; win/loss counts cover those trades. Up to 200 viewers at once.
