# HTTP layer hardening audit

Adversarial audit of `app/main.py`, `app/security.py`, `app/tokens.py`, the
static mount and the canon panel file path. Break tests are in
`tests/test_http_layer_hardening.py`; existing owner, security, response header,
form limit and public copy tests stay in their own files. Public page content,
canon text, workflows, secrets and Render settings did not change.

| Risk | File | Fix | Test | Result |
| --- | --- | --- | --- | --- |
| Path traversal, encoded `..`, backslashes, absolute paths, null bytes or symlinks serve a file outside the static folder | `app/main.py` | Added `SafeStaticFiles`, which accepts only regular files whose resolved real path stays under `app/static/`. It rejects dot segments, backslashes, absolute paths, control bytes including NUL, and symlinks that resolve outside the folder. Missing files and refusals use the existing plain 404 page. | `tests/test_http_layer_hardening.py::test_static_traversal_encoded_backslash_absolute_and_null_never_serve_outside`; `::test_static_symlink_to_outside_and_symlink_directory_are_refused`; `::test_missing_static_file_gives_the_plain_404_page_and_headers` | pass |
| A canon panel file symlink reads JSON from outside its folder | `app/canon.py` | `canon.panel()` refuses a symlink target with one fixed log line and returns `None`, before opening the file. | `tests/test_http_layer_hardening.py::test_canon_panel_symlink_to_outside_file_is_hidden` | pass |
| Body far over the documented limit with `Content-Length` or chunked upload | `app/main.py` | Existing `FormBodyLimitMiddleware` counted both declared and streamed bytes and refused with one plain 413 before form parsing. Tests now cover both forms and confirm no waitlist or service request write and no save call. | `tests/test_http_layer_hardening.py::test_oversized_body_content_length_and_chunked_refused_without_store_write` | pass |
| Wrong or missing `Content-Type`, missing fields, duplicated fields or non-UTF-8 bytes | `app/main.py` | Added a raw body UTF-8 check before form parsing for both public forms and owner actions, and added `_form_is_ambiguous()` to refuse repeated keys and replacement characters. Duplicates and bad bytes get one plain 400 line on public forms and the plain 404 refusal on owner actions. Missing fields keep their existing plain 400 or error redirect. | `tests/test_http_layer_hardening.py::test_wrong_content_type_missing_and_duplicated_fields_refused_without_write`; `::test_non_utf8_form_bytes_refused_plain_without_store_write`; `::test_owner_action_refuses_duplicate_and_non_utf8_form_fields` | fixed |
| Very long URL or query string and many repeated query keys | `app/main.py` | Added `RequestGuardMiddleware` before routing. Request targets over 16,384 bytes get one plain 414 line; more than 64 query parameters get one plain 400 line. The route store read does not run. | `tests/test_http_layer_hardening.py::test_very_long_url_query_and_many_query_keys_refused_before_route_work` | fixed |
| Cross-site public form posts with missing, empty, wrong-host or duplicated `Origin` or `Referer` | `app/main.py` | `_same_origin_values()` now reads every raw header value, refuses duplicates, explicit empty values, `null`, non-http schemes, userinfo and wrong hosts. `FormBodyLimitMiddleware` refuses cross-site form posts with one plain 403 before rate-limit work, body read or store writes. Both public form routes repeat the check. A request with no `Origin` and no `Referer` is still allowed, as documented for command-line checks and existing tests. | `tests/test_http_layer_hardening.py::test_cross_site_bad_origin_and_referer_refused_on_public_forms`; `::test_same_origin_and_missing_origin_policy_for_public_forms`; `::test_owner_actions_refuse_bad_origins_and_keep_missing_origin_policy` | fixed |
| Owner action accepts duplicated or empty origin headers or duplicate form keys | `app/main.py` | The owner action guard now uses the same strict header check (plain 404 refusal) and refuses ambiguous form data before token validation or any read or write. The missing-`Origin` allowance is unchanged. | `tests/test_http_layer_hardening.py::test_owner_actions_refuse_bad_origins_and_keep_missing_origin_policy`; `::test_owner_action_refuses_duplicate_and_non_utf8_form_fields` | fixed |
| Cookies lose `HttpOnly`, `SameSite` or `Secure` when live, including behind a trusted proxy | `app/main.py` | `_cookie_secure()` now accepts the configured `https` base address, a direct https request, or trusted-proxy https. Both the signup removal cookie and the owner cookie use it. No `Domain` is set. Owner cookies remain signed with the owner token, so changing the token invalidates old cookies and form tokens. | `tests/test_http_layer_hardening.py::test_cookie_flags_stay_http_only_same_site_and_secure_when_live`; `::test_owner_cookie_and_form_token_are_invalid_after_owner_token_changes` | fixed |
| Error pages, headers or logs expose a stack trace, local path, token, key, database URL or internal repo name | `app/main.py`, `app/security.py` | Existing security headers wrapper covers success, redirects, 404, form refusals and forced 500 answers. `scrub_access_line()` now also redacts secret query names such as `key`, `secret` and `password`, database URLs and `KingVacua`/`vacua-site` repo names. Tests scan responses, headers and app/access logs after bad requests and a forced 500. | `tests/test_http_layer_hardening.py::test_error_pages_headers_and_logs_never_expose_internal_details` | fixed |
| Token comparisons, bad token values and limits after work | `app/tokens.py`, `app/main.py` | Comparisons stay on `hmac.compare_digest`. `tokens.fingerprint()` now refuses wrong types, empty text and text over 4,096 characters before hashing. The `/leave` route skips the store call for an empty fingerprint. Existing `tokens.parse()` length cap runs before base64 decode. Bad confirm, leave and owner token values keep plain redirects or the plain 404 page. | `tests/test_http_layer_hardening.py::test_tokens_and_owner_helpers_compare_in_constant_time_and_refuse_bad_values`; `::test_bad_token_values_on_routes_are_refused_plainly`; `::test_token_limits_run_before_decode_hash_or_compare` | fixed |
| Owner token stays in page URLs after the cookie is set | `app/main.py` | The owner page and its form actions use only the session cookie and session-bound hidden form token. Action redirects carry only the `done` label. Tests confirm the owner token is absent from the page, action URLs and redirects after the first cookie-setting response. | `tests/test_http_layer_hardening.py::test_owner_token_is_not_kept_in_urls_after_cookie_is_set` | pass |

## Residual notes

- Public forms and owner actions still accept a request with no `Origin` and
  no `Referer`. This was the existing owner-action rule for command-line
  checks, and the audit kept it for public forms too. The request still needs
  valid form data and, for owner actions, the session cookie and matching form
  token. Refusing every request without those headers would be a separate
  policy change.
- The first `/owner?token=...` request still returns the owner page with
  `Set-Cookie` on that URL. Later page loads, action forms and redirects use
  only the cookie and carry no token. A redirect from the login URL to `/owner`
  would clear the address bar but would change the existing login flow and
  tests.
- The request target cap is 16,384 bytes and the query parameter cap is 64.
  These keep the existing 10,000-character owner token refusal test on the
  plain 404 page while refusing oversized URLs before route work.
- The two new plain HTTP refusal lines are `Request is too long.` and
  `Bad request.`. They are not in `app/content.py`, so public page copy did
  not change.
