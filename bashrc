#!/usr/bin/env bash

[ -r "$HOME/.shellenv" ] && . "$HOME/.shellenv"

# If not running interactively, don't do anything
case $- in
  *i*) ;;
    *) return;;
esac

# GNU grep 3.8+ warns about the obsolete GREP_COLOR variable. Preserve its
# setting using the supported GREP_COLORS syntax if it is inherited.
if [[ ${GREP_COLOR+x} ]]; then
  export GREP_COLORS="${GREP_COLORS:-mt=${GREP_COLOR}}"
  unset GREP_COLOR
fi

# Path to the bash it configuration
export BASH_IT="${BASH_IT:-$HOME/.bash-it}"
# Login Bash reaches this file through ~/.profile. Reload only the interactive configuration.
: "${BASH_IT_BASHRC:=$HOME/.bashrc}"

# Lock and Load a custom theme file.
# Leave empty to disable theming.
# Built-in themes live under "$BASH_IT/themes/".
export BASH_IT_THEME="${BASH_IT_THEME-bobby}"

# (Advanced): Change this to the name of your remote repo if you
# cloned bash-it with a remote other than origin such as `bash-it`.
# export BASH_IT_REMOTE='bash-it'

# Your place for hosting Git repos. I use this for private repos.
#export GIT_HOSTING='git@git.domain.com'

# Don't check mail when opening terminal.
unset MAILCHECK

# Change this to your console based IRC client of choice.
#export IRC_CLIENT='irssi'

# Set this to the command you use for todo.txt-cli
export TODO="t"

# Set this to false to turn off version control status checking within the prompt for all themes
export SCM_CHECK=true

# Set Xterm/screen/Tmux title with only a short hostname.
# Uncomment this (or set SHORT_HOSTNAME to something else),
# Will otherwise fall back on $HOSTNAME.
#export SHORT_HOSTNAME=$(hostname -s)

# Set Xterm/screen/Tmux title with only a short username.
# Uncomment this (or set SHORT_USER to something else),
# Will otherwise fall back on $USER.
#export SHORT_USER=${USER:0:8}

# Set Xterm/screen/Tmux title with shortened command and directory.
# Uncomment this to set.
#export SHORT_TERM_LINE=true

# Set vcprompt executable path for scm advance info in prompt (demula theme)
# https://github.com/djl/vcprompt
#export VCPROMPT_EXECUTABLE=~/.vcprompt/bin/vcprompt

# (Advanced): Uncomment this to make Bash-it reload itself automatically
# after enabling or disabling aliases, plugins, and completions.
# export BASH_IT_AUTOMATIC_RELOAD_AFTER_CONFIG_CHANGE=1

# Uncomment this to make Bash-it create alias reload.
# export BASH_IT_RELOAD_LEGACY=1

# Optional host settings (including Bash-it overrides).
[ -r "$HOME/.bashrc.local" ] && . "$HOME/.bashrc.local"

