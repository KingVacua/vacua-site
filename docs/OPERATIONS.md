# Operations

Live values are in the Render dashboard: **vacua-site** service, then
**Environment**. Keep secret values out of the repo, commits and chat.

## Service request intake

The token is not set yet. Jermont will set `VACUA_INTAKE_TOKEN` in Render.
Until then, intake is off: the app makes no network call and logs one plain
line that intake is off. It never crashes and never retries in a loop.

When the token is set, after a valid service request is stored and the mail
path runs, the app sends one POST to
`https://api.github.com/repos/<VACUA_INTAKE_REPO>/dispatches`. The event type
is `service-request`. The payload carries only the validated `name`, `email`,
`repository` and `note` fields, plus the stored request id as
`site_reference_id`. `VACUA_INTAKE_REPO` defaults to
`KingVacua/pre-push-audit`.

The token is sent only in the Authorization header. It is never written to a
log line, an error message or a URL. A GitHub failure or timeout logs one plain
warning with the status code only. The request stays saved, the mail path still
runs, and the visitor sees the same saved answer. No request content goes to
any other address, and no new data is stored.

## Environment values

| Key | Required | Default | What it does |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | none | the Postgres address. A `sqlite://` address also works for local tests. |
| `VACUA_SECRET_KEY` | yes | none | 16+ characters, signs the confirm links. Keep it secret. |
| `VACUA_EMAIL_SENDER` | yes | none | the address site mail comes from. |
| `RESEND_API_KEY` | yes | none | the key for the mail provider. |
| `VACUA_REQUEST_EMAIL` | no | sender | the inbox for service request notices. If empty, notices go to `VACUA_EMAIL_SENDER`. |
| `VACUA_BASE_URL` | no | empty | the public address used in links. If empty, links use the request address. |
| `VACUA_TRUSTED_PROXY` | no | `no` | trust forwarded https headers only from this proxy. |
| `VACUA_FORM_HOURLY_LIMIT` | no | `2` | posts one address may make per hour on each public form. |
| `VACUA_FORM_DAILY_LIMIT` | no | `10` | posts one address may make per day on each public form. |
| `VACUA_MAIL_HOURLY_LIMIT` | no | `20` | mails the app may send in one hour across all forms. |
| `VACUA_FORM_MIN_SECONDS` | no | `2` | minimum seconds between opening a form and sending it. |
| `VACUA_EMAIL_PROVIDER` | no | `resend` | the mail provider name. Use `log` for local runs. |
| `VACUA_EMAIL_LOG` | no | empty | file path for the log mailer. If empty, log lines go to standard output. |
| `VACUA_OWNER_TOKEN` | no | empty | 32+ characters, opens the private `/owner` page. The blueprint generates it. |
| `VACUA_INTAKE_TOKEN` | no | empty | GitHub token for service request intake. Empty keeps intake off. The token is not set yet; Jermont sets it in Render. Keep it secret. |
| `VACUA_INTAKE_REPO` | no | `KingVacua/pre-push-audit` | repository that receives one dispatch for each valid saved service request. |

Run `python scripts/env_check.py` to check that `render.yaml` and the app agree.
The code for service request intake is in `app/intake.py`.
