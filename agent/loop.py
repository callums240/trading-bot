"""One market day: run the agent every 5 minutes, push its memory to git every 15, exit after the close.
A failed run (exit 2 = 15% loss halt) makes this job fail so GitHub emails the human."""
import os
import subprocess
import sys
import time
from datetime import timezone
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(ROOT / ".env")

FILES = ["state/agent", "agent/journal.csv", "agent/REPORT.md", "agent/review.md", "logs/agent.log"]


def push():
    run = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)
    for f in FILES:                                # one by one: a missing file must not block the rest
        if (ROOT / f).exists():
            run("add", "-f", f)
    if run("diff", "--cached", "--quiet").returncode != 0:
        run("commit", "-m", "agent: memory update")
        run("pull", "--rebase", "-X", "ours", "--quiet")
        run("push", "--quiet")


def chain():
    """Start the next run ourselves (GitHub's cron is unreliable). Skip if one is already waiting."""
    if not os.environ.get("GH_TOKEN"):
        return
    gh = lambda *a: subprocess.run(["gh", *a], capture_output=True, text=True, cwd=ROOT)
    q = gh("run", "list", "--workflow", "agent", "--status", "queued", "--json", "databaseId")
    if q.returncode == 0 and q.stdout.strip() not in ("", "[]"):
        return
    gh("workflow", "run", "agent")


def main():
    from alpaca.trading.client import TradingClient
    tc = TradingClient(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], paper=True)
    clk = tc.get_clock()
    if not clk.is_open and (clk.next_open - clk.timestamp).total_seconds() > 30 * 60:
        wait = (clk.next_open - clk.timestamp).total_seconds() - 20 * 60
        print(f"no session soon, sleeping {max(wait, 0) / 60:.0f} min then chaining")
        time.sleep(min(max(wait, 0), 5 * 3600))
        chain()
        return 0
    rc, i, started = 0, 0, time.time()
    while time.time() - started < 5.5 * 3600:      # GitHub kills jobs at 6h; chain() hands over to a fresh run
        clk = tc.get_clock()
        if clk.is_open:
            r = subprocess.run([sys.executable, "-m", "agent.run"], cwd=ROOT).returncode
            rc = max(rc, r)
            i += 1
            if i % 3 == 0:
                push()
        elif i > 0:
            break                                  # it was open, now it's closed: day done
        time.sleep(300)
    push()
    chain()
    return rc


if __name__ == "__main__":
    sys.exit(main())
