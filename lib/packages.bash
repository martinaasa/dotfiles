# Ubuntu package profiles used by the dotfiles CLI.

package_diff() {
    local profile=$1 manifest manager package extra apt_packages apps installed count=0
    local manifests=("$repo/packages/base")
    if [[ $profile != base ]]; then manifests+=("$repo/packages/$profile"); fi
    apt_packages=$(dpkg-query -W -f='${db:Status-Status}\t${Package}\n' |
        awk -F '\t' '$1 == "installed" {print $2}') || return 1
    printf 'Package profile: %s\n' "$profile"
    for manifest in "${manifests[@]}"; do
        while read -r manager package extra || [[ -n $manager ]]; do
            [[ -z $manager || $manager == \#* ]] && continue
            if [[ -z $package || -n $extra ]]; then
                printf 'Expected a manager and package in %s\n' "$manifest" >&2
                return 2
            fi
            case $manager in
                apt) installed=$apt_packages ;;
                flatpak)
                    if [[ ! ${apps+x} ]]; then
                        apps=
                        if command -v flatpak >/dev/null; then
                            # With no installation selector Flatpak lists both user and system apps.
                            apps=$(flatpak list --app --columns=application) || return 1
                        fi
                    fi
                    installed=$apps ;;
                *) printf 'Unknown package manager in %s: %s\n' "$manifest" "$manager" >&2; return 2 ;;
            esac
            if ! grep -Fxq -- "$package" <<< "$installed"; then
                printf 'Missing %s %s\n' "$manager" "$package"
                count=$((count + 1))
            fi
        done < "$manifest" || return 1
    done
    printf 'Missing packages: %d\n' "$count"
}

packages() {
    local config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/dotfiles"
    local config="$config_dir/packages.conf" profile=base
    case "$#:${1-}" in
        2:profile) profile=$2 ;;
        1:profile|1:diff)
            if [[ -f $config ]]; then
                profile=$(git config --file "$config" --get packages.profile) || return 1
            fi ;;
        *) echo 'Usage: dotfiles packages diff | dotfiles packages profile [base|server|workstation]' >&2
           return 2 ;;
    esac
    case $profile in
        base|server|workstation) ;;
        *) printf 'Unknown profile %s. Choose base, server or workstation.\n' "$profile" >&2; return 2 ;;
    esac
    if [[ $1 == diff ]]; then
        package_diff "$profile"
    else
        if [[ $# == 2 ]]; then
            mkdir -p -- "$config_dir"
            git config --file "$config" packages.profile "$profile"
        fi
        printf '%s\n' "$profile"
    fi
}
