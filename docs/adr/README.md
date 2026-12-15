# Architecture Decision Records

Each ADR records one decision of the platform modernisation: the context, the choice, the
alternatives that were rejected, and the consequences. The source of the decisions is the
"Open Decisions and Options" section of the spec in
`.kiro/specs/watermark-platform-modernisation/requirements.md`. All decisions are resolved.

An ADR is not edited after acceptance. To change a decision, add a new ADR that supersedes it and
set the old one to `Superseded by ADR-NNNN`.

| ADR | Decision | Topic | Status |
|---|---|---|---|
| [0001](0001-aws-ecs-fargate.md) | A | Cloud provider and runtime: AWS ECS Fargate | Accepted |
| [0002](0002-terraform.md) | B | IaC tool: Terraform, OpenTofu compatible | Accepted |
| [0003](0003-auth0.md) | C | Identity provider: Auth0 | Accepted |
| [0004](0004-keyed-spread-spectrum.md) | D | Watermark algorithm: keyed spread-spectrum default | Accepted |
| [0005](0005-redis-only.md) | E | Message broker and cache: Redis only | Accepted |
| [0006](0006-repository-layout.md) | F | Repository layout | Accepted |
| [0007](0007-fastapi-stack.md) | G | API framework and data access | Accepted |
| [0008](0008-capacity-based-image-size.md) | H | Image size policy and Reference_Mode | Accepted |
| [0009](0009-redis-durability-celery-delivery.md) | I | Redis durability and Celery delivery settings | Accepted |
| [0010](0010-local-development-stack.md) | J | Local development stack | Accepted |
| [0011](0011-monorepo.md) | n/a | Monorepo instead of one repository per concern | Accepted |

Template for a new ADR: title, Status, Context, Decision, Alternatives considered, Consequences,
Related requirements.