# Load Bash It when installed.
if [ -r "$BASH_IT/bash_it.sh" ]; then
    # Bash-it wraps only PROMPT_COMMAND[0]. Later hooks would consume the
    # preexec event meant for the next command typed over SSH.
    if [[ -n ${SSH_CONNECTION:-${SSH_TTY:-}} ]]; then
        for _dotfiles_index in "${!PROMPT_COMMAND[@]}"; do
            case ${PROMPT_COMMAND[_dotfiles_index]} in
                __systemd_osc_context_precmdline|__vte_prompt_command|__vte_precmd|__vte_osc7)
                    precmd_functions+=("${PROMPT_COMMAND[_dotfiles_index]}")
                    unset 'PROMPT_COMMAND[_dotfiles_index]'
                    ;;
            esac
        done
        unset _dotfiles_index
    fi

    . "$BASH_IT/bash_it.sh"

    # Enabling the plugin globally prints installation advice on hosts without NVM.
    if [[ -s ${NVM_DIR:-$HOME/.nvm}/nvm.sh ]]; then
        . "$BASH_IT/plugins/available/nvm.plugin.bash"
        . "$BASH_IT/completion/available/nvm.completion.bash"
    fi

    if [[ -n ${SSH_CONNECTION:-${SSH_TTY:-}} ]] && declare -F preexec_xterm_title >/dev/null; then
        _dotfiles_ssh_title() {
            local host=${SHORT_HOSTNAME:-${HOSTNAME%%.*}} marker=
            case ${HOSTNAME%%.*} in
                martin-nuc)     marker='🔵 ' ;;
                microserver)    marker='🟠 ' ;;
                martin-pc)      marker='🟢 ' ;;
                martin-zenbook) marker='🟣 ' ;;
            esac
            printf '\033]0;%s%s: %s\007' "$marker" "${host//[[:cntrl:]]/}" "${1//[[:cntrl:]]/}"
        }
        precmd_xterm_title() {
            local dir=$PWD
            if [[ $dir == "$HOME" || $dir == "$HOME/"* ]]; then
                dir="~${dir#"$HOME"}"
            fi
            _dotfiles_ssh_title "$dir"
        }
        preexec_xterm_title() {
            # Skip simple assignments and wrappers without evaluating shell input.
            local line=$BASH_COMMAND cmd
            local prefix='^([[:alnum:]_]+=[[:alnum:]_./:+-]*|sudo|command|env)[[:space:]]+'
            while [[ $line =~ $prefix ]]; do
                local rest=${line#"${BASH_REMATCH[0]}"}
                [[ $rest != -* ]] || break
                line=$rest
            done
            cmd=${line%%[[:space:]]*}
            [[ $cmd != *=* ]] || return 0
            _dotfiles_ssh_title "${cmd##*/}"
        }
    fi

    if [[ $BASH_IT_THEME == bobby ]] && declare -F safe_append_preexec >/dev/null; then
        _dotfiles_bobby_detect_laptop() {
            local sys=$1 chassis=
            _dotfiles_bobby_power_supply=
            if [[ -r $sys/class/dmi/id/chassis_type ]]; then
                IFS= read -r chassis < "$sys/class/dmi/id/chassis_type"
            fi
            case $chassis in
                # SMBIOS portable, laptop, notebook, sub-notebook, convertible, detachable.
                8|9|10|14|31|32) ;;
                # An ACPI lid switch also identifies laptops with incomplete firmware data.
                ''|0|1|2) compgen -G "$sys/bus/acpi/devices/PNP0C0D:*" >/dev/null || return 0 ;;
                *) return 0 ;;
            esac
            _dotfiles_bobby_power_supply=$sys/class/power_supply
        }
        _dotfiles_bobby_detect_laptop /sys

        # Bobby calls battery_char for each prompt. Read only a present system battery.
        battery_char() {
            local supply scope capacity
            [[ -n $_dotfiles_bobby_power_supply && $THEME_BATTERY_PERCENTAGE_CHECK == true ]] || return 0
            for supply in "$_dotfiles_bobby_power_supply"/*; do
                [[ -r $supply/type && $(<"$supply/type") == Battery ]] || continue
                scope=
                if [[ -r $supply/scope ]]; then IFS= read -r scope < "$supply/scope"; fi
                case $scope in
                    System) ;;
                    Device) continue ;;
                    # ACPI laptop batteries often omit scope.
                    *) [[ ${supply##*/} == BAT* || ${supply##*/} == CMB* ]] || continue ;;
                esac
                [[ ! -r $supply/present || $(<"$supply/present") == 1 ]] || continue
                if [[ -r $supply/capacity ]] && IFS= read -r capacity < "$supply/capacity" &&
                    [[ $capacity =~ ^([0-9]{1,2}|100)$ ]]; then
                    printf '%s%02d%%' "$bold_red" "$((10#$capacity))"
                    return 0
                fi
            done
        } 2>/dev/null  # A hot-plugged supply can disappear between sysfs reads.

        _dotfiles_bobby_start() {
            local now=${EPOCHREALTIME:-$SECONDS.000000}
            _dotfiles_bobby_started=${now/[.,]/}
        }
        _dotfiles_bobby_result() {
            local code=$?
            [[ $BASH_IT_THEME == bobby ]] || return 0
            # The upstream theme leaves a space before the clock when the battery is hidden.
            PS1=${PS1/#'\n '/'\n'}
            local hostname_prompt="$purple\h "
            if [[ -n ${SSH_CONNECTION:-${SSH_TTY:-}} ]]; then
                hostname_prompt="$bold_yellow\h "
                PS1=${PS1/"$purple\\h "/"$hostname_prompt"}
            fi
            [[ -n ${_dotfiles_bobby_started:-} ]] || return 0
            local now=${EPOCHREALTIME:-$SECONDS.000000}
            local elapsed=$(( ${now/[.,]/} - _dotfiles_bobby_started ))
            unset _dotfiles_bobby_started
            local details=
            # Bash already reports missing commands with "command not found".
            if (( code != 0 && code != 127 )); then details+="✗ $code  "; fi
            if (( elapsed > 5000000 )); then
                local seconds=$((elapsed / 1000000))
                details+='⏱ '
                if (( seconds >= 3600 )); then details+="$((seconds / 3600))h "; fi
                if (( seconds >= 60 )); then details+="$((seconds / 60 % 60))m "; fi
                details+="$((seconds % 60))s  "
            fi
            if [[ -n $details ]]; then
                PS1=${PS1/" $hostname_prompt"/" $reset_color$details$hostname_prompt"}
            fi
        }
        safe_append_preexec _dotfiles_bobby_start
        safe_append_prompt_command _dotfiles_bobby_result
    fi
fi

# Ptyxis appends the local foreground process to the remote OSC title. For
# plain interactive logins, keep Bash as the foreground process group leader.
if [[ -n ${PTYXIS_VERSION:-} && -z ${SSH_CONNECTION:-${SSH_TTY:-}} && $(type -t ssh) == file ]]; then
    function ssh {
        if [[ $# == 1 && $1 != -* && -t 0 && -t 1 && $- == *m* ]]; then
            # The explicit exit keeps Bash from replacing itself with ssh.
            (command ssh "$@"; exit $?)
        else
            command ssh "$@"
        fi
    }
fi

# Use fzf's own Bash history picker, including the scripts shipped by older Ubuntu packages.
if command -v fzf >/dev/null && ! declare -F __fzf_history__ >/dev/null; then
    if [[ -r /usr/share/doc/fzf/examples/key-bindings.bash ]]; then
        . /usr/share/doc/fzf/examples/key-bindings.bash
    elif [[ -r /usr/share/fzf/key-bindings.bash ]]; then
        . /usr/share/fzf/key-bindings.bash
    elif [[ -r $HOME/.fzf/shell/key-bindings.bash ]]; then
        . "$HOME/.fzf/shell/key-bindings.bash"
    else
        # Standalone fzf releases since 0.48 embed their Bash integration.
        source <(fzf --bash 2>/dev/null)
    fi
fi
