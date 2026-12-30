#!/usr/bin/env python3
"""Garapan Watcher — personal agent for Fly.io Hack-mas 2026.

Lives on a Fly Sprite, watches GitHub PRs/issues through a Sprites
connector (the GitHub credential stays in the gateway, never on the
Sprite), remembers everything on the Sprite disk, and serves a
gloriously tacky Christmas-sweater web UI.

Stdlib only: no pip installs, no model subscription, no token in env.

Config (env):
  GITHUB_GATEWAY_URL  Sprites connector gateway base, e.g.
                      http://sprite.internal/v1/gateway/github/<conn_id>
                      (find it inside the Sprite:
                       `sprite-env connectors find github`)
                      If unset, falls back to the public GitHub API
                      (unauthenticated, read-only) for local demo.
  WATCH_REPOS         comma-separated owner/repo list
  WATCH_USER          GitHub user whose authored PRs/issues to watch
  STATE_DIR           where state.json lives (default ./data)
  PORT                web UI port (default 8080)
  POLL_INTERVAL_SECONDS  background auto-poll interval, 0 = off (default 0;
                      on the Sprite use e.g. 21600 = every 6 hours)
"""
import html, json, os, shutil, threading, time, urllib.request, urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GATEWAY = os.environ.get("GITHUB_GATEWAY_URL", "").rstrip("/")
REPOS = [r.strip() for r in os.environ.get("WATCH_REPOS", "").split(",") if r.strip()]
USER = os.environ.get("WATCH_USER", "Rahadian1702")
STATE_DIR = Path(os.environ.get("STATE_DIR", "data"))
STATE_FILE = STATE_DIR / "state.json"
PORT = int(os.environ.get("PORT", "8080"))
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL_SECONDS", "0"))


def gh(path):
    """GET a GitHub API path via the connector gateway if configured."""
    base = GATEWAY or "https://api.github.com"
    req = urllib.request.Request(base + path, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "garapan-watcher/1.0",
    })  # deliberately no Authorization header: gateway attaches it
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"items": {}, "events": [], "last_poll": None, "polls": 0}


def save_state(state):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE_FILE)


def fetch_items():
    """Authored PRs+issues for WATCH_USER, plus open items in WATCH_REPOS."""
    items = {}
    queries = [f"/search/issues?q=author:{USER}+is:open&per_page=50",
               f"/search/issues?q=author:{USER}+is:closed&per_page=20"]
    for repo in REPOS:
        queries.append(f"/repos/{repo}/issues?state=all&per_page=50")
    for q in queries:
        for it in gh(q).get("items", []) if "search" in q else gh(q):
            repo = it.get("repository_url", "").split("/repos/")[-1] or "?"
            key = f"{repo}#{it['number']}"
            items[key] = {
                "key": key, "repo": repo, "number": it["number"],
                "title": it["title"], "state": it["state"],
                "is_pr": "pull_request" in it,
                "merged": bool(it.get("pull_request", {}).get("merged_at")),
                "updated_at": it["updated_at"], "url": it["html_url"],
                "comments": it.get("comments", 0),
            }
    return items


def diff_events(old_items, fresh):
    """Pure diff: what changed between the remembered items and fresh ones."""
    events = []
    for key, item in fresh.items():
        old = old_items.get(key)
        if old is None:
            events.append(f"NEW {'PR' if item['is_pr'] else 'issue'} {key}: {item['title']}")
        elif old["state"] != item["state"] or old["merged"] != item["merged"]:
            what = "MERGED" if item["merged"] else item["state"].upper()
            events.append(f"{what} {key}: {item['title']}")
        elif old["updated_at"] != item["updated_at"]:
            events.append(f"UPDATED {key}: {item['title']}")
    return events


def poll():
    state = load_state()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fresh = fetch_items()
    events = diff_events(state["items"], fresh)
    state["items"] = fresh
    state["events"] = ([{"at": now, "text": e} for e in events]
                       + state["events"])[:200]
    state["last_poll"] = now
    state["polls"] += 1
    save_state(state)
    return {"polled_at": now, "items": len(fresh), "changes": events,
            "via": "sprites-connector-gateway" if GATEWAY else "public-api-fallback"}


