# Download site

Static product and download site. No build step, no external assets, no
CDN fonts, no trackers: plain HTML, one stylesheet, two scripts, and
`release-manifest.json`. Pages: download (`index.html`), account
verification, SES setup, sending rules, support, terms of use
(`terms.html`) and privacy notice (`privacy.html`); every page links the
terms and privacy pages. Public verification copy stays generic
("additional verification or review may be required") — `make check`
rejects review-mechanics language on the site.

## Shape (Cloudflare Pages + R2)

- Cloudflare Pages serves this `site/` directory as-is on the product
  domain. `site/_headers` carries the security headers Pages applies.
- The Windows installer lives in an R2 bucket bound to the `downloads`
  subdomain of the same domain, under the exact filename in
  `release-manifest.json`. R2 egress is free, so downloads cost ~nothing.
- `assets/config.js` is the single place the domain, support email and
  download base URL are defined, plus the two launch-gate flags
  (`repoPrivateConfirmed`, `downloadEnabled`). Until the real domain is
  supplied it holds a clearly marked placeholder, and the pages say the
  domain is to be announced instead of showing it.
- `release-manifest.json` is generated from the built installer by
  `python -m tools.site.release_manifest` (see
  `docs/RELEASE_CHECKLIST.md`). Never edit its checksum or size by hand.
- The download button is rendered by `assets/site.js` only when the
  config gate, the private-repo confirmation and the manifest all agree
  the download is enabled and a checksum is published. Otherwise the
  button stays disabled with an explanation. `make check` enforces the
  same gate statically, so a live installer link cannot be committed
  before the repository is private.

## Local preview

```bash
python -m http.server --directory site 8000
```

Then open <http://127.0.0.1:8000/>. The download stays disabled in
preview, exactly as it does before launch.

## Render alternative (undecided)

`render.yaml` at the repository root also declares this directory as a
Render static site (publish path `./site`, no build step, security
headers declared in the Blueprint because Render does not read
`_headers`). That is a prepared alternative to the Cloudflare Pages
shape above, not a decided replacement: the owner picks one host for
the pages, and the installer file's home depends on the still
unconfirmed subdomain names. See RUNBOOK section 18. Either way the
download gate above applies unchanged.
