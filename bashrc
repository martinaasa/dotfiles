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
    . "$BASH_IT/bash_it.sh"
    if [[ $BASH_IT_THEME == bobby ]] && declare -F safe_append_preexec >/dev/null; then
        _dotfiles_bobby_start() {
            local now=${EPOCHREALTIME:-$SECONDS.000000}
            _dotfiles_bobby_started=${now/[.,]/}
        }
        _dotfiles_bobby_result() {
            local code=$?
            [[ $BASH_IT_THEME == bobby && -n ${_dotfiles_bobby_started:-} ]] || return 0
            local now=${EPOCHREALTIME:-$SECONDS.000000}
            local elapsed=$(( ${now/[.,]/} - _dotfiles_bobby_started ))
            unset _dotfiles_bobby_started
            if (( code != 0 )); then PS1+="✗ $code "; fi
            if (( elapsed > 5000000 )); then PS1+="⏱ $((elapsed / 1000000))s "; fi
        }
        safe_append_preexec _dotfiles_bobby_start
        safe_append_prompt_command _dotfiles_bobby_result
    fi
fi
