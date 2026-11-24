#!/usr/bin/env bash
# Development wrapper around the Debian testing image.
#
# Usage: tools/docker.sh <command> [arguments]
#
#   build            build the image from files/Dockerfile
#   test [ARGS]      run pytest with PyQt6, then PyQt5, without display
#   lint [ARGS]      run "ruff check" on src/ and tests/
#   tr               update the translation sources (.ts) from the code,
#                    then compile them (.qm)
#   deb [ARGS]       build the Debian package into dist/, run lintian, then
#                    install it in a fresh container
#   run [ARGS]       start the application on the local display
#                    (Wayland when WAYLAND_DISPLAY is set, X11 otherwise;
#                    force with HIKE_DISPLAY=wayland or HIKE_DISPLAY=x11)
#   shell            open an interactive shell in the container
#
# The repository is mounted at /src. The container runs with the calling
# user's identity, so files it creates belong to that user.

set -euo pipefail

IMAGE="${HIKE_IMAGE:-hike-dev}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

##
#  \brief Print an error message and exit.
#
# @param $*             message
#
die() {
    echo "docker.sh: $*" >&2
    exit 1
}

##
#  \brief Print the usage text (the header comment of this script).
#
usage() {
    sed -n '2,19s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"
}

##
#  \brief Run a command in a new container with the common options.
#
#       Options shared by every command: repository mount, user identity,
#       writable HOME, Python path to the source tree.
#
# @param $@             extra "docker run" options, then "--", then the
#                       command executed in the container
#
run_container() {
    local options=()
    while [ $# -gt 0 ] && [ "$1" != "--" ]; do
        options+=("$1")
        shift
    done
    [ "${1:-}" = "--" ] && shift

    local tty=()
    [ -t 0 ] && [ -t 1 ] && tty=(-it)

    docker run --rm "${tty[@]}" \
        --user "$(id -u):$(id -g)" \
        -e HOME=/tmp \
        -e PYTHONPATH=/src/src \
        -e PYTHONDONTWRITEBYTECODE=1 \
        -v "$REPO:/src" \
        -w /src \
        "${options[@]}" \
        "$IMAGE" "$@"
}

##
#  \brief Build the image.
#
cmd_build() {
    docker build -t "$IMAGE" -f "$REPO/files/Dockerfile" "$REPO/files"
}

##
#  \brief Run the test suite with each Qt binding, offscreen.
#
# @param $@             extra pytest arguments
#
cmd_test() {
    local api status=0
    for api in pyqt6 pyqt5; do
        echo "=== Tests with $api ==="
        run_container -e QT_QPA_PLATFORM=offscreen -e HIKE_QT_API="$api" -- \
            python3 -m pytest -q -p no:cacheprovider "$@" || status=1
    done
    return "$status"
}

##
#  \brief Run the static analysis.
#
# @param $@             extra ruff arguments
#
cmd_lint() {
    run_container -e RUFF_CACHE_DIR=/tmp/ruff-cache -- ruff check src tests "$@"
}

##
#  \brief Update and compile the translations.
#
#       pylupdate6 adds the new texts of src/hike to every
#       src/hike/translations/hike_<language>.ts file and drops the texts no
#       longer used; lrelease then writes the .qm files next to them. The
#       first lrelease found is used (Qt 6 first). Without any .ts file, the
#       French one is created.
#
cmd_tr() {
    run_container -e LANG=C.UTF-8 -- bash -c '
        set -euo pipefail
        shopt -s nullglob
        sources=(src/hike/translations/hike_*.ts)
        [ ${#sources[@]} -gt 0 ] || sources=(src/hike/translations/hike_fr.ts)
        for ts in "${sources[@]}"; do
            pylupdate6 --no-obsolete --ts "$ts" src/hike
        done
        for tool in lrelease6 /usr/lib/qt6/bin/lrelease lrelease; do
            if command -v "$tool" >/dev/null; then
                "$tool" "${sources[@]}"
                exit 0
            fi
        done
        echo "docker.sh: lrelease not found (package qt6-l10n-tools)" >&2
        exit 1
    '
}

##
#  \brief Build the Debian package, check it, and copy it to dist/.
#
#       dpkg-buildpackage writes its results next to the source tree, so the
#       build runs on a copy in the container, which leaves the repository
#       untouched. The tests run against the built package: PYTHONPATH is
#       cleared. DEB_BUILD_OPTIONS is passed on (e.g. "nocheck" skips the
#       tests). lintian findings are shown but do not fail the command.
#
# @param $@             extra dpkg-buildpackage arguments
#
cmd_deb() {
    mkdir -p "$REPO/dist"
    run_container -e PYTHONPATH= -e DEB_BUILD_OPTIONS="${DEB_BUILD_OPTIONS:-}" -- \
        bash -c '
        set -euo pipefail
        build=/tmp/build/hike
        mkdir -p "$build"
        cp -a src tests data debian pyproject.toml LICENSE "$build"
        find "$build" -name __pycache__ -type d -prune -exec rm -rf {} +
        cd "$build"
        dpkg-buildpackage -us -uc -b "$@"
        cd ..
        lintian --info *.changes || echo "docker.sh: lintian reported problems" >&2
        cp *.deb *.buildinfo *.changes /src/dist/
        ls -l /src/dist
    ' deb "$@"
    install_deb
}

##
#  \brief Install the built package in a fresh Debian testing container.
#
#       Checks that the dependencies are enough: apt installs the package
#       from dist/, then the hike command starts, every module imports with
#       PyQt6, and the manual pages are in place. The newest .deb of dist/ is
#       used. Needs network access for apt.
#
install_deb() {
    local deb
    deb="$(ls -t "$REPO"/dist/hike_*_all.deb | head -n 1)"
    echo "=== Installing $(basename "$deb") in a fresh container ==="
    docker run --rm \
        -e DEBIAN_FRONTEND=noninteractive \
        -e QT_QPA_PLATFORM=offscreen \
        -v "$deb:/tmp/hike.deb:ro" \
        "$(base_image)" bash -c '
        set -euo pipefail
        apt-get update -qq
        apt-get install -y -qq --no-install-recommends /tmp/hike.deb >/dev/null
        hike --help
        python3 -c "import hike.app, hike.qt; print(\"binding:\", hike.qt.QT_API)"
        ls /usr/share/man/man1/hike.1.gz /usr/share/man/fr/man1/hike.1.gz
        echo "docker.sh: package installed and started"
    '
}

##
#  \brief Print the base image of files/Dockerfile (its FROM line).
#
base_image() {
    sed -n 's/^FROM[[:space:]]\{1,\}//p' "$REPO/files/Dockerfile" | head -n 1
}

##
#  \brief Allow the local user to reach the X server, until exit.
#
#       The container runs with the caller's uid, so "si:localuser" access
#       is enough. The grant is removed on exit, unless it already existed.
#
grant_x11_access() {
    command -v xhost >/dev/null || die "xhost not found (package x11-xserver-utils)"
    local entry="si:localuser:$USER"
    if xhost | grep -qi "^SI:localuser:$USER\$"; then
        return
    fi
    xhost "+$entry" >/dev/null
    trap 'xhost "-'"$entry"'" >/dev/null 2>&1 || true' EXIT
}

##
#  \brief Tell whether DISPLAY designates a TCP display.
#
#       "localhost:10.0" (SSH X11 forwarding) or "host:0" are TCP displays;
#       ":0" and "unix:0" use the local socket in /tmp/.X11-unix.
#
# @return               0 for a TCP display, 1 otherwise
#
is_tcp_display() {
    local host="${DISPLAY%%:*}"
    [ -n "$host" ] && [ "$host" != "unix" ] && [[ "$host" != /* ]]
}

##
#  \brief Write the X11 cookie of DISPLAY to a file usable in the container.
#
#       The cookie family is rewritten to "any host" (ffff), so it matches
#       whatever host name the container uses. The file is removed on exit.
#
# @return               prints the path of the cookie file
#
make_x11_cookie() {
    command -v xauth >/dev/null || die "xauth not found (package xauth)"
    local file
    file="$(mktemp "${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/hike-xauth.XXXXXX")"
    xauth nlist "$DISPLAY" | sed -e 's/^..../ffff/' | xauth -f "$file" nmerge -
    [ -s "$file" ] || { rm -f "$file"; die "no X11 cookie found for $DISPLAY"; }
    echo "$file"
}

##
#  \brief Start the application on the local display.
#
# @param $@             application arguments (e.g. --lang fr --qt-api pyqt5)
#
cmd_run() {
    local mode="${HIKE_DISPLAY:-}"
    if [ -z "$mode" ]; then
        if [ -n "${WAYLAND_DISPLAY:-}" ]; then
            mode=wayland
        elif [ -n "${DISPLAY:-}" ]; then
            mode=x11
        else
            die "no display found (neither WAYLAND_DISPLAY nor DISPLAY is set)"
        fi
    fi

    local uid
    uid="$(id -u)"

    # Share the user's settings (start position) with the container:
    # inside, HOME is /tmp, so Qt reads /tmp/.config/Hike/Hike.conf. The
    # directory is created first, otherwise Docker would create it as root.
    local host_config="${XDG_CONFIG_HOME:-$HOME/.config}/Hike"
    mkdir -p "$host_config"
    local config=(-v "$host_config:/tmp/.config/Hike")

    # Pass the user's language and locale settings, so the interface follows
    # them. Only the variables set on the host are passed.
    local name
    for name in LANG LANGUAGE LC_ALL LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE \
            LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE \
            LC_MEASUREMENT LC_IDENTIFICATION; do
        if [ -n "${!name:-}" ]; then
            config+=(-e "$name=${!name}")
        fi
    done

    case "$mode" in
        wayland)
            local socket="${WAYLAND_DISPLAY:-wayland-0}"
            [ -n "${XDG_RUNTIME_DIR:-}" ] || die "XDG_RUNTIME_DIR is not set"
            run_container \
                "${config[@]}" \
                -e QT_QPA_PLATFORM=wayland \
                -e WAYLAND_DISPLAY="$socket" \
                -e XDG_RUNTIME_DIR="/run/user/$uid" \
                -v "$XDG_RUNTIME_DIR/$socket:/run/user/$uid/$socket" \
                -- python3 -m hike "$@"
            ;;
        x11)
            [ -n "${DISPLAY:-}" ] || die "DISPLAY is not set"
            if is_tcp_display; then
                # SSH X11 forwarding: the display is a TCP port on the host's
                # loopback, reached through the host network with a cookie.
                local cookie
                cookie="$(make_x11_cookie)"
                trap 'rm -f "'"$cookie"'"' EXIT
                run_container \
                    "${config[@]}" \
                    --network host \
                    -e QT_QPA_PLATFORM=xcb \
                    -e QT_X11_NO_MITSHM=1 \
                    -e DISPLAY="$DISPLAY" \
                    -e XAUTHORITY=/tmp/.Xauthority \
                    -e XDG_RUNTIME_DIR=/tmp \
                    -v "$cookie:/tmp/.Xauthority:ro" \
                    -- python3 -m hike "$@"
            else
                grant_x11_access
                run_container \
                    "${config[@]}" \
                    -e QT_QPA_PLATFORM=xcb \
                    -e DISPLAY="$DISPLAY" \
                    -e XDG_RUNTIME_DIR=/tmp \
                    -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
                    -- python3 -m hike "$@"
            fi
            ;;
        *)
            die "unknown HIKE_DISPLAY value: $mode (expected wayland or x11)"
            ;;
    esac
}

##
#  \brief Open an interactive shell in the container.
#
cmd_shell() {
    run_container -- bash
}

command="${1:-}"
[ $# -gt 0 ] && shift
case "$command" in
    build) cmd_build "$@" ;;
    test) cmd_test "$@" ;;
    lint) cmd_lint "$@" ;;
    tr) cmd_tr "$@" ;;
    deb) cmd_deb "$@" ;;
    run) cmd_run "$@" ;;
    shell) cmd_shell "$@" ;;
    -h | --help | help | "") usage ;;
    *) usage >&2; die "unknown command: $command" ;;
esac
