# Shared by the local CLI and the read-only SSH status probe.
checkout_revision() {
    local path=$1 root
    root=$(git -C "$path" rev-parse --show-toplevel 2>/dev/null) && [[ "$path" -ef "$root" ]] &&
        git -C "$path" rev-parse --verify HEAD
}

status_summary() {
    local checkout=${1-} cli commit pin installed changes stashes
    if [[ -z $checkout ]]; then
        checkout=$HOME/.dotfiles
        cli=$HOME/.local/bin/dotfiles
        if [[ -x $cli ]]; then
            cli=$(realpath -- "$cli") || return 1
            checkout=${cli%/bin/dotfiles}
        fi
    fi
    commit=$(checkout_revision "$checkout") || return 1
    IFS= read -r pin < "$checkout/bash-it.version" || return 1
    installed=$(checkout_revision "${BASH_IT:-$HOME/.bash-it}") || installed=missing
    changes=$(git --no-optional-locks -C "$checkout" status --porcelain=v1 | wc -l) || return 1
    stashes=$(git -C "$checkout" stash list --format=%gd | wc -l) || return 1
    printf '%s\t%s\t%s\t%d\t%d\n' "$commit" "$installed" "$pin" "$changes" "$stashes"
}
