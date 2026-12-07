# Synthetic validation supplement (isolated candidate)

This supplement combines the previously audited design gate and descriptive longitudinal contract into a deterministic offline report. It is not connected to the existing `integrated_demo.py` or `offline_explorer.py`. No external asset, scientific significance, causal inference, clinical use or deployment is authorized.

Tested with Python 3.13.5 and NumPy 2.3.5. In this directory, in a prepared environment with the pinned dependency already available, run:

```bash
python -B -m unittest discover -v
python -B validation_bridge.py --output new_demo_directory
```

The output directory must be new. Verify the output with `validation_bridge.verify(path, trusted_manifest_sha256)`. Preserve the manifest digest independently. The report contains theoretical permutation resolution, separate pooled/between/within/time-adjusted descriptive associations, and explicit scientific HOLD and legacy calibration FAIL warnings. The input fixture is built into the module; do not use it with real data. See `../evidence/validation_supplement_integration_2026-12-07.json` for the actual execution and limitations. Full product regression and browser QA remain required. No deployment workflows or authorization changes.

## Offline report portal

The generated `../evidence/report_portal.html` links the two unchanged archived reports and summarizes separately computed synthetic design and longitudinal results. In a complete checkout with the pinned dependency available, run `python -B report_portal.py --name report_portal_new.html` from this directory to verify the pinned source manifests and 16 declared outputs before writing a new report in `../evidence/`. Existing files are not overwritten. The current execution used `render()` locally, fixture-based `run()` tests, and separate actual GitHub archive digest verification. Full-checkout CLI and browser E2E remain pending. See `../evidence/report_portal_validation_2026-12-07.json`. Do not use a detached HTML file as a complete archive.

### Fail-closed source and evidence guard

Portal generation now also checks the fixed SHA256 of `../source_policy.json` and `../evidence/validation_supplement_integration_2026-12-07.json`, requires their scientific and source permissions to remain denied, and rejects unexpected report authorization flags. A reviewed legitimate policy or evidence update requires explicit re-pinning and tests. Existing archived HTML is unchanged. 59 independent supplement tests pass; the complete checkout CLI remains pending. See `../evidence/portal_guard_and_asset_review_2026-12-07.json`.
