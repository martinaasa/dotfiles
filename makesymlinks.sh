#!/usr/bin/env bash
set -euo pipefail

# Resolve the checkout location; home symlinks provide stable runtime paths.
dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
case "${1-}" in
    '') files=(shellenv profile bashrc vimrc bash-it gitconfig neofetch) ;;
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
link_file "$dir/bin/dotfiles" "$HOME/.local/bin/dotfiles" bin-dotfiles

for file in "${files[@]}"; do
    if [[ "$file" == bash-it && "$home_checkout" -ef "$checkout" ]]; then
        continue
    fi
    link_file "$dir/$file" "$HOME/.$file" "$file"
done
if [[ -e "$HOME/.bash_profile" || -e "$HOME/.bash_login" ]]; then
    echo 'A Bash login file overrides ~/.profile; ensure it sources ~/.profile.' >&2
fi
