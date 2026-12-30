#!/usr/bin/env python3
"""Offline tests for Garapan Watcher (no network): python3 test_app.py"""
import os, tempfile
os.environ["STATE_DIR"] = tempfile.mkdtemp(prefix="gw-test-")
import app

def item(key, state="open", merged=False, updated="2026-12-27T00:00:00Z", title="T"):
    return {"key": key, "repo": "o/r", "number": 1, "title": title,
            "state": state, "is_pr": True, "merged": merged,
            "updated_at": updated, "url": "https://example.invalid/1", "comments": 0}

# diff: new / merged / closed / updated / unchanged
old = {"o/r#1": item("o/r#1"), "o/r#2": item("o/r#2"),
       "o/r#3": item("o/r#3"), "o/r#4": item("o/r#4")}
fresh = {"o/r#1": item("o/r#1", state="closed", merged=True),
         "o/r#2": item("o/r#2", state="closed"),
         "o/r#3": item("o/r#3", updated="2026-12-27T01:00:00Z"),
         "o/r#4": item("o/r#4"),
         "o/r#5": item("o/r#5")}
ev = app.diff_events(old, fresh)
assert len(ev) == 4, ev
assert ev[0].startswith("MERGED o/r#1"), ev
assert ev[1].startswith("CLOSED o/r#2"), ev
assert ev[2].startswith("UPDATED o/r#3"), ev
assert ev[3].startswith("NEW PR o/r#5"), ev
assert app.diff_events(fresh, fresh) == []

# checkpoint -> wipe -> restore round-trip
state = {"items": fresh, "polls": 3, "last_poll": "2026-12-27T02:00:00+00:00",
         "events": [{"at": "2026-12-27T02:00:00+00:00", "text": "MERGED o/r#1: T"},
                    {"at": "2026-12-26T02:00:00+00:00", "text": "NEW PR o/r#5: T"}]}
app.save_state(state)
cp = app.checkpoint()
assert os.path.exists(cp), cp
app.save_state({"items": {}, "events": [], "last_poll": None, "polls": 0})
r = app.restore()
assert r["items"] == 5 and r["events"] == 2, r
assert app.load_state()["polls"] == 3

# digest groups by day, newest first
dg = app.digest()
assert [d["date"] for d in dg] == ["2026-12-27", "2026-12-26"], dg
assert dg[0]["count"] == 1 and "MERGED" in dg[0]["changes"][0]

# UI escapes hostile titles instead of injecting them
state["items"]["o/r#5"]["title"] = "<script>alert(1)</script>"
app.save_state(state)
page = app.render()
assert "<script>alert(1)</script>" not in page
assert "&lt;script&gt;" in page
assert "Daily digest" in page and "RESTORE" in page

# stats scoreboard
st = app.stats()
assert st["total"] == 5 and st["merged"] == 1 and st["closed"] == 1, st
assert st["open"] == 3 and st["repos"] == ["o/r"], st
assert "Scoreboard" in app.render()

# shareable markdown digest + attention list + checkpoint listing
state["items"]["o/r#3"]["comments"] = 4
app.save_state(state)
md = app.digest_markdown()
assert md.startswith("# 🎄 Garapan Watcher"), md[:60]
assert "2026-12-27" in md and "MERGED o/r#1" in md, md
assert app.stats()["needs_attention"] == ["o/r#3"], app.stats()
assert app.checkpoints() and app.checkpoints()[0].startswith("checkpoint-")
page = app.render()
assert "Needs attention" in page and "/api/digest.md" in page and "❄️" in page

# agent brief + judge card
brief = app.agent_brief()
assert brief["watch_user"] == app.USER and "Watching 5" in brief["brief"], brief
assert brief["checkpoints"] >= 1 and brief["stats"]["total"] == 5, brief
page = app.render()
assert "Agent brief" in page and "For the judges" in page and "/api/brief" in page

print("all tests passed")
