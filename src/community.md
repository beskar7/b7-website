---
title: Community
description: How to reach the beskar7 maintainers, join the community meeting, report a security issue and contribute.
hide:
  - navigation
---

# Community

beskar7 is developed in the open under the Apache License 2.0. Issues, pull requests and the community meeting are open to everyone.

## Community meeting

Everyone is welcome at the beskar7 Planning and Community Meeting, where the maintainers plan the next releases and anyone can bring a question, a BMC that misbehaves or a proposal.

[Add the meeting to your calendar](https://calendar.google.com/calendar/event?action=TEMPLATE&tmeid=N292ZTg3NmpsYWVyYjJtbjIxMmI2YmFjcThfMjAyNjEyMTVUMTM0NTAwWiAyZThhNTc5YTJjNDNhYWU3MzczOTQ3NDcwNDRhMWEyY2Y2MGI3MDdkMWUxZTRmMmYzZmMyOTVlYzAyZTUyZDBiQGc&tmsrc=2e8a579a2c43aae737394747044a1a2cf60b707d1e1e4f2f3fc295ec02e52d0b%40group.calendar.google.com&scp=ALL){ .md-button .md-button--primary }

## Issues and questions

Open every issue in [beskar7/beskar7](https://github.com/beskar7/beskar7/issues), including issues about the inspector. Say which beskar7 and inspector versions you run, and paste the `PhysicalHost` and `Beskar7Machine` conditions: they name the reason a run stopped.

## Security issues

Do not open a public issue for a vulnerability. Report it privately through [GitHub Security Advisories](https://github.com/beskar7/beskar7/security/advisories/new), which only the maintainers can see. The [security policy](https://github.com/beskar7/beskar7/blob/main/SECURITY.md) lists the supported versions and what to expect after you report.

## Contributing

Bug fixes and documentation corrections can go straight to a pull request. Open an issue first for an API change, a new CRD field or anything that touches the controller–inspector contract. [CONTRIBUTING.md](https://github.com/beskar7/beskar7/blob/main/CONTRIBUTING.md) lists the checks to run before a pull request and the parts of the code that carry constraints the code alone does not show.

This website has its own repository, [beskar7/b7-website](https://github.com/beskar7/b7-website). Every page has an edit link at the top.

The project follows a [Code of Conduct](https://github.com/beskar7/beskar7/blob/main/CODE_OF_CONDUCT.md).

## Repositories

| Repository | What it holds |
|---|---|
| [beskar7/beskar7](https://github.com/beskar7/beskar7) | The controller, the CRDs, the Helm chart and these docs' source of truth |
| [beskar7/beskar7-inspector](https://github.com/beskar7/beskar7-inspector) | The kernel and initramfs a host boots to report its hardware and write its image |
| [beskar7/design](https://github.com/beskar7/design) | The design system this site is painted with |
| [beskar7/b7-website](https://github.com/beskar7/b7-website) | This website |

## Maintainers

| Name | GitHub | Organization |
|---|---|---|
| William Rizzo | [wrkode](https://github.com/wrkode) | Mirantis |
| Bohdan Leshchenko | [thebhdn](https://github.com/thebhdn) | Clastix |
| Patryk Rostkowski | [patrostkowski](https://github.com/patrostkowski) | Clastix |

[MAINTAINERS.md](https://github.com/beskar7/beskar7/blob/main/MAINTAINERS.md) says how maintainers are chosen.

## Acknowledgements

beskar7 learns from [Tinkerbell](https://tinkerbell.org/), [Metal³](https://metal3.io/) and [Cluster API](https://cluster-api.sigs.k8s.io/).
