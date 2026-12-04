# Security policy

## Reporting a vulnerability

**Please report it privately, not in a public issue or pull request.**

Use GitHub's private vulnerability reporting: open the repository's **Security** tab, choose **Report a
vulnerability**, and fill in the form. Only the maintainers can see it. If you can't see that button, open a public
issue that says only "I have a security report" (no details), and a maintainer will start a private advisory with you.

A useful report says:

- what you found and where (file, route or container, and the commit or version you tried);
- the steps to reproduce it, or a short proof of concept;
- what an attacker gains (read someone's recordings, run code, take over an account, and so on);
- anything you already know about a fix.

Please don't test against a stack that isn't yours, don't read or keep other people's data, and give us a reasonable
time to fix the problem before you publish it.

## What to expect

This is a small project with one maintainer, so these are targets, not guarantees:

| Step | Target |
|---|---|
| We acknowledge your report | within 7 days |
| We tell you whether we think it is a vulnerability, and how serious | within 14 days |
| A fix is released, or we agree a date with you | within 90 days (sooner for serious ones) |

We publish the fix and a GitHub security advisory together, and credit you if you want to be named. We follow
coordinated disclosure: please wait for the advisory (or the 90 days, whichever is first) before you go public.

## Supported versions

Only the latest code on `main` is supported. There are no long-lived release branches: a fix lands on `dev`, then
`main`, and you update by pulling and rebuilding (`docker compose up -d --build`). Older tags don't get patches.

| Version | Supported |
|---|---|
| `main` (latest) | yes |
| anything older | no |

## What is in scope

The game server (`karaoke_app`), the two audio services, the player and phone pages, the compose files and the
container setup in this repository. Out of scope: weaknesses in the third-party software it runs on (Redpanda, MinIO,
Postgres, Caddy, Docker, your browser), which you should report to their own projects, and problems that need
physical or root access to the machine running the game.

## How the project handles security

How the game is hardened, and what each protection does and doesn't cover, is written down in
[docs/security/](docs/security/): API keys and routes, hosts, sessions and passkeys, uploads and paths, phone rooms,
the [MCP server](docs/security/mcp-server.md), containers and the network, logging and personal data, dependencies, and
the static scans. It is also a good starting point if you want to know where to look.

Two things are on you when you run the game for others: keep `.env` private (it holds every secret) and don't put the
plain HTTP port on the open internet; use the `https` profile and a network you trust ([docs/https.md](docs/https.md)).
