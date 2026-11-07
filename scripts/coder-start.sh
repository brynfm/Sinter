#!/bin/sh
# CIDE in a Coder workspace: coder_script (run_on_start, start_blocks_login) fetches CIDE at a pinned commit into a
# clone, then runs `cide.py install --apply` unattended. INSTALL.md "Coder workspaces"; spec j48 call 4.
# Env: CIDE_URL (required, no user or token in it: sign-in = the workspace's credential helper), CIDE_REF (40-hex
# commit), CIDE_FOLLOW=main (opt-in: newest main, CIDE_REF ignored), CIDE_DIR (default $HOME/cide), CIDE_MACHINE
# (default linux). Empty = unset.
# Exit: 2 bad input, before any git call; 3 HEAD not the pinned commit, or the clone holds a credential; 4 no clone
# and the fetch failed; else cide.py install's exit code (1 = an edited file or uncommitted shipped files: its lines say
# which). Never prints the env's values (a URL or ref may be a secret by mistake).
set -eu
set -f  # no globbing: config lines are split on newlines below
exec 2>&1  # one log: Coder's script log shows stdout

log() { printf 'coder-start: %s\n' "$1"; }

has_userinfo() {  # $1 a URL: true when scheme://user[:password]@ comes before the host
    rest=${1#*://}
    [ "$rest" != "$1" ] || return 1
    case ${rest%%/*} in
        *@*) return 0 ;;
    esac
    return 1
}

# 1. The URL: set, and no user or token in it.
url=${CIDE_URL:-}
if [ -z "$url" ]; then
    log 'CIDE_URL is not set: nothing to fetch CIDE from.'
    exit 2
fi
if has_userinfo "$url"; then
    log "CIDE_URL holds a user name or token: remove it; the workspace's git credential helper signs in."
    exit 2
fi

# 2. What to check out: a pinned commit, or main only when CIDE_FOLLOW=main says so.
follow=${CIDE_FOLLOW:-}
ref=${CIDE_REF:-}
if [ -n "$follow" ]; then
    if [ "$follow" != main ]; then
        log 'CIDE_FOLLOW takes only main.'
        exit 2
    fi
    if [ -n "$ref" ]; then
        log 'Following main (CIDE_FOLLOW=main): CIDE_REF is ignored.'
    else
        log 'Following main (CIDE_FOLLOW=main).'
    fi
    fetch_ref=main
    target=FETCH_HEAD
else
    case $ref in
        *[!0-9a-f]*) ref_ok=0 ;;
        *) ref_ok=1 ;;
    esac
    if [ "$ref_ok" = 0 ] || [ "${#ref}" -ne 40 ]; then
        log 'CIDE_REF must be a full 40-character commit id in lowercase (or set CIDE_FOLLOW=main to follow main).'
        exit 2
    fi
    fetch_ref=$ref
    target=$ref
fi

if [ -n "${CIDE_DIR:-}" ]; then
    dir=$CIDE_DIR
elif [ -n "${HOME:-}" ]; then
    dir=$HOME/cide
else
    log 'Neither CIDE_DIR nor HOME is set: nowhere to put CIDE.'
    exit 2
fi
machine=${CIDE_MACHINE:-linux}

# 3. Clone once, then fetch on every start.
if [ ! -e "$dir/.git" ]; then
    log "No clone at $dir yet: cloning."
    if ! git clone --no-checkout "$url" "$dir"; then
        log 'Could not clone CIDE, and there is no copy here to install.'
        exit 4
    fi
fi
if git -C "$dir" fetch origin "$fetch_ref"; then
    fetched=1
else
    fetched=0
    log 'Could not fetch CIDE: installing the copy already here.'
fi

# 4. No credential kept in the clone (security I2): its remote URL, or a header, helper or URL rewrite in its config.
if has_userinfo "$(git -C "$dir" remote get-url origin || true)"; then
    log "The clone's origin URL holds a user name or token: remove it (git remote set-url)."
    exit 3
fi
if git -C "$dir" config --local --get-regexp '^(http\..*\.extraheader|credential\..*|url\..*)' >/dev/null; then
    log "The clone's git config holds an http extraheader, credential or url setting: remove it; the workspace's git credential helper signs in."
    exit 3
fi
config=$(git -C "$dir" config --local --list || true)
newline='
'
saved_ifs=$IFS
IFS=$newline
for line in $config; do
    if has_userinfo "$line"; then
        log "The clone's git config holds a URL with a user name or token: remove it."
        exit 3
    fi
done
IFS=$saved_ifs

# 5. Check out what was fetched; a pinned commit must be HEAD after it.
if [ "$fetched" = 1 ]; then
    if ! git -C "$dir" checkout --force --detach "$target"; then
        log 'Could not check out what was fetched: nothing installed.'
        exit 3
    fi
    if [ -z "$follow" ]; then
        head=$(git -C "$dir" rev-parse HEAD || true)
        if [ "$head" != "$ref" ]; then
            log 'HEAD is not the commit CIDE_REF names: nothing installed.'
            exit 3
        fi
    fi
elif [ ! -f "$dir/cide.py" ]; then
    log 'The clone holds no checked-out CIDE to install.'
    exit 4
fi

# 6. Install unattended: its exit code is this script's.
python=$(command -v python3 || echo /usr/bin/python3)
cd "$dir"
exec "$python" cide.py install --machine "$machine" --apply </dev/null