def checkpoint():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    dest = STATE_DIR / f"checkpoint-{stamp}.json"
    if STATE_FILE.exists():
        shutil.copy(STATE_FILE, dest)
    else:
        dest.write_text(json.dumps(load_state()))
    return str(dest)


def restore():
    """Restore state.json from the newest checkpoint (demo: sleep, wake, remember)."""
    checkpoints = sorted(STATE_DIR.glob("checkpoint-*.json"))
    if not checkpoints:
        return {"restored": None, "error": "no checkpoint yet"}
    latest = checkpoints[-1]
    state = json.loads(latest.read_text())  # validate before overwriting
    save_state(state)
    return {"restored": str(latest), "items": len(state.get("items", {})),
            "events": len(state.get("events", []))}


def digest():
    """Daily digest: change events grouped by UTC date, newest day first."""
    days = {}
    for e in load_state()["events"]:
        days.setdefault(e["at"][:10], []).append(e["text"])
    return [{"date": d, "count": len(texts), "changes": texts}
            for d, texts in sorted(days.items(), reverse=True)]


def stats():
    """Scoreboard: counts by state, repos watched, stalest open items."""
    items = list(load_state()["items"].values())
    open_items = [i for i in items if i["state"] == "open"]
    return {
        "total": len(items),
        "open": len(open_items),
        "merged": sum(1 for i in items if i["merged"]),
        "closed": sum(1 for i in items if i["state"] == "closed" and not i["merged"]),
        "repos": sorted({i["repo"] for i in items}),
        "stalest_open": [i["key"] for i in
                         sorted(open_items, key=lambda x: x["updated_at"])[:5]],
        # open items with discussion are the ones a human should look at first
        "needs_attention": [i["key"] for i in sorted(
            (i for i in open_items if i.get("comments", 0) > 0),
            key=lambda x: x["updated_at"], reverse=True)[:5]],
    }


def digest_markdown():
    """Shareable Markdown digest (paste into a post / submission notes)."""
    st, state = stats(), load_state()
    lines = ["# 🎄 Garapan Watcher — daily digest", "",
             f"Watching {st['total']} PRs/issues across {len(st['repos'])} repos "
             f"({st['open']} open · {st['merged']} merged · {st['closed']} closed). "
             f"Last poll: {state['last_poll'] or 'never'} "
             f"({state['polls']} polls so far).", ""]
    for day in digest()[:7]:
        lines += [f"## {day['date']} — {day['count']} change(s)", ""]
        lines += [f"- {t}" for t in day["changes"]]
        lines.append("")
    lines.append("_Personal agent on a Fly Sprite; GitHub via Sprites "
                 "connector gateway — the key never enters the Sprite._")
    return "\n".join(lines)


def checkpoints():
    return [p.name for p in sorted(STATE_DIR.glob("checkpoint-*.json"))]


STARTED_AT = datetime.now(timezone.utc).isoformat(timespec="seconds")


def agent_brief():
    """One-paragraph brief a human (or a Hack-mas judge) can read in 10s."""
    st, state = stats(), load_state()
    attn = ", ".join(st["needs_attention"]) or "nothing urgent"
    stale = st["stalest_open"][0] if st["stalest_open"] else "none"
    text = (f"Watching {st['total']} PRs/issues for {USER} across "
            f"{len(st['repos'])} repos: {st['open']} open, {st['merged']} "
            f"merged, {st['closed']} closed. Needs attention: {attn}. "
            f"Stalest open: {stale}. Last poll {state['last_poll'] or 'never'} "
            f"({state['polls']} polls remembered on this Sprite's disk).")
    return {"brief": text, "watch_user": USER,
            "via": "sprites-connector-gateway" if GATEWAY else "public-api-fallback",
            "connector": bool(GATEWAY), "started_at": STARTED_AT,
            "checkpoints": len(checkpoints()), "stats": st}


