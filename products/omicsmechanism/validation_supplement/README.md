# Synthetic validation supplement (isolated candidate)

This supplement combines the previously audited design gate and descriptive longitudinal contract into a deterministic offline report. It is not connected to the existing `integrated_demo.py` or `offline_explorer.py`. No external asset, scientific significance, causal inference, clinical use or deployment is authorized.

Tested with Python 3.13.5 and NumPy 2.3.5. In this directory, in a prepared environment with the pinned dependency already available, run:

```bash
python -B -m unittest discover -v
python -B validation_bridge.py --output new_demo_directory
```

The output directory must be new. Verify the output with `validation_bridge.verify(path, trusted_manifest_sha256)`. Preserve the manifest digest independently. The report contains theoretical permutation resolution, separate pooled/between/within/time-adjusted descriptive associations, and explicit scientific HOLD and legacy calibration FAIL warnings. The input fixture is built into the module; do not use it with real data. See `../evidence/validation_supplement_integration_2026-12-07.json` for the actual execution and limitations. Full product regression and browser QA remain required. No deployment workflows or authorization changes.
