#!/bin/sh
# Sinter in a Coder workspace: coder_script (run_on_start, start_blocks_login) fetches Sinter at a pinned commit into a
# clone, then runs `sinter.py install --apply` unattended. INSTALL.md "Coder workspaces"; spec j48 call 4.
# Env: SINTER_URL (required; no password, and no user but ssh's: sign-in = the workspace's credential helper), SINTER_REF
# (40-hex commit), SINTER_FOLLOW=main (opt-in: origin's good when it has one, else newest main; SINTER_REF ignored),
# SINTER_DIR (absolute; default $HOME/sinter), SINTER_MACHINE (default linux). Empty = unset.
# Exit: 2 bad input, before any git call; 3 the clone holds a credential, another origin or a setting that runs a
# command, its checkout failed, or HEAD is not the pinned commit; 4 nothing to install (no clone; the fetch failed and
# the clone is not at the pin; or, following main, the fetch failed and the clone has nothing checked out yet, as on a
# first start); else sinter.py install's exit code (1 = an edited file, uncommitted shipped files or a failed self-check:
# its lines say which). The install's gate on commits the canary has not proven (j172) never refuses here: following
# main checks out origin's good when it has one, and a pin is the workspace owner's choice (--unproven).
# Fetch and checkout run with the clone's hooks and fsmonitor off: git runs no command the clone names.
# Prints SINTER_DIR and git's own output (which names SINTER_URL and the commit once they passed the checks); never a value
# it refuses.
set -eu
set -f  # no globbing: config lines are split on newlines below
exec 2>&1  # one log: Coder's script log shows stdout

log() { printf 'coder-start: %s\n' "$1"; }

