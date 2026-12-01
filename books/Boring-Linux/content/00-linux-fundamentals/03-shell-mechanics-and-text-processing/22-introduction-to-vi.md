---
title: 'Chapter 22: Introduction to vi'
---

# Chapter 22: Introduction to `vi`

`vi` (and its ubiquitous modern successor **`vim`**) is installed on virtually every Linux server, container, and rescue image. Its power comes from **modal editing**: separating navigation and text manipulation (**Normal mode**) from typing text (**Insert mode**).

## The Four Core Modes

| Mode | How to Enter | Purpose |
|------|--------------|---------|
| **Normal** | Press `Esc` from any mode | Navigate, delete, copy, paste, undo |
| **Insert** | `i` (before cursor), `a` (after), `o` (new line below), `O` (above) | Type text normally |
| **Visual** | `v` (char), `V` (line), `Ctrl+v` (block) | Select regions to yank, delete, or indent |
| **Command-line** | `:` from Normal mode | Save, quit, search/replace, set options |

## Essential Movement, Editing, Buffers, and Search/Replace

```text
Navigation:   h j k l (left/down/up/right)  |  w / b (next/prev word)
              0 / $ (start/end of line)     |  gg / G (top/bottom of file)  |  42G (line 42)

Editing:      x (delete char)   |  dd (delete line)   |  dw (delete word)   |  ci" (change inside quotes)
              yy (yank/copy line) | p / P (paste after/before) | u (undo) | Ctrl+r (redo) | . (repeat last edit!)

Search:       /pattern (forward)  |  ?pattern (backward)  |  n / N (next/prev match)

Replace:      :%s/old/new/gc      (replace across whole file with confirmation)

Save & Quit:  :w (save)  |  :q (quit)  |  :wq or ZZ (save & quit)  |  :q! (quit without saving)
```

### Named Registers (Buffers) and Minimal `~/.vimrc`

Prefix `y` or `d` with `"a` to copy into named register `a` (`"ayy`), and paste it later with `"ap`. Create a clean `~/.vimrc` for comfortable editing:

```vim
set number              " Show line numbers
set relativenumber      " Relative jump distances for 5j / 3k
set expandtab           " Insert spaces for Tab
set tabstop=4 shiftwidth=4
set ignorecase smartcase
set incsearch hlsearch
syntax on
```
