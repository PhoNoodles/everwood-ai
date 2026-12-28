"""Exercise the Linux launcher with a private HOME and fake executables."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Ubuntu launcher")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/dev-start.sh"
TOKEN = Path(".config/bws/everwood-ai-dev.token")


def executable(path: Path, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\nset -eu\n" + source)
    path.chmod(0o700)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts")
    TOKEN.parent.mkdir(parents=True)
    TOKEN.write_text("dummy-token\n")
    TOKEN.chmod(0o600)
    executable(
        Path("bin/bws"),
        """
[[ $BWS_ACCESS_TOKEN == dummy-token ]]
[[ ! -v EVERWOOD_GEMINI_KEY && ! -v everwood_database_url && ! -v Everwood_Groq_Key ]]
[[ ! -v EVERWOOD_STORAGE_KEY && ! -v EVERWOOD_API_DSN && ! -v EVERWOOD_WORKER_DSN ]]
[[ $1 == run && $2 == --project-id && $3 == 1c321cf6-375d-47ee-a6bb-b52300788b3b ]]
[[ $4 == --shell && $5 == bash && $6 == -- && $# == 7 ]]
[[ $7 != *dummy-token* ]]
touch called
echo dummy-diagnostic >&2
case $MOCK in
    denied) exit 17 ;;
    blank-api) export EVERWOOD_API_DSN=$' \\t\\n' EVERWOOD_WORKER_DSN=dummy-worker ;;
    blank-worker) export EVERWOOD_API_DSN=dummy-api EVERWOOD_WORKER_DSN=$'\\r\\t ' ;;
    worker) export EVERWOOD_WORKER_DSN=dummy-worker ;;
    api) export EVERWOOD_API_DSN='dummy-api $literal ;' ;;
    *) export EVERWOOD_API_DSN='dummy-api $literal ;'
       export EVERWOOD_WORKER_DSN=dummy-worker ;;
esac
export EVERWOOD_GROQ_KEY=dummy-groq EVERWOOD_STORAGE_KEY=dummy-storage
export EVERWOOD_GEMINI_KEY=dummy-gemini EVERWOOD_STORAGE_JWT=dummy-jwt
export everwood_database_url=dummy-stale Everwood_Storage_Jwt=dummy-stale
export everwood_groq_key=dummy-stale everwood_gemini_key=dummy-stale
export EVERWOOD_OPERATOR_DSN=dummy-operator Postgres_Password=dummy-password
export ADMIN=dummy-admin everwood_worker=dummy-helper
if [[ $MOCK == local ]]; then
    unset EVERWOOD_GEMINI_KEY EVERWOOD_GROQ_KEY
    unset EVERWOOD_STORAGE_KEY EVERWOOD_STORAGE_JWT
fi
if [[ $MOCK == special ]]; then
    export EVERWOOD_API_DSN='dummy-$(touch unexpected); $USER & * `id` "quoted"'
    export EVERWOOD_WORKER_DSN="$EVERWOOD_API_DSN"
    export EVERWOOD_GEMINI_KEY="$EVERWOOD_API_DSN"
fi
exec bash -c "$7"
""",
    )
    executable(
        Path(".venv/bin/python"),
        """
[[ $1 == -m && $# == 2 && ! -v BWS_ACCESS_TOKEN ]]
[[ ! -v EVERWOOD_OPERATOR_DSN && ! -v Postgres_Password && ! -v ADMIN ]]
[[ ! -v everwood_worker && ! -v everwood_database_url && ! -v everwood_groq_key ]]
[[ ! -v EVERWOOD_API_DSN && ! -v EVERWOOD_WORKER_DSN ]]
[[ $EVERWOOD_GEMINI_KEY == dummy-gemini && $EVERWOOD_PORT == 9000 ]]
case $2 in
    app)
        [[ $EVERWOOD_DATABASE_URL == 'dummy-api $literal ;' ]]
        [[ ! -v EVERWOOD_STORAGE_KEY && ! -v EVERWOOD_STORAGE_JWT ]]
        [[ $EVERWOOD_GROQ_KEY == dummy-groq ]] ;;
    app.worker)
        [[ $EVERWOOD_DATABASE_URL == dummy-worker && ! -v EVERWOOD_GROQ_KEY ]]
        [[ $EVERWOOD_STORAGE_KEY == dummy-storage ]]
        [[ $EVERWOOD_STORAGE_JWT == dummy-jwt ]]
        ;;
    *) exit 2 ;;
