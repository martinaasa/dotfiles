Dotfiles
========
This repository includes all of my custom dotfiles.  They can be cloned anywhere; `~/.dotfiles/` is the default location.  The included setup
script creates symlinks from your home directory to the files which are located
in `~/.dotfiles/`.

The setup script is smart enough to back up your existing dotfiles into a
`~/.dotfiles_old/` directory if you already have any dotfiles of the same name as
the dotfile symlinks being created in your home directory.

The installer manages a pinned release of Bash-it from https://github.com/Bash-it/bash-it.

So, to recap, the install script will:

1. Install or upgrade Bash-it and enable the components in `bash-it.enabled`
2. Back up existing home entries that need replacing under `~/.dotfiles_old/`
3. Create symlinks from your home directory to the dotfiles in this checkout

Installation
------------

``` bash
git clone https://github.com/martinaasa/dotfiles ~/.dotfiles
cd ~/.dotfiles
./makesymlinks.sh
```

Shell configuration
-------------------

`~/.shellenv`, `~/.profile`, and `~/.bashrc` link to this repository. The shared
POSIX environment adds existing `~/bin` and `~/.local/bin` directories once.
Both login shells and interactive Bash load it; ordinary scripts inherit PATH.
An already duplicated inherited PATH is not rewritten; use a fresh login after
migrating. Bash-it is loaded only when its entrypoint is readable.

Interactive Bash loads Bash-it’s NVM plugin and tab completion when
`~/.nvm/nvm.sh` exists. Install NVM separately. For a different location,
set `NVM_DIR` in `~/.bashrc.local`.

The `bobby` prompt shows failed commands' exit codes and durations over five
seconds on the first line before the hostname. Times appear as `7s`, `1m 1s` or
`1h 2m 3s`. Bobby skips exit code 127 because Bash already reports missing
commands. Quick successful commands use the usual prompt.
On laptops it also shows the system battery percentage, including
while plugged in. Laptop detection uses the Linux chassis type, with an ACPI lid
switch as a fallback when the chassis type is unknown. The clock comes first
on desktops and whenever a laptop's battery level is unavailable. The hostname
is purple in a local terminal and bold yellow in an SSH session.

Over SSH, the Bash-it xterm plugin shows the remote host and current directory
in the terminal tab, for example `🟠 microserver: ~/projects`. While a command
runs, its name replaces the directory, for example `🟠 microserver: sleep`.
Arguments are omitted. The remote host chooses its marker by short hostname
so it stays the same across clients and SSH aliases. The mapping in
`_dotfiles_ssh_title` is 🔵 martin-nuc, 🟠 microserver, 🟢 martin-pc and
🟣 martin-zenbook. Other hosts have no marker. Run `dotfiles update` on the
remote host and reconnect to pick up the change.

In a new local Ptyxis tab, `ssh host` keeps Bash as the foreground process
group leader so Ptyxis leaves the remote title alone. This can suppress the
SSH color and the warning when closing a connected tab. Use `command ssh host`
to restore Ptyxis's usual SSH indicators and command suffix for one connection.
SSH calls with options or a remote command already use that behavior.

Type a prefix such as `ssh ` and use the up and down arrows to search matching
commands in this shell's history. With Ubuntu's `fzf` package installed,
the shell loads its Bash key bindings. Ctrl-R opens a filterable history list
and places the selection on the command line for editing.

Keep host-specific Bash settings in `~/.bashrc.local` (loaded before Bash-it,
so it can override `BASH_IT` and `BASH_IT_THEME`). Login-only settings belong in
`~/.profile.local`. These files live outside the repository. If you have a
`~/.bash_profile` or `~/.bash_login`, make it source `~/.profile`.

To install only the shell configuration:

```bash
./makesymlinks.sh --shell-only
```

The installer puts the `dotfiles` command in `~/.local/bin`. Run `dotfiles status`
from any directory to see the branch, commit, working tree changes, Bash-it pin,
installed revision and component links. Add `--remote` to query the upstream ref.

