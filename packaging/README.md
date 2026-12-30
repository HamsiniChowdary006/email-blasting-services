# Desktop packaging (Windows)

Claims Mailer ships as a per-user Windows installer. PyInstaller cannot
cross-compile, so the bundle and installer are built on Windows — in CI by the
`build-windows` workflow on a `windows-latest` runner (canonical copy staged at
`packaging/build-windows.yml`; it lands at `.github/workflows/build-windows.yml`
once the Muse GitHub App has Workflows permission), or by hand
on a Windows machine with the steps below. Nothing here produces a Windows
binary on Linux or macOS.

## Build on Windows

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install . ".[build]"
python -m PyInstaller --noconfirm packaging\claims-mailer.spec
```

This produces the onedir bundle at `dist\ClaimsMailer\ClaimsMailer.exe`
(windowed, no console). Templates, static files and SQL migrations are bundled
as data by the spec; `mailer.resources` resolves them from the bundle root at
runtime.

The spec compiles with `optimize=2`, excludes the account-service,
test, tool and demo-seed packages, and disables the windowed traceback
dialog (ADR-26). After building, verify the bundle ships no source,
map or debug files and write its deterministic manifest:

```powershell
python -m tools.verify_bundle dist\ClaimsMailer --manifest dist\installer\BUNDLE-MANIFEST.txt
```

The Windows workflow runs the same check and publishes the manifest
beside the installer. A non-zero exit means a `.py`, `.pyc`, `.map`,
`.pdb` or similar file reached the bundle; fix the spec instead of
deleting files from `dist` by hand.

Smoke test the bundle before packaging it:

```powershell
$env:CLAIMS_MAILER_NO_BROWSER = "1"
$env:CLAIMS_MAILER_GATEWAY = "fake"
$env:CLAIMS_MAILER_APP_DATA = "$env:TEMP\claims-mailer-smoke"
Start-Process dist\ClaimsMailer\ClaimsMailer.exe
Get-Content "$env:CLAIMS_MAILER_APP_DATA\runtime.json"
```

Open the `url` from `runtime.json`, check `/healthz` reports `"status": "ok"`
and `/login` loads, then close the process.

## Installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then:

```powershell
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" packaging\claims-mailer.iss
```

The installer lands in `dist\installer\ClaimsMailer-<version>-setup.exe`. It
installs per user under `%LOCALAPPDATA%\Programs\ClaimsMailer` with no admin
rights. Uninstalling removes the program only; user data in
`%LOCALAPPDATA%\ClaimsMailer` (database, backups, DPAPI-protected secrets,
logs) is kept so a reinstall picks up where the user left off. Delete that
folder by hand for a full reset.

Keep `AppVersion` in `claims-mailer.iss` equal to the version in
`pyproject.toml`; `make check` enforces it.

## Checksums and the unsigned installer

The v1 installer is unsigned, so Windows SmartScreen will warn on first run
("Windows protected your PC" → **More info** → **Run anyway**). Publish a
SHA-256 checksum next to every download so users can verify the file they got
is the file that was built. The CI workflow writes `SHA256SUMS.txt` beside the
installer; by hand:

```powershell
Get-FileHash dist\installer\ClaimsMailer-0.1.0-setup.exe -Algorithm SHA256
```

Users verify with the same command and compare the hash with the published
one. Code signing is the first post-launch upgrade and removes the SmartScreen
warning.

## Runtime layout

- App data: `%LOCALAPPDATA%\ClaimsMailer` — `claims-mailer.db`, `backups\`,
  `secrets.json.dpapi` (DPAPI-encrypted, tied to the Windows user),
  `logs\desktop.log`, `runtime.json` (the running instance's local URL).
- The UI binds `127.0.0.1` on a random port and opens in the default browser.
  Launching the app again reopens the running instance instead of starting a
  second one.
- Overrides for support and testing: `CLAIMS_MAILER_APP_DATA` (data folder),
  `CLAIMS_MAILER_NO_BROWSER=1` (do not open a browser),
  `CLAIMS_MAILER_GATEWAY=fake` (record mail locally, send nothing),
  `CLAIMS_MAILER_ACCOUNT_SERVICE_URL` (from-source testing only; the
  packaged app ignores it and always uses the built-in
  `DEFAULT_ACCOUNT_SERVICE_URL` constant in `src/mailer/desktop.py`
  (https://accounts.agentsforyou.co).
  The account service must be live at that URL before the installer is
  handed out, or first run shows the account wizard and sending stays
  off).
