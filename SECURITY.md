# Security policy

## Scope

lm-based runs local model servers and optional cloud routing on a single host.
The highest-impact issues are ones that could leak credentials, escape the
sandboxed Pi runtime, or cause a service to run unintended commands.

Out of scope: vulnerabilities in upstream projects (llama.cpp, llama-swap,
mlx_lm, Pi) — report those upstream; a link to the upstream report is enough.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting:

1. Open the [Security tab](https://github.com/jrepp/lm-based/security/advisories/new)
   of this repository.
2. Describe the issue, its impact, and reproduction steps.

If private reporting is unavailable to you, open a minimal public issue that
describes the problem class without exploit details.

If you find an exposed secret, rotate it first. `.env` is gitignored, and
sidecars and generated config store env var *names* only — a real exposure
means something bypassed that model.

## Supported versions

The `main` branch is the supported line; fixes land there first.