SWEATER = """<!doctype html><title>Garapan Watcher 🎄</title>
<meta name="description" content="Personal agent on a Fly Sprite watching GitHub PRs/issues through a Sprites connector — key never touches the Sprite.">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🎄</text></svg>">
<style>
.snow{position:fixed;inset:0;pointer-events:none;overflow:hidden;z-index:9}
.snow i{position:absolute;top:-40px;font-style:normal;animation:fall linear infinite}
@keyframes fall{to{transform:translateY(110vh) rotate(360deg)}}
.marquee{background:gold;color:#7a0c0c;font-weight:bold;overflow:hidden;white-space:nowrap;
border:4px dotted #c00;border-radius:10px;padding:6px;margin:14px auto;max-width:760px}
.marquee div{display:inline-block;animation:slide 18s linear infinite}
@keyframes slide{from{transform:translateX(100%)}to{transform:translateX(-100%)}}
body{background:repeating-linear-gradient(45deg,#7a0c0c 0 40px,#0c5a2a 40px 80px);
color:#fff8dc;font-family:'Comic Sans MS',cursive;margin:0;padding:24px}
.card{background:#fff8dc;color:#333;border:6px dashed #c00;border-radius:18px;
padding:16px;margin:14px auto;max-width:760px;box-shadow:0 0 24px gold}
h1{text-align:center;text-shadow:3px 3px #0c5a2a,6px 6px #c00;font-size:44px}
button{background:#c00;color:#fff;border:4px dotted gold;border-radius:12px;
padding:10px 18px;font-size:18px;cursor:pointer}
a{color:#0c5a2a}.merged{color:#7a0c0c;font-weight:bold}
.lights{text-align:center;font-size:26px;letter-spacing:8px}
.lights span{animation:blink 1s infinite alternate}
.lights span:nth-child(2n){animation-delay:.5s}
@keyframes blink{from{opacity:.25}to{opacity:1}}
</style>
<div class=snow aria-hidden=true>__SNOW__</div>
<h1>*~ Garapan Watcher ~*</h1>
<div class=marquee><div>🎅 NOW WATCHING YOUR PRS FROM A FLY SPRITE 🎄 GITHUB KEY STAYS IN THE GATEWAY 🧶 UGLIEST SWEATER, PRETTIEST DIGEST 🎁</div></div>
<p style="text-align:center">🎄 personal agent on a Fly Sprite · GitHub via
Sprites connector (key never touches the Sprite) 🎄</p>
<div class=card><button onclick="fetch('/api/poll',{method:'POST'})
.then(r=>r.json()).then(()=>location.reload())">POLL NOW</button>
<button onclick="fetch('/api/checkpoint',{method:'POST'})
.then(r=>r.json()).then(d=>alert('checkpoint: '+d.path))">CHECKPOINT</button>
<button onclick="fetch('/api/restore',{method:'POST'})
.then(r=>r.json()).then(d=>alert('restored: '+(d.restored||d.error)))
.then(()=>location.reload())">RESTORE</button>
<p>Last poll: __LAST__ · polls so far: __POLLS__ · watching __N__ items</p></div>
<p class=lights><span>🔴</span><span>🟡</span><span>🟢</span><span>🔵</span><span>🟣</span></p>
<div class=card><h2>🧑‍🎄 Agent brief</h2>__BRIEF__</div>
<div class=card><h2>Scoreboard</h2>__STATS__</div>
<div class=card><h2>🎁 For the judges</h2><p>This agent lives on a Fly
Sprite and calls GitHub only through a Sprites connector gateway — no
GitHub token exists on the Sprite. Its memory is a file on the Sprite
disk: checkpoint it, wipe it, restore it, it still remembers. Endpoints:
<a href='/api/brief'>/api/brief</a> · <a href='/api/digest.md'>/api/digest.md</a>
· <a href='/api/stats'>/api/stats</a> · <a href='/healthz'>/healthz</a></p></div>
<div class=card><h2>Daily digest</h2>__DIGEST__</div>
<div class=card><h2>What changed</h2>__EVENTS__</div>
<div class=card><h2>Watched PRs &amp; issues</h2>__ITEMS__</div>
<p style="text-align:center">🧶 knitted with love for Hack-mas 2026 🧶</p>"""


