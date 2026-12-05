#!/usr/bin/env bash
set -euo pipefail

# Resolve the checkout location; home symlinks provide stable runtime paths.
dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
case "${1-}" in
    '') files=(shellenv profile bashrc vimrc bash-it neofetch) ;;
    --shell-only) files=(shellenv profile bashrc bash-it) ;;
    *) echo "Usage: $0 [--shell-only]" >&2; exit 2 ;;
esac

backup_dir=''
ensure_backup() {
    if [[ -z "$backup_dir" ]]; then
        mkdir -p "$HOME/.dotfiles_old"
        backup_dir=$(mktemp -d "$HOME/.dotfiles_old/install.XXXXXXXX")
        echo "Backup: $backup_dir"
    fi
}
backup() {
    ensure_backup
    mv -- "$1" "$backup_dir/$2"
}
link_file() {
    local source=$1 target=$2 label=$3
    if [[ -L "$target" && "$(readlink -- "$target")" == "$source" ]]; then
        return
    fi
    if [[ -e "$target" || -L "$target" ]]; then
        backup "$target" "$label"
    fi
    ln -s -- "$source" "$target"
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
    local config="$home_config"
    link_file "$dir/gitconfig" "$HOME/.gitconfig.shared" gitconfig-shared
    if [[ -L "$home_config" && "$home_config" -ef "$dir/gitconfig" ]]; then
        backup "$home_config" gitconfig
    fi
    if [[ -L "$xdg_config" && "$xdg_config" -ef "$dir/gitconfig" ]]; then
        backup "$xdg_config" xdg-gitconfig
    fi
    if has_git_include "$home_config" || has_git_include "$xdg_config"; then
        return
    fi
    # Git reads XDG first. Put shared defaults before all existing host settings.
    if [[ -f "$xdg_config" ]]; then config="$xdg_config"; fi
    if [[ -L "$config" && ! -e "$config" ]]; then backup "$config" gitconfig-dangling; fi
    config=$(realpath -m -- "$config")
    if [[ -e "$config" ]]; then
        [[ -f "$config" ]] || { echo "Expected a Git config file at $config" >&2; return 1; }
        ensure_backup
    fi
    prepend_git_include "$config"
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
else
    staging=$(mktemp -d "$dir/.bash-it.XXXXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    worktree="$staging/bash-it"
    git clone --no-checkout https://github.com/Bash-it/bash-it.git "$worktree"
fi

if ! git -C "$worktree" cat-file -e "$version^{commit}" 2>/dev/null; then
    git -C "$worktree" fetch origin "$version"
fi
# Check every baseline file in the pinned tree before switching the active checkout.
while read -r name target; do
    [[ -n "$name" ]] || continue
    if [[ "$(git -C "$worktree" cat-file -t "$version:${target#../}" 2>/dev/null)" != blob ]]; then
        echo "Missing Bash-it component in $version: $target" >&2
        exit 1
    fi
done < "$dir/bash-it.enabled"

if [[ "$current" != "$version" ]]; then
    if [[ -n "$current" ]]; then
        ensure_backup
        cp -a "$checkout/." "$backup_dir/bash-it-checkout"
    fi
    git -C "$worktree" checkout --no-overwrite-ignore --detach "$version"
fi
if [[ "$worktree" != "$checkout" ]]; then
    mv -- "$worktree" "$dir/"
fi

# Keep existing host additions; restore the versioned baseline on new hosts.
enabled="$checkout/enabled"
mkdir -p "$enabled"
while read -r name target; do
    [[ -n "$name" ]] || continue
    if [[ ! -f "$enabled/$target" ]]; then
        echo "Missing Bash-it component: $target" >&2
        exit 1
    fi
    link_file "$target" "$enabled/$name" "bash-it-$name"
done < "$dir/bash-it.enabled"

# Retire only the exact old baseline links after installing their replacements.
retire_link() {
    local old=$1 target=$2 replacement=$3
    local link="$enabled/$old"
    if [[ -L "$enabled/$replacement" && -L "$link" && "$(readlink -- "$link")" == "$target" ]]; then
        backup "$link" "bash-it-$old"
    fi
}
for alias_group in fuck general git vim; do
    alias_file="$alias_group.aliases.bash"
    retire_link "150---$alias_file" "../aliases/available/$alias_file" "750---$alias_file"
done
retire_link 350---system.completion.bash ../completion/available/system.completion.bash \
    325---system.completion.bash
retire_link 365---alias-completion.plugin.bash ../plugins/available/alias-completion.plugin.bash \
    800---aliases.completion.bash
link_file "$dir/aliases" "$checkout/aliases/custom.aliases.bash" bash-it-custom-aliases

mkdir -p "$HOME/.local/bin"
for tool in dotfiles sysinfo; do
    link_file "$dir/bin/$tool" "$HOME/.local/bin/$tool" "bin-$tool"
done

for file in "${files[@]}"; do
    if [[ "$file" == bash-it && "$home_checkout" -ef "$checkout" ]]; then
        continue
    fi
    link_file "$dir/$file" "$HOME/.$file" "$file"
done
if [[ -z "${1-}" ]]; then configure_git; fi
if [[ -e "$HOME/.bash_profile" || -e "$HOME/.bash_login" ]]; then
    echo 'A Bash login file overrides ~/.profile; ensure it sources ~/.profile.' >&2
fi
