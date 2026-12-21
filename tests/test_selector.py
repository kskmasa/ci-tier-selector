import json
import subprocess
import sys

import pytest

from ci_tier_selector import Policy, lane


@pytest.fixture
def policy(tmp_path):
    path = tmp_path / "tiers.json"
    path.write_text(json.dumps({
        "tiers": ["fast", "full", "critical"],
        "rules": [{"glob": glob, "tier": tier} for glob, tier in (
            ("docs/*", "fast"), ("src/*", "full"), ("src/auth/*", "critical"),
        )],
    }))
    return path


def git(root, *args):
    return subprocess.check_output(("git", "-C", str(root), *args), text=True).strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "docs").mkdir()
    (root / "docs" / "one.md").write_text("original")
    (root / "src" / "auth").mkdir(parents=True)
    (root / "src" / "auth" / "old.py").touch()
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    return root, git(root, "rev-parse", "HEAD")


def test_highest_match_and_unknown_path(policy):
    rules = Policy.load(policy)
    assert rules.select(["docs/a"]).tier == "fast"
    assert rules.select(["docs/a", "src/foo/x.py"]).tier == "full"
    assert rules.select(["src/auth/a", "src/x.py"]).tier == "critical"
    unknown = rules.select(["unmapped"])
    assert (unknown.tier, unknown.reason) == ("critical", "unmapped path")


def test_diff_combines_commits_and_tracked_edits(policy, repo):
    root, base = repo
    path = "docs/spaces and\nnewlines.md"
    (root / path).touch()
    git(root, "add", "--", path)
    git(root, "commit", "-qm", "docs")
    (root / "docs" / "one.md").write_text("edited")
    (root / "untracked").touch()
    result = lane(root / "docs", base, Policy.load(policy))
    assert result.tier == "fast"
    assert result.paths == ("docs/one.md", path)


def test_rename_counts_old_path(repo, policy):
    root, base = repo
    git(root, "mv", "src/auth/old.py", "docs/new.py")
    result = lane(root, base, Policy.load(policy))
    assert result.tier == "critical"
    assert result.paths == ("docs/new.py", "src/auth/old.py")


@pytest.mark.parametrize("committed", [False, True])
def test_submodule_bump_overrides_ignore_config(repo, policy, tmp_path, committed):
    root, _ = repo
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q")
    git(upstream, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-qm", "old", "--allow-empty")
    path = "src/auth/dependency"
    git(root, "-c", "protocol.file.allow=always", "submodule", "add", str(upstream), path)
    git(root, "commit", "-qm", "add dependency")
    base = git(root, "rev-parse", "HEAD")
    git(root, "config", "diff.ignoreSubmodules", "all")
    git(root, "config", f"submodule.{path}.ignore", "all")
    git(root / path, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-qm", "new", "--allow-empty")
    (root / "docs" / "one.md").write_text("edited")
    if committed:
        git(root, "add", "--", path, "docs/one.md")
        git(root, "commit", "-qm", "update dependency")
    result = lane(root, base, Policy.load(policy))
    assert result.paths == ("docs/one.md", path)
    assert result.tier == "critical"


@pytest.mark.parametrize("tracked", [False, True])
def test_submodule_worktree_ignores_only_untracked_files(repo, policy, tmp_path, tracked):
    root, _ = repo
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q")
    (upstream / "tracked").touch()
    git(upstream, "add", "--", "tracked")
    git(upstream, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "base")
    path = "src/auth/dependency"
    git(root, "-c", "protocol.file.allow=always", "submodule", "add", str(upstream), path)
    git(root, "commit", "-qm", "add dependency")
    base = git(root, "rev-parse", "HEAD")
    git(root, "config", "diff.ignoreSubmodules", "all")
    (root / "docs" / "one.md").write_text("edited")
    (root / path / ("tracked" if tracked else "untracked")).write_text("edited")
    result = lane(root, base, Policy.load(policy))
    assert result.paths == (("docs/one.md", path) if tracked else ("docs/one.md",))
    assert result.tier == ("critical" if tracked else "fast")


@pytest.mark.parametrize("base", ["", "HEAD", "0" * 40, None])
def test_selection_errors_choose_maximum(repo, policy, base):
    root, actual_base = repo
    assert lane(root, actual_base if base is None else base, Policy.load(policy)).tier == "critical"


def test_dry_run_cli_and_invalid_policy(repo, policy):
    root, base = repo
    (root / "docs" / "one.md").write_text("edited")
    command = [sys.executable, "-m", "ci_tier_selector", "lane", "--base", base,
               "--dry-run", "--config", str(policy), "--repo", str(root)]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert result.stdout == "lane: tier fast for 1 changed path(s): highest matching tier\n"
    policy.write_text('{"tiers":["fast","fast"],"rules":[]}')
    invalid = subprocess.run(command, capture_output=True, text=True)
    assert invalid.returncode == 2 and "cannot load policy" in invalid.stderr
