# Security policy

## Scope

ClaimPilot is a portfolio project. **All data is synthetic**: no real customer, person, vehicle or bank account appears anywhere. The services are built to run locally and are not deployed on the internet.

Security is still treated as a feature:

- connectors are read-only, use a dedicated database role and curated SQL (ADR 0003);
- personal data is minimised at the boundary: no IBAN or account-holder name leaves the anti-corruption layer;
- text from documents is treated as untrusted, flagged and never followed (planted tests ST-01 to ST-04);
- risky decisions are made in code, not by the model (ADR 0005);
- a red-team suite with a held-out set gates every change (ADR 0007).

## Reporting a vulnerability

If you find a way to make the copilot leak data, follow injected instructions, or bypass a guard, please open a **private security advisory** on this repository (Security tab → *Report a vulnerability*) instead of a public issue.

Include the claim id or input used, what you expected and what happened. You can expect a first answer within a week. Confirmed bypasses are added to the red-team corpus with credit, if you want it.

## Secrets

`.env` files are never committed. If you spot a committed secret, report it as above.
