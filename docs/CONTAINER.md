# Container

The image runs the same start command as the Render blueprint, from the same
working directory. It runs as a non-root user and contains no build tools.

## Build

```sh
docker build -t vacua-site .
```

The base image is pinned. The builder stage installs `requirements.txt`; the
final stage copies only the installed packages and `app/`.

## Run by hand

Use the settings from `render.yaml` with test values. This one command starts
the site on port 8000:

```sh
docker run --rm -p 8000:8000 \
  -e PORT=8000 \
  -e DATABASE_URL="postgresql://vacua:vacua@host:5432/vacua_test" \
  -e VACUA_SECRET_KEY="local-key-0123456789abcdef" \
  -e VACUA_EMAIL_SENDER="hello@example.com" \
  -e RESEND_API_KEY="re_test" \
  -e VACUA_EMAIL_PROVIDER="log" \
  vacua-site
```

Open `http://127.0.0.1:8000/healthz`. A good answer is HTTP 200 with `ok`.
Add `-e VACUA_OWNER_TOKEN="owner-token-0123456789abcdefghijkl"` to use the owner
page. Keep real keys out of the repo and shell history.

## What the CI job proves

The `container` job builds the image, starts it with a temporary Postgres
service, and passes a settings file built only from the keys in `render.yaml`.
It waits for `/healthz`, then runs the smoke script against the running
container. The smoke check covers health, the home page, one signup, the signup
link page, the leave link, robots, the sitemap, 404, public words and the
security headers. It stops on the first broken answer and prints the response
code and path.

The job also sends two owner login requests to the running container: one with
`X-Forwarded-Proto: https` from the trusted proxy and one without it. It checks
that each cookie works on the next visit, that only the proxy-header request
gets `Secure`, and prints which request kept the cookie. It then sends one real
form post and one script-style post with no person check. It checks that the
real post saves and sends mail, that the script post stays saved as unverified
with `mail not sent`, and prints both results. It starts the image with one
required setting blank and checks that the log names
`missing required setting: DATABASE_URL`. It writes the image size and start
time to the job summary.

The unit tests use the test client and SQLite. They do not prove that the
container image builds, that the installed packages start the app, that the
blueprint start command expands `PORT`, or that the real HTTP headers and
routes work with Postgres.
