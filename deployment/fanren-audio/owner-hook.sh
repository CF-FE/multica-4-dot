if [ -n "${MULTICA_TASK_ENV_FILE:-}" ] && [ "${FANREN_RESOLVED_RUN:-}" != 1 ]; then
    case "${1:-}" in
        record|flush|audio-speed-ticket|audio-approval-check|pilot-register|pilot-recall|pilot-observe|pilot-flush|pilot-use)
            exec "$python" -I -B "$root/cycle/warm.py" registrar "$@" ;;
    esac
fi
# Keep the original command, stdin, stdout and exit code. Only a confirmed
# observation/application can request a separate native continuation.
if [ "${FANREN_CYCLE_INNER:-}" != 1 ] && [ -n "${MULTICA_TASK_ID:-}" ]; then
    audio_registration=
    case "${1:-}" in
        record|pilot-observe|pilot-flush) audio_registration=${2:-} ;;
        flush) if [ "${2:-}" = --registration-id ]; then audio_registration=${3:-}; fi ;;
    esac
    if [ -n "$audio_registration" ] && [ -x "$root/audio-cycle" ]; then
        FANREN_CYCLE_INNER=1 "$root/run" "$@" || exit $?
        if ! "$root/audio-cycle" after "$audio_registration" >&2; then
            echo "Original action returned successfully. Check the native continuation with audio-cycle after $audio_registration." >&2
        fi
        exit 0
    fi
fi