def render():
    s = load_state()
    esc = html.escape
    ev = "".join(f"<p>{esc(e['at'])} — {esc(e['text'])}</p>" for e in s["events"][:30]) \
        or "<p>Nothing yet. Hit POLL NOW.</p>"
    dg = "".join(
        f"<p><b>{esc(d['date'])}</b> — {d['count']} change(s)</p>"
        + "".join(f"<p>· {esc(t)}</p>" for t in d["changes"][:10])
        for d in digest()[:7]) or "<p>No digest yet.</p>"
    rows = "".join(
        f"<p>{'PR' if i['is_pr'] else 'issue'} <a href='{esc(i['url'], quote=True)}'>{esc(i['key'])}</a>"
        f" [{'<span class=merged>merged</span>' if i['merged'] else esc(i['state'])}]"
        f" {esc(i['title'])}</p>"
        for i in sorted(s["items"].values(), key=lambda x: x["updated_at"], reverse=True))
    st = stats()
    stale = "".join(f"<p>🐌 {esc(k)}</p>" for k in st["stalest_open"]) or "<p>—</p>"
    attn = "".join(f"<p>🔔 {esc(k)}</p>" for k in st["needs_attention"]) \
        or "<p>— quiet, all good 🎄</p>"
    stats_html = (f"<p>🎁 {st['total']} watched · 🟢 {st['open']} open · "
                  f"🎉 {st['merged']} merged · 🧦 {st['closed']} closed "
                  f"· {len(st['repos'])} repos</p>"
                  f"<p><b>Needs attention (open, with discussion):</b></p>{attn}"
                  f"<p><b>Stalest open (needs love):</b></p>{stale}"
                  f"<p><a href='/api/digest.md'>📋 shareable digest (Markdown)</a></p>")
    snow = "".join(
        f"<i style='left:{(n * 37) % 100}%;font-size:{14 + n % 3 * 8}px;"
        f"animation-duration:{7 + n % 5 * 2}s;animation-delay:-{n % 7}s'>❄️</i>"
        for n in range(24))
    brief_html = f"<p>{esc(agent_brief()['brief'])}</p>"
    return (SWEATER.replace("__SNOW__", snow)
            .replace("__BRIEF__", brief_html)
            .replace("__STATS__", stats_html)
            .replace("__LAST__", s["last_poll"] or "never")
            .replace("__POLLS__", str(s["polls"]))
            .replace("__N__", str(len(s["items"])))
            .replace("__DIGEST__", dg)
            .replace("__EVENTS__", ev)
            .replace("__ITEMS__", rows or "<p>—</p>"))


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/state":
            self._send(load_state())
        elif self.path == "/api/stats":
            self._send(stats())
        elif self.path == "/api/digest":
            self._send(digest())
        elif self.path == "/api/digest.md":
            self._send(digest_markdown(), "text/markdown; charset=utf-8")
        elif self.path == "/api/checkpoints":
            self._send({"checkpoints": checkpoints()})
        elif self.path == "/api/brief":
            self._send(agent_brief())
        elif self.path == "/healthz":
            self._send({"ok": True, "connector": bool(GATEWAY)})
        else:
            self._send(render(), "text/html; charset=utf-8")

    def do_POST(self):
        try:
            if self.path == "/api/poll":
                self._send(poll())
            elif self.path == "/api/checkpoint":
                self._send({"path": checkpoint()})
            elif self.path == "/api/restore":
                self._send(restore())
            else:
                self._send({"error": "not found"})
        except urllib.error.URLError as e:
            self._send({"error": f"github unreachable: {e}"})

    def log_message(self, *a):
        pass


def _auto_poll():
    while True:
        time.sleep(POLL_INTERVAL)
        try:
            print("auto-poll:", poll())
        except Exception as e:  # keep the agent alive on transient failures
            print("auto-poll failed:", e)


if __name__ == "__main__":
    print(f"Garapan Watcher on :{PORT} "
          f"({'connector gateway' if GATEWAY else 'public API fallback'})")
    if POLL_INTERVAL > 0:
        threading.Thread(target=_auto_poll, daemon=True).start()
        print(f"auto-poll every {POLL_INTERVAL}s")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
