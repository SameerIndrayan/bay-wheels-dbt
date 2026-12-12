"""checks CHANGELOG.md against the merged pull requests in git and the readme ci badge against the workflow"""

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

from pipeline.run import REPO

CHANGELOG = REPO / "CHANGELOG.md"
README = REPO / "README.md"
WORKFLOWS = REPO / ".github" / "workflows"

MERGE = re.compile(r"^Merge pull request #(\d+) from ")  # subject github writes on a merge commit
HEADING = re.compile(r"^## \[(.+?)\](.*)$")  # every version heading, checked below
RELEASE = re.compile(r"^ - (\d{4}-\d{2}-\d{2})$")  # what has to follow [x.y.z]
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
PR_REF = re.compile(r"\(#(\d+)\)")  # how a line names its pull request
BADGE = re.compile(  # [![ci](.../actions/workflows/x.yml/badge.svg)](.../actions/workflows/x.yml)
    r"\[!\[[^\]]*\]\(https://github\.com/([\w.-]+/[\w.-]+)/actions/workflows/([\w.-]+\.ya?ml)/badge\.svg[^)]*\)\]"
    r"\(https://github\.com/([\w.-]+/[\w.-]+)/actions/workflows/([\w.-]+\.ya?ml)\)"
)
SECTIONS = ("What I learned", "Next steps")  # readme sections the issue asks for


def merged_prs(log: str) -> list[int]:
    """pr numbers from git log subjects, oldest first"""
    nums = [int(m.group(1)) for line in log.splitlines() if (m := MERGE.match(line.strip()))]
    return sorted(set(nums))


def versions(text: str) -> tuple[list[tuple[str, str | None]], list[str]]:
    """(version, date) per heading in file order plus a message for each bad heading"""
    out, bad = [], []
    for line in text.splitlines():
        if not (m := HEADING.match(line)):
            continue
        name, rest = m.group(1), m.group(2)
        if name == "Unreleased":
            if rest.strip():
                bad.append(f"unreleased heading takes no date: {line}")
            out.append((name, None))
            continue
        d = RELEASE.match(rest)
        if not SEMVER.match(name) or not d:
            bad.append(f"version heading is not ## [x.y.z] - yyyy-mm-dd: {line}")
            continue
        try:
            dt.date.fromisoformat(d.group(1))  # catches 2026-13-01 and the like
        except ValueError:
            bad.append(f"not a real date: {line}")
            continue
        out.append((name, d.group(1)))
    return out, bad


def order_problems(vs: list[tuple[str, str | None]]) -> list[str]:
    """unreleased only at the top, then newest version first with dates not going up"""
    msgs = []
    names = [v for v, _ in vs]
    if "Unreleased" in names and names.index("Unreleased") != 0:
        msgs.append("## [Unreleased] has to be the first heading")
    rel = [(tuple(map(int, v.split("."))), d, v) for v, d in vs if v != "Unreleased"]
    if not rel:
        msgs.append("no released version heading")
    for (a, da, va), (b, db, vb) in zip(rel, rel[1:]):
        if a <= b:
            msgs.append(f"{va} is listed above {vb} but is not newer")
        if da < db:
            msgs.append(f"{va} ({da}) is dated before {vb} ({db}) below it")
    if len(set(names)) != len(names):
        msgs.append("a version heading is repeated")
    return msgs


def missing_prs(text: str, prs: list[int]) -> list[int]:
    """merged prs that no changelog line points at with (#n)"""
    named = {int(n) for n in PR_REF.findall(text)}
    return [p for p in prs if p not in named]


def badge_problems(readme: str, workflow_files: list[str], repo: str | None) -> list[str]:
    """the badge image and its link point at the same workflow, it exists and it runs on push and pull_request"""
    m = BADGE.search(readme)
    if not m:
        return ["no ci badge linking to a github actions workflow in the readme"]
    img_repo, img_wf, link_repo, link_wf = m.groups()
    msgs = []
    if (img_repo, img_wf) != (link_repo, link_wf):
        msgs.append(f"badge image is {img_repo} {img_wf} but it links to {link_repo} {link_wf}")
    if link_wf not in workflow_files:
        msgs.append(f"badge points at {link_wf} which is not in .github/workflows")
    if repo and link_repo.lower() != repo.lower():
        msgs.append(f"badge points at {link_repo} but origin is {repo}")
    return msgs


def section_problems(readme: str) -> list[str]:
    """each asked for section is a ## heading with some text under it"""
    msgs = []
    for title in SECTIONS:
        m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", readme, flags=re.M | re.S)
        if not m:
            msgs.append(f"no ## {title} section in the readme")
        elif not m.group(1).strip():
            msgs.append(f"## {title} section is empty")
    return msgs


def triggers(workflow: str) -> set[str]:
    """events under on: in a workflow file, enough for the flat style ci.yml uses"""
    m = re.search(r"^on:\s*\n((?:[ \t]+.*\n)+)", workflow, flags=re.M)
    if not m:
        return set()
    return {e for e in re.findall(r"^[ \t]+(\w+):", m.group(1), flags=re.M)}


def origin_repo() -> str | None:
    """owner/name from the origin remote, none when there is no remote"""
    r = subprocess.run(["git", "remote", "get-url", "origin"], cwd=REPO, capture_output=True, text=True)
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", r.stdout.strip())
    return m.group(1) if m else None


def git_log() -> str:
    r = subprocess.run(["git", "log", "--format=%s"], cwd=REPO, capture_output=True, text=True, check=True)
    return r.stdout


def check(changelog: str, readme: str, log: str, workflows: dict[str, str], repo: str | None) -> list[str]:
    """every problem as one line, empty when all is fine"""
    vs, msgs = versions(changelog)
    msgs += order_problems(vs)
    prs = merged_prs(log)
    if not prs:
        msgs.append("no merged pull requests in git log, a shallow clone needs fetch-depth: 0")
    msgs += [f"pull request #{p} is merged but not in the changelog" for p in missing_prs(changelog, prs)]
    msgs += badge_problems(readme, sorted(workflows), repo)
    m = BADGE.search(readme)
    if m and m.group(4) in workflows:
        missing = {"push", "pull_request"} - triggers(workflows[m.group(4)])
        msgs += [f"{m.group(4)} does not run on {e}" for e in sorted(missing)]
    msgs += section_problems(readme)
    return msgs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--changelog", default=str(CHANGELOG))
    ap.add_argument("--readme", default=str(README))
    a = ap.parse_args()
    changelog = Path(a.changelog).read_text()
    log = git_log()
    wfs = {p.name: p.read_text() for p in sorted(WORKFLOWS.glob("*.y*ml"))}
    msgs = check(changelog, Path(a.readme).read_text(), log, wfs, origin_repo())
    vs, _ = versions(changelog)
    print(f"versions: {', '.join(v for v, _ in vs)}")  # quick view of what was read
    print(f"merged pull requests in git: {len(merged_prs(log))}")
    for m in msgs:
        print(f"problem: {m}")
    return 1 if msgs else 0


if __name__ == "__main__":
    sys.exit(main())
