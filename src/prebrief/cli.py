"""CLI entry point: prebrief rebuild-index | status | search | stats."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="prebrief",
        description="PreBrief -- dynamic knowledge injection for AI coding agents",
    )
    sub = parser.add_subparsers(dest="command")

    # rebuild-index
    sub.add_parser("rebuild-index", help="Rebuild the FAISS index from all sources")

    # status
    sub.add_parser("status", help="Show indexed sources and chunk counts")

    # search
    sp_search = sub.add_parser("search", help="Search the index")
    sp_search.add_argument("query", help="Search query text")
    sp_search.add_argument("-k", "--top-k", type=int, default=5, help="Number of results")

    # stats
    sp_stats = sub.add_parser("stats", help="Show usage analytics")
    sp_stats.add_argument("-d", "--days", type=int, default=7, help="Days to report")
    sp_stats.add_argument("--distribution", action="store_true", help="Show score distribution")
    sp_stats.add_argument("--clear", action="store_true", help="Clear analytics data")

    # daemon
    sp_daemon = sub.add_parser("daemon", help="Manage the embedding daemon")
    daemon_sub = sp_daemon.add_subparsers(dest="daemon_command")
    daemon_sub.add_parser("start", help="Start the embedding daemon")
    daemon_sub.add_parser("stop", help="Stop the embedding daemon")
    daemon_sub.add_parser("status", help="Check daemon status")

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return

    if args.command == "rebuild-index":
        _cmd_rebuild()
    elif args.command == "status":
        _cmd_status()
    elif args.command == "search":
        _cmd_search(args.query, args.top_k)
    elif args.command == "stats":
        _cmd_stats(args.days, args.distribution, args.clear)
    elif args.command == "daemon":
        _cmd_daemon(args.daemon_command)


def _cmd_rebuild() -> None:
    from prebrief.indexer import rebuild
    from prebrief.scanner import scan_skill_dirs
    from prebrief.config import load_config

    config = load_config()
    skill_dirs = config["sources"]["skills"]
    chunks = scan_skill_dirs(skill_dirs)
    skills = {c.skill_name for c in chunks}
    print(f"Rebuilding index: {len(chunks)} chunks from {len(skills)} skills...")

    count, elapsed = rebuild(chunks=chunks)
    print(f"Done. Indexed {count} chunks in {elapsed:.1f}s.")


def _cmd_status() -> None:
    from prebrief.config import INDEX_DIR, load_config
    from prebrief.indexer import get_build_info, load_index

    config = load_config()
    index, metadata = load_index()

    if index is None:
        print("No index found. Run: prebrief rebuild-index")
        return

    build_info = get_build_info()

    print(f"Index: {INDEX_DIR}")
    print(f"Chunks: {index.ntotal}")

    if build_info:
        from datetime import datetime

        ts = build_info.get("build_time", 0)
        dt = datetime.fromtimestamp(ts)
        print(f"Built: {dt.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Sources indexed: {len(build_info.get('source_mtimes', {}))}")

    # Staleness check
    from prebrief.indexer import check_staleness

    stale = check_staleness()
    if stale:
        print(f"\nWARNING: {len(stale)} file(s) changed since last build:")
        for f in stale[:5]:
            print(f"  {f}")
        if len(stale) > 5:
            print(f"  ... and {len(stale) - 5} more")
        print("Run: prebrief rebuild-index")

    # Skill breakdown
    skills = set()
    for m in metadata:
        skills.add(m.get("skill_name", "unknown"))
    if skills:
        print(f"\nSkills ({len(skills)}):")
        for s in sorted(skills):
            count = sum(1 for m in metadata if m.get("skill_name") == s)
            print(f"  {s}: {count} chunks")

    print(f"\nSkill directories:")
    for d in config["sources"]["skills"]:
        print(f"  {d}")

    ms = config["sources"].get("mindshelf", {})
    if ms.get("enabled"):
        print(f"Mindshelf: {ms.get('url', 'http://localhost:8002')}")


def _cmd_search(query: str, top_k: int) -> None:
    from prebrief.config import load_config
    from prebrief.searcher import search

    config = load_config()
    high = config["thresholds"]["high"]
    moderate = config["thresholds"]["moderate"]

    results = search(query, top_k=top_k)

    if not results:
        print("No results found.")
        return

    for i, r in enumerate(results, 1):
        tier = "HIGH" if r.score >= high else "MOD" if r.score >= moderate else "LOW"
        print(f"\n[{i}] [{tier}] {r.skill_name} > {r.section} (score: {r.score:.3f})")
        print(f"    Source: {r.source}")
        # Show first 200 chars of text
        preview = r.text[:200].replace("\n", " ")
        if len(r.text) > 200:
            preview += "..."
        print(f"    {preview}")


def _cmd_stats(days: int, distribution: bool, clear: bool) -> None:
    from prebrief.analytics import clear_analytics, compute_stats

    if clear:
        clear_analytics()
        print("Analytics cleared.")
        return

    stats = compute_stats(days=days)

    if stats["total"] == 0:
        print(f"No analytics data for the last {days} days.")
        return

    total = stats["total"]
    print(f"Last {days} days: {total} prompts processed")
    print(f"  High-confidence injections: {stats['high']} ({stats['high']*100//total}%)")
    print(f"  Moderate-confidence injections: {stats['moderate']} ({stats['moderate']*100//total}%)")
    print(f"  No match: {stats['none']} ({stats['none']*100//total}%)")
    print(f"  Average latency: {stats['avg_latency_ms']:.0f}ms")

    if stats.get("top_sources"):
        print(f"\nTop sources:")
        for name, count in stats["top_sources"]:
            print(f"  {name}: {count}x")

    if distribution and stats.get("score_distribution"):
        print(f"\nScore distribution:")
        for bucket, count in stats["score_distribution"].items():
            bar = "#" * min(count, 50)
            print(f"  {bucket}: {count:4d} {bar}")


def _cmd_daemon(daemon_command: str | None) -> None:
    from prebrief.config import load_config
    from prebrief.daemon import (
        DEFAULT_PORT,
        IDLE_TIMEOUT,
        ping_daemon,
        read_pid_info,
        start_daemon_background,
        stop_daemon,
    )

    config = load_config()
    daemon_cfg = config.get("daemon", {})
    port = daemon_cfg.get("port", DEFAULT_PORT)
    idle_timeout = daemon_cfg.get("idle_timeout", IDLE_TIMEOUT)

    if daemon_command == "start":
        if ping_daemon(port):
            print(f"Daemon already running on port {port}.")
            return
        print(f"Starting daemon on port {port}...")
        start_daemon_background(port=port, idle_timeout=idle_timeout)
        # Wait for daemon to become responsive
        import time

        for _ in range(50):  # Up to ~10 seconds
            time.sleep(0.2)
            if ping_daemon(port):
                print("Daemon started.")
                return
        print("Daemon launched but not yet responsive (model still loading).")
        print("It will be ready for the next hook invocation.")

    elif daemon_command == "stop":
        info = read_pid_info()
        if info and stop_daemon():
            print(f"Daemon stopped (was PID {info['pid']}, port {info['port']}).")
        else:
            print("No daemon running.")

    elif daemon_command == "status":
        info = read_pid_info()
        if info and ping_daemon(info["port"]):
            print(f"Daemon running (PID {info['pid']}, port {info['port']})")
        elif info:
            print(f"Daemon PID file exists (PID {info['pid']}) but not responsive.")
        else:
            print("Daemon not running.")
        print(f"\nConfig:")
        print(f"  Port: {port}")
        print(f"  Idle timeout: {idle_timeout}s")
        print(f"  Auto-start: {daemon_cfg.get('auto_start', True)}")

    else:
        print("Usage: prebrief daemon {start|stop|status}")


if __name__ == "__main__":
    main()
