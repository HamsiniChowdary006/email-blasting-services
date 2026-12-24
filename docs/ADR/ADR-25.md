# ADR-25

Decision: hosting for the account service and the download site is
prepared as a Render Blueprint (`render.yaml` at the repository root),
created and filled in by a human; nothing deploys from this slice.
The account service is a Python web service in Render's Singapore
region on the free plan, built with `pip install .`, started with
`python -m service`, health-checked at the existing `GET /healthz`.
The download site is a static service publishing `site/` as-is with
the security headers declared in the Blueprint, as an alternative to
the Cloudflare Pages shape in `site/README.md`; which host serves the
pages is still an owner decision, and the installer file is served
from neither repository nor Blueprint.

The Blueprint commits only non-secret configuration: a full 3.12.x
`PYTHON_VERSION` pin (the package requires `==3.12.*` and Render's
default interpreter is newer), `SERVICE_ENV=production`,
`SERVICE_HOST=0.0.0.0`, secure cookies, identity checks on, the
30-day retention default, and Resend as the OTP provider. Secrets are
`sync: false` dashboard values (database URL, admin token, OTP key,
Didit key, workflow id and webhook secret) or Render-generated
(`SERVICE_APP_SECRET`); no secret value is ever committed.
`tools/checks/render_blueprint.py` enforces this deterministically:
service fields, region, plan, health path, env var names derived from
`service_environment_fields()` so a renamed setting cannot drift from
the Blueprint, secret entries without values, static publish path and
headers, package data, and no `domains:` block while the
`accounts.`/`downloads.` names are unconfirmed.

Two code changes make the hosted shape work. The service reads the
host-injected `PORT` when `SERVICE_PORT` is unset, because Render
routes traffic to the port it assigns; local defaults are unchanged.
And `pyproject.toml` declares setuptools package data for templates,
static files and migrations, because a non-editable `pip install .`
otherwise ships code without the admin UI's templates and static
assets. Both are covered by tests and the Blueprint check.

Free-plan caveats are accepted for the first client, with the upgrade
trigger recorded in RUNBOOK section 18: the free web service sleeps
after about 15 idle minutes and takes roughly a minute to wake, so
the first signup, login, licence refresh or Didit webhook after a
quiet spell is slow; the smallest paid instance (about $7/month) is
always on and needs no code change. Auto-deploy is off in the
Blueprint until the first deploy is verified by hand. The health
endpoint reports process liveness only; startup already proves valid
configuration and schema creation, and the first-deploy checklist
(RUNBOOK 18.7) proves database rows, OTP delivery, the Didit sandbox
flow, webhook replay handling and licence issue end to end.

Not yet verified: no Render service has been created. The first real
Blueprint creation must confirm the build on Render's Python 3.12,
the `sync: false` prompts, free-plan behaviour in the Singapore
region, custom-domain DNS at Spaceship (without touching the Zoho
root mail records), and the RUNBOOK 18.7 checklist before any user is
pointed at it. Open owner decisions: subdomain names and where the
installer file lives, free versus paid plan, Resend versus SES,
retention days, and who holds Render, Spaceship and admin-token
access.
