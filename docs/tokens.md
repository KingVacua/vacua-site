# Job-specific access tokens

Tokens are created per job, with a name, a short list of scopes, and an
optional expiry. The plaintext token is shown once, at creation, and is
never stored. Only a salted hash is stored, plus a short prefix and the
last four characters so a token can be recognised in a list.

## Rules

- A token never gets more than its scope allows. Every route that uses a
  token checks the scope and refuses with 403 when it is missing.
- A token can be revoked at any time. It stops working on the next request.
  Revoked tokens stay in the list as revoked, with who revoked them and when.
- Every use writes one audit line: token name, scope, route, result
  (allowed or refused), client address, and the time in Minneapolis time
  with UTC kept behind it.
- The number of tokens stays small and visible on the owner page: name,
  scope, created, last used, revoke button.
- Refuse to create a token with no scope.

## How to update

Tokens are created and revoked from the owner page. The plaintext is
shown only at creation; if it is lost, revoke the token and create a new
one. Do not paste a token into logs, issues or chat.
"""
