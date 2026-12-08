# CSS Vercel deployment policy — manual only

All Git-triggered Production and Preview deployments are disabled by
`git.deploymentEnabled: false` in `apps/css-sales-workspace/vercel.json`.
This supersedes the previous branch allowlist. The user requested a
manual-only release policy on 2026-12-06.

- No automatic Git deployment on any branch.
- Manual releases require the existing explicit approval and exact SHA checks.
- Existing Production domains, data, credentials and access protection remain unchanged.
- Offline configuration tests are not proof of live Vercel event suppression.
- GitHub Actions validation is separate from deployment; no automatic release is authorized.

## 2026-12-06 Git-event compatibility follow-up

Git integration remains connected by user request. After #1359, the main
commit `b79a165e86298c0a1d7380f316c24623a44f1db6` still generated two
Production-target deployment records approximately five seconds after merge.
Both had source `git` and were CANCELED. The current configuration already
contained `git.deploymentEnabled: false` at all four known Codex roots;
the cause of Vercel-side event creation is not yet established.

Retain the supported Git option and temporarily also set the documented
legacy `github.enabled: false` in the repository root, CSS, Kalman web,
and MasterOS web configurations. Vercel deprecates the legacy key; this
is a bounded compatibility experiment, not a guarantee of suppression.
See https://vercel.com/docs/project-configuration/git-configuration.
The legacy option also disables GitHub deploy hooks; ordinary GitHub CI
and existing service data are outside this change.

Verify the exact merged SHA against the next naturally occurring main
update and check whether new Production deployment records are created,
including CANCELED records. A passing offline test, or zero READY builds,
is not enough to certify event suppression. Do not deploy merely to
establish the configuration; Vercel may need to adopt it through a later
separately approved manual release. Keep the existing ignore-build safety
setting until live behavior is verified. To restore Git automation later,
review and change both options together; do not disconnect the repository.
