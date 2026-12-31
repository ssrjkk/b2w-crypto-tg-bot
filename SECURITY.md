# Security Policy

## Reporting a Vulnerability

Report vulnerabilities through GitHub **Private vulnerability reporting** (Security tab → Report a vulnerability) or by emailing ray013lefe@gmail.com

Do NOT open a public issue for security vulnerabilities.

## Response Time

- Critical: 24 hours
- High: 72 hours
- Medium/Low: 1 week


## Telegram dependency baseline

Use aiogram 3.33.0 or newer. Versions through 3.32.0 are affected by upstream
advisories on token redaction, filter enforcement and webhook validation:
[GHSA-52j5-qrwv-2vf2](https://github.com/aiogram/aiogram/security/advisories/GHSA-52j5-qrwv-2vf2),
[GHSA-fvpw-9jw8-rj3h](https://github.com/aiogram/aiogram/security/advisories/GHSA-fvpw-9jw8-rj3h),
[GHSA-hv98-r5fx-wc83](https://github.com/aiogram/aiogram/security/advisories/GHSA-hv98-r5fx-wc83).
A successful dependency audit alone is not a substitute for this minimum supported
version.
