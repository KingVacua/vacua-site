# Security headers

One line per header, and why it exists.

- `Content-Security-Policy`: default-src 'self' keeps every resource on our own origin, so a page cannot load a script, style, font or image from anywhere else.
- `Content-Security-Policy` script-src and style-src use a fresh per-response nonce, so inline code runs only when we put it there.
- `Strict-Transport-Security: max-age=31536000; includeSubDomains`: tells browsers to use HTTPS for a year, including subdomains; sent only on HTTPS or trusted-proxy HTTPS.
- `X-Content-Type-Options: nosniff`: stops browsers from guessing a content type and running a file as code.
- `Referrer-Policy: strict-origin-when-cross-origin`: sends only the origin to other sites, not the full page address.
- `X-Frame-Options: DENY`: stops another site from framing these pages; frame-ancestors 'none' in the CSP says the same.
- `Permissions-Policy`: turns off camera, microphone, geolocation and other device features the site does not use.
- `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin` and `X-Permitted-Cross-Domain-Policies: none`: keep our pages and files out of other origins' reach.
- `Cache-Control` and `Pragma`: keep owner, form, token and cookie responses out of caches, and let static files cache for a year.
- `X-Robots-Tag: noindex, nofollow`: keeps owner and status pages out of search results.
- `X-Content-Fingerprint`: marks each response for our own change tracking.
- `Content-Security-Policy-Report-Only` is not sent: reports are accepted at `/csp-report`, but the enforced policy stands on its own.
- `Content-Security-Policy` on ad pages adds `https://pagead2.googlesyndication.com` to script-src, so the Google ad script may run on pages marked Ad.
- `Content-Security-Policy` on ad pages adds `https://pagead2.googlesyndication.com` and `https://googleads.g.doubleclick.net` to img-src, so ad images may load on pages marked Ad.
- `Content-Security-Policy` on ad pages adds `https://pagead2.googlesyndication.com` and `https://ep1.adtrafficquality.google` to connect-src, so the ad script may report on pages marked Ad.
- `Content-Security-Policy` on ad pages adds `https://googleads.g.doubleclick.net` and `https://tpc.googlesyndication.com` to frame-src, so ad frames may load on pages marked Ad.
- Pages without an ad slot keep the strict own-origin policy unchanged.