refuses_userinfo() {  # $1 a URL: true when its user part holds a password, or names a user on a scheme other than ssh
    case $1 in
        *://*) ;;
        *) return 1 ;;  # no scheme (scp-style host:path, a path): no user part to hold a token
    esac
    scheme=${1%%://*}
    rest=${1#*://}
    authority=${rest%%/*}
    case $authority in
        *@*) ;;
        *) return 1 ;;
    esac
    userinfo=${authority%@*}
    case $userinfo in
        *:*) return 0 ;;
    esac
    case $scheme in
        ssh | git+ssh | ssh+git) return 1 ;;
    esac
    return 0
}

# 0. A workspace set up before the rename keeps its variables: each old name is read when the new one is unset or empty.
SINTER_URL=${SINTER_URL:-${CIDE_URL:-}}
SINTER_REF=${SINTER_REF:-${CIDE_REF:-}}
SINTER_FOLLOW=${SINTER_FOLLOW:-${CIDE_FOLLOW:-}}
SINTER_DIR=${SINTER_DIR:-${CIDE_DIR:-}}
SINTER_MACHINE=${SINTER_MACHINE:-${CIDE_MACHINE:-}}

# 1. The URL: set, not an option, no user or token in it.
url=${SINTER_URL:-}
if [ -z "$url" ]; then
    log 'SINTER_URL is not set: nothing to fetch Sinter from.'
    exit 2
fi
case $url in
    -*)
        log 'SINTER_URL must not start with -.'
        exit 2
        ;;
esac
if refuses_userinfo "$url"; then
    log "SINTER_URL holds a user name or token: remove it; the workspace's git credential helper signs in."
    exit 2
fi

# 2. What to check out: a pinned commit, or main only when SINTER_FOLLOW=main says so.
follow=${SINTER_FOLLOW:-}
ref=${SINTER_REF:-}
if [ -n "$follow" ]; then
    if [ "$follow" != main ]; then
        log 'SINTER_FOLLOW takes only main.'
        exit 2
    fi
    case $url in
        [Hh][Tt][Tt][Pp]://* | [Gg][Ii][Tt]://*)  # no commit pins what an unauthenticated transport hands over
            log 'SINTER_FOLLOW=main needs an https or ssh SINTER_URL.'
            exit 2
            ;;
    esac
    if [ -n "$ref" ]; then
        log 'Following main (SINTER_FOLLOW=main): SINTER_REF is ignored.'
    else
        log 'Following main (SINTER_FOLLOW=main).'
    fi
else
    case $ref in
        *[!0123456789abcdef]*) ref_ok=0 ;;
        *) ref_ok=1 ;;
    esac
    if [ "$ref_ok" = 0 ] || [ "${#ref}" -ne 40 ]; then
        log 'SINTER_REF must be a full 40-character commit id in lowercase (or set SINTER_FOLLOW=main to follow main).'
        exit 2
    fi
fi

if [ -n "${SINTER_DIR:-}" ]; then
    dir=$SINTER_DIR
elif [ -n "${HOME:-}" ]; then
    dir=$HOME/sinter
else
    log 'Neither SINTER_DIR nor HOME is set: nowhere to put Sinter.'
    exit 2
fi
case $dir in
    /*) ;;
    *)
        log 'SINTER_DIR must be an absolute path (and HOME, when SINTER_DIR is unset).'
        exit 2
        ;;
esac
machine=${SINTER_MACHINE:-linux}
python=$(command -v python3 || true)
case $python in
    /*) ;;
    *) python=/usr/bin/python3 ;;  # never a relative PATH entry
esac

newline='
'
# Config keys refused (security I2; SEC-N1, SEC-N4: filter, uploadpack, receivepack and the core ones make git run a
# command the clone names)
refused_keys='^(http\.(.*\.)?extraheader|credential\..*|url\..*|include\..*|includeif\..*|filter\..*'\
'|remote\..*\.(uploadpack|receivepack)|core\.(hookspath|fsmonitor|sshcommand|gitproxy|askpass))'

check_clone() {  # exit 3 unless each origin URL is SINTER_URL and the config holds no credential or command (security I2)
    origins=$(git -C "$dir" config --local --get-all remote.origin.url || true)
    [ -n "$origins" ] || origins=' '  # no origin URL: refused below like another one
    saved_ifs=$IFS
    IFS=$newline
    for origin in $origins; do  # git fetches from the first; a later SINTER_URL must not hide it
        if [ "$origin" != "$url" ]; then
            log "The clone's origin is not SINTER_URL: point it there (git remote set-url origin) or move the clone away."
            exit 3
        fi
    done
    IFS=$saved_ifs
    if refuses_userinfo "$(git -C "$dir" remote get-url origin || true)"; then
        log "The clone's origin URL holds a user name or token: remove it (git remote set-url)."
        exit 3
    fi
    if git -C "$dir" config --local --includes --get-regexp "$refused_keys" >/dev/null; then
        log "The clone's git config holds an http extraheader, credential, url, include, filter, uploadpack,"\
" receivepack, hooksPath, fsmonitor, sshCommand, gitProxy or askPass setting: remove it."
        exit 3
    fi
    config=$(git -C "$dir" config --local --includes --list || true)
    saved_ifs=$IFS
    IFS=$newline
    for line in $config; do
        if refuses_userinfo "${line%%=*}" || refuses_userinfo "${line#*=}"; then
            log "The clone's git config holds a URL with a user name or token: remove it."
            exit 3
        fi
    done
    IFS=$saved_ifs
}

check_out() {  # $1 what to check out: exit 3 when it fails, or when a pinned HEAD is not SINTER_REF after it
    if ! git -c core.hooksPath=/dev/null -c core.fsmonitor=false -C "$dir" checkout --force --detach "$1"; then
        log 'Could not check out Sinter: nothing installed.'
        exit 3
    fi
    if [ -z "$follow" ] && [ "$(git -C "$dir" rev-parse HEAD || true)" != "$ref" ]; then
        log 'HEAD is not the commit SINTER_REF names: nothing installed.'
        exit 3
    fi
}

# 3. Clone once; check the clone before any fetch; fetch on every start.
if [ ! -e "$dir/.git" ]; then
    log "No clone at $dir yet: cloning."
    if ! git clone --no-checkout -- "$url" "$dir"; then
        log 'Could not clone Sinter, and there is no copy here to install.'
        exit 4
    fi
fi
check_clone
fetch() {  # git fetch from origin; no auto gc or maintenance after it: a local gc setting can name a command (j63 M4)
    git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c gc.auto=0 -c maintenance.auto=false -C "$dir" \
        fetch origin "$@"
}
main_spec=+refs/heads/main:refs/remotes/origin/main  # full names: a tag named main must not win
good_spec=+refs/heads/good:refs/remotes/origin/good
if [ -n "$follow" ]; then
    # good = the newest commit the canary installed cleanly (j172); the install's gate passes on it. origin answers
    # first: exit 2 = it has no good; any other failure = it could not be asked, never read as "no good" (final M7:
    # that dropped a stale good and installed unproven main unattended).
    has_good=0
    git -c core.hooksPath=/dev/null -c core.fsmonitor=false -C "$dir" ls-remote --exit-code origin refs/heads/good \
        >/dev/null || has_good=$?
    if [ "$has_good" = 0 ] && fetch "$main_spec" "$good_spec"; then
        log 'Following main: origin has a good branch (proven on the canary machine), so good is checked out.'
        check_out refs/remotes/origin/good
    elif [ "$has_good" = 2 ] && fetch "$main_spec"; then
        # A good left from the clone or an older fetch, now gone from origin, must not hold main back at the gate.
        git -c core.hooksPath=/dev/null -C "$dir" update-ref -d refs/remotes/origin/good 2>/dev/null || true
        log 'Following main: origin has no good branch, so main is checked out.'
        check_out refs/remotes/origin/main
    else
        log 'Could not fetch Sinter: installing the copy already here.'
    fi
elif fetch "$ref"; then
    check_out "$ref"
elif git -C "$dir" cat-file -e "$ref^{commit}"; then
    log 'Could not fetch Sinter: the pinned commit is here already, so that is checked out.'
    check_out "$ref"
else
    log 'Could not fetch SINTER_REF and the clone is at another commit: nothing installed.'
    exit 4
fi
if [ ! -f "$dir/sinter.py" ]; then
    log 'The clone holds no checked-out Sinter to install.'
    exit 4
fi

# 4. Install unattended: its exit code is this script's. A pin passes --unproven (the owner chose it); a commit from
# before the gate (no sinterlib/proven.py) knows no such flag.
cd "$dir"
if [ -z "$follow" ] && [ -f sinterlib/proven.py ]; then
    exec "$python" sinter.py install --machine "$machine" --apply --unproven </dev/null
fi
exec "$python" sinter.py install --machine "$machine" --apply </dev/null
