# Contributing to the beskar7 website

Thanks for helping. This repository holds the website; the code it documents lives in [beskar7/beskar7](https://github.com/beskar7/beskar7).

## Ground rules

- **The code wins.** A page says what the release in `BESKAR7_VERSION` does. Check a claim against that release's code (`api/v1beta2/`, `controllers/`, `cmd/manager/`, `charts/beskar7/`) before you write it, not against older docs. Do not document unreleased behaviour.
- **Fix it upstream too.** A correction to a page under `src/docs/` usually belongs in `docs/` of `beskar7/beskar7` as well. Say in the pull request whether you opened one there.
- **Paint with tokens.** Colours, type and spacing come from the design system's tokens (`var(--token)`). Do not add a hex value, a font host or a shadow. To change the design, change [beskar7/design](https://github.com/beskar7/design) and run `make sync-design`.
- **Write for operators.** Say what the system does and what to do next, in the API's words (PhysicalHost, Beskar7Machine, InUse). No secrets in examples, no wordplay on the name.

## Before you open a pull request

```bash
make check
```

It builds the site with `--strict` and checks every internal link, anchor and asset. CI runs the same, and also fails when the generated CRD reference is stale (`make generate-crds`).

## Commits

Commits follow [Conventional Commits](https://www.conventionalcommits.org/) (`docs:`, `feat:`, `fix:`, `chore:`, `ci:`) and carry a [Developer Certificate of Origin](https://developercertificate.org/) sign-off:

```bash
git commit -s -m "docs: describe the cleaning timeout"
```

The sign-off certifies that you wrote the change or have the right to submit it under the project's licence.