esac
echo "$2"
""",
    )
    return tmp_path


def run(
    home: Path, mode: str, response: str = "both", *extra: str
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(  # noqa: S603
        [home / "scripts/dev-start.sh", mode, *extra],
        cwd=home / "scripts",
        env={
            "HOME": str(home),
            "PATH": f"{home}/bin/only"
            if response == "missing"
            else f"{home}/bin:/usr/bin:/bin",
            "MOCK": response,
            "QA_TAG": "test1",
            "QA_GEMINI_CALLS": "0" if response == "empty" else "12",
            "QA_GROQ_CALLS": "2",
            "QA_RESUME": "true" if response == "resume" else "false",
            "EVERWOOD_HOSTED_SYNTHETIC": "false" if response == "disabled" else "true",
            "TEST_PYTHON": sys.executable,
            "BWS_ACCESS_TOKEN": "dummy-stale",
            "EVERWOOD_GEMINI_KEY": "dummy-stale",
            "EVERWOOD_STORAGE_KEY": "dummy-stale",
            "Everwood_Groq_Key": "dummy-stale",
            "everwood_database_url": "dummy-stale",
            "EVERWOOD_PORT": "9000",
            "EVERWOOD_DATABASE_URL": "dummy-stale",
            "EVERWOOD_API_DSN": "dummy-stale",
            "EVERWOOD_WORKER_DSN": "dummy-stale",
        },
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert "dummy" not in result.stdout + result.stderr
    return result


@pytest.mark.parametrize(("mode", "module"), [("api", "app"), ("worker", "app.worker")])
@pytest.mark.parametrize("both", [True, False])
def test_launch(home: Path, mode: str, module: str, both: bool) -> None:
    result = run(home, mode, "both" if both else mode)
    assert result.returncode == 0
    assert result.stdout.strip() == module


def test_verify(home: Path) -> None:
    Path(".venv/bin/python").unlink()
    TOKEN.chmod(0o400)
    result = run(home, "verify")
    assert result.returncode == 0
    assert result.stdout == "Both development DSNs were injected.\n"
    assert not result.stderr
    assert run(home, "api").returncode != 0


@pytest.mark.parametrize(
    ("mode", "response"),
    [("api", "worker"), ("worker", "api"), ("verify", "worker"), ("verify", "api")],
)
def test_missing_role(home: Path, mode: str, response: str) -> None:
    result = run(home, mode, response)
    assert result.returncode != 0
    assert "Missing EVERWOOD_" in result.stderr


def test_auth_failure(home: Path) -> None:
    result = run(home, "verify", "denied")
    assert result.returncode == 17
    assert "verify failed (exit 17)" in result.stderr


def test_token_checks(home: Path) -> None:
    TOKEN.chmod(0o640)
    assert run(home, "api").returncode != 0
    TOKEN.chmod(0o600)
    TOKEN.write_text("")
    assert run(home, "api").returncode != 0
    TOKEN.unlink()
    assert run(home, "api").returncode != 0
    TOKEN.symlink_to(home / "bin/bws")
    assert run(home, "api").returncode != 0
    assert not Path("called").exists()


def test_help_and_invalid_mode(home: Path) -> None:
    TOKEN.unlink()
    assert run(home, "help").returncode == 0
    assert run(home, "invalid").returncode == 2
    assert run(home, "api", "both", "extra").returncode == 2
    assert not Path("called").exists()


def test_wrong_owner(home: Path) -> None:
    executable(Path("bin/stat"), 'echo "$((EUID + 1)):600"')
    assert run(home, "api").returncode != 0
    assert not Path("called").exists()


def test_missing_cli(home: Path) -> None:
    Path("bin/bws").unlink()
    Path("bin/only").mkdir()
    for tool in ("bash", "dirname"):
        Path("bin/only", tool).symlink_to(Path("/usr/bin", tool))
    result = run(home, "api", "missing")
    assert result.returncode != 0
    assert "Install" in result.stderr


@pytest.mark.parametrize("mode", ["api", "worker"])
@pytest.mark.parametrize("response", ["both", "special"])
def test_settings_in_child(home: Path, mode: str, response: str) -> None:
    # Import only the settings module. Never start the service or load a dotenv file.
    (home / "app").symlink_to(SCRIPT.parents[1] / "app", target_is_directory=True)
    executable(
        Path(".venv/bin/python"),
        """
