# dotfiles

My personal dotfiles: Zsh, Git, SSH, Kerberos, Homebrew and Claude Code configuration.

Symlinks are managed by [dotbot](https://github.com/anishathalye/dotbot), vendored as a submodule. Files are stored here and linked to their dotted destinations.

## Install

```bash
git clone --recurse-submodules https://github.com/barnes-c/dotfiles.git
cd dotfiles
./install
```

[`install`](https://github.com/barnes-c/dotfiles/blob/master/install) syncs the dotbot
submodule and links everything declared in
[`install.conf.yaml`](https://github.com/barnes-c/dotfiles/blob/master/install.conf.yaml).
It is idempotent — re-run it after pulling changes.

To add a dotfile, commit it here and add an entry to `install.conf.yaml`. Don't link by hand.

### What gets linked

|                   Source                   |                     Destination                     |    Platform     |
| ------------------------------------------ | --------------------------------------------------- | --------------- |
| `aliases`, `bash_profile`, `zshrc`         | `~/.aliases`, `~/.bash_profile`, `~/.zshrc`         | all             |
| `gitconfig`, `gitconfig.cern`, `gitignore` | `~/.gitconfig`, `~/.gitconfig.cern`, `~/.gitignore` | all             |
| `gitconfig.signers`                        | `~/.ssh/git_signers`                                | all             |
| `githooks`                                 | `~/.config/git/hooks`                               | all             |
| `gitconfig.agent`                          | `~/.config/git/agent`                               | all             |
| `sshconfig`                                | `~/.ssh/config`                                     | all             |
| `rex/init.lua`                             | `~/.config/rex/init.lua`                            | all             |
| `claude`                                   | `~/.claude`                                         | macOS           |
| `krb5.conf`                                | `/etc/krb5.conf`                                    | macOS           |
| `gitconfig.macos`                          | `~/.gitconfig.macos`                                | macOS           |
| `gpg-agent.conf`                           | `~/.gnupg/gpg-agent.conf`                           | macOS           |
| `vscode/settings.json`                     | VS Code user settings                               | macOS           |
| `lima/claude.yaml`                         | `~/.lima/_templates/claude.yaml`                    | macOS           |
| `krb5.conf`                                | `~/krb5.conf`                                       | Linux           |
| `hosts`                                    | `/etc/hosts`                                        | Linux, non-CERN |
| `hosts`                                    | `/etc/hosts` (copied, needs sudo)                   | macOS           |

`claude/` is linked as a whole directory, so `claude/settings.json` and `claude/agents/` are
the running Claude Code configuration rather than copies of it.

### oh-my-zsh

Plugins are not vendored. `zshrc` enables each one only if present, so this step is optional
(and skipped on CERN hosts, where only `git` is available):

```bash
git clone https://github.com/zsh-users/zsh-syntax-highlighting.git \
  ${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/zsh-syntax-highlighting

git clone https://github.com/zsh-users/zsh-autosuggestions \
  ${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/zsh-autosuggestions

git clone https://github.com/zsh-users/zsh-completions \
  ${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/zsh-completions
```

### fzf on Linux

On macOS fzf comes from the `Brewfile`. On Linux, install the binary into `~/bin` (already on
`PATH`; on CERN this is AFS, so it is shared across hosts):

```bash
git clone --depth 1 https://github.com/junegunn/fzf.git ~/.fzf
~/.fzf/install --bin
mkdir -p ~/bin && ln -sf ~/.fzf/bin/fzf ~/bin/fzf
```

### Homebrew

The `Brewfile` is shared by all Macs. To install everything in it:

```bash
brew bundle --file ./Brewfile
```

It is edited by hand: `brew bundle dump --force` would drop whatever the current Mac does not have.
To see how a Mac differs from it:

```bash
diff <(grep -v '^#' Brewfile | sort) <(brew bundle dump --file=- | grep -v '^#' | sort)
```

Lines only on the right are packages missing from the `Brewfile`, or dependencies, which are left out.

## Git identities

`gitconfig` holds the personal identity and conditionally includes `gitconfig.cern` via
`includeIf "gitdir:"` for work checkouts under `~/Code/cern/` and the AFS home. Personal
commits are signed with GPG, CERN ones with an SSH key. `gitconfig.signers` is the allowed-signers
file used to verify SSH signatures.

HTTPS credentials go to the macOS Keychain (`gitconfig.macos`) and, on Linux, to the plaintext
`~/.git-credentials`.

## Git hooks

`githooks/` is linked to `~/.config/git/hooks` and enabled globally through
`core.hooksPath`, so it applies to every repository without per-repo setup.

`commit-msg` strips AI attribution trailers (`Co-Authored-By:` naming an assistant,
`Generated with [Claude Code]`) before a commit is written. Co-authors who are actual
people are left alone. Because `core.hooksPath` takes precedence over a repository's own
`.git/hooks`, the hook chains to a repo-local `commit-msg` first if one exists.

Note that `git commit --no-verify` skips it.

`claude-guard`, called by `prepare-commit-msg`, `applypatch-msg` and `pre-push`, refuses commits and
pushes made by Claude Code outside the repos in `claude/hooks/allowed-repos`.

## Claude sandbox VM

`lima/claude.yaml` is a Lima VM for running `claude --dangerously-skip-permissions`. Only
`~/Code/claude-work` is shared with the host (as `/work`), no SSH agent or keys are forwarded,
and egress is restricted to an allowlist (Anthropic, GitHub, package registries) re-applied
on every boot. Extend `DOMAINS` in the file to allow more hosts.

```bash
mkdir -p ~/Code/claude-work
limactl start --name=claude template:claude
limactl shell --workdir /work claude
claude --dangerously-skip-permissions
```

`limactl snapshot` is not implemented for `vz`, so keep a stopped clone as the clean state:

```bash
limactl stop claude && limactl clone claude claude-clean               # save
limactl delete -f claude && limactl clone claude-clean claude --start  # roll back
```

## License

- This repository is licensed under the [GNU AGPLv3](https://github.com/barnes-c/dotfiles/blob/master/LICENSE).