`dotfiles hosts` shows the dotfiles commit, installed Bash-it revision, working
tree change count and stash count for the four machines in `dotfiles.hosts`.
An exclamation mark after the Bash-it revision means it differs from that host's
pin. The REF column compares commits with the local cached `origin/master`.
Use `dotfiles hosts --remote` to check GitHub once for the current reference.

The current machine is checked locally. Other hosts use your existing SSH aliases
and noninteractive authentication. An unreachable machine gets its own row.
The read-only probe also works on older checkouts in `~/.dotfiles` or linked from
`~/.local/bin/dotfiles`. To use different SSH aliases or a smaller list, put one
per line in `~/.config/dotfiles/hosts` (or under `$XDG_CONFIG_HOME`).

Use `./makesymlinks.sh --dry-run` to preview a full installation. Combine it
with `--shell-only` in either order. The preview lists link changes, backup
entries, the Git include and the Bash-it revision. An uncached pin is verified
at installation time. The preview works offline and leaves the checkout and home
untouched. The actual run chooses a unique backup directory.

Installation preserves replaced files under a unique `~/.dotfiles_old/install.*`
directory and skips links already pointing to the expected target. Inspect the
backups and move any additional host customizations to the local files above.
The installer resolves its checkout directory and creates absolute symlinks.
Fresh installations link `~/.bash-it` to the Bash-it clone inside the dotfiles
checkout. An existing standalone Git clone at `~/.bash-it` is upgraded in place.
After moving the dotfiles checkout, rerun the installer. `BASH_IT` defaults to
`~/.bash-it`; an exported value or `~/.bashrc.local` can override it.

Bash-it is pinned to the commit for the stable **v3.2.0** release in
`bash-it.version`. The entries in `bash-it.enabled` set the component load
order. System completions load first among completions. The `aliases`
completion loads after the alias groups and replaces the old
`alias-completion` plugin. Bash-it also loads this repository's `aliases`
through its `aliases/custom.aliases.bash` hook.

Run `dotfiles update` from any directory to fast-forward the dotfiles checkout
and run the shell installer. The installer also reconciles Bash-it when Git is
already up to date. Open a new Bash shell to load the changes. From the checkout,
`git -C "$HOME/.bash-it" rev-parse HEAD` should match `cat bash-it.version`.
The installer checks the manifest against the target commit before switching.
It backs up the old Bash-it checkout, including ignored custom files, under
`~/.dotfiles_old/install.*/bash-it-checkout`. It archives the replaced baseline
links and preserves host-added components. Tracked local changes stop the
upgrade. Review the backed-up profile for settings to move to `~/.profile.local`.
During a Bash-it reload, `~/.bashrc` reads the interactive settings.

On Ubuntu, `chkup` lists upgradable APT packages, user and system Flatpak updates,
and the reboot status. `aptupd` refreshes the APT index. `aptupg` installs APT
and Flatpak upgrades. `aptupgd` refreshes the index first, runs those upgrades,
cleans up unused Flatpaks and finally runs `codex-update --if-installed --with-server`
as the invoking user. A failed step stops the command and returns an error.
`pkgfiles` lists files installed by a Debian package.

For a headless maintenance job, run `"$HOME/.local/bin/aptupgd" --non-interactive`
as your normal user. The full command also selects this mode automatically when
standard input is not a terminal. It uses `apt-get -y` with dpkg's default
configuration-file decision (keeping the local file when a decision is needed),
noninteractive Flatpak updates and `sudo -n` for system operations.
The job needs existing noninteractive sudo authorization or runs as root for
root's own installation. Interactive runs retain APT's usual confirmations.

`dotfiles packages diff` lists desired APT packages and Flatpak apps missing
on this machine. A Flatpak in either the user or system installation counts.
The common `base` profile includes Bash completion, curl, fzf, Git, the SSH
client, ripgrep, tmux and Vim. Choose an additional role once per machine:

```bash
dotfiles packages profile workstation   # Flatpak and the Meld graphical diff tool
dotfiles packages profile server        # btop and the OpenSSH server
```

With no saved role the command checks `base`. Use `dotfiles packages profile`
to see the role or `dotfiles packages profile base` to return to the common list.
The choice is stored in `$XDG_CONFIG_HOME/dotfiles/packages.conf` (normally
`~/.config/dotfiles/packages.conf`) and also applies over SSH. Edit the
versioned lists in `packages/` to change the desired software.
The comparison reads the local package databases and does not install software.

GNOME window borders
-------------------

`dotfiles update` and `makesymlinks.sh` (including `--shell-only`) also
configure P7 Borders on the `workstation` profile
with GNOME Shell 45–50. It installs version 58 from GNOME Extensions if
missing, checks the download against a pinned SHA-256 checksum, and enables
3-pixel borders (blue `#2b6cb0` for the active window and gray `#777777` for
other windows). The current theme and other extensions are preserved.
Existing compatible installations are reused. The update needs a user D-Bus
session; if unavailable, rerun it from GNOME. Sign out and back in after a
fresh installation if needed. Base and server profiles skip this step.

Locale and regional settings on Ubuntu 26.04 LTS
--------------------------------------------------

The installer links `dotfiles` into `~/.local/bin`. Open a new login shell if
that directory is missing from PATH. Neither installation nor `dotfiles update`
applies locale changes. Run these commands as your normal user with Python 3
available. Choose the existing package profile above first (`base` by default).

```bash
dotfiles packages profile
dotfiles locale diff
dotfiles locale apply --dry-run
dotfiles locale apply
dotfiles locale diff
```

The first two locale commands show differences without sudo. Apply installs
only missing dependencies with APT, makes the listed changes and checks the
result again. It uses sudo for system changes only. A successful comparison
can list differences. An incomplete check, an unsupported OS or a failed
apply returns a nonzero status. Rerunning apply on a matching machine makes
no changes.

The policy lives at the top of `lib/locale_settings.py`. All profiles use
`locale-gen` and `update-locale` for British English (`LANG` and `LC_MESSAGES`
set to `en_GB.UTF-8`, `LANGUAGE=en_GB:en`) and Swedish (`sv_SE.UTF-8`) for
all other categories, including collation, dates, currency, numbers, metric
units and A4 paper. `LC_ALL` is removed from `/etc/locale.conf`. Ubuntu's
`/etc/default/locale` normally links there. `timedatectl` sets
`Europe/Stockholm` and enables the existing NTP provider. A missing provider
is reported. Synchronising with a time source can take longer.

Only `workstation` manages GNOME. It sets the current account's language and
formats through AccountsService and checks GNOME regional formats, a 24-hour
clock, Monday week start and automatic time zone detection (off). The dedicated
`/usr/share/glib-2.0/schemas/99_dotfiles-locale.gschema.override` supplies
unlocked defaults for new accounts and GDM where the greeter uses those keys.
Existing per-user settings and site policy can take precedence. Only the
invoking user's conflicting GNOME keys are changed. Keyboard layouts, input
methods and home directories are left alone.

Over SSH the workstation command can use an existing user D-Bus socket. If
the bus or account service is unavailable, check the reported omissions
and repeat apply from your GNOME session. On `server`, the command also
reports possible locale forwarding from readable `AcceptEnv` directives in
`sshd_config` and standard drop-ins. This is advisory since connection-specific
rules and client settings determine what gets forwarded. SSH files are never
edited. Both `server` and `base` skip all desktop work.

Sign out and back in when convenient to load the new environment. The command
does not log anyone out or restart the desktop. Inherited shell differences
are reported separately and never trigger writes. After a fresh login, check
`locale`, `timedatectl status` and, on GNOME, `gsettings get org.gnome.system.locale region`.
If the shell still differs, check SSH forwarding and per-user login overrides.

