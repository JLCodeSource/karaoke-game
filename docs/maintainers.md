# Maintainers: repository settings

Settings that live on GitHub, not in the code. They are written here as exact `gh api` calls so they can be reviewed
and repeated. **Nothing here has been applied**: changing repository settings is the owner's call. Run the calls as the
repository owner (`gh auth status` shows who you are), from any directory.

```bash
export REPO=karaoke-knight/karaoke-knight
```

Branch protection on a private repository needs a paid GitHub plan; on a public one it is free. Apply it right after the
repository is made public.

## What the rules are

| Rule | `main` | `dev` |
|---|---|---|
| Change only through a pull request | yes | yes |
| Required status checks, branch up to date first | `Fast checks`, `Full (real servers, images, e2e)` | `Fast checks` |
| Required approving reviews | 0 (one maintainer can't approve their own pull request) | 0 |
| Force-push | blocked | blocked |
| Deletion of the branch | blocked | blocked |
| Merge commits only | yes (repository setting) | yes (repository setting) |
| Linear history required | **off** (merge commits are not linear) | **off** |
| Rules apply to administrators | no, so the owner can still merge `dev` into `main` | no |
| Resolve every conversation before merge | yes | yes |

The check names are the job names in `.github/workflows/ci.yml`: `Fast checks` (job `fast`) and
`Full (real servers, images, e2e)` (job `full`). A pull request into `dev` runs only the fast level, and `full` is
skipped unless the change needs it; GitHub treats a skipped required job as passing. If a name is ever changed in the
workflow, change it here and in the rule, or every pull request will wait for a check that never reports. Look at
what a recent run reports before you apply: `gh pr checks <number> --repo "$REPO"`.

## 1. Merge settings (merge commits only)

AGENTS.md says never squash and never rebase, so switch those two off for everyone, and delete a branch automatically
once its pull request is merged:

```bash
gh api -X PATCH "repos/$REPO" \
  -F allow_merge_commit=true \
  -F allow_squash_merge=false \
  -F allow_rebase_merge=false \
  -F delete_branch_on_merge=true \
  -F allow_auto_merge=false
```

Auto-merge stays off on purpose: merging is a decision, not a side effect of green checks.

## 2. Protect `main`

```bash
gh api -X PUT "repos/$REPO/branches/main/protection" --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["Fast checks", "Full (real servers, images, e2e)"]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": {
    "required_approving_review_count": 0,
    "dismiss_stale_reviews": false
  },
  "restrictions": null,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "block_creations": false,
  "required_conversation_resolution": true,
  "lock_branch": false
}
JSON
```

## 3. Protect `dev`

Same, but the pull requests into `dev` only run the fast checks, and `dev` is where the work lands first:

```bash
gh api -X PUT "repos/$REPO/branches/dev/protection" --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["Fast checks"]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": {
    "required_approving_review_count": 0,
    "dismiss_stale_reviews": false
  },
  "restrictions": null,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "block_creations": false,
  "required_conversation_resolution": true,
  "lock_branch": false
}
JSON
```

`strict: true` makes GitHub ask for the branch to be up to date with the target, which matches the rule "merge the
latest `dev` into your branch before pushing for review".

Check the result, and undo it if it gets in the way:

```bash
gh api "repos/$REPO/branches/main/protection" --jq '{checks: .required_status_checks.contexts, force: .allow_force_pushes.enabled, delete: .allow_deletions.enabled, linear: .required_linear_history.enabled}'
gh api -X DELETE "repos/$REPO/branches/dev/protection"   # removes the rule from dev
```

## 4. Security features for a public repository

SECURITY.md tells people to report privately through GitHub, so switch private vulnerability reporting on:

```bash
gh api -X PUT "repos/$REPO/private-vulnerability-reporting"
gh api "repos/$REPO/private-vulnerability-reporting" --jq .enabled   # true
```

Secret scanning and push protection (free on public repositories), and Dependabot alerts (the version-update PRs are
already configured in `.github/dependabot.yml`):

```bash
gh api -X PATCH "repos/$REPO" --input - <<'JSON'
{
  "security_and_analysis": {
    "secret_scanning": {"status": "enabled"},
    "secret_scanning_push_protection": {"status": "enabled"}
  }
}
JSON
gh api -X PUT "repos/$REPO/vulnerability-alerts"
gh api -X PUT "repos/$REPO/automated-security-fixes"   # optional: Dependabot security update PRs
```

## 5. The day the repository goes public

1. Check [SECURITY.md](../SECURITY.md) and [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) are on `main`.
2. Make the repository public: **Settings → General → Danger Zone → Change visibility**.
3. Run sections 1 to 4 above.
4. Open a pull request into `dev` and check the new rules behave: the fast check must run and be required, and a squash
   or rebase button must be gone.
