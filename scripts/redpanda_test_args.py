"""Print the options a test Redpanda is started with, one argument per line (scripts/test-changed.sh reads them).

    python3 scripts/redpanda_test_args.py KAFKA_PORT REGISTRY_PORT PROXY_PORT USER PASSWORD
    python3 scripts/redpanda_test_args.py --container    # docker run's options for the broker's container instead

The definition is shared/testing/redpanda_options.py, which the pytest-started broker uses too, so the two cannot differ.
Standard library only: the script runs with the system python3.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.testing.redpanda_options import broker_options, container_options


def main(argv: list[str]) -> int:
    if argv[1:] == ["--container"]:
        print("\n".join(container_options()))
        return 0
    kafka, registry, proxy, user, password = argv[1:6]
    print("\n".join(broker_options(int(kafka), int(registry), int(proxy), user, password)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
