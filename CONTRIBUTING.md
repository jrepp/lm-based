# Contributing

Thanks for your interest in improving lm-based!

## Ground rules

- This stack runs real model servers, often on a shared host. Prefer small,
  declarative changes — sidecars, policy, and docs over serving logic.
- Generated files are never hand-edited: `llama-swap.yaml`, `clawrouter.json`,
  and anything under `.runtime/`. Change the inputs and regenerate.
- Never commit model weights, secrets, or machine-local paths. Sidecars
  describe the model, not the host; generated config stores env var *names*
  only.
- `runs/` and `artifacts/` contents belong to the machine that produced them;
  don't reference them as if they were part of the repo.

## Setup

Follow the [README quickstart](README.md). The core stack needs only `uv` and
`llama-server`; everything else is an optional extra.

## Before you open a pull request

Run the same checks CI runs:

```bash
uv sync --frozen
uv run --frozen python -m unittest discover -s tests
go test ./...
npm ci --no-fund --no-audit          # in support/pi
node --test support/pi/extensions/*.test.ts support/pi/extensions/*/*.test.ts support/pi/sandbox/*.test.ts
./route-config.py --validate
uv run --no-project --python 3.11 --with docuchango==1.17.1 docuchango validate
uvx --from pre-commit==4.6.1 pre-commit run --all-files
```

## Conventions

- Commit messages are a plain imperative summary line; no co-author trailers.
- To add a model, follow the checklist and sidecar schema in [AGENTS.md](AGENTS.md).
- Decisions and investigations live in `docs-cms/` (ADRs, RFCs, memos). New
  ADRs start as `Proposed` and are accepted only after human review; never
  mark your own proposal `Accepted`.
- Reference docs live in `docs/`; when you add one, index it in
  [docs/README.md](docs/README.md).
- Tests must not depend on live services or on host-global tool configuration.

[AGENTS.md](AGENTS.md) documents the architecture and the agent workflow in
more depth.