Codex CLI updates
-----------------

Run `codex-update` as the user who owns the installation. For cron, use
`"$HOME/.local/bin/codex-update"`. It runs the CLI's `codex update` command
with no input or terminal prompt and prints the installed version on success.
Current releases select the updater for their installation method. For an
older CLI installed globally with npm, the script verifies that the active
executable belongs to that npm prefix before updating `@openai/codex@latest`.

Jobs can use `--if-installed` to skip machines where Codex is absent.
The script also searches `~/.local/bin`, `~/bin`, a configured
`CODEX_INSTALL_DIR` and the active npm global prefix. If a version manager
such as nvm supplies Node, include its `bin` directory in the job's `PATH`.
The owning user needs write access to the install location.

Run `codex-update --with-server` to also bring a running Codex app-server on
this host up to the installed CLI version. `aptupgd` uses this option. It
checks loaded threads, queued prompts and background terminals over the local
control socket. Busy servers and servers whose activity cannot be verified are
skipped. A graceful drain lets work admitted during the check finish before the
server exits. A later run resumes an interrupted update.

The script uses the CLI package to repair an older server without a managed
package. It pins the daemon to that CLI release, so future upgrades via
`aptupgd` keep the two versions in step. It starts the local app-server for the
desktop SSH connection and keeps the saved Remote Control preference. The
desktop can lose contact briefly while the server restarts. This step requires
Python 3.9 or later and Linux pidfds, included in Ubuntu 22.04 and newer.

Persistent terminal sessions
----------------------------

Run `tat drift` after connecting to the microserver to create or reattach to
the tmux session named `drift`. Detach with Ctrl-B then D. After an SSH
disconnect, log back into the same host and run `tat drift` to resume.
With no argument `tat` uses the current directory's name. New sessions start
in that directory, and invoking `tat` inside tmux switches the current client.
Dots and colons in session names become underscores. The Ubuntu `tmux` package
provides the runtime.

Vim project search
------------------

Use `,g` to search for literal text across the Git worktree, or select text
and press `gv`. Outside Git, searches start in Vim's working directory.
Vim uses ripgrep when installed and its built-in `:vimgrep` otherwise.
The results open in quickfix. Use `,n` and `,p` for the next and previous match.

Git configuration
-----------------

Full installation adds `~/.gitconfig.shared` as an include before your own Git
settings. Your name, email, signing and conditional includes retain precedence.
When an XDG Git config already exists, the installer prepends the include there
because Git reads it first. Previous dotfiles-managed `~/.gitconfig` symlinks
are backed up and replaced by a host-owned configuration.

System information
------------------

Run `sysinfo` to show the Ubuntu system overview with Fastfetch. Its disk module
shows the root filesystem and mounted data volumes. On machines with Neofetch
the command can use the bundled Neofetch profile as a fallback. Install either
tool with your usual package manager. Use `sysinfo --public-ip` to add an HTTPS
public-IP lookup with curl. The default profile shows the local address.

The Neofetch profile also discovers mounts under `/mnt`, `/media`,
`/run/media`, `/srv` and `/data`. Override `disk_show` in
`~/.neofetch.local` for a host-specific list.

The shell installer does not update system packages. Bash startup supports Bash 3.2+
(including the absence of `GREP_COLOR`); the shared environment uses POSIX syntax.

Tests
-----

GitHub Actions runs the suite on Ubuntu 24.04 on every push and pull request.
It fetches the exact commit in `bash-it.version` for the interactive Bash tests.
To run the suite locally with offline Git fixtures, use

```bash
python3 -m unittest discover -s tests -v
```

They cover fresh installation, retries after a failed pin, component migration,
host additions and backups, invalid manifests, tracked local changes, paths containing
spaces, and environment loading in available POSIX shells. When the local
`bash-it/` checkout is present, the suite also starts and reloads an interactive
Bash shell using the pinned release in a temporary home with spaces in its name.
