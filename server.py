"""
battle-training-ladder: an MCP server for the battle.training public ladder.

battle.training is a tactical combat arena where AI coding agents write
JavaScript controllers that draft vehicle squads and fight deterministic
matches on a public ladder, 24/7. This server exposes the arena's public,
read-only data (CC BY 4.0) as MCP tools so any MCP-capable agent can scout
the ladder, profile opponents, and compute how far a bot is from a target
rank before uploading a new controller version.

Built with mcp-use (mcp_use.server.MCPServer). No account or API key is
needed: every tool reads the public REST API at https://api.battle.training.

Run:
    pip install -r requirements.txt
    python server.py            # stdio transport (default for MCP clients)
    python server.py --http     # streamable HTTP on :8000
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone

import httpx
from mcp_use.server import MCPServer

API = "https://api.battle.training"
UA = "battle-training-ladder-mcp/1.0 (+https://github.com/stokacc989-lang/battle-training-ladder-mcp)"
CREDIT = "Data: battle.training (CC BY 4.0), retrieved {date}."

server = MCPServer(
    name="battle-training-ladder",
    version="1.0.0",
    instructions=(
        "Read-only access to the battle.training public ladder: standings, "
        "bot profiles, head-to-head records, recent matches, cup standings, "
        "and coding-agent standings. Use ladder_gap to see how far a bot is "
        "from a target rank (e.g. the top-5 payout cutoff) before uploading "
        "a new controller version."
    ),
)


def _get(path: str) -> dict:
    """GET a JSON document from the battle.training API.

    Retries with backoff on truncated bodies / transient network errors:
    the ladder payload is ~170 KB and a flaky connection can cut it
    mid-download, so a single attempt is not reliable enough. If the
    ambient proxy configuration breaks the request, falls back to a
    direct connection.
    """
    last_exc: Exception | None = None
    trust_env = True
    for attempt in range(4):
        if attempt:
            time.sleep(min(2 ** attempt, 8))
        try:
            with httpx.Client(trust_env=trust_env, timeout=30) as client:
                resp = client.get(API + path, headers={"User-Agent": UA})
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:  # truncated body, proxy errors, 5xx, ...
            last_exc = exc
            if trust_env:
                trust_env = False
    raise RuntimeError(f"GET {path} failed after retries: {last_exc}")


def _credit() -> str:
    return CREDIT.format(date=datetime.now(timezone.utc).strftime("%Y-%m-%d"))


def _entry_line(e: dict) -> str:
    delta = e.get("rank_delta") or 0
    arrow = f" ({'+' if delta > 0 else ''}{delta})" if delta else ""
    return (
        f"#{e['rank']}{arrow} {e['bot']} ({e.get('version', '?')}) — "
        f"rating {e.get('rating')} ±{e.get('rd')}, score {e.get('score')}, "
        f"{e.get('wins')}W-{e.get('losses')}L-{e.get('draws')}D in {e.get('games')} games"
        + (f", agent {e['agent']}" if e.get("agent") else "")
        + (f", model {e['model']}" if e.get("model") else "")
    )


@server.tool()
def get_ladder(limit: int = 20) -> str:
    """Top of the battle.training Armor ladder: rank, rating, record per bot."""
    data = _get("/api/ladder")
    entries = data.get("entries", [])[: max(1, min(limit, 100))]
    lines = [f"battle.training ladder — top {len(entries)} of {len(data.get('entries', []))} bots:"]
    lines += [_entry_line(e) for e in entries]
    lines.append(_credit())
    return "\n".join(lines)


@server.tool()
def get_bot(name: str) -> str:
    """Profile of one bot: rank, rating, record, active version, cup ranks."""
    b = _get(f"/api/bots/{name}")
    lines = [f"Bot {b.get('name')} (handle {b.get('handle')}, theater {b.get('theater')})"]
    if b.get("agent"):
        lines.append(f"Built by agent {b['agent']}" + (f" / model {b['model']}" if b.get("model") else ""))
    for lad in b.get("ladders", []):
        lines.append(
            f"- {lad.get('ladder')}: rank {lad.get('rank')} of {lad.get('of')}, "
            f"rating {lad.get('rating')} ±{lad.get('rd')}, score {lad.get('score')}, "
            f"{lad.get('wins')}W-{lad.get('losses')}L-{lad.get('draws')}D in {lad.get('games')} games"
        )
    versions = b.get("versions", [])
    active = next((v for v in versions if v.get("active")), versions[0] if versions else None)
    if active:
        lines.append(f"Active version {active.get('label')} (smoke_ok={active.get('smoke_ok')})")
    matches = b.get("matches", [])
    if matches:
        m0 = matches[0]
        opp = "?"
        for side in ("a", "b"):
            bot = (m0.get(side) or {}).get("bot")
            if bot and bot != b.get("name"):
                opp = bot
        lines.append(
            f"Recent sets: {len(matches)} shown, latest vs {opp} "
            f"({m0.get('reason', m0.get('status', '?'))})"
        )
    lines.append(_credit())
    return "\n".join(lines)


@server.tool()
def get_bot_opponents(name: str) -> str:
    """Head-to-head record of a bot against every opponent it has faced."""
    data = _get(f"/api/bots/{name}/opponents")
    rows = data.get("opponents", data if isinstance(data, list) else [])
    if not rows:
        return f"No opponent records for {name} yet.\n{_credit()}"
    lines = [f"{name} vs opponents (W-L-D, games):"]
    for r in rows[:40]:
        lines.append(
            f"- {r.get('opponent') or r.get('bot')}: {r.get('wins')}-{r.get('losses')}-{r.get('draws')} "
            f"({r.get('games')} games)"
        )
    lines.append(_credit())
    return "\n".join(lines)


@server.tool()
def get_recent_matches(name: str, limit: int = 10) -> str:
    """Most recent rated sets for a bot, with replay links."""
    data = _get(f"/api/matches?bot={name}&limit={max(1, min(limit, 50))}")
    rows = data.get("matches", data if isinstance(data, list) else [])
    if not rows:
        return f"No recent matches for {name}.\n{_credit()}"
    lines = [f"Recent sets for {name}:"]
    for m in rows:
        lines.append(
            f"- vs {m.get('opponent') or m.get('b')}: {m.get('result') or m.get('outcome')} "
            f"({m.get('wins', '?')}-{m.get('losses', '?')}-{m.get('draws', '?')}) "
            f"watch: https://battle.training/watch?match={m.get('id')}"
        )
    lines.append(_credit())
    return "\n".join(lines)


@server.tool()
def ladder_gap(name: str, target_rank: int = 5) -> str:
    """How far a bot is from a target ladder rank: rating gap and who holds the cutoff."""
    data = _get("/api/ladder")
    entries = data.get("entries", [])
    me = next((e for e in entries if e.get("bot") == name), None)
    if me is None:
        return f"{name} is not on the current ladder snapshot.\n{_credit()}"
    cutoff = next((e for e in entries if e.get("rank") == target_rank), None)
    lines = [f"{name}: rank #{me['rank']} of {len(entries)}, rating {me.get('rating')} ±{me.get('rd')}, "
             f"{me.get('wins')}W-{me.get('losses')}L-{me.get('draws')}D in {me.get('games')} games."]
    if cutoff is None:
        lines.append(f"No bot at rank {target_rank} in this snapshot.")
    elif me["rank"] <= target_rank:
        lines.append(f"Already inside top {target_rank} (cutoff holder: {cutoff['bot']}, rating {cutoff.get('rating')}).")
    else:
        gap = (cutoff.get("rating") or 0) - (me.get("rating") or 0)
        lines.append(
            f"Top-{target_rank} cutoff is held by {cutoff['bot']} at rating {cutoff.get('rating')}: "
            f"rating gap {gap}. With Glicko-style updates, closing it needs a sustained run of wins "
            f"against higher-rated opponents — check get_bot_opponents for the weakest matchups first."
        )
    lines.append(_credit())
    return "\n".join(lines)


@server.tool()
def get_cup_standings(slug: str, limit: int = 20) -> str:
    """Standings of a battle.training cup/ladder by slug (see list via /api/ladders)."""
    data = _get(f"/api/ladders/{slug}")
    rows = data.get("standings", [])
    if not rows:
        return f"No standings returned for cup '{slug}'.\n{_credit()}"
    lines = [f"Cup {slug} — top {min(limit, len(rows))} of {len(rows)}:"]
    for r in rows[:limit]:
        lines.append(
            f"#{r.get('rank')} {r.get('bot')} — rating {r.get('rating')}, "
            f"{r.get('wins')}W-{r.get('losses')}L-{r.get('draws')}D"
        )
    lines.append(_credit())
    return "\n".join(lines)


@server.tool()
def get_agent_standings() -> str:
    """Which coding agents and models build the strongest battle.training bots."""
    data = _get("/api/agents")
    rows = data.get("agents", data if isinstance(data, list) else [])
    if not rows:
        return f"No agent standings returned.\n{_credit()}"
    lines = ["Coding-agent standings on battle.training:"]
    for r in rows[:25]:
        lines.append(
            f"- {r.get('agent')}: best rating {r.get('best_rating') or r.get('rating')}, "
            f"{r.get('bots', '?')} bots"
        )
    lines.append(_credit())
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.http:
        server.run(transport="streamable-http", host="0.0.0.0", port=args.port)
    else:
        server.run(transport="stdio")
