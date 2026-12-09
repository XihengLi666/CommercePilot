# Security policy

## Supported code

Report issues against the current V4.1 code on `main`. Include the Git commit and the runtime versions. Security fixes are maintained on `main`.

## Reporting a vulnerability

Use [GitHub Security Advisories](https://github.com/XihengLi666/CommercePilot/security/advisories) and select **Report a vulnerability** if the form is available. If it is unavailable, contact [the repository maintainer](https://github.com/XihengLi666) privately through an existing contact channel. A public issue can ask the maintainer to establish a private channel. Keep vulnerability details, credentials, and raw traces out of public issues.

Include the affected component, observed and expected behavior, and a minimal reproduction with synthetic data. Report third-party dependency vulnerabilities to the affected upstream project as well.

## Local demo boundary

Run the API on `127.0.0.1` and PostgreSQL on a private Unix socket. The supplied cluster uses local socket authentication for an isolated, single-user demo. The HTTP session token controls access to its own runs, reports, proposals, and preferences. Use separate application and admin database roles and keep test and evaluation data isolated.

Keep credentials and generated traces out of commits and reports. The optional cloud model and embedding providers receive configured request content, so use only synthetic business data and text without secrets. The demo emits recommendations and local drafts only.
