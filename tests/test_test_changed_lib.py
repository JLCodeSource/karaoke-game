"""scripts/test-changed-lib.sh: which base a run diffs against, how a run is named, and when its checks may be skipped."""

import contextlib
import os
import re
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.git_support import without_git_env
from tests.script_support import fake_on_path, script_function

LIB = Path(__file__).resolve().parent.parent / "scripts" / "test-changed-lib.sh"


@pytest.fixture(autouse=True)
def private_fullcheck_lock(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run of the script in a test takes a lock of its own, never the real one: a full check holding that (the one that
    runs these tests, or another worktree's) would make the test wait for it."""
    monkeypatch.setenv("KARAOKE_FULLCHECK_LOCK", str(tmp_path_factory.mktemp("lock") / "fullcheck.lock"))


@pytest.fixture(autouse=True)
def as_a_pre_push_hook_runs_it(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Git exports GIT_DIR to its hooks, and the pre-push hook runs scripts/test-changed.sh and so these tests. Every test
    here runs with GIT_DIR naming a scratch repo that stands for the real one; what the tests do to their own temp repos
    must never reach it (it once flipped the real repo's core.bare to true, breaking every worktree)."""
    real = tmp_path_factory.mktemp("stands-for-the-real-repo")
    subprocess.run(["git", "init", "-q", "-b", "main", str(real)], check=True, env=without_git_env())  # noqa: S603, S607
    monkeypatch.setenv("GIT_DIR", str(real / ".git"))
    yield real
    config = subprocess.run(
        ["git", "config", "--get", "core.bare"],  # noqa: S607
        cwd=real, capture_output=True, text=True, check=True, env=without_git_env(),
    )  # fmt: skip
    assert config.stdout.strip() == "false", "a test's git call reached the repo GIT_DIR named"
    assert not (real / ".git" / "refs" / "remotes").exists()


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],  # noqa: S607
        cwd=repo, check=True, capture_output=True, text=True, env=without_git_env(),
    )  # fmt: skip
    return result.stdout.strip()


def commit(repo: Path, name: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", name)


def sh(repo: Path, script: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", "-c", f'source "{LIB}"; {script}'],  # noqa: S607
        cwd=repo, capture_output=True, text=True, env=clean_env(**env),
    )  # fmt: skip


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A clone whose origin has main and a dev that is ahead of it."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    commit(origin, "README.txt")
    git(origin, "checkout", "-qb", "dev")
    commit(origin, "shared/utils/a.py")
    git(origin, "checkout", "-q", "main")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, env=without_git_env())  # noqa: S603, S607
    git(clone, "fetch", "-q", "origin")
    return clone


def cut_from_dev(repo: Path, changed_file: str = "notes_service/x.py") -> None:
    """Check out `feat`, cut from dev, with one commit that changes CHANGED_FILE."""
    git(repo, "checkout", "-qb", "feat", "origin/dev")
    commit(repo, changed_file)


def changed(repo: Path, base: str) -> list[str]:
    return git(repo, "diff", "--name-only", f"{base}...HEAD").splitlines()


def test_a_branch_cut_from_dev_diffs_against_dev_so_only_its_own_file_counts(repo: Path) -> None:
    cut_from_dev(repo)
    base = sh(repo, "pick_base").stdout.strip()
    assert base == "origin/dev"
    assert changed(repo, base) == ["notes_service/x.py"]


def test_the_full_level_diffs_against_main_even_when_dev_exists(repo: Path) -> None:
    git(repo, "checkout", "-qb", "feat", "origin/dev")
    assert sh(repo, "pick_base full").stdout.strip() == "origin/main"


def test_an_explicit_base_wins_over_the_default(repo: Path) -> None:
    assert sh(repo, "pick_base full", BASE="origin/dev").stdout.strip() == "origin/dev"


def test_without_a_dev_branch_the_base_is_main(repo: Path) -> None:
    git(repo, "update-ref", "-d", "refs/remotes/origin/dev")
    assert sh(repo, "pick_base").stdout.strip() == "origin/main"


def test_run_names_differ_between_worktrees_and_between_runs(repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "other-worktree"
    git(repo, "worktree", "add", "-q", "-b", "wt", str(other), "origin/dev")
    here = sh(repo, "run_name").stdout.strip()
    there = sh(other, "run_name").stdout.strip()
    again = sh(repo, "run_name").stdout.strip()
    assert here.startswith("karaoke-ci-")
    assert there.startswith("karaoke-ci-")
    assert len({here, there, again}) == 3


def test_a_run_name_is_a_valid_compose_project_name(repo: Path) -> None:
    name = sh(repo, "run_name").stdout.strip()
    assert name == name.lower()
    assert all(c.isalnum() or c in "-_" for c in name)


def stamps(repo: Path) -> list[Path]:
    """The recorded passes, one file per tree, in the clone's common git dir."""
    folder = repo / ".git" / "karaoke-fullcheck"
    return sorted(folder.iterdir()) if folder.exists() else []


def record(repo: Path, mode: str) -> None:
    """Record a pass of the tree HEAD has now, as a run that started on it records it at its end."""
    assert sh(repo, f'record_pass "{mode}" "$(head_tree)"').returncode == 0


def passed(repo: Path, mode: str) -> bool:
    return sh(repo, f'passed_before "{mode}"').returncode == 0


def test_a_recorded_pass_skips_the_checks_for_the_same_tree_and_mode(repo: Path) -> None:
    cut_from_dev(repo)
    assert not passed(repo, "quick")
    record(repo, "quick")
    assert passed(repo, "quick")
    assert not passed(repo, "e2e")  # a stronger mode is not covered by a weaker one
    commit(repo, "notes_service/y.py")
    assert not passed(repo, "quick")  # a new tree is not covered


def test_a_new_commit_with_the_same_tree_is_covered(repo: Path) -> None:
    """A merge that changes nothing (dev had not moved) has the tree the branch already passed."""
    cut_from_dev(repo)
    record(repo, "everything e2e")
    git(repo, "commit", "-q", "--allow-empty", "-m", "same tree, new commit")
    assert passed(repo, "everything e2e")


def test_a_pass_recorded_in_one_worktree_covers_the_same_tree_in_another(repo: Path, tmp_path: Path) -> None:
    cut_from_dev(repo)
    record(repo, "everything e2e")
    review = tmp_path / "review"
    git(repo, "worktree", "add", "-q", "--detach", str(review), "feat")
    assert passed(review, "everything e2e")


@pytest.mark.parametrize("asked", ["quick", "e2e", "everything", "everything e2e"])
def test_a_pass_covers_a_mode_that_asks_for_no_more_than_it_ran(repo: Path, asked: str) -> None:
    record(repo, "everything e2e")
    assert passed(repo, asked)


@pytest.mark.parametrize(("recorded", "asked"), [
    ("everything e2e", "images e2e"),
    ("e2e", "everything e2e"),
    ("quick", "everything"),
])  # fmt: skip
def test_a_pass_never_covers_a_mode_that_asks_for_more(repo: Path, recorded: str, asked: str) -> None:
    record(repo, recorded)
    assert not passed(repo, asked)


def test_a_pass_of_the_changed_areas_covers_only_the_same_base(repo: Path) -> None:
    """Without `everything` a run tests what differs from its base: the same tree against another base is another test."""
    record(repo, "base:aaa")
    assert passed(repo, "base:aaa")
    assert not passed(repo, "base:bbb")


def test_a_pass_of_everything_covers_any_base(repo: Path) -> None:
    record(repo, "everything e2e")
    assert passed(repo, "base:bbb e2e")


def test_a_quick_pass_is_not_reused_once_dev_has_moved(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    assert stubbed_run(repo, tmp_path)[0] == 0
    assert stubbed_run(repo, tmp_path)[2] == []  # the same tree and base: skipped
    origin = tmp_path / "origin"
    git(origin, "checkout", "-q", "dev")
    commit(origin, "notes_service/elsewhere.py")
    git(repo, "fetch", "-q", "origin")
    assert stubbed_run(repo, tmp_path)[2] != []


def test_the_recorded_pass_is_printed_with_its_mode_and_commit(repo: Path) -> None:
    record(repo, "everything e2e")
    result = sh(repo, "passed_before quick")
    assert "everything e2e" in result.stdout
    assert git(repo, "rev-parse", "HEAD") in result.stdout


def test_a_pass_is_not_recorded_when_the_tree_changed_during_the_run(repo: Path) -> None:
    started_on = git(repo, "rev-parse", "HEAD^{tree}")
    commit(repo, "notes_service/x.py")
    sh(repo, f"record_pass quick {started_on}")
    assert stamps(repo) == []
    assert not passed(repo, "quick")


def test_a_dirty_tree_never_counts_as_passed(repo: Path) -> None:
    record(repo, "quick")
    (repo / "README.txt").write_text("edited")
    assert not passed(repo, "quick")


def test_a_dirty_tree_is_never_recorded(repo: Path) -> None:
    (repo / "README.txt").write_text("edited")
    sh(repo, 'record_pass quick "$(head_tree)"')
    assert stamps(repo) == []


def needs_e2e(repo: Path, *files: str) -> bool:
    """Whether the shell function container_changed accepts this list of changed files."""
    return sh(repo, f"printf '%s\\n' {' '.join(files)} | container_changed").returncode == 0


@pytest.mark.parametrize(
    "changed_file",
    [
        "docker-compose.yml",
        "docker-compose.e2e.yml",
        "docker-compose.cache.yml",
        "karaoke_app/Dockerfile",
        "separation_service/Dockerfile",
        "notes_service/Dockerfile",
        "ops/Caddyfile",
        "ops/deploy/run.sh",
        ".env.example",
        "tests/e2e/test_pipeline.py",
    ],
)
def test_a_container_path_needs_the_e2e_pipeline(repo: Path, changed_file: str) -> None:
    assert needs_e2e(repo, "README.md", changed_file)


@pytest.mark.parametrize(
    "changed_file",
    [
        "karaoke_app/main.py",
        "frontend/js/app.ts",
        "docs/testing.md",
        "tests/test_caddyfile.py",
        "scripts/push.sh",
        "shared/a.py",
        "opsy/x",
        "x/ops/y",
    ],
)
def test_other_paths_stay_on_the_fast_level(repo: Path, changed_file: str) -> None:
    assert not needs_e2e(repo, changed_file)


def test_a_change_list_with_no_files_needs_no_e2e(repo: Path) -> None:
    assert not needs_e2e(repo)


SCRIPTS = LIB.parent


def clean_env(**env: str) -> dict[str, str]:
    """The environment without what a run by hand sets (TEST_EVERYTHING, TEST_RERUN, BASE, the slot, job and shard counts)
    and git's GIT_DIR and kin."""
    by_hand = ("TEST_EVERYTHING", "TEST_RERUN", "BASE", "KARAOKE_TEST_SLOTS", "KARAOKE_TEST_JOBS", "KARAOKE_E2E_SHARDS")
    kept = {k: v for k, v in without_git_env().items() if k not in by_hand}
    return {**kept, **env}


def install_scripts(repo: Path) -> None:
    """Untracked copies of the scripts, so a run inside the clone is the real script on a throwaway history."""
    (repo / "scripts").mkdir(exist_ok=True)
    for name in ("test-changed.sh", "test-changed-lib.sh"):
        (repo / "scripts" / name).write_text((SCRIPTS / name).read_text())
    (repo / "scripts" / "test-changed.sh").chmod(0o755)


def plan(repo: Path, *args: str, **env: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["bash", "scripts/test-changed.sh", "--plan", *args],  # noqa: S607
        cwd=repo, capture_output=True, text=True, check=True, env=clean_env(**env),
    )  # fmt: skip
    return result.stdout.strip().splitlines()[-1]


def branch_changing(repo: Path, changed_file: str) -> None:
    """Cut `feat` from dev with one changed file, and the real scripts installed."""
    cut_from_dev(repo, changed_file)
    install_scripts(repo)


def feature_branch(repo: Path) -> None:
    branch_changing(repo, "notes_service/x.py")


def test_a_branch_cut_from_dev_with_one_changed_file_plans_only_that_area(repo: Path) -> None:
    feature_branch(repo)
    line = plan(repo)
    assert "base=origin/dev" in line
    assert "areas=notes_service" in line


def test_a_change_to_the_mcp_server_plans_only_its_own_area(repo: Path) -> None:
    """The MCP server is a client of the API: its own suite runs, and nothing else."""
    branch_changing(repo, "mcp_service/server.py")
    assert plan(repo).endswith(" areas=mcp_service e2e=skip")


def test_the_full_level_plans_against_main(repo: Path) -> None:
    feature_branch(repo)
    line = plan(repo, "--images", "--e2e")
    assert "base=origin/main" in line
    assert "areas=shared" in line  # dev's shared/ change is part of the dev -> main diff


def test_two_runs_at_once_in_separate_worktrees_get_their_own_projects(repo: Path, tmp_path: Path) -> None:
    feature_branch(repo)
    other = tmp_path / "second-worktree"
    git(repo, "worktree", "add", "-q", "-b", "feat2", str(other), "feat")
    install_scripts(other)
    runs = [
        subprocess.Popen(
            ["bash", "scripts/test-changed.sh", "--plan"],  # noqa: S607
            cwd=tree,
            stdout=subprocess.PIPE,
            env=clean_env(),
            text=True,
        )
        for tree in (repo, other)
    ]
    outputs = [run.communicate()[0].strip() for run in runs]
    assert [run.returncode for run in runs] == [0, 0]
    projects = {line.split("project=")[1].split()[0] for line in outputs}
    assert len(projects) == 2


def areas_of(line: str) -> list[str]:
    return line.split("areas=")[1].split()


@pytest.mark.parametrize("changed_file", ["tests/test_new_thing.py", "scripts/helper.py", "tests/batch_support.py"])
def test_a_changed_root_test_or_script_selects_the_root_tests(repo: Path, changed_file: str) -> None:
    branch_changing(repo, changed_file)
    assert "root" in areas_of(plan(repo))


def test_root_tests_are_selected_when_everything_is_tested(repo: Path) -> None:
    feature_branch(repo)
    assert "root" not in areas_of(plan(repo))
    assert "root" in areas_of(plan(repo, TEST_EVERYTHING="1"))


@pytest.mark.parametrize("changed_file", ["frontend/js/app.ts", "karaoke_app/main.py", "tests/e2e/test_pipeline.py"])
def test_a_change_elsewhere_does_not_select_the_root_tests(repo: Path, changed_file: str) -> None:
    branch_changing(repo, changed_file)
    assert "root" not in areas_of(plan(repo))


STUBS = ("uv", "uvx", "python3")


def path_with(bin_dir: Path) -> str:
    """PATH with bin_dir (holding stub tools) in front of the real one."""
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


def stub_tool(bin_dir: Path, name: str, body: str) -> None:
    """An executable `name` in bin_dir whose whole behaviour is the shell snippet `body`."""
    stub = bin_dir / name
    stub.write_text(f"#!/bin/sh\n{body}\n")
    stub.chmod(0o755)


def logging_stubs(tmp_path: Path, names: tuple[str, ...], fail: str = "") -> tuple[Path, Path]:
    """A fresh bin folder whose NAMES each append their command line to a fresh log (FAIL, when named, then exits 1).
    Return the folder and the log."""
    bin_dir, log = tmp_path / "stub-bin", tmp_path / "calls.log"
    bin_dir.mkdir(exist_ok=True)
    log.unlink(missing_ok=True)
    for name in names:
        stub_tool(bin_dir, name, f'echo "{name} $*" >> "{log}"' + ("; exit 1" if name == fail else ""))
    return bin_dir, log


def logged_calls(log: Path) -> list[str]:
    return log.read_text().splitlines() if log.exists() else []


def run_with_stubbed_tools(repo: Path, tmp_path: Path) -> list[str]:
    """Run the real script with uv, uvx and python3 replaced by stubs that only log their command line; return the log."""
    bin_dir, log = logging_stubs(tmp_path, STUBS)
    subprocess.run(
        ["bash", "scripts/test-changed.sh"],  # noqa: S607
        cwd=repo, capture_output=True, text=True, check=True,
        env=clean_env(PATH=path_with(bin_dir)),
    )  # fmt: skip
    return logged_calls(log)


def root_pytest_calls(calls: list[str]) -> list[str]:
    return [c for c in calls if "pytest" in c and " tests " in f"{c} " and "--ignore=tests/e2e" in c]


def test_the_root_tests_run_under_coverage_and_reach_the_gate(repo: Path, tmp_path: Path) -> None:
    branch_changing(repo, "tests/test_new_thing.py")
    calls = run_with_stubbed_tools(repo, tmp_path)
    (root_run,) = root_pytest_calls(calls)
    assert "coverage run --source=scripts" in root_run
    assert "--ignore=tests/shared" in root_run
    assert "--ignore=tests/utils" in root_run
    (gate,) = [c for c in calls if "coverage_gate.py" in c]
    assert "root=coveragepy:" in gate


def test_a_branch_that_leaves_the_root_tests_alone_does_not_run_them(repo: Path, tmp_path: Path) -> None:
    branch_changing(repo, "prototypes/wasm-pitch/bench.mjs")
    calls = run_with_stubbed_tools(repo, tmp_path)
    assert root_pytest_calls(calls) == []
    assert not [c for c in calls if "root=coveragepy:" in c]


def owners_under(root: Path) -> set[int]:
    return {path.lstat().st_uid for path in [root, *root.rglob("*")]}


def test_a_node_container_leaves_only_files_owned_by_the_caller(tmp_path: Path) -> None:
    """The player step's container used to run as root, so `git worktree remove` failed on what it left behind."""
    work = tmp_path / "frontend"
    work.mkdir()
    script = 'mkdir -p node_modules/pkg coverage && touch node_modules/pkg/x coverage/y && echo ok > "$HOME/home-is-writable"'
    result = sh(work, f"node_docker node:24 \"{work}\" bash -c '{script}'")
    assert result.returncode == 0, result.stderr
    assert (work / "node_modules" / "pkg" / "x").exists()
    assert owners_under(work) == {os.getuid()}


def test_the_script_runs_its_node_containers_through_node_docker() -> None:
    """A bare `docker run` of a node or playwright image would run as root again."""
    script = (SCRIPTS / "test-changed.sh").read_text()
    bare = [line for line in script.splitlines() if "docker run --rm" in line and ("node:" in line or "playwright" in line)]
    assert bare == []


def npm_homes(docker_log: Path) -> list[str]:
    """The HOME each node container was given, from the calls the fake docker recorded (see with_fake_docker)."""
    return [env for call in docker_calls(docker_log) for env in option_values(call, "-e") if env.startswith("HOME=")]


def test_concurrent_node_containers_do_not_share_an_npm_cache(repo: Path, tmp_path: Path, docker_log: Path) -> None:
    """HOME=/tmp made every run's npm cache /tmp/.npm: two runs at once raced on it (npm exits with -errno, e.g. 243)."""
    work = tmp_path / "frontend"
    work.mkdir()
    sh(repo, f'node_docker node:24 "{work}" true; node_docker node:24 "{work}" true', **with_fake_docker(docker_log))
    homes = npm_homes(docker_log)
    assert len(homes) == 2
    assert len(set(homes)) == 2
    assert "HOME=/tmp" not in homes


def test_a_node_containers_npm_home_is_made_under_tmpdir_and_removed_after(
    repo: Path, tmp_path: Path, docker_log: Path
) -> None:
    """A hard-coded /tmp filled the per-user /tmp quota though the run had pointed TMPDIR at a disk; the home goes after."""
    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()
    work = tmp_path / "frontend"
    work.mkdir()
    sh(repo, f'node_docker node:24 "{work}" true', TMPDIR=str(tmpdir), **with_fake_docker(docker_log))
    (home,) = npm_homes(docker_log)
    assert Path(home.removeprefix("HOME=")).parent == tmpdir
    assert list(tmpdir.iterdir()) == []


def test_a_failing_step_names_itself_even_when_the_tool_prints_nothing(repo: Path, tmp_path: Path) -> None:
    """The player step once exited 243 with no output at all: the script now says which section and command failed."""
    branch_changing(repo, "notes_service/x.py")
    bin_dir = tmp_path / "failing-bin"
    bin_dir.mkdir()
    stub_tool(bin_dir, "uvx", "exit 243")
    result = subprocess.run(
        ["bash", "scripts/test-changed.sh"],  # noqa: S607
        cwd=repo, capture_output=True, text=True,
        env=clean_env(PATH=path_with(bin_dir)),
    )  # fmt: skip
    assert result.returncode == 243
    assert "test-changed: FAILED (exit 243) in section 'lint'" in result.stderr
    assert "uvx" in result.stderr


def clean_branch(repo: Path) -> None:
    """`feat` changing only a workflow file (no service area, so the stubbed tools are all a run calls), with the real
    scripts installed and kept out of `git status`: a recorded pass needs a clean tree."""
    branch_changing(repo, ".github/workflows/x.yml")
    (repo / ".git" / "info" / "exclude").write_text("/scripts/\n")


def stubbed_run(repo: Path, tmp_path: Path, *args: str, fail: bool = False, **env: str) -> tuple[int, str, list[str]]:
    """Run the real script with the STUBS logging their command lines (uvx failing when FAIL); return its exit code, its
    output and the tools it called."""
    bin_dir, log = logging_stubs(tmp_path, STUBS, fail="uvx" if fail else "")
    result = subprocess.run(  # noqa: S603 -- arguments from the tests
        ["bash", "scripts/test-changed.sh", *args],  # noqa: S607
        cwd=repo, capture_output=True, text=True,
        env=clean_env(PATH=path_with(bin_dir), **env),
    )  # fmt: skip
    return result.returncode, result.stdout + result.stderr, logged_calls(log)


def test_pushing_a_tree_that_passed_the_full_check_runs_nothing_and_shows_the_pass(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    record(repo, "everything e2e")
    status, output, calls = stubbed_run(repo, tmp_path)
    assert (status, calls) == (0, [])
    assert "already passed" in output
    assert "everything e2e" in output
    assert git(repo, "rev-parse", "HEAD^{tree}") in output


def test_a_review_of_a_tree_that_already_passed_everything_runs_nothing(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    record(repo, "everything e2e")
    git(repo, "commit", "-q", "--allow-empty", "-m", "the reviewer's merge, changing nothing")
    status, _, calls = stubbed_run(repo, tmp_path, "--e2e", TEST_EVERYTHING="1")
    assert (status, calls) == (0, [])


def test_testing_everything_reruns_a_tree_that_passed_only_the_quick_checks(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    record(repo, "quick")
    _, _, calls = stubbed_run(repo, tmp_path, TEST_EVERYTHING="1")
    assert calls != []


def test_test_rerun_runs_a_tree_that_already_passed(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    record(repo, "everything e2e")
    _, _, calls = stubbed_run(repo, tmp_path, TEST_RERUN="1")
    assert calls != []


def test_a_changed_tree_runs_the_checks_again(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    record(repo, "everything e2e")
    commit(repo, ".github/workflows/y.yml")
    _, _, calls = stubbed_run(repo, tmp_path)
    assert calls != []


def test_a_passing_run_is_recorded_and_the_next_run_of_its_tree_skips(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    status, _, calls = stubbed_run(repo, tmp_path)
    assert (status, calls != []) == (0, True)
    assert len(stamps(repo)) == 1
    status, _, calls = stubbed_run(repo, tmp_path)
    assert (status, calls) == (0, [])


def test_a_failed_run_records_nothing(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    status, _, _ = stubbed_run(repo, tmp_path, fail=True)
    assert status != 0
    assert stamps(repo) == []


SAMPLE_CONTAINER_FILES = ["ops/Caddyfile", "docker-compose.yml", "notes_service/Dockerfile", ".env.example"]


def e2e_of(line: str) -> str:
    return line.partition("e2e=")[2].split()[0] if "e2e=" in line else "(no e2e= in the plan)"


@pytest.mark.parametrize("changed_file", SAMPLE_CONTAINER_FILES)
def test_a_container_change_runs_the_e2e_section_without_any_flag(repo: Path, changed_file: str) -> None:
    branch_changing(repo, changed_file)
    assert e2e_of(plan(repo)) == "run"


def test_a_code_only_change_skips_the_e2e_section_without_the_flag(repo: Path) -> None:
    feature_branch(repo)
    assert e2e_of(plan(repo)) == "skip"


@pytest.mark.parametrize("changed_file", SAMPLE_CONTAINER_FILES)
def test_testing_everything_still_runs_e2e_when_the_branch_changes_a_container(repo: Path, changed_file: str) -> None:
    branch_changing(repo, changed_file)
    assert e2e_of(plan(repo, TEST_EVERYTHING="1")) == "run"


def test_testing_everything_without_a_container_change_skips_e2e_unless_asked(repo: Path) -> None:
    feature_branch(repo)
    assert e2e_of(plan(repo, TEST_EVERYTHING="1")) == "skip"
    assert e2e_of(plan(repo, "--e2e", TEST_EVERYTHING="1")) == "run"


def test_the_e2e_flag_still_runs_the_pipeline_when_the_code_changed(repo: Path) -> None:
    feature_branch(repo)
    assert e2e_of(plan(repo, "--e2e")) == "run"


def test_the_e2e_flag_skips_the_pipeline_when_nothing_it_covers_changed(repo: Path) -> None:
    branch_changing(repo, "frontend/js/app.ts")
    assert e2e_of(plan(repo, "--e2e", BASE="origin/dev")) == "skip"


CI = LIB.parent.parent / ".github" / "workflows" / "ci.yml"


def test_ci_asks_the_script_whether_a_pull_request_into_dev_needs_e2e() -> None:
    """One rule, in container_changed: the workflow runs the script's plan and keeps no path list of its own."""
    text = CI.read_text()
    assert "scripts/test-changed.sh --plan" in text
    assert "e2e=run" in text
    assert "Dockerfile" not in text.replace("Dockerfiles", "")  # no second copy of the container paths


FAKE_DOCKER = """#!/usr/bin/env bash
# Records each call's arguments, one per line, then a blank line; `volume ls` answers with what $LEFTOVER_VOLUMES names
printf '%s\\n' "$@" >>"$DOCKER_LOG"
echo >>"$DOCKER_LOG"
if [ "$1 $2" = "volume ls" ] && [ -n "${LEFTOVER_VOLUMES:-}" ]; then printf '%s\\n' $LEFTOVER_VOLUMES; fi
"""


@pytest.fixture
def docker_log(tmp_path: Path) -> Path:
    """Where the fake docker that with_fake_docker puts first on PATH records its calls (see docker_calls)."""
    return tmp_path / "docker.log"


def with_fake_docker(docker_log: Path) -> dict[str, str]:
    return {"PATH": fake_on_path(docker_log.parent, "docker", FAKE_DOCKER), "DOCKER_LOG": str(docker_log)}


def docker_calls(docker_log: Path) -> list[list[str]]:
    if not docker_log.exists():
        return []
    return [call.splitlines() for call in docker_log.read_text().split("\n\n") if call]


def option_values(call: list[str], option: str) -> list[str]:
    """The values a docker call gave ``option`` (``--label``, ``--tmpfs``), in order."""
    return [call[i + 1] for i, arg in enumerate(call) if arg == option]


def test_a_test_server_keeps_its_data_on_tmpfs(tmp_path: Path, docker_log: Path) -> None:
    """The image's VOLUME folder would otherwise get an anonymous volume, left behind on every run."""
    sh(tmp_path, "test_server karaoke-test-minio-1 /data image server /data", **with_fake_docker(docker_log))
    calls = docker_calls(docker_log)
    assert len(calls) == 1
    call = calls[0]
    assert call[:3] == ["run", "-d", "--rm"]
    assert option_values(call, "--name") == ["karaoke-test-minio-1"]
    assert option_values(call, "--label")[0] == "karaoke-test"
    assert option_values(call, "--tmpfs") == ["/data:mode=1777"]
    assert call.index("--tmpfs") < call.index("image")
    assert call[-3:] == ["image", "server", "/data"]


def test_removing_test_servers_removes_their_volumes_too(tmp_path: Path, docker_log: Path) -> None:
    sh(tmp_path, "remove_test_servers one two", **with_fake_docker(docker_log))
    assert docker_calls(docker_log) == [["rm", "-f", "-v", "one", "two"]]


def test_removing_no_test_servers_calls_no_docker(tmp_path: Path, docker_log: Path) -> None:
    result = sh(tmp_path, "remove_test_servers", **with_fake_docker(docker_log))
    assert result.returncode == 0
    assert docker_calls(docker_log) == []


def test_a_test_server_is_labelled_with_the_script_that_owns_it(tmp_path: Path, docker_log: Path) -> None:
    """The reaper removes a test server whose run has died; the run is the shell that sourced the lib (the script's $$)."""
    result = sh(tmp_path, "test_server karaoke-test-minio-1 /data image; echo $$", **with_fake_docker(docker_log))
    (call,) = docker_calls(docker_log)
    labels = option_values(call, "--label")
    assert f"karaoke-test.pid={result.stdout.strip()}" in labels
    assert f"karaoke-test.pidns={os.readlink('/proc/self/ns/pid')}" in labels


def test_reaping_runs_the_reaper_on_the_test_servers(docker_log: Path) -> None:
    result = sh(SCRIPTS.parent, "reap_test_servers", **with_fake_docker(docker_log))
    assert result.returncode == 0, result.stderr
    assert docker_calls(docker_log) == [["ps", "-a", "-q", "--filter", "label=karaoke-test"]]


def test_test_changed_reaps_before_it_starts_anything() -> None:
    """A killed run's servers are removed by the next run, before it starts its own."""
    script = (SCRIPTS / "test-changed.sh").read_text()
    assert "\nreap_test_servers\n" in script
    assert script.index("\nreap_test_servers\n") < script.index("\nsection lint\n")


def test_a_node_containers_npm_home_names_the_run_that_owns_it(repo: Path, tmp_path: Path, docker_log: Path) -> None:
    """The reaper removes a home whose run died: karaoke-npm-home.<the script's $$>.<its pid namespace inode>.<random>."""
    work = tmp_path / "frontend"
    work.mkdir()
    result = sh(repo, f'node_docker node:24 "{work}" true; echo $$', **with_fake_docker(docker_log))
    (home,) = npm_homes(docker_log)
    namespace = "".join(c for c in os.readlink("/proc/self/ns/pid") if c.isdigit())
    assert Path(home.removeprefix("HOME=")).name.split(".")[:3] == ["karaoke-npm-home", result.stdout.strip(), namespace]


# The browser workflow tests (frontend/e2e/specs, Playwright Test) run against the e2e stack through browser_e2e.
OLD_NODE = "#!/usr/bin/env bash\necho 18\n"  # too old to run the harness on the host: the Playwright image runs it


def pinned_playwright_version() -> str:
    """The playwright version scripts/test-changed-lib.sh pins for the browser tests."""
    found = re.search(r"^PLAYWRIGHT_VERSION=([0-9.]+)$", (SCRIPTS / "test-changed-lib.sh").read_text(), re.MULTILINE)
    assert found is not None
    return found.group(1)


def browser_e2e_call(tmp_path: Path, docker_log: Path, *specs: str, **env: str) -> list[str]:
    work = tmp_path / "frontend"
    work.mkdir()
    path = fake_on_path(docker_log.parent, "node", OLD_NODE)
    path = fake_on_path(docker_log.parent, "docker", FAKE_DOCKER)
    result = sh(tmp_path, " ".join([f'browser_e2e "{work}"', *specs]), PATH=path, DOCKER_LOG=str(docker_log), **env)
    assert result.returncode == 0, result.stderr
    (call,) = docker_calls(docker_log)
    return call


def test_the_browser_tests_run_in_the_playwright_image_of_the_pinned_version(tmp_path: Path, docker_log: Path) -> None:
    """One playwright for every browser test: Playwright Test and its image are the pinned PLAYWRIGHT_VERSION."""
    call = browser_e2e_call(tmp_path, docker_log, E2E_API_URL="http://localhost:41234")
    version = pinned_playwright_version()
    assert f"mcr.microsoft.com/playwright:v{version}-jammy" in call
    command = call[-1]
    assert f"@playwright/test@{version}" in command
    assert "@axe-core/playwright@4.10.1" in command  # the accessibility checks in the browser tests
    assert "playwright test -c e2e/playwright.config.mjs" in command


NEW_NODE = "#!/usr/bin/env bash\necho 24\n"  # new enough for the host path that CI's runner used to take
SUCCEEDS = "#!/usr/bin/env bash\nexit 0\n"


def test_the_browser_tests_run_in_the_image_even_where_the_host_has_chrome_and_a_new_node(
    tmp_path: Path, docker_log: Path
) -> None:
    """GitHub's runner has Node 24 and Chrome, so the browser tests ran there on the host: a path no local run takes
    (no Node on the host), and in CI it printed nothing for 50 minutes, not even the test count. The image is the
    path every passing run used, so it is the only one."""
    work = tmp_path / "frontend"
    work.mkdir()
    path = fake_on_path(docker_log.parent, "node", NEW_NODE)
    for tool in ("google-chrome", "npm", "npx"):
        path = fake_on_path(docker_log.parent, tool, SUCCEEDS)
    path = fake_on_path(docker_log.parent, "docker", FAKE_DOCKER)
    result = sh(tmp_path, f'browser_e2e "{work}"', PATH=path, DOCKER_LOG=str(docker_log), E2E_API_URL="http://localhost:41234")
    assert result.returncode == 0, result.stderr
    calls = docker_calls(docker_log)
    assert [c for c in calls if f"mcr.microsoft.com/playwright:v{pinned_playwright_version()}-jammy" in c], calls


def test_the_browser_tests_reach_the_stack_on_the_hosts_published_port(tmp_path: Path, docker_log: Path) -> None:
    """The stack publishes karaoke-app on a localhost port, and localhost is the secure origin a microphone needs."""
    call = browser_e2e_call(tmp_path, docker_log, E2E_API_URL="http://localhost:41234", KARAOKE_API_KEY="k")
    assert option_values(call, "--network") == ["host"]
    assert {"E2E_API_URL", "KARAOKE_API_KEY"} <= set(option_values(call, "-e"))


def test_the_e2e_step_runs_the_browser_tests_on_its_stack() -> None:
    """After the pipeline tests, on the same stack, before it is taken down."""
    step = script_function("e2e_section")
    assert step.index("pytest -m e2e tests/e2e") < step.index("e2e_browsers 1")
    assert 'browser_e2e "$PWD/frontend"' in script_function("e2e_browsers")


def leftovers(tmp_path: Path, docker_log: Path, volumes: str = "") -> subprocess.CompletedProcess[str]:
    path = fake_on_path(docker_log.parent, "docker", FAKE_DOCKER)
    return sh(tmp_path, "stack_leftovers karaoke-ci-1", PATH=path, DOCKER_LOG=str(docker_log), LEFTOVER_VOLUMES=volumes)


def test_a_torn_down_stack_with_nothing_left_passes(tmp_path: Path, docker_log: Path) -> None:
    result = leftovers(tmp_path, docker_log)
    assert result.returncode == 0, result.stderr
    filters = [option_values(call, "--filter") for call in docker_calls(docker_log)]
    assert filters
    assert all(f == ["label=com.docker.compose.project=karaoke-ci-1"] for f in filters)
    assert {tuple(call[:2]) for call in docker_calls(docker_log)} >= {("ps", "-aq"), ("volume", "ls"), ("network", "ls")}


def test_a_volume_the_teardown_left_fails_and_is_named(tmp_path: Path, docker_log: Path) -> None:
    """The acceptance of the browser e2e: no containers or volumes outlive a run (a quiet `down -v` hid them)."""
    result = leftovers(tmp_path, docker_log, volumes="karaoke-ci-1_music-e2e")
    assert result.returncode == 1
    assert "karaoke-ci-1_music-e2e" in result.stderr


def test_the_run_checks_its_stack_is_gone_after_taking_it_down() -> None:
    script = (SCRIPTS / "test-changed.sh").read_text()
    cleanup = script[script.index("cleanup() {") : script.index("trap cleanup EXIT")]
    assert cleanup.index("down -v --remove-orphans") < cleanup.index("stack_leftovers")


def test_the_browser_tests_join_the_stacks_own_network_when_named(tmp_path: Path, docker_log: Path) -> None:
    """On the host network Chrome saw every other run's Docker networks come and go, and failed pages with
    net::ERR_NETWORK_CHANGED. Inside the stack's own network it sees none of that, and reaches karaoke-app by name,
    forwarded to localhost: the microphone needs a secure origin, and Chrome's headless shell ignored
    --unsafely-treat-insecure-origin-as-secure (navigator.mediaDevices stayed undefined)."""
    call = browser_e2e_call(
        tmp_path, docker_log, E2E_API_URL="http://localhost:41234", E2E_NETWORK="karaoke-ci-1_default", KARAOKE_API_KEY="k"
    )
    assert option_values(call, "--network") == ["karaoke-ci-1_default"]
    assert "E2E_API_URL=http://localhost:5000" in option_values(call, "-e")
    assert 'connect(5000, "karaoke-app")' in call[-1]  # localhost is forwarded to the stack's karaoke-app


def test_the_e2e_step_names_its_stacks_network_for_the_browser_tests() -> None:
    script = (SCRIPTS / "test-changed.sh").read_text()
    assert 'E2E_NETWORK="${project}_default" browser_e2e "$PWD/frontend"' in script


@pytest.fixture
def slot_base(tmp_path: Path) -> Path:
    """Where the test slots' lock files start, private to the test (KARAOKE_FULLCHECK_LOCK): slot N is `<slot_base>.N`."""
    return tmp_path / "fullcheck.lock"


# A slot count the tests set, so they never depend on what this machine would pick
THREE_SLOTS = "3"


@contextlib.contextmanager
def slots_held(slot_base: Path, tmp_path: Path, *slots: int) -> Iterator[None]:
    """Other runs holding test slots SLOTS until the block ends."""
    holders = []
    for slot in slots:
        ready = tmp_path / f"holding-{slot}"
        script = f'touch "{ready}"; sleep 60'
        command = ["flock", f"{slot_base}.{slot}", "sh", "-c", script]
        holders.append(subprocess.Popen(command, start_new_session=True))  # noqa: S603
        for _ in range(100):
            if ready.exists():
                break
            subprocess.run(["sleep", "0.05"], check=True)  # noqa: S607
    try:
        yield
    finally:
        for holder in holders:
            os.killpg(holder.pid, signal.SIGKILL)  # its sh and sleep too, which hold the lock as flock does
            holder.wait()


@pytest.fixture
def all_slots_held(slot_base: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Other runs holding every one of three test slots until the test ends."""
    monkeypatch.setenv("KARAOKE_TEST_SLOTS", THREE_SLOTS)
    with slots_held(slot_base, tmp_path, 0, 1, 2):
        yield


def machine(folder: Path, load: float = 0.5, free_gib: int = 48) -> dict[str, str]:
    """The environment naming a pretend machine's load average and free memory, so no test depends on the real one's."""
    loadavg, meminfo = folder / "loadavg", folder / "meminfo"
    loadavg.write_text(f"{load} {load} {load} 1/100 1\n")
    meminfo.write_text(f"MemTotal:       64000000 kB\nMemAvailable:   {free_gib * 1048576} kB\n")
    return {"KARAOKE_LOADAVG": str(loadavg), "KARAOKE_MEMINFO": str(meminfo), "KARAOKE_CORES": "20"}


def run_slot_script(
    slot_base: Path, script: str, env: dict[str, str], *, under: str = "", seconds: float = 10
) -> subprocess.CompletedProcess[str]:
    """Run SCRIPT after sourcing the script's library (inside UNDER, a command prefix, when given), on SLOT_BASE's slots."""
    return subprocess.run(  # noqa: S603 -- arguments from the tests
        [*under.split(), "bash", "-c", f'source "{LIB}"; {script}'],
        capture_output=True, text=True, timeout=seconds,
        env=clean_env(KARAOKE_FULLCHECK_LOCK=str(slot_base), **env),
    )  # fmt: skip


def take_slot(slot_base: Path, *, under: str = "", seconds: float = 3, **env: str) -> subprocess.CompletedProcess[str] | None:
    """Run take_test_slot (inside UNDER, a command prefix, when given) and say "took"; None if it was still waiting after
    SECONDS."""
    if "KARAOKE_LOADAVG" not in env:
        env = {**machine(slot_base.parent), **env}
    env.setdefault("KARAOKE_SETTLE_SECONDS", "0")
    try:
        return run_slot_script(slot_base, "take_test_slot; echo took", env, under=under, seconds=seconds)
    except subprocess.TimeoutExpired:
        return None


def test_a_run_takes_a_free_slot_while_other_runs_hold_the_rest(slot_base: Path, tmp_path: Path) -> None:
    with slots_held(slot_base, tmp_path, 0, 2):
        result = take_slot(slot_base, KARAOKE_TEST_SLOTS=THREE_SLOTS)
    assert result is not None
    assert result.stdout.strip() == "took"


def test_with_one_slot_a_run_waits_while_another_holds_it(slot_base: Path, tmp_path: Path) -> None:
    with slots_held(slot_base, tmp_path, 0):
        assert take_slot(slot_base, seconds=1.5, KARAOKE_TEST_SLOTS="1") is None


@pytest.mark.parametrize(("slots", "held"), [("2", (0,)), ("4", (0, 1, 2))])
def test_karaoke_test_slots_sets_how_many_runs_go_at_once(
    slot_base: Path, tmp_path: Path, slots: str, held: tuple[int, ...]
) -> None:
    with slots_held(slot_base, tmp_path, *held):
        assert take_slot(slot_base, seconds=1.5, KARAOKE_TEST_SLOTS=slots) is not None


def test_a_slot_is_taken_at_once_when_all_are_free(slot_base: Path) -> None:
    result = take_slot(slot_base)
    assert result is not None
    assert result.stdout.strip() == "took"


@pytest.mark.usefixtures("all_slots_held")
def test_a_run_waits_while_other_runs_hold_every_slot(slot_base: Path) -> None:
    assert take_slot(slot_base, seconds=1.5) is None


def test_a_caller_still_wrapping_the_script_in_flock_does_not_block_a_slot(slot_base: Path) -> None:
    """Callers used to wrap the whole script in `flock` of the old single lock: until they all stop, that must not deadlock."""
    result = take_slot(slot_base, under=f"flock {slot_base}")
    assert result is not None
    assert result.stdout.strip().endswith("took")


SLOT_STUBS = (*STUBS, "docker", "npm", "node")  # the browser tests only run in the image now: no host Chrome to stub


def run_while_slots_held(repo: Path, tmp_path: Path, slot_base: Path, seconds: float = 4) -> tuple[bool, list[str]]:
    """Run the real script with every tool it calls stubbed to log its command line, while other runs hold every slot. Return
    whether it finished within SECONDS, and the tools it called."""
    bin_dir, log = logging_stubs(tmp_path, SLOT_STUBS)
    run = subprocess.Popen(
        ["bash", "scripts/test-changed.sh"],  # noqa: S607
        cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        env=clean_env(PATH=path_with(bin_dir), KARAOKE_FULLCHECK_LOCK=str(slot_base)),
    )  # fmt: skip
    try:
        run.wait(timeout=seconds)
        finished = True
    except subprocess.TimeoutExpired:
        os.killpg(run.pid, 9)
        run.wait()
        finished = False
    return finished, logged_calls(log)


def branch_changing_all(repo: Path, *changed_files: str) -> None:
    cut_from_dev(repo, changed_files[0])
    for name in changed_files[1:]:
        commit(repo, name)
    install_scripts(repo)


@pytest.mark.usefixtures("all_slots_held")
@pytest.mark.parametrize("changed_file", ["mcp_service/x.py", "frontend/src/x.ts", ".github/workflows/x.yml"])
def test_sections_that_start_no_servers_run_while_every_slot_is_held(
    repo: Path, tmp_path: Path, slot_base: Path, changed_file: str
) -> None:
    branch_changing(repo, changed_file)
    finished, calls = run_while_slots_held(repo, tmp_path, slot_base)
    assert finished, calls
    assert any(c.startswith("uvx ruff") for c in calls)


@pytest.mark.usefixtures("all_slots_held")
@pytest.mark.parametrize("changed_file", ["notes_service/x.py", "karaoke_app/x.py", "tests/test_new_thing.py"])
def test_sections_that_start_servers_wait_for_a_slot_after_the_rest(
    repo: Path, tmp_path: Path, slot_base: Path, changed_file: str
) -> None:
    """Lint, the MCP server's suite and the player run first, so a run waits only once the rest is done."""
    branch_changing_all(repo, "mcp_service/x.py", "frontend/src/x.ts", changed_file)
    finished, calls = run_while_slots_held(repo, tmp_path, slot_base)
    assert not finished
    assert any(c.startswith("uvx ruff") for c in calls)
    assert any("pytest" in c for c in calls), "the MCP server's suite runs before the wait"
    assert any(c.startswith(("npm", "docker run")) for c in calls), "the player runs before the wait"
    assert not [c for c in calls if "docker run" in c and "karaoke-test" in c], "no test server starts before a slot"
    assert not [c for c in calls if "pytest" in c and "mcp" not in c and "--cov" in c and "tests " in f"{c} "]


SCRIPT = SCRIPTS / "test-changed.sh"


def section_text(name: str) -> str:
    """The script's text from the condition that starts section NAME up to its start."""
    text = SCRIPT.read_text()
    start = text.index(f'start_section "{name}')
    return text[text.rindex("\nif ", 0, start) : start]


@pytest.mark.parametrize("name", ["e2e pipeline", "root tests"])
def test_the_sections_that_start_servers_or_stacks_take_a_slot(name: str) -> None:
    assert "take_test_slot" in section_text(name)


def test_the_test_servers_are_started_in_a_slot() -> None:
    text = SCRIPT.read_text()
    servers = text[text.index("servers() {") :]
    assert "take_test_slot" in servers[: servers.index("\n}\n")]


def test_what_a_hooks_run_starts_never_sees_the_pushing_repo(repo: Path, tmp_path: Path) -> None:
    """Git exports GIT_DIR to the pre-push hook; a test run started with it reads the pushing repo instead of its own
    temp repos (33 check_cycles and commit message tests failed so)."""
    clean_branch(repo)
    bin_dir, log = logging_stubs(tmp_path, STUBS)
    stub_tool(bin_dir, "uvx", f'echo "GIT_DIR=${{GIT_DIR-unset}}" >> "{log}"')
    subprocess.run(
        ["bash", "scripts/test-changed.sh"],  # noqa: S607
        cwd=repo, capture_output=True, text=True, check=True,
        env=clean_env(PATH=path_with(bin_dir), GIT_DIR=str(repo / ".git")),
    )  # fmt: skip
    assert "GIT_DIR=unset" in logged_calls(log)


@pytest.mark.parametrize("service", ["notes_service", "separation_service"])
def test_the_service_suites_run_with_no_gpu_so_they_need_no_gpu_lock(repo: Path, tmp_path: Path, service: str) -> None:
    """The checks never use the GPU, so hiding it replaces taking turns on its lock with every other run and GPU job."""
    branch_changing(repo, f"{service}/x.py")
    bin_dir, log = logging_stubs(tmp_path, (*STUBS, "docker", "curl", "timeout"))
    stub_tool(bin_dir, "uv", f'echo "uv gpus=${{CUDA_VISIBLE_DEVICES-all}} $*" >> "{log}"')
    stub_tool(bin_dir, "timeout", 'shift; exec "$@"')
    result = subprocess.run(
        ["bash", "scripts/test-changed.sh"],  # noqa: S607
        cwd=repo, capture_output=True, text=True,
        env=clean_env(PATH=path_with(bin_dir), TEST_MINIO_ENDPOINT="x:1", TEST_REDPANDA_BROKERS="x:2"),
    )  # fmt: skip
    (suite,) = [c for c in logged_calls(log) if "pytest" in c]
    assert suite.startswith("uv gpus= "), result.stderr


def test_the_checks_take_no_lock_that_serialises_whole_runs() -> None:
    """Each run has its own project, ports and folders, so nothing is left to take turns on but the test slots."""
    script = SCRIPT.read_text()
    assert "karaoke-gpu.lock" not in script
    assert "karaoke-e2e.lock" not in script


def run_tmpdir(repo: Path, tmp_path: Path, outer: Path) -> Path:
    """The TMPDIR a run with TMPDIR=OUTER gave the tools it called."""
    bin_dir, log = logging_stubs(tmp_path, STUBS)
    stub_tool(bin_dir, "uvx", f'echo "tmp=$TMPDIR" >> "{log}"')
    stubbed = clean_env(PATH=path_with(bin_dir), TMPDIR=str(outer), TEST_RERUN="1")
    subprocess.run(["bash", "scripts/test-changed.sh"], cwd=repo, capture_output=True, text=True, check=True, env=stubbed)  # noqa: S607
    (found,) = {c.removeprefix("tmp=") for c in logged_calls(log) if c.startswith("tmp=")}
    return Path(found)


def test_each_run_has_a_temporary_folder_of_its_own_and_removes_it(repo: Path, tmp_path: Path) -> None:
    clean_branch(repo)
    outer = tmp_path / "outer"
    outer.mkdir()
    first, second = run_tmpdir(repo, tmp_path, outer), run_tmpdir(repo, tmp_path, outer)
    assert first.parent == second.parent == outer
    assert first.name.startswith("karaoke-run.")
    assert first != second
    assert list(outer.iterdir()) == []


@pytest.mark.parametrize(("machine", "slots"), [("20 61", 3), ("4 15", 1), ("2 4", 1), ("64 32", 2), ("64 256", 10)])
def test_the_number_of_test_slots_follows_the_machines_cores_and_memory(repo: Path, machine: str, slots: int) -> None:
    assert sh(repo, f"default_slots {machine}").stdout.strip() == str(slots)


def test_this_machines_own_cores_and_memory_give_at_least_one_slot(repo: Path) -> None:
    assert int(sh(repo, "default_slots").stdout) >= 1


# Admission: how many runs go at once follows the machine's load and free memory at the time, under the slot count
@pytest.mark.parametrize(("load", "free_gib"), [(999, 48), (0.5, 2)], ids=["loaded", "short of memory"])
def test_a_second_run_waits_while_the_machine_has_no_room(slot_base: Path, tmp_path: Path, load: float, free_gib: int) -> None:
    with slots_held(slot_base, tmp_path, 0):
        busy = machine(tmp_path, load, free_gib)
        assert take_slot(slot_base, seconds=1.5, KARAOKE_TEST_SLOTS=THREE_SLOTS, **busy) is None


def test_the_only_run_starts_however_loaded_the_machine_is(slot_base: Path, tmp_path: Path) -> None:
    assert take_slot(slot_base, seconds=3, **machine(tmp_path, load=999, free_gib=0)) is not None


def test_a_waiting_run_starts_once_the_load_falls(slot_base: Path, tmp_path: Path) -> None:
    busy = machine(tmp_path, load=999)
    with slots_held(slot_base, tmp_path, 0):
        calm_later = subprocess.Popen(["bash", "-c", f'sleep 1.5; echo "0.5 0.5 0.5 1/9 1" > "{busy["KARAOKE_LOADAVG"]}"'])  # noqa: S603, S607
        started = time.monotonic()
        result = take_slot(slot_base, seconds=15, KARAOKE_TEST_SLOTS=THREE_SLOTS, **busy)
        waited = time.monotonic() - started
        calm_later.wait()
    assert result is not None
    assert waited >= 1.5


def test_a_run_waits_until_the_load_of_one_just_admitted_can_show(slot_base: Path, tmp_path: Path) -> None:
    with slots_held(slot_base, tmp_path, 0):
        assert take_slot(slot_base, seconds=1.5, KARAOKE_TEST_SLOTS=THREE_SLOTS, KARAOKE_SETTLE_SECONDS="600") is None


# The e2e browser tests go in shards, each on a stack of its own, so each shard holds a slot: as many as are free and
# the machine has room for when the e2e section starts, three at most
def shard_count(
    slot_base: Path, folder: Path, load: float = 0.5, free_gib: int = 48, settle_after: str = "", **env: str
) -> int:
    """How many shards a run gets; SETTLE_AFTER sets the settling time once the run itself holds its slot."""
    env = {**machine(folder, load, free_gib), "KARAOKE_TEST_SLOTS": THREE_SLOTS, "KARAOKE_SETTLE_SECONDS": "0", **env}
    later = f"KARAOKE_SETTLE_SECONDS={settle_after}; " if settle_after else ""
    return int(run_slot_script(slot_base, f'take_test_slot; {later}take_shard_slots; echo "$e2e_shards"', env).stdout)


@pytest.mark.parametrize(
    ("load", "free_gib", "env", "shards"),
    [
        (0.5, 48, {}, 3),
        (999, 48, {}, 1),
        (11, 48, {}, 2),
        (0.5, 20, {}, 2),
        (0.5, 48, {"KARAOKE_TEST_SLOTS": "1"}, 1),
        (0.5, 48, {"KARAOKE_TEST_SLOTS": "9"}, 3),
        (999, 2, {"KARAOKE_E2E_SHARDS": "2"}, 2),
    ],
    ids=["calm", "loaded", "load for two", "memory for two", "one slot", "never more than three", "set by hand"],
)
def test_the_number_of_shards_follows_the_free_slots_and_the_load(
    slot_base: Path, tmp_path: Path, load: float, free_gib: int, env: dict[str, str], shards: int
) -> None:
    assert shard_count(slot_base, tmp_path, load, free_gib, **env) == shards


def test_a_shard_takes_only_a_slot_no_other_run_holds(slot_base: Path, tmp_path: Path) -> None:
    with slots_held(slot_base, tmp_path, 0):
        assert shard_count(slot_base, tmp_path) == 2


def test_the_shards_slots_stay_held_so_another_run_waits(slot_base: Path, tmp_path: Path) -> None:
    other = f"""timeout 2 bash -c 'source "{LIB}"; take_test_slot'"""
    env = {**machine(tmp_path), "KARAOKE_TEST_SLOTS": THREE_SLOTS, "KARAOKE_SETTLE_SECONDS": "0"}
    result = run_slot_script(slot_base, f"take_test_slot; take_shard_slots; {other}", env)
    assert result.returncode == 124, result.stdout + result.stderr


# Each stack to come adds about 6 to a 20-core machine's load, which must stay within it
@pytest.mark.parametrize(("load", "starts"), [(13, True), (15, False)], ids=["room", "no room"])
def test_a_second_run_counts_the_load_it_would_add(slot_base: Path, tmp_path: Path, load: float, *, starts: bool) -> None:
    with slots_held(slot_base, tmp_path, 0):
        result = take_slot(slot_base, seconds=1.5, KARAOKE_TEST_SLOTS=THREE_SLOTS, **machine(tmp_path, load))
    assert (result is not None) is starts


def test_a_shard_is_not_added_beside_a_run_admitted_a_moment_ago(slot_base: Path, tmp_path: Path) -> None:
    with slots_held(slot_base, tmp_path, 0):
        assert shard_count(slot_base, tmp_path, settle_after="600") == 1


# Sections of one run go side by side: start_section NAME COMMAND... and, at the end, finish_sections
def sections(tmp_path: Path, script: str, **env: str) -> subprocess.CompletedProcess[str]:
    return sh(tmp_path, f'set -euo pipefail; section_logs="{tmp_path}"; {script}', **env)


# Waits (3 s at most) until the other section has started, so it only passes when both run at once
MEET = 'meet() {{ touch "$1"; for _ in $(seq 1 30); do [ -f "$2" ] && return 0; sleep 0.1; done; return 1; }}; '
BOTH = MEET.format() + "start_section one meet a b; start_section two meet b a; finish_sections"


def test_two_sections_run_at_once(tmp_path: Path) -> None:
    assert sections(tmp_path, BOTH, KARAOKE_TEST_JOBS="2").returncode == 0


def test_no_more_sections_run_at_once_than_karaoke_test_jobs_says(tmp_path: Path) -> None:
    assert sections(tmp_path, BOTH, KARAOKE_TEST_JOBS="1").returncode != 0


def test_each_sections_output_is_printed_whole_under_its_name_with_its_time(tmp_path: Path) -> None:
    talk = 'talk() { echo "$1 first"; sleep 0.3; echo "$1 last"; }; '
    script = talk + "start_section one talk a; start_section two talk b; finish_sections"
    result = sections(tmp_path, script, KARAOKE_TEST_JOBS="2")
    assert result.returncode == 0, result.stderr
    for name, word in (("one", "a"), ("two", "b")):
        assert re.search(rf"== \[[0-9:]+\] {name}\n{word} first\n{word} last\n-- {name} took \d+s", result.stdout)


def test_a_failing_section_fails_the_run_by_name_with_its_log_and_the_others_finish(tmp_path: Path) -> None:
    script = (
        'bad() { echo "the reason"; false; echo "not reached"; }; good() { sleep 0.5; touch finished; }; '
        "start_section broken bad; start_section fine good; finish_sections; echo went on"
    )
    result = sections(tmp_path, script, KARAOKE_TEST_JOBS="2")
    assert result.returncode != 0
    assert "the reason" in result.stdout
    assert "not reached" not in result.stdout
    assert "went on" not in result.stdout
    assert "test-changed: failed sections: broken" in result.stderr
    assert (tmp_path / "finished").exists()


def test_a_run_tests_its_services_side_by_side(repo: Path, tmp_path: Path) -> None:
    branch_changing_all(repo, "notes_service/x.py", "separation_service/x.py")
    bin_dir, log = logging_stubs(tmp_path, (*STUBS, "docker", "curl"))
    stub_tool(
        bin_dir,
        "uv",
        'case "$*" in *pytest*"not api"*) here=$(basename "$PWD"); touch "$TOGETHER/$here"\n'
        '  for _ in $(seq 1 50); do [ -f "$TOGETHER/notes_service" ] && [ -f "$TOGETHER/separation_service" ] && exit 0\n'
        "  sleep 0.1; done; exit 1 ;; esac",
    )
    env = clean_env(
        PATH=path_with(bin_dir),
        TEST_MINIO_ENDPOINT="x:1",
        TEST_REDPANDA_BROKERS="x:2",
        KARAOKE_TEST_JOBS="3",
        TOGETHER=str(tmp_path),
    )
    result = subprocess.run(["bash", "scripts/test-changed.sh"], cwd=repo, capture_output=True, text=True, env=env)  # noqa: S607
    assert result.returncode == 0, result.stdout + result.stderr


# Benchmarks (@pytest.mark.slow) assert wall-clock time, which a shared machine can't promise: only the release level
# (--images, as CI's full job runs it) takes them in.
def pytest_selections(repo: Path, tmp_path: Path, *flags: str) -> list[str]:
    """The pytest -m expression of each suite a run of every area starts."""
    areas = ("karaoke_app", "separation_service", "notes_service", "mcp_service", "frontend")
    branch_changing_all(repo, "shared/x.py", *(f"{area}/x.py" for area in areas))  # shared/ means every suite runs
    bin_dir, log = logging_stubs(tmp_path, (*STUBS, "docker", "curl"))
    env = clean_env(PATH=path_with(bin_dir), TEST_MINIO_ENDPOINT="x:1", TEST_REDPANDA_BROKERS="x:2")
    command = ["bash", "scripts/test-changed.sh", *flags]
    subprocess.run(command, cwd=repo, capture_output=True, text=True, env=env)  # noqa: S603 - the script under test
    suites = [x for x in logged_calls(log) if "pytest" in x and ("--cov-report=" in x or "tests/shared tests/utils" in x)]
    marked = [re.search(r" -m (?!pytest)(.*)", line) for line in suites]
    return [found[1] if found else "" for found in marked]


def test_a_run_below_the_release_level_leaves_the_benchmarks_out(repo: Path, tmp_path: Path) -> None:
    selections = pytest_selections(repo, tmp_path)
    assert len(selections) == 5, selections  # four services and shared
    assert all("not slow" in selected for selected in selections), selections


def test_the_release_level_runs_the_benchmarks(repo: Path, tmp_path: Path) -> None:
    selections = pytest_selections(repo, tmp_path, "--images")
    assert len(selections) == 5, selections
    assert not any("slow" in selected for selected in selections), selections


@contextlib.contextmanager
def waiting_run(slot_base: Path, tmp_path: Path) -> Iterator[subprocess.Popen[bytes]]:
    """A run queued behind held slots: it prints "took" once admitted. Yielded stopped, so it cannot poll until it is
    sent SIGCONT; killed at the end."""
    said = tmp_path / "waiter.log"
    env = {**machine(tmp_path), "KARAOKE_SETTLE_SECONDS": "0", "KARAOKE_TEST_SLOTS": "1"}
    with said.open("w") as out:
        waiter = subprocess.Popen(  # noqa: S603
            ["bash", "-c", f'source "{LIB}"; take_test_slot; echo took'],  # noqa: S607
            stdout=out, start_new_session=True, env=clean_env(KARAOKE_FULLCHECK_LOCK=str(slot_base), **env),
        )  # fmt: skip
    try:
        for _ in range(100):
            if "waiting" in said.read_text():
                break
            time.sleep(0.05)
        os.killpg(waiter.pid, signal.SIGSTOP)
        yield waiter
    finally:
        with contextlib.suppress(ProcessLookupError):  # it was admitted and ended
            os.killpg(waiter.pid, signal.SIGKILL)
        waiter.wait()


def test_a_later_run_never_overtakes_one_already_waiting(slot_base: Path, tmp_path: Path) -> None:
    holding = slots_held(slot_base, tmp_path, 0)
    holding.__enter__()
    with waiting_run(slot_base, tmp_path) as first:
        holding.__exit__(None, None, None)  # the slot is free, and the first run has not polled yet
        assert take_slot(slot_base, seconds=2.5, KARAOKE_TEST_SLOTS="1") is None
        os.killpg(first.pid, signal.SIGCONT)
        assert first.wait(timeout=10) == 0
    assert "took" in (tmp_path / "waiter.log").read_text()


def test_a_waiting_run_that_died_holds_nobody_back(slot_base: Path, tmp_path: Path) -> None:
    with slots_held(slot_base, tmp_path, 0), waiting_run(slot_base, tmp_path):
        pass
    assert take_slot(slot_base, KARAOKE_TEST_SLOTS="1") is not None


def test_no_shard_is_added_while_another_run_waits_for_a_slot(slot_base: Path, tmp_path: Path) -> None:
    holding = slots_held(slot_base, tmp_path, 0)
    holding.__enter__()
    with waiting_run(slot_base, tmp_path):
        holding.__exit__(None, None, None)
        env = {**machine(tmp_path), "KARAOKE_SETTLE_SECONDS": "0", "KARAOKE_TEST_SLOTS": THREE_SLOTS}
        assert run_slot_script(slot_base, 'take_shard_slots; echo "$e2e_shards"', env).stdout.strip() == "1"


# A recursive removal given a wrong or empty variable takes whatever it names: the harness removes only folders its own
# mktemp made.
@pytest.mark.parametrize("name", ["karaoke-run.1.2.Ab12Cd", "karaoke-npm-home.1.2.Ab12Cd"])
def test_a_scratch_folder_of_a_run_is_removed(slot_base: Path, tmp_path: Path, name: str) -> None:
    (tmp_path / name / "sub").mkdir(parents=True)
    run_slot_script(slot_base, f'remove_scratch "{tmp_path / name}"', {})
    assert not (tmp_path / name).exists()


@pytest.mark.parametrize("name", ["plain", "karaoke-run.1.2.Ab12Cd/..", ""], ids=["any folder", "its parent", "empty"])
def test_nothing_else_is_ever_removed(slot_base: Path, tmp_path: Path, name: str) -> None:
    (tmp_path / "plain").mkdir()
    (tmp_path / "karaoke-run.1.2.Ab12Cd").mkdir()
    target = f"{tmp_path}/{name}" if name else ""
    result = run_slot_script(slot_base, f'remove_scratch "{target}"', {})
    assert result.returncode != 0
    assert (tmp_path / "plain").exists()


def test_the_script_removes_its_folders_only_through_that_guard() -> None:
    for script in (SCRIPT, LIB):
        text = script.read_text()
        assert text.count("rm -rf") == text.count('rm -rf -- "$1"'), script.name


# Something cleared /tmp while runs were going: lock and ticket files went from under their holders
def test_a_slot_whose_lock_file_was_deleted_stays_held(slot_base: Path, tmp_path: Path) -> None:
    holding = slots_held(slot_base, tmp_path, 0)
    holding.__enter__()
    try:
        Path(f"{slot_base}.0").unlink()
        assert take_slot(slot_base, seconds=2.5, KARAOKE_TEST_SLOTS="1") is None
        busy = machine(tmp_path, load=999)
        assert take_slot(slot_base, seconds=1.5, KARAOKE_TEST_SLOTS=THREE_SLOTS, **busy) is None
    finally:
        holding.__exit__(None, None, None)


def test_a_waiting_run_whose_ticket_was_deleted_still_gets_its_slot(slot_base: Path, tmp_path: Path) -> None:
    holding = slots_held(slot_base, tmp_path, 0)
    holding.__enter__()
    with waiting_run(slot_base, tmp_path) as waiter:
        for ticket in slot_base.parent.glob(f"{slot_base.name}.ticket.*"):
            ticket.unlink()
        holding.__exit__(None, None, None)
        os.killpg(waiter.pid, signal.SIGCONT)
        assert waiter.wait(timeout=10) == 0


def test_the_browser_tests_can_be_one_spec_in_approval_mode(tmp_path: Path, docker_log: Path) -> None:
    """The sign-up approval spec runs on its own, after the stack is restarted with SIGN_UP=approval."""
    call = browser_e2e_call(tmp_path, docker_log, "approval.spec.mjs", E2E_SIGN_UP="approval")
    assert call[-1].endswith("playwright test -c e2e/playwright.config.mjs approval.spec.mjs")
    assert "E2E_SIGN_UP" in option_values(call, "-e")
