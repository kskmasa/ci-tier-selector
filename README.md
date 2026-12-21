# CI Tier Selector

Select a CI lane by matching changed Git paths against a JSON policy.
The tool prints one decision and never runs tests or executes the policy as
code. Requires Python 3.10+ and Git.

```sh
python -m pip install .
ci-tier-selector lane --base "$BASE_SHA" --dry-run --config ci-tiers.example.json
```

`--base` expects a full commit ID already available locally. Run from the
repository or supply `--repo /path/to/repo`. Without `--config`, the tool reads
`ci-tiers.json` relative to the current directory. The report-only behavior
also applies when `--dry-run` is omitted.

The policy lists tiers from least to most conservative. Each rule maps a
case-sensitive shell-style glob to one tier; the highest matching tier
across every changed path wins. Matching uses Python's `fnmatchcase`: `*`
can match across directory separators. For instance, `src/*` also matches
`src/subdir/module.py`. See the example policy for overlapping rules.

The selector includes changes from the base to HEAD and tracked changes
relative to HEAD. Renames count as a deletion and addition so both paths are
classified. Untracked files are intentionally ignored. An unknown path,
empty diff, invalid base, or Git failure selects the highest tier. An
unreadable or invalid policy exits nonzero rather than guessing a tier.
In CI, load policy from an approved revision and treat selector errors as
blocking; do not let an untrusted change lower its own required checks.

The selector does not infer import dependencies or branch protection.
Your CI workflow decides which commands and requirements each tier implies.

Tests: `python -m pip install '.[test]'` then `python -m pytest`.

## 日本語

Git の変更パスと JSON のルールから CI のレーンを選びます。
複数候補では最上位を選び、未分類の変更や差分取得失敗も最上位になります。
テストの起動や Git の変更は行いません。
