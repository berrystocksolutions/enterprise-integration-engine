# Synthetic change-assurance demo

Run the end-to-end demonstration from the repository root with:

```bash
.venv/bin/python scripts/change_assurance_demo.py --approve-synthetic --rollback-synthetic
```

The policy and offline fixtures are packaged under
`src/integration_engine/change_assurance/assets`; the demo does not connect to
live infrastructure. See the main README for installation, operator controls,
and production-readiness limitations.
