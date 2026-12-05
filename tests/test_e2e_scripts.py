"""The browser tests under frontend/e2e run under the page policy, which forbids eval.

Playwright's ``waitForFunction`` compiles its predicate with eval, so the accounts spec waits with ``expect``'s retries
instead, and ``night.mjs`` polls ``evaluate``. The spec talks to the e2e stack's game, which has no policy of its own
(Caddy adds it in production), so it applies the policy to the pages it loads, as ``static.mjs`` does for smoke and night.
"""

import re
from pathlib import Path

E2E = Path(__file__).resolve().parents[1] / "frontend" / "e2e"


ACCOUNTS = "specs/accounts.spec.mjs"


def test_the_accounts_and_night_tests_do_not_wait_with_eval() -> None:
    for name in (ACCOUNTS, "night.mjs"):
        assert not re.search(r"\.waitForFunction\(", (E2E / name).read_text()), f"{name} uses waitForFunction"


def test_the_accounts_test_serves_its_pages_under_the_policy() -> None:
    script = (E2E / ACCOUNTS).read_text()
    assert 'from "../static.mjs"' in script, "it should use the policy static.mjs reads from csp.txt"
    assert "context.route(" in script, "it should add the policy to the game's responses"
    assert 'from "../harness/fixtures.mjs"' in script, "a policy violation should fail the run (the harness's open)"


def test_the_policy_is_exported_for_the_tests_that_proxy_a_live_game() -> None:
    assert re.search(r"export const policy\b", (E2E / "static.mjs").read_text())
