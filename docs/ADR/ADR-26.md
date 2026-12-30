# ADR-26

Decision: the packaged desktop bundle is hardened with what PyInstaller
6.21 already provides, and no obfuscator dependency is added for v1.
The spec compiles application modules with `optimize=2` (asserts and
docstrings stripped from bytecode; the asserts in `src/` are
type-narrowing only), keeps `debug=False`, `noarchive=False` (bytecode
inside the compressed PYZ archive, no loose `.pyc` files),
`disable_windowed_traceback=True` (no traceback dialog leaking source
paths on a crash), and `upx=False` (UPX-packed binaries trigger
antivirus false positives and unpack trivially). The account-service,
test, tool and demo-seed packages are excluded from the bundle by name.
`strip` stays `False`: PyInstaller's symbol stripping is a Unix
`strip` invocation and does not strip Windows PE debug data; the
Windows build ships no PDB, and `tools.verify_bundle` fails the build
if any `.py`, `.pyc`, `.pyi`, `.map`, `.pdb` or `.spec` file, cache
directory or `.env` file is present in the bundle. The same tool
writes `BUNDLE-MANIFEST.txt`, a deterministic sorted SHA-256 manifest
of every shipped file, so two builds can be diffed file by file and a
downloaded bundle can be checked against the published manifest. The
Windows workflow runs the verifier after building the installer and
publishes the manifest beside `SHA256SUMS.txt`.

Obfuscation was evaluated and rejected for v1. PyArmor, Cython and
Nuitka each add a new dependency (and, for PyArmor, a commercial
licence), a new build failure mode on the Windows runner we cannot
test locally, and a higher antivirus false-positive rate, in exchange
for raising the cost of reading bytecode that remains extractable from
the PYZ archive and decompilable with public tools. That trade is not
worth it while the real controls are server-side: identity
verification before approval, a short-lived signed licence token the
desktop cannot forge, admin suspend that revokes every licence and
locks sending at the next refresh (15-minute refresh interval, 48-hour
maximum token lifetime offline), DPAPI-protected secrets, and the
user's own SES credentials, which never leave their machine. Anyone
with the .exe and enough patience can patch a desktop binary; no
packaging option prevents that, and this ADR does not claim otherwise.
Revisit obfuscation only with a measured reason, a Windows build we
can test, and a separate ADR approving the dependency.

The same slice closes two hosted-service gaps found in the audit: the
account service now limits request bodies (64 KB JSON, 2 MB Didit
webhook, 15 MB base64 document upload, matching the 10 MB document
cap) instead of reading unbounded bodies into memory, and it no
longer publishes its OpenAPI schema. Recipient-list XLSX uploads are
rejected before parsing when the archive has more than 200 entries or
more than 32 MB uncompressed, so a small zip-bomb workbook cannot
expand unboundedly inside openpyxl.
