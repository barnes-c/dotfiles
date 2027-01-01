" Vim skips its defaults (syntax highlighting, filetype plugins) once a vimrc exists.
" Apple's system vimrc also sets skip_defaults_vim, which makes defaults.vim a no-op.
unlet! skip_defaults_vim
runtime defaults.vim

set number

" Yank, delete and paste through the system clipboard
set clipboard=unnamed
