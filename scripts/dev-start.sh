#!/usr/bin/env bash
set +x
set -euo pipefail

usage() {
    echo 'Usage: scripts/dev-start.sh {api|worker|verify|verify-hosted|independent|intent|help}'
    echo 'verify checks both development DSNs without starting Python or connecting to the database.'
}

fail() {
    echo "dev-start: $*" >&2
    exit 1
}

mode=${1:-help}
(( $# <= 1 )) || { usage >&2; exit 2; }
case $mode in
    help|-h|--help) usage; exit 0 ;;
    api|worker|verify|verify-hosted|independent|intent) ;;
    *) usage >&2; exit 2 ;;
esac

if [[ $mode == independent || $mode == intent ]]; then
    [[ ${EVERWOOD_HOSTED_SYNTHETIC:-} == true && ${QA_TAG:-} =~ ^[a-zA-Z0-9]+$ ]] ||
        fail "Set EVERWOOD_HOSTED_SYNTHETIC=true and an alphanumeric QA_TAG."
    [[ ${QA_GEMINI_CALLS:-} =~ ^[1-9][0-9]*$ && ${QA_GROQ_CALLS:-} =~ ^[1-9][0-9]*$ ]] ||
        fail "Supply verified remaining free request budgets for this batch."
    [[ ${QA_RESUME:-false} == true || ${QA_RESUME:-false} == false ]] ||
        fail "QA_RESUME must be true or false."
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
command -v bws >/dev/null || fail 'Install the Bitwarden Secrets Manager CLI (bws).'
if [[ $mode != verify && $mode != verify-hosted && ! -x .venv/bin/python ]]; then
    fail 'Run uv sync --locked first.'
fi

# Bash distinguishes case, but Settings folds it. Before injection remove all
# managed credentials. Afterwards keep only exact project keys for this role.
filter_credentials() {
    local name LC_ALL=C
    shopt -u nocasematch
    unset BWS_ACCESS_TOKEN || exit 1
    while IFS= read -r name; do
        case "$1:$name" in
            hosted:EVERWOOD_GROQ_KEY|hosted:EVERWOOD_GEMINI_KEY) continue ;;
            api:EVERWOOD_API_DSN|api:EVERWOOD_GROQ_KEY|worker:EVERWOOD_WORKER_DSN|\
            worker:EVERWOOD_STORAGE_KEY|worker:EVERWOOD_STORAGE_JWT|\
            api:EVERWOOD_GEMINI_KEY|worker:EVERWOOD_GEMINI_KEY|\
            verify:EVERWOOD_API_DSN|verify:EVERWOOD_WORKER_DSN) continue ;;
        esac
        case ${name^^} in
            BWS_ACCESS_TOKEN|EVERWOOD_DATABASE_URL|EVERWOOD_API_DSN|EVERWOOD_WORKER_DSN|\
            EVERWOOD_GEMINI_KEY|EVERWOOD_GROQ_KEY|EVERWOOD_STORAGE_KEY|EVERWOOD_STORAGE_JWT|\
            EVERWOOD_OPERATOR_DSN|POSTGRES_PASSWORD|ADMIN|CUSTOMER|QUERY|DOCUMENTS|\
            TEST_DSN|EVERWOOD_API|EVERWOOD_WORKER) unset -v "$name" || exit 1 ;;
        esac
    done < <(compgen -e)
}

# Only function source and the validated mode go on the command line.
launch() {
    set +x
    case $1 in
        verify-hosted|independent|intent) filter_credentials hosted ;;
        *) filter_credentials "$1" ;;
    esac
    exec 1>&3 2>&4 3>&- 4>&-
    case $1 in
        verify-hosted|independent|intent)
            if [[ -z ${EVERWOOD_GEMINI_KEY//[[:space:]]/} || -z ${EVERWOOD_GROQ_KEY//[[:space:]]/} ]]; then
                echo 'Missing hosted credentials in everwood-ai-dev.' >&2
                exit 1
            fi
            if [[ $1 == verify-hosted ]]; then
                echo 'Gemini and Groq credentials injected.'
                exit 0
            fi
            [[ ${EVERWOOD_HOSTED_SYNTHETIC:-} == true && ! -e .env ]] || {
                echo 'Hosted evaluation requires explicit synthetic opt-in and no .env.' >&2
                exit 1
            }
            local -a args=(run "$1" --hosted --tag "${QA_TAG:?Set QA_TAG}"
                --gemini-calls "$QA_GEMINI_CALLS" --groq-calls "$QA_GROQ_CALLS")
            if [[ ${QA_RESUME:-false} == true ]]; then args+=(--resume); fi
            # Serialize batches across tags in this worktree before opening checkpoints.
            exec flock --nonblock . .venv/bin/python -m checks.quality "${args[@]}"
            ;;
    esac
    if [[ $1 != worker && -z ${EVERWOOD_API_DSN//[[:space:]]/} ]]; then
        echo 'Missing EVERWOOD_API_DSN in everwood-ai-dev.' >&2
        exit 1
    fi
    if [[ $1 != api && -z ${EVERWOOD_WORKER_DSN//[[:space:]]/} ]]; then
        echo 'Missing EVERWOOD_WORKER_DSN in everwood-ai-dev.' >&2
        exit 1
    fi
    case $1 in
        verify) echo 'Both development DSNs were injected.'; exit 0 ;;
        api)
            export EVERWOOD_DATABASE_URL="$EVERWOOD_API_DSN"
            module=app ;;
        worker)
            export EVERWOOD_DATABASE_URL="$EVERWOOD_WORKER_DSN"
            module=app.worker ;;
    esac
    unset EVERWOOD_API_DSN EVERWOOD_WORKER_DSN
    exec .venv/bin/python -m "$module"
}

filter_credentials inherited
project=1c321cf6-375d-47ee-a6bb-b52300788b3b
token_file=$HOME/.config/bws/everwood-ai-dev.token
[[ -f $token_file && ! -L $token_file && -r $token_file ]] ||
    fail 'Expected a readable regular file at ~/.config/bws/everwood-ai-dev.token (no symlinks).'
exec 5<"$token_file"
# Check the opened file, so a path replacement cannot change what we read.
metadata=$(stat -Lc '%u:%a' /proc/$$/fd/5) || fail 'Cannot check token permissions.'
[[ $metadata == "$EUID:600" || $metadata == "$EUID:400" ]] ||
    fail 'The token must belong to the current user and have mode 600 or 400.'
BWS_ACCESS_TOKEN=$(cat <&5)
exec 5<&-
[[ -n $BWS_ACCESS_TOKEN && $BWS_ACCESS_TOKEN != *[[:space:]]* ]] ||
    fail 'Expected one nonempty token without whitespace.'
export BWS_ACCESS_TOKEN

# Keep raw CLI diagnostics private, including on authentication failure.
bws run --project-id "$project" --shell bash -- "$(declare -f filter_credentials launch); launch $mode" \
    3>&1 4>&2 >/dev/null 2>&1 || {
    status=$?
    echo "dev-start: $mode failed (exit $status). Check errors above or verify bws project access." >&2
    exit "$status"
}
