import subprocess

import pytest

from pipeline.changelog import (CHANGELOG, README, REPO, WORKFLOWS, badge_problems, check, git_log, merged_prs,
                                missing_prs, order_problems, section_problems, triggers, versions)

BADGE = ("[![ci](https://github.com/me/proj/actions/workflows/ci.yml/badge.svg)]"
         "(https://github.com/me/proj/actions/workflows/ci.yml)")
GOOD_README = f"# proj\n\n{BADGE}\n\n## What I learned\n\n- a thing\n\n## Next steps\n\n- another\n"
GOOD_LOG = ("fix typo\nMerge pull request #3 from me/b\nadd thing\nMerge pull request #2 from me/a\n"
            "Merge branch 'main' into b\n")  # a plain branch merge is not a pr
GOOD_CHANGELOG = """# Changelog

## [Unreleased]

## [1.1.0] - 2026-12-12

- second thing (#3)

## [1.0.0] - 2026-12-01

- first thing (#2)
"""
CI = "name: ci\n\non:\n  push:\n  pull_request:\n\njobs:\n  test:\n    runs-on: ubuntu-latest\n"


def test_merged_prs_from_subjects_by_hand():
    # two pr merges, oldest number first, the branch merge and normal commits ignored
    assert merged_prs(GOOD_LOG) == [2, 3]
    assert merged_prs("") == []


def test_a_good_changelog_has_no_problems():
    assert check(GOOD_CHANGELOG, GOOD_README, GOOD_LOG, {"ci.yml": CI}, "me/proj") == []


def test_versions_read_and_bad_headings():
    vs, bad = versions(GOOD_CHANGELOG)
    assert vs == [("Unreleased", None), ("1.1.0", "2026-12-12"), ("1.0.0", "2026-12-01")] and bad == []
    # no date, a v prefix, a month 13 and a dated unreleased each give one message
    _, bad = versions("## [1.0.0]\n## [v1.0.0] - 2026-12-01\n## [1.0.0] - 2026-13-01\n## [Unreleased] - 2026-12-01\n")
    assert len(bad) == 4


def test_order_problems_by_hand():
    assert order_problems([("1.0.0", "2026-12-01"), ("Unreleased", None)]) == ["## [Unreleased] has to be the first heading"]
    # 1.0.0 above 1.1.0 is not newer, and its date is also earlier
    msgs = order_problems([("1.0.0", "2026-12-01"), ("1.1.0", "2026-12-12")])
    assert msgs == ["1.0.0 is listed above 1.1.0 but is not newer", "1.0.0 (2026-12-01) is dated before 1.1.0 (2026-12-12) below it"]
    # 1.10.0 is newer than 1.9.0 as numbers even though "1.10.0" < "1.9.0" as text
    assert order_problems([("1.10.0", "2026-12-12"), ("1.9.0", "2026-12-12")]) == []
    assert order_problems([("Unreleased", None)]) == ["no released version heading"]


def test_a_merged_pr_missing_from_the_changelog_is_caught():
    text = GOOD_CHANGELOG.replace(" (#3)", "")
    assert missing_prs(text, [2, 3]) == [3]
    assert check(text, GOOD_README, GOOD_LOG, {"ci.yml": CI}, "me/proj") == ["pull request #3 is merged but not in the changelog"]
    # #30 written in a line does not count for #3
    assert missing_prs(text.replace("first thing (#2)", "first thing (#2) (#30)"), [3]) == [3]


def test_shallow_clone_is_reported():
    assert check(GOOD_CHANGELOG, GOOD_README, "one commit\n", {"ci.yml": CI}, "me/proj") == [
        "no merged pull requests in git log, a shallow clone needs fetch-depth: 0"]


def test_badge_problems_by_hand():
    assert badge_problems("# proj\n", ["ci.yml"], None) == ["no ci badge linking to a github actions workflow in the readme"]
    # image and link to different workflows, and the link one does not exist
    mixed = BADGE.replace("ci.yml)", "build.yml)")
    assert badge_problems(mixed, ["ci.yml"], None) == [
        "badge image is me/proj ci.yml but it links to me/proj build.yml", "badge points at build.yml which is not in .github/workflows"]
    assert badge_problems(BADGE, ["ci.yml"], "someone/else") == ["badge points at me/proj but origin is someone/else"]
    # a branch filter on the image is fine
    assert badge_problems(BADGE.replace("badge.svg", "badge.svg?branch=main"), ["ci.yml"], "Me/Proj") == []


def test_workflow_triggers():
    assert triggers(CI) == {"push", "pull_request"}
    push_only = CI.replace("  pull_request:\n", "")
    assert check(GOOD_CHANGELOG, GOOD_README, GOOD_LOG, {"ci.yml": push_only}, "me/proj") == ["ci.yml does not run on pull_request"]


def test_sections_by_hand():
    assert section_problems(GOOD_README) == []
    empty = GOOD_README.replace("- a thing\n\n", "")
    assert section_problems(empty) == ["## What I learned section is empty"]
    assert section_problems("# proj\n") == ["no ## What I learned section in the readme", "no ## Next steps section in the readme"]


def test_the_repo_changelog_lists_every_merged_pr():
    log = git_log()
    if not merged_prs(log):
        pytest.skip("shallow clone without the merge commits")
    wfs = {p.name: p.read_text() for p in WORKFLOWS.glob("*.y*ml")}
    origin = subprocess.run(["git", "remote", "get-url", "origin"], cwd=REPO, capture_output=True, text=True).stdout
    repo = "SameerIndrayan/bay-wheels-dbt" if "bay-wheels-dbt" in origin else None
    assert check(CHANGELOG.read_text(), README.read_text(), log, wfs, repo) == []
    # the release heading the roadmap asked for is there
    assert ("1.0.0", "2026-12-12") in versions(CHANGELOG.read_text())[0]
