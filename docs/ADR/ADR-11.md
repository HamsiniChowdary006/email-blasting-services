# ADR-11

Decision: Vendor axe-core 4.10.2 (`tools/driver/vendor/axe.min.js`, MPL-2.0, license in `tools/driver/vendor/LICENSE`) for the verification driver only.
Reason: UI_UX section 7 requires an automated accessibility scan with zero serious violations. Vendoring a pinned build keeps the driver reproducible without a Node toolchain or a new Python dependency. The script is injected into driver-driven pages only; it is never shipped in or served by the app, so the no-external-assets rule for the product UI is unchanged. Upgrading means replacing the pinned file and license together and re-running `make test-e2e`.
