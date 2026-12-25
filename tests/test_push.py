"""An album update must never undo site changes made elsewhere.

Run:  python tests/test_push.py
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import update_all


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    git(tmp, "init", "-q", "--bare", "-b", "main", "origin")
    git(tmp, "clone", "-q", "origin", "laptop")
    laptop, other = tmp / "laptop", tmp / "other"
    for name in ("index.html", "classic/index.html", "albums.json", "heatmap_data.json", "covers.json",
                 "covers/a.webp", "covers.py", "update_all.py", "update_rpm.py", "update_lastplayed.py",
                 "export_notion.py", "notion_covers.py", "mb_client.py"):
        (laptop / name).parent.mkdir(exist_ok=True)
        (laptop / name).write_text("old")
    git(laptop, "add", "-A"); git(laptop, "commit", "-qm", "start"); git(laptop, "push", "-q", "origin", "HEAD:main")
    git(tmp, "clone", "-q", "origin", "other")

    # Elsewhere: a redesign, plus the 15-minute listening update
    (other / "index.html").write_text("new site")
    (other / "fonts.css").write_text("new file")
    (other / "albums.json").write_text("cron data")
    git(other, "add", "-A"); git(other, "commit", "-qm", "redesign"); git(other, "push", "-q")

    # On the laptop, which has not pulled: a new record
    (laptop / "albums.json").write_text("new record")
    for k, v in (("user.name", "t"), ("user.email", "t@example.test"), ("push.default", "upstream")):
        git(laptop, "config", k, v)
    git(laptop, "branch", "-q", "--set-upstream-to=origin/main")
    update_all.SITE_DIR = laptop
    update_all.git_push()

    git(other, "pull", "-q")
    got = {n: (other / n).read_text() if (other / n).exists() else None
           for n in ("index.html", "fonts.css", "albums.json")}
    assert got == {"index.html": "new site", "fonts.css": "new file", "albums.json": "new record"}, got
print("OK: site changes survive an album update")
