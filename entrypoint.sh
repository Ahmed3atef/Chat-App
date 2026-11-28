#!/bin/sh
# Container start (every Koyeb deploy / wake-up):
#   1. Start Redis inside the container, unless REDIS_URL points elsewhere.
#      It backs the Django cache (incl. allauth login rate limiting) and the
#      Django Channels layer that delivers chat messages over WebSockets.
#   2. Run migrations, retrying while Koyeb's scaled-to-zero Postgres wakes up.
#   3. Prepare runtime state (public chat exists, reset stale "online" users).
#   4. Start daphne (ASGI: HTTP + WebSockets).
set -u

MIGRATE_WAIT="${MIGRATE_WAIT:-90}"
RETRY_EVERY=5

case "${REDIS_URL:-}" in
    ""|redis://127.0.0.1*|redis://localhost*)
        echo "redis: starting local redis-server"
        # Cache + channel layer only: no persistence needed, memory capped so
        # it fits next to the app in a 512 MB instance; old keys get evicted.
        redis-server --bind 127.0.0.1 --port 6379 --save "" --appendonly no \
            --maxmemory "${REDIS_MAXMEMORY:-48mb}" --maxmemory-policy allkeys-lru \
            --daemonize yes --logfile /tmp/redis.log
        i=0
        until redis-cli -h 127.0.0.1 ping >/dev/null 2>&1; do
            i=$((i + 1))
            if [ "$i" -ge 50 ]; then echo "redis: did not start" >&2; cat /tmp/redis.log >&2; exit 1; fi
            sleep 0.1
        done
        echo "redis: ready"
        ;;
    *)
        echo "redis: using external REDIS_URL"
        ;;
esac

run_migrations() {
    deadline=$(( $(date +%s) + $1 ))
    attempt=1
    until python manage.py migrate --noinput; do
        if [ "$(date +%s)" -ge "$deadline" ]; then
            echo "migrate: database still not ready after attempt $attempt" >&2
            return 1
        fi
        echo "migrate: database not ready (attempt $attempt), retrying in ${RETRY_EVERY}s" >&2
        attempt=$((attempt + 1))
        sleep "$RETRY_EVERY"
    done
    python manage.py prepare_runtime || true
    echo "migrate: done"
}

if ! run_migrations "$MIGRATE_WAIT"; then
    echo "migrate: starting the web server anyway; retrying in the background" >&2
    ( run_migrations 1800 ) &
fi

exec daphne -b 0.0.0.0 -p "${PORT:-8000}" --proxy-headers mainProject.asgi:application
