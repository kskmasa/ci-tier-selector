import argparse
import fnmatch
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


@dataclass(frozen=True)
class Lane:
    tier: str
    paths: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class Policy:
    tiers: tuple[str, ...]
    rules: tuple[tuple[str, str], ...]

    @classmethod
    def load(cls, path: Path) -> "Policy":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != {"tiers", "rules"}:
            raise ValueError("policy must contain tiers and rules")
        tiers, rules = data["tiers"], data["rules"]
        if (not isinstance(tiers, list) or not tiers
                or any(not isinstance(t, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", t) for t in tiers)
                or len(set(tiers)) != len(tiers) or not isinstance(rules, list)):
            raise ValueError("invalid tier order or rules")
        pairs = []
        for rule in rules:
            if (not isinstance(rule, dict) or set(rule) != {"glob", "tier"}
                    or not isinstance(rule["glob"], str) or not rule["glob"]
                    or rule["tier"] not in tiers):
                raise ValueError("invalid path rule")
            pairs.append((rule["glob"], rule["tier"]))
        return cls(tuple(tiers), tuple(pairs))

    def select(self, paths: Iterable[str]) -> Lane:
        changed = tuple(sorted(set(paths)))
        if not changed:
            return Lane(self.tiers[-1], changed, "empty diff")
        ranks = {tier: index for index, tier in enumerate(self.tiers)}
        rank = 0
        for path in changed:
            matches = [ranks[tier] for pattern, tier in self.rules
                       if fnmatch.fnmatchcase(path, pattern)]
            if not matches:
                return Lane(self.tiers[-1], changed, "unmapped path")
            rank = max(rank, *matches)
        return Lane(self.tiers[rank], changed, "highest matching tier")


def _git(repository: Path, *args: str) -> bytes:
    return subprocess.run(
        ("git", "-C", str(repository), *args), stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=True, timeout=30,
    ).stdout


def lane(repository: Path, base: str, policy: Policy) -> Lane:
    if not _SHA.fullmatch(base):
        return Lane(policy.tiers[-1], (), "base must be a full commit ID")
    try:
        root = Path(os.fsdecode(_git(repository, "rev-parse", "--show-toplevel").removesuffix(b"\n")))
        commit = _git(root, "rev-parse", "--verify", base + "^{commit}").strip()
        if commit != base.encode("ascii"):
            return Lane(policy.tiers[-1], (), "base is not a commit ID")
        args = ("diff", "--no-ext-diff", "--name-only", "--no-renames", "--ignore-submodules=untracked", "-z")
        diff = _git(root, *args, base, "HEAD", "--") + _git(root, *args, "HEAD", "--")
    except (OSError, subprocess.SubprocessError):
        return Lane(policy.tiers[-1], (), "Git diff unavailable")
    return policy.select(os.fsdecode(p) for p in diff.split(b"\0") if p)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ci-tier-selector")
    sub = parser.add_subparsers(dest="action", required=True)
    select = sub.add_parser("lane", help="report the selected tier without executing anything")
    select.add_argument("--base", required=True)
    select.add_argument("--dry-run", action="store_true", help="explicitly request report-only mode")
    select.add_argument("--config", type=Path, default=Path("ci-tiers.json"))
    select.add_argument("--repo", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        policy = Policy.load(args.config)
    except (OSError, ValueError) as exc:
        parser.error(f"cannot load policy: {exc}")
    result = lane(args.repo, args.base, policy)
    print(f"lane: tier {result.tier} for {len(result.paths)} changed path(s): {result.reason}")
    return 0
