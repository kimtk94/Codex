# Retire Vercel release entrypoints

User requested removal of the automatic Production/Preview deployment code while retaining GitHub integration, CI, research and existing services.

Base commit: `b79a165e86298c0a1d7380f316c24623a44f1db6`.

Remove 16 push/dispatch release-only workflows and 18 direct release shell scripts. These release scripts call Vercel deployment and promotion APIs via the CLI. Retired paths are listed in the regression test. The old sources remain available in normal Git history for a future explicitly reviewed restoration. Do not restore the old push triggers by default.

The source-only historical recovery builder `build_investment_hub_v7420_recovery.py` reads historical shell heredocs using `git show` from a separate existing historical branch and the pinned v7.4.11 commit; it does not execute the shell script. Preserve the historical references and source builder. The deleted live wrappers are not needed for its historical extraction.

Retain read-only monitors, scope audits, application source, regular Actions, existing service data, secrets and Git connection. Keep current manual-only vercel.json settings. This removal covers direct repository CLI deployment entrypoints in the examined default branch; Vercel-native Git events are a separate route and may still create canceled deployment records. Do not dispatch old workflow refs or deploy as a test. Validate via natural Git events only.
