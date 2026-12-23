# === Homebrew ===
# Before Oh My Zsh, whose compinit then picks up the completions of brew packages
if [[ "$OSTYPE" == darwin* ]]; then
  export HOMEBREW_NO_ANALYTICS=1
  export HOMEBREW_NO_UPGRADE_QUIT_CASKS=1
  if [ -x /opt/homebrew/bin/brew ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  fi
fi

# === Oh My Zsh Setup ===
export ZSH="$HOME/.oh-my-zsh"
ZSH_THEME="robbyrussell"

# Always-on plugins, plus optional ones only when installed (CERN has only git)
plugins=(git)
for _p in zsh-syntax-highlighting zsh-autosuggestions; do
  [[ -d "$ZSH/custom/plugins/$_p" ]] && plugins+=("$_p")
done
unset _p

# As a plugin it would only be added after compinit has run
[[ -d "$ZSH/custom/plugins/zsh-completions/src" ]] && fpath+=("$ZSH/custom/plugins/zsh-completions/src")

source $ZSH/oh-my-zsh.sh

# === Host indicator (distinguish CERN hosts with different permissions) ===
case "${HOST%%.*}" in
  aiadm*)  _host_color=red ;;
  ciadm*)  _host_color=yellow ;;
  lxplus*) _host_color=cyan ;;
  *)       _host_color="" ;;
esac
if [ -n "$_host_color" ]; then
  PROMPT="%{$fg_bold[$_host_color]%}[%m]%{$reset_color%} $PROMPT"
fi
unset _host_color

# Accept autosuggestion on Shift+Tab (only when the plugin is loaded)
if [[ " ${plugins[*]} " == *" zsh-autosuggestions "* ]]; then
  bindkey -M emacs '^[[Z' autosuggest-accept
  bindkey -M viins '^[[Z' autosuggest-accept
  bindkey '^[[Z' autosuggest-accept
fi

# === SSH Agent ===
# No-ops on CERN where a forwarded agent already provides SSH_AUTH_SOCK
if [ -z "$SSH_AUTH_SOCK" ]; then
  eval "$(ssh-agent -s)" > /dev/null
fi

# === macOS-only ===
if [[ "$OSTYPE" == darwin* ]]; then
  # OpenSSL (prepend so it takes priority)
  export PATH="/opt/homebrew/opt/openssl/bin:$PATH"
  export LDFLAGS="-L/opt/homebrew/opt/openssl/lib"
  export CPPFLAGS="-I/opt/homebrew/opt/openssl/include"
  export PKG_CONFIG_PATH="/opt/homebrew/opt/openssl/lib/pkgconfig"

  # GNU coreutils under their normal names (prepend so they shadow the BSD tools)
  if [ -d /opt/homebrew/opt/coreutils/libexec/gnubin ]; then
    export PATH="/opt/homebrew/opt/coreutils/libexec/gnubin:$PATH"
  fi

  # VS Code
  export PATH="$PATH:/Applications/Visual Studio Code.app/Contents/Resources/app/bin"
  # pipx and other user installs
  export PATH="$HOME/.local/bin:$PATH"

  # bun
  export BUN_INSTALL="$HOME/.bun"
  export PATH="$BUN_INSTALL/bin:$PATH"
  [ -s "$HOME/.bun/_bun" ] && source "$HOME/.bun/_bun"
fi

# === CERN/Linux-only ===
if [[ "$OSTYPE" == linux* ]]; then
  # AFS bin
  export PATH=$PATH:/afs/cern.ch/user/c/chbarnes/bin
fi

# === Common ===
export PATH="$HOME/bin:$PATH"
typeset -U path PATH

# Go
export GOPATH="${GOPATH:-$HOME/go}"
export PATH=$PATH:$GOPATH/bin

# === Aliases ===
source $HOME/.aliases

# fzf key bindings: ctrl+r history, ctrl+t files, alt+c cd
# fzf < 0.48 lacks --zsh; fall back to the distro-packaged key bindings
if _fzf_init=$(fzf --zsh 2>/dev/null); then
  eval "$_fzf_init"
elif [[ -f /usr/share/fzf/shell/key-bindings.zsh ]]; then
  source /usr/share/fzf/shell/key-bindings.zsh
fi
unset _fzf_init
