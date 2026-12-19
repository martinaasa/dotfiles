#!/usr/bin/env bash
set -euo pipefail

# Resolve the checkout location; home symlinks provide stable runtime paths.
dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
dry_run=false
shell_only=false
for option in "$@"; do
    case "$option" in
        --dry-run) dry_run=true ;;
        --shell-only) shell_only=true ;;
        *) echo "Usage: $0 [--shell-only] [--dry-run]" >&2; exit 2 ;;
    esac
done
files=(shellenv profile bashrc bash-it)
if ! $shell_only; then files+=(vimrc neofetch); fi
if $dry_run; then
    export GIT_OPTIONAL_LOCKS=0 GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL=''
    echo 'Installation preview'
fi

make_dir() {
    if [[ -d "$1" ]]; then return; fi
    if $dry_run; then printf 'Create directory %s\n' "$1"; else mkdir -p -- "$1"; fi
}

backup_dir=''
ensure_backup() {
    if [[ -z "$backup_dir" ]]; then
        if $dry_run; then
            backup_dir="$HOME/.dotfiles_old/install.<unique>"
        else
            mkdir -p "$HOME/.dotfiles_old"
            backup_dir=$(mktemp -d "$HOME/.dotfiles_old/install.XXXXXXXX")
        fi
        echo "Backup: $backup_dir"
    fi
}
backup() {
    ensure_backup
    if $dry_run; then
        printf 'Back up %s -> %s/%s\n' "$1" "$backup_dir" "$2"
    else
        mv -- "$1" "$backup_dir/$2"
    fi
}
link_file() {
    local source=$1 target=$2 label=$3
    if [[ -L "$target" && "$(readlink -- "$target")" == "$source" ]]; then
        return
    fi
    if [[ -e "$target" || -L "$target" ]]; then
        backup "$target" "$label"
    fi
    if $dry_run; then printf 'Link %s -> %s\n' "$target" "$source"; else ln -s -- "$source" "$target"; fi
}

has_git_include() {
    [[ -f "$1" ]] && git config --file "$1" --no-includes --fixed-value \
        --get-all include.path '~/.gitconfig.shared' >/dev/null
}

prepend_git_include() (
    local config=$1 lock="$1.lock"
    # Use the same lock as 'git config' and publish the complete file atomically.
    (set -C; umask 077; : > "$lock") || exit 1
    trap 'rm -f -- "$lock"' EXIT
    printf '[include]\n\tpath = ~/.gitconfig.shared\n' > "$lock"
    if [[ -f "$config" ]]; then
        cp -p -- "$config" "$backup_dir/git-config-before-include"
        cat -- "$config" >> "$lock"
        chmod --reference="$config" "$lock"
    fi
    git config --file "$lock" --no-includes --list >/dev/null
    mv -T -- "$lock" "$config"
    trap - EXIT
)

configure_git() {
    local home_config="$HOME/.gitconfig" xdg_config="${XDG_CONFIG_HOME:-$HOME/.config}/git/config"
    local config="$home_config" candidate label included=false existing=false
    link_file "$dir/gitconfig" "$HOME/.gitconfig.shared" gitconfig-shared
    # Git reads XDG first. Put shared defaults before all existing host settings.
    for candidate in "$home_config" "$xdg_config"; do
        label=gitconfig
        if [[ "$candidate" == "$xdg_config" ]]; then label=xdg-gitconfig; fi
        if [[ -L "$candidate" && ( "$candidate" -ef "$dir/gitconfig" || ! -e "$candidate" ) ]]; then
            backup "$candidate" "$label"
        elif [[ -f "$candidate" ]]; then
            config=$(realpath -- "$candidate")
            existing=true
            if has_git_include "$candidate"; then included=true; fi
        elif [[ -e "$candidate" ]]; then
            echo "Expected a Git config file at $candidate" >&2
            return 1
        fi
    done
    if $included; then return; fi
    if $existing; then ensure_backup; fi
    if $dry_run; then
        if $existing; then printf 'Back up %s -> %s/git-config-before-include\n' "$config" "$backup_dir"; fi
        printf 'Prepend include ~/.gitconfig.shared to %s\n' "$config"
    else
        prepend_git_include "$config"
    fi
}

read -r version < "$dir/bash-it.version"
checkout="$dir/bash-it"
# A standalone Bash-it clone already in use should keep its host components.
home_checkout="$HOME/.bash-it"
if [[ ! -L "$home_checkout" && -d "$home_checkout/.git" && -f "$home_checkout/bash_it.sh" ]]; then
    checkout="$home_checkout"