exec "$TEST_PYTHON" -B - "$2" <<'PY'
import os
import sys
from app.core.config import Settings

api = sys.argv[1] == "app"
s = Settings(_env_file=None)
special = 'dummy-$(touch unexpected); $USER & * `id` "quoted"'
dsn = 'dummy-api $literal ;' if api else 'dummy-worker'
if os.environ['MOCK'] == 'special':
    dsn = special
assert s.database_url.get_secret_value() == dsn
key = special if os.environ['MOCK'] == 'special' else 'dummy-gemini'
assert s.gemini_key.get_secret_value() == key
assert s.port == 9000
if api:
    assert s.storage_key is None and s.storage_jwt is None
    assert s.groq_key.get_secret_value() == 'dummy-groq'
else:
    assert s.groq_key is None
    assert s.storage_key.get_secret_value() == 'dummy-storage'
    assert s.storage_jwt.get_secret_value() == 'dummy-jwt'
print(sys.argv[1])
PY
""",
    )
    result = run(home, mode, response)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ("app" if mode == "api" else "app.worker")
    assert not (home / "unexpected").exists()


@pytest.mark.parametrize("role", ["api", "worker"])
@pytest.mark.parametrize("verify", [False, True])
def test_blank_dsn(home: Path, role: str, verify: bool) -> None:
    result = run(home, "verify" if verify else role, f"blank-{role}")
    assert result.returncode != 0
    assert f"Missing EVERWOOD_{role.upper()}_DSN" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("value", ["  ", "dummy-token\nsecond", "dummy token"])
def test_invalid_token(home: Path, value: str) -> None:
    TOKEN.write_text(value)
    assert run(home, "verify").returncode != 0
    assert not Path("called").exists()


def test_app_failure(home: Path) -> None:
    executable(Path(".venv/bin/python"), "echo starting\necho stopped >&2\nexit 23")
    result = run(home, "api")
    assert result.returncode == 23
    assert result.stdout == "starting\n"
    assert "stopped" in result.stderr
    assert "api failed (exit 23)" in result.stderr


@pytest.mark.parametrize("mode", ["api", "worker"])
def test_absent_provider_keys_stay_absent(home: Path, mode: str) -> None:
    executable(
        Path(".venv/bin/python"),
        """
[[ ! -v EVERWOOD_GEMINI_KEY && ! -v EVERWOOD_GROQ_KEY ]]
[[ ! -v EVERWOOD_STORAGE_KEY && ! -v EVERWOOD_STORAGE_JWT ]]
[[ ! -v Everwood_Groq_Key && ! -v Everwood_Storage_Jwt ]]
[[ ! -v everwood_gemini_key && ! -v everwood_groq_key ]]
""",
    )
    assert run(home, mode, "local").returncode == 0


def test_hosted_verification(home: Path) -> None:
    Path(".venv/bin/python").unlink()
    assert run(home, "verify-hosted").returncode == 0
    assert run(home, "verify-hosted", "local").returncode != 0


@pytest.mark.parametrize("mode", ["independent", "intent"])
def test_hosted_qa(home: Path, mode: str) -> None:
    executable(
        Path(".venv/bin/python"),
        """
[[ $* == *' --hosted --tag test1 --gemini-calls 12 --groq-calls 2'* ]]
if [[ $MOCK == resume ]]; then [[ ${!#} == --resume ]]; else [[ ${!#} == 2 ]]; fi
[[ ! -v EVERWOOD_API_DSN && ! -v EVERWOOD_WORKER_DSN && ! -v EVERWOOD_DATABASE_URL ]]
[[ ! -v BWS_ACCESS_TOKEN && ! -v EVERWOOD_STORAGE_KEY && ! -v EVERWOOD_STORAGE_JWT ]]
[[ $EVERWOOD_GEMINI_KEY == dummy-gemini && $EVERWOOD_GROQ_KEY == dummy-groq ]]
echo "$4"
""",
    )
    assert run(home, mode, "empty").returncode != 0
    assert run(home, mode, "resume").stdout.strip() == mode
    assert run(home, mode, "disabled").returncode != 0
    assert run(home, mode, "local").returncode != 0
    assert run(home, mode).stdout.strip() == mode
    Path(".env").touch()
    assert run(home, mode).returncode != 0
