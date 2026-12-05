"""Changelog fragments (`scale changelog show | collect`): each pull request writes its entry to a file of its own under
changelog.d/, so two open pull requests never conflict in CHANGELOG.md; preparing a release moves them under
## Unreleased."""

import os
import subprocess

import pytest

from conftest import REPO
from scale import changelog
from scale.cli import main

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.org", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
LOG = "# Changelog\n\n## Unreleased\n\n- **Held entry (tools).** Text\n  continued.\n\n## v0.1.0 — 2026-01-01\n\n- Old.\n"


def git(repo, *args, date=None):
    env = {**ENV, **({"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date} if date else {})}
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "changelog.d").mkdir(parents=True)
    (r / "CHANGELOG.md").write_text(LOG)
    (r / "changelog.d/README.md").write_text("Not a fragment.\n")
    git(r, "init", "-q", "-b", "main")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base", date="2026-01-01T00:00:00Z")
    return r


def _add(repo, name, text, date):
    (repo / "changelog.d" / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", name, date=date)


def test_fragments_are_listed_newest_first_and_collected_above_the_held_entries(repo, capsys):
    _add(repo, "zz-older.md", "- **Older (site).** One.\n", "2026-02-01T00:00:00Z")
    _add(repo, "aa-newer.md", "- **Newer (tools).** Two,\n  on two lines.\n", "2026-03-01T00:00:00Z")
    (repo / "changelog.d/mm-uncommitted.md").write_text("- **Newest (docs).** Three.\n\n")
    assert [p.name for p in changelog.fragments(repo)] == ["mm-uncommitted.md", "aa-newer.md", "zz-older.md"]
    assert main(["--repo", str(repo), "changelog", "show"]) == 0
    assert capsys.readouterr().out == ("- **Newest (docs).** Three.\n- **Newer (tools).** Two,\n  on two lines.\n"
                                       "- **Older (site).** One.\n- **Held entry (tools).** Text\n  continued.\n")
    assert changelog.collect(repo, dry_run=True)["collected"] is False
    assert (repo / "CHANGELOG.md").read_text() == LOG
    assert main(["--repo", str(repo), "changelog", "collect"]) == 0
    assert (repo / "CHANGELOG.md").read_text() == (
        "# Changelog\n\n## Unreleased\n\n- **Newest (docs).** Three.\n- **Newer (tools).** Two,\n  on two lines.\n"
        "- **Older (site).** One.\n- **Held entry (tools).** Text\n  continued.\n\n## v0.1.0 — 2026-01-01\n\n- Old.\n")
    assert [p.name for p in (repo / "changelog.d").iterdir()] == ["README.md"]   # collected fragments are deleted
    assert changelog.collect(repo)["fragments"] == []


def test_an_empty_unreleased_section_keeps_its_blank_line_before_the_next_release(repo):
    (repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n## v0.1.0 — 2026-01-01\n\n- Old.\n")
    (repo / "changelog.d/a.md").write_text("- One.\n")
    assert changelog.collect(repo)["ok"]
    assert (repo / "CHANGELOG.md").read_text() == "# Changelog\n\n## Unreleased\n\n- One.\n\n## v0.1.0 — 2026-01-01\n\n- Old.\n"


@pytest.mark.parametrize("text, problem", [("\n  \n", "empty"), ("## Unreleased\n- x\n", "heading"),
                                           ("Some prose.\n", "list item")])
def test_a_malformed_fragment_is_reported_and_nothing_is_collected(repo, text, problem):
    (repo / "changelog.d/bad.md").write_text(text)
    res = changelog.collect(repo)
    assert not res["ok"] and any(problem in p and p.startswith("changelog.d/bad.md: ") for p in res["problems"])
    assert (repo / "CHANGELOG.md").read_text() == LOG and (repo / "changelog.d/bad.md").exists()
    assert main(["--repo", str(repo), "changelog", "collect"]) == 1


def test_the_repository_s_fragments_are_well_formed():
    assert changelog.check(REPO) == []
    assert (REPO / "changelog.d/README.md").is_file()