fi
worktree="$checkout"
current=''
if [[ -e "$checkout" || -L "$checkout" ]]; then
    root=$(git -C "$checkout" rev-parse --show-toplevel)
    if [[ ! "$root" -ef "$checkout" ]]; then
        echo "$checkout must be the root of a Bash-it checkout." >&2
        exit 1
    fi
    changes=$(git -C "$checkout" status --porcelain --untracked-files=no)
    if [[ -n "$changes" ]]; then
        echo 'Bash-it has tracked local changes; preserve them before installing.' >&2
        exit 1
    fi
    current=$(git -C "$checkout" rev-parse HEAD)
elif $dry_run; then
    printf 'Clone Bash-it into %s\n' "$checkout"
else
    staging=$(mktemp -d "$dir/.bash-it.XXXXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    worktree="$staging/bash-it"
    git clone --no-checkout https://github.com/Bash-it/bash-it.git "$worktree"
fi

validate=true
if [[ ! -d "$worktree" ]] || ! git -C "$worktree" cat-file -e "$version^{commit}" 2>/dev/null; then
    if $dry_run; then
        printf 'Fetch %s and verify manifest targets during installation\n' "$version"
        validate=false
    else
        git -C "$worktree" fetch origin "$version"
    fi
fi
# Check every baseline file in the pinned tree before switching the active checkout.
while read -r name target; do
    [[ -n "$name" ]] || continue
    if $validate && [[ "$(git -C "$worktree" cat-file -t "$version:${target#../}" 2>/dev/null)" != blob ]]; then
        echo "Missing Bash-it component in $version: $target" >&2
        exit 1
    fi
done < "$dir/bash-it.enabled"

if $dry_run; then printf 'Bash-it %s -> %s at %s\n' "${current:-uninstalled}" "$version" "$checkout"; fi
if [[ "$current" != "$version" ]]; then
    if [[ -n "$current" ]]; then
        ensure_backup
        if $dry_run; then
            printf 'Back up %s -> %s/bash-it-checkout\n' "$checkout" "$backup_dir"
        else
            cp -a "$checkout/." "$backup_dir/bash-it-checkout"
        fi
    fi
    if ! $dry_run; then git -C "$worktree" checkout --no-overwrite-ignore --detach "$version"; fi
fi
if [[ "$worktree" != "$checkout" ]]; then
    mv -- "$worktree" "$dir/"
fi

# Keep existing host additions; restore the versioned baseline on new hosts.
enabled="$checkout/enabled"
make_dir "$enabled"
retire_link() {
    local old=$1 target=$2 link="$enabled/$1"
    if [[ -L "$link" && "$(readlink -- "$link")" == "$target" ]]; then
        backup "$link" "bash-it-$old"
    fi
}
while read -r name target; do
    [[ -n "$name" ]] || continue
    if ! $dry_run && [[ ! -f "$enabled/$target" ]]; then
        echo "Missing Bash-it component: $target" >&2
        exit 1
    fi
    link_file "$target" "$enabled/$name" "bash-it-$name"
    # Archive only the old baseline symlink corresponding to this replacement.
    case "$name" in
        750---fuck.aliases.bash|750---general.aliases.bash|750---git.aliases.bash|750---vim.aliases.bash)
            retire_link "150---${name#*---}" "$target" ;;
        325---system.completion.bash) retire_link 350---system.completion.bash "$target" ;;
        800---aliases.completion.bash)
            retire_link 365---alias-completion.plugin.bash ../plugins/available/alias-completion.plugin.bash ;;
    esac
done < "$dir/bash-it.enabled"
link_file "$dir/aliases" "$checkout/aliases/custom.aliases.bash" bash-it-custom-aliases

make_dir "$HOME/.local/bin"
for tool in dotfiles sysinfo tat codex-update aptupg aptupgd; do
    link_file "$dir/bin/$tool" "$HOME/.local/bin/$tool" "bin-$tool"
done

for file in "${files[@]}"; do
    if [[ "$file" == bash-it && "$home_checkout" -ef "$checkout" ]]; then
        continue
    fi
    link_file "$dir/$file" "$HOME/.$file" "$file"
done
if ! $shell_only; then configure_git; fi
if [[ -e "$HOME/.bash_profile" || -e "$HOME/.bash_login" ]]; then
    echo 'A Bash login file overrides ~/.profile; ensure it sources ~/.profile.' >&2
fi

# dotfiles update runs this installer from the newly pulled checkout.
if ! $dry_run; then
    repo=$dir
    source "$repo/lib/packages.bash"
    profile=$(packages profile)
    if [[ $profile == workstation ]]; then
        python3 -IB "$repo/lib/desktop_settings.py"
    fi
fi
