# Render build filter

`KingVacua/vacua-site` uses `render.yaml` as its Render blueprint. The site
service ignores bot-only commits so Render does not build and mail a failure
for commits under `.github/` or in the report and build folders.

Run the check from the repo:

```sh
python scripts/render_config_check.py
```

## The exact `render.yaml`

```yaml
services:
  - type: web
    name: vacua-site
    runtime: python
    plan: free
    region: oregon
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    healthCheckPath: /healthz
    buildFilter:
      ignoredPaths:
        - .github/**
        - reports/**
        - build/**
        - dist/**
        - __pycache__/**
        - "**/__pycache__/**"
        - .pytest_cache/**
        - .venv/**
    envVars:
      # Required. Postgres address. Render fills this from the database below.
      - key: DATABASE_URL
        fromDatabase:
          name: vacua-waitlist
          property: connectionString
      # Required. Signs confirm links. Render generates a random value of 16+ characters.
      - key: VACUA_SECRET_KEY
        generateValue: true
      # Required for the owner page. Render generates a random value of 32+ characters.
      - key: VACUA_OWNER_TOKEN
        generateValue: true
      # Required. Paste the address mail comes from. Use a verified Resend sender.
      - key: VACUA_EMAIL_SENDER
        sync: false
      # Required and secret. Paste the Resend API key. Do not commit it.
      - key: RESEND_API_KEY
        sync: false
      # Optional. Paste the address for service request notices. Empty uses the sender address.
      - key: VACUA_REQUEST_EMAIL
        sync: false
      # Optional. Paste the public site address, for example https://vacua-site.onrender.com.
      - key: VACUA_BASE_URL
        sync: false
      # Optional. Trust forwarded https headers only from this proxy: yes, an address, or no.
      - key: VACUA_TRUSTED_PROXY
        value: no
      # Optional. Form posts one address may make per hour for each form.
      - key: VACUA_FORM_HOURLY_LIMIT
        value: "2"
      # Optional. Form posts one address may make per day for each form.
      - key: VACUA_FORM_DAILY_LIMIT
        value: "10"
      # Optional. Mails the app may send in one hour across all forms.
      - key: VACUA_MAIL_HOURLY_LIMIT
        value: "20"
      # Optional. Minimum seconds between opening a form and sending it.
      - key: VACUA_FORM_MIN_SECONDS
        value: "2"
      # Optional. Mail provider name. Use resend on the live site and log for local runs.
      - key: VACUA_EMAIL_PROVIDER
        value: resend
      # Optional. Paste a file path for the local mail log, or leave empty to print log lines.
      - key: VACUA_EMAIL_LOG
        sync: false
      # Optional. Audit intake endpoint address. Empty keeps request intake, Start audit and polling off.
      # Jermont sets it in Render and in GitHub Actions secrets; see docs/audits/audit-intake.md.
      - key: VACUA_INTAKE_URL
        sync: false
      # Optional and secret. Bearer token for service request intake and audit intake. Empty keeps intake off.
      # The token is not set yet. Jermont sets it in Render and in GitHub Actions secrets.
      - key: VACUA_INTAKE_TOKEN
        sync: false
      # Optional. Repository that receives service request dispatches.
      - key: VACUA_INTAKE_REPO
        value: KingVacua/pre-push-audit

databases:
  - name: vacua-waitlist
    plan: free
    databaseName: vacua
    user: vacua
```

The site service keeps the existing build command, start command, health check
path and environment variable names. It sets `plan: free` so Render does not
make a paid service, and `region: oregon` so Render keeps the documented
place. It leaves out `autoDeploy` so the current setting stays.

## Refusal lines

The script refuses a file with one plain line per problem and exits 1. Each
missing required key gives this line:

```text
FAIL: render.yaml: service vacua-site is missing required key: type.
FAIL: render.yaml: service vacua-site is missing required key: name.
FAIL: render.yaml: service vacua-site is missing required key: runtime.
FAIL: render.yaml: service vacua-site is missing required key: buildCommand.
FAIL: render.yaml: service vacua-site is missing required key: startCommand.
FAIL: render.yaml: service vacua-site is missing required key: healthCheckPath.
FAIL: render.yaml: service vacua-site is missing required key: envVars.
FAIL: render.yaml: service vacua-site is missing required key: buildFilter.
```

A missing plan, missing region, paid plan or other region gives this line:

```text
FAIL: render.yaml: service vacua-site must set plan: free; a missing plan lets Render make a paid service.
FAIL: render.yaml: service vacua-site must set region: oregon; a missing region lets Render pick another place.
FAIL: render.yaml: service vacua-site must keep plan: free; a paid plan costs Jermont money.
FAIL: render.yaml: service vacua-site must keep region: oregon; another region moves the service out of oregon.
```

A changed auto-deploy setting gives this line:

```text
FAIL: render.yaml: service vacua-site must keep autoDeploy as it is; remove it or set it to true.
FAIL: render.yaml: service vacua-site must keep autoDeployTrigger as it is; remove it or set it to commit.
```

A build filter that would skip a commit touching a needed path gives this
line for each path:

```text
FAIL: render.yaml: build filter would skip a commit touching app/.
FAIL: render.yaml: build filter would skip a commit touching scripts/.
FAIL: render.yaml: build filter would skip a commit touching spec/.
FAIL: render.yaml: build filter would skip a commit touching templates/.
FAIL: render.yaml: build filter would skip a commit touching requirements.txt.
```

On success it prints:

```text
PASS: render.yaml site service is safe.
```

`python scripts/launch_check.py --allow-marked` runs this check inside the
launch check, so it runs on every push in `ci.yml`. `site_check.py` stays at
11 checks because this runs inside the existing `launch_check` check. No other
workflow changed. Tests are in `tests/test_render_config_check.py` and use
local file fixtures only.

## What Jermont does in Render

1. Open <https://dashboard.render.com/blueprints> and click **New Blueprint
   Instance**.
2. Choose repo `KingVacua/vacua-site` and branch `main`, then click **Apply**.
   Render reads `render.yaml`. Keep the plan on Free. Leave region and
   auto-deploy as they are.
3. Or, to keep the current service, open it, then **Settings → Build & Deploy
   → Build Filters**, and paste the ignored paths from `render.yaml`. Do not
   change the plan, region, build command, start command or health check path;
   the file already carries them.
4. After the next `main` commit that changes `app/`, open the service log and
   check that it built. A bot-only commit under `.github/`, `reports/`,
   `build/`, `dist/`, `__pycache__/`, `.pytest_cache/` or `.venv/` now skips
   the build.
