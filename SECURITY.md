# Security Policy

## Security Architecture

TreeHoster is designed for hosting both public family-history showcases and private family archives:

- **Strict Content Security Policy (CSP)**: Enforced via `django-csp` (`default-src 'none'`, `script-src 'self'`, `style-src 'self'`, zero inline scripts/styles).
- **Sanitized HTML**: User-authored story pages and archival transcriptions are sanitized server-side with `nh3`.
- **Subtree Privacy & Build-Time Pruning**: Living and downstream branches can be hidden at runtime or physically excluded from the database at build time (`prune_to_root: true`).
- **Private Deployment Mode**: Setting `REQUIRE_LOGIN=1` or `require_login: true` gates all views and `/media/` files behind Django authentication (using Nginx `X-Accel-Redirect` in production).

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities. Instead, report the issue privately via GitHub Security Advisories (under the repository's **Security** tab) or contact the maintainer directly. Include a clear description of the issue, steps to reproduce, and any affected versions or deployment configurations.
