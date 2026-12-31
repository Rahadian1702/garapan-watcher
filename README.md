# Garapan Watcher 🎄

A personal agent built for **Fly.io Hack-mas 2026** (26 Dec 2026 – 1 Jan 2027).

It lives on a **Fly Sprite**, watches my GitHub pull requests and issues
through a **Sprites connector** — the GitHub credential stays in the
Sprites gateway and never enters the Sprite — remembers every change on
the Sprite's persistent disk (sleep, wake, it still knows), and serves a
gloriously tacky Christmas-sweater web UI. Yes, we're also coming for the
Ugliest Sweater Award.

**Live demo:** https://garapan-watcher-canj4.sprites.app/
**Code:** https://github.com/Rahadian1702/garapan-watcher

> Garapan Watcher is a personal agent living on a Fly Sprite that watches
> my GitHub PRs/issues through a Sprites connector (the key never enters
> the Sprite), remembers every change on the Sprite's persistent disk,
> and reports a daily digest from a gloriously tacky sweater UI.

## What it does

- Polls authored PRs/issues (plus any repos in `WATCH_REPOS`) via the
  connector gateway; detects new / merged / closed / updated items.
  Optional background auto-poll (`POLL_INTERVAL_SECONDS`, e.g. 21600).
- Keeps a persistent change digest (`state.json` on the Sprite disk),
  grouped by day at `/api/digest` and in the UI.
- Shareable Markdown digest at `/api/digest.md`; checkpoint list at
  `/api/checkpoints`; scoreboard also flags open items with discussion
  ("needs attention").
- One-paragraph agent brief at `/api/brief` (also a card in the UI),
  plus a "For the judges" card explaining the Sprite + connector setup.
- Sweater UI: scoreboard (open/merged/closed, needs-attention, stalest open), blinking lights, falling snow, a marquee, daily digest, timeline, **POLL NOW**,
  **CHECKPOINT** + **RESTORE** (snapshot the state, wipe it, bring it
  back — sleep/wake memory demo).
- Offline tests: `python3 test_app.py` (diff, checkpoint/restore,
  digest, HTML escaping).
- Stdlib-only Python: no installs, no model subscription, no token in env.

## Run on a Sprite

```bash
# inside the Sprite, find the GitHub connector gateway URL:
sprite-env connectors find github
export GITHUB_GATEWAY_URL=http://sprite.internal/v1/gateway/github/<conn_id>
export WATCH_USER=Rahadian1702
python3 app.py   # serves on :8080
```

The connector's access policy is scoped to this Sprite only
(deny-by-default). No `Authorization` header is sent by the app — the
gateway attaches the credential.

## Try the live demo (30 seconds)

1. Open https://garapan-watcher-canj4.sprites.app/ — sweater UI,
   scoreboard, agent brief, daily digest, timeline.
2. Hit **POLL NOW** — it polls GitHub through the connector gateway
   (`via: sprites-connector-gateway`, no token in the Sprite) and only
   reports what changed since the last poll.
3. Hit **CHECKPOINT**, then **RESTORE** — state snapshots to the
   Sprite's persistent disk and comes back; sleep/wake keeps memory.
4. Machine-readable proof: `/healthz` (`connector: true`),
   `/api/brief`, `/api/stats`, `/api/digest.md`, `/api/checkpoints`.

Built during Hack-mas (26–31 Dec 2026), one commit per day, stdlib-only
Python, $0 out of pocket on the welcome credit, no card added.

## Run locally (demo fallback)

Without `GITHUB_GATEWAY_URL` it reads the public GitHub API
unauthenticated, read-only:

```bash
python3 app.py
curl -X POST localhost:8080/api/poll
open http://localhost:8080
```
