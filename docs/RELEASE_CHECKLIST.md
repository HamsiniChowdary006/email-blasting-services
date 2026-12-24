# Release checklist — download site launch gate

The download stays disabled until every box below is checked, in this
order. `make check` enforces the machine-checkable parts: while
`repoPrivateConfirmed` or `downloadEnabled` is `false` in
`site/assets/config.js`, no page may link to an installer and the release
manifest must stay disabled; enabling the download additionally requires a
real domain (no placeholder), a published SHA-256 checksum and size in
`site/release-manifest.json`, and those values must match the built
installer and its `SHA256SUMS.txt` when they are present.

## Launch gate, in order

- [x] Real domain supplied (agentsforyou.co, 2026-12-21); placeholder
      replaced in the one config constant (`site/assets/config.js`) —
      domain, support email and download base URL. Nothing else in
      `site/` may contain the placeholder; `make check` fails if it does.
- [x] `DEFAULT_ACCOUNT_SERVICE_URL` in `src/mailer/desktop.py` points at
      https://accounts.agentsforyou.co. The packaged app ignores
      environment overrides for this URL, so the built-in constant is
      the only route to verification.
- [ ] Flip the GitHub repository to private. This must happen before any
      download goes live, so the codebase is not public while the product
      is downloadable. Only then set `repoPrivateConfirmed: true` in
      `site/assets/config.js`.
- [ ] Build the Windows installer (see `packaging/README.md`) and confirm
      the clean-install smoke test passes.
- [ ] Generate the release manifest from the built installer and its
      checksums, and commit the result:

      ```powershell
      python -m tools.site.release_manifest `
        --installer dist\installer\ClaimsMailer-<version>-setup.exe `
        --checksums dist\installer\SHA256SUMS.txt
      ```

      The generator refuses to write a manifest whose checksum disagrees
      with `SHA256SUMS.txt` or whose version disagrees with
      `pyproject.toml`.
- [ ] Upload the installer to the R2 bucket behind the download subdomain
      (see `site/README.md`), keeping the exact filename from the manifest.
- [ ] Deploy `site/` to Cloudflare Pages on the real domain; confirm the
      security headers from `site/_headers` are served.
- [ ] Download the installer from the public site, verify its SHA-256
      against the published checksum with `Get-FileHash`, and run it once
      to confirm the SmartScreen guidance on the download page matches
      what Windows actually shows.
- [ ] Complete a legal review of the terms and privacy pages
      (`site/terms.html`, `site/privacy.html`, and the verification
      disclosure in `site/verification.html`). They are an internal draft,
      not lawyer-approved; do not enable the download until a lawyer has
      reviewed them or the owner explicitly accepts the risk in writing.
- [ ] Confirm the 30-day identity document retention period stated on the
      privacy and verification pages. It is an UNCONFIRMED default
      (`SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS`, ADR-23); confirm it, or
      change the service setting and both pages together.
- [ ] Confirm who reviews verification cases that need additional review
      (owner, co-founder, or both); admin token holders are the reviewers
      (RUNBOOK section 16).
- [ ] Set `download_enabled: true` in `site/release-manifest.json` and
      `downloadEnabled: true` in `site/assets/config.js`, run
      `make check`, and redeploy. The download button appears only when
      the manifest, the config gate and the private-repo confirmation all
      agree.
- [ ] Confirm the support address (help@agentsforyou.co) receives mail
      before announcing.

## After launch

- [ ] Code signing is the first post-launch upgrade; it removes the
      SmartScreen warning. Update the download page guidance when the
      installer is signed.
- [ ] For every later release: rebuild, regenerate the manifest, upload
      the new installer, verify the checksum from the public site, then
      redeploy. Never edit the checksum by hand.
