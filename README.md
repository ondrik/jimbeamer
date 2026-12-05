# jimbeamer

[![tests](https://github.com/ondrik/jimbeamer/actions/workflows/test.yml/badge.svg)](https://github.com/ondrik/jimbeamer/actions/workflows/test.yml)

Turns Markdown into LaTeX Beamer slides. A lightweight alternative to
`pandoc -t beamer`, built on [marko](https://github.com/frostming/marko).

```console
$ jimbeamer deck.md -o deck.tex     # convert
$ jimbeamer --pdf deck.md           # convert, and build the PDF
```

The guiding principle is **LaTeX passthrough**: whatever the Markdown parser
does not recognize is assumed to be LaTeX and emitted untouched. That is why a
slide can always fall back to raw LaTeX, why `\begin{align}` and `@theorem`
both work without the tool knowing either name, and why you can write
`$p \land \lnot q$` in the middle of a bullet and get exactly that back.

```markdown
---
title: 'How to Give a Talk'
subtitle: 'And Other Unsolved Problems'
author: 'Jane Doe'
toc: true
theme: Madrid
---

# The rules

* keep every slide to **one** idea
* and every idea to $n \leq 3$ bullets

@theorem[Murphy's law]
For every demo of length $t$, the *interesting* failure happens at $t+1$.
@end theorem
```

becomes a title page, a table of contents, and

```latex
\begin{frame}{The rules}
\begin{itemize}
\tightlist
\item keep every slide to \textbf{one} idea
\item and every idea to $n \leq 3$ bullets
\end{itemize}
\begin{theorem}[Murphy's law]
For every demo of length $t$, the \emph{interesting} failure happens at $t+1$.
\end{theorem}
\end{frame}
```


## Installing

```console
$ pipx install jimbeamer
```

[pipx](https://pipx.pypa.io/) puts the command on your `PATH` in an
environment of its own, which is what a command-line tool wants and what
sidesteps the `error: externally-managed-environment` that a plain
`pip install` meets on Debian, Ubuntu and every other
[PEP 668](https://peps.python.org/pep-0668/) Python. `pip install jimbeamer`
inside a virtual environment does the same job.

The two runtime dependencies, `marko` (>= 2.2.3) and `PyYAML` (>= 6.0), come
with it. Python 3.9 or newer.

To work on it instead, or to get the vim syntax file, clone it:

```console
$ git clone https://github.com/ondrik/jimbeamer.git
$ cd jimbeamer
$ pip install -e '.[test]'
$ jimbeamer deck.md -o deck.tex
```

`python -m jimbeamer` is the same command spelled the other way, and works
without installing anything as long as the checkout is on `PYTHONPATH`.

The Beamer preamble travels with the package, so there is nothing to put
beside the command; `JIMBEAMER_TEMPLATE` points at one of your own.

`--pdf` additionally needs a TeX installation with beamer, listings, lmodern,
graphicx, color, xspace, booktabs, tabularx and (optionally, but do have
it) upquote. Only upquote is loaded conditionally; the rest the template
pulls in unconditionally, and lmodern is the one a lean install is likeliest
to lack — it is `fontfamily`'s default, and on Debian it lives in the
`lmodern` package, which `texlive-base` only recommends. A document also
wants amsthm, tcolorbox and paracol; on Debian the last two are in
`texlive-latex-extra`.

`highlighter: minted` is the one option that asks for more than LaTeX, which
is why it is not the default. It wants the `minted` package (Debian:
`texlive-latex-extra`) and, outside it, a program to do the colouring:
`pygmentize` for minted 2 (`python3-pygments`), or `latexminted` for minted 3
(`pip install latexminted`). None of this is a dependency of jimbeamer
itself — nothing in the suite compiles a minted document — and a deck that
leaves `highlighter` alone needs none of it.

The deck's template loads no `fontenc` and no `inputenc`, and `babel` only
when `lang:` asks for it. A deck with accented prose — `naïve`, `café`, `Köln` — compiles cleanly and looks right, but the glyphs are OT1 composites:
the PDF cannot be searched or copied out of, and an accented word is never
hyphenated. One line of `@preamble` fixes both:

```markdown
@preamble
\usepackage[T1]{fontenc}
@end preamble
```

For that language's hyphenation patterns, give `lang:` in the metadata —
`lang: cs`, or babel's own name, `lang: czech` — if your TeX has the
language pack. A document's template loads `fontenc` itself.

**babel and TikZ.** Some languages — Czech and Slovak among them — make `-`
an active character, and TikZ then cannot read a negative length:
`xshift=-6mm` or `[y=-13mm]` stops the build with `Missing number, treated
as zero`. TikZ ships a cure for exactly this, `\usetikzlibrary{babel}`, and
it does not work in a deck: beamer reads a frame's body into tokens before
the library can change what `-` means, so the same picture that it fixes in
an `article` still fails in a frame. **`lang:` does this for you in a
deck**; written by hand, disarm the shorthand once the document has begun:

```markdown
@preamble
\usepackage[czech]{babel}
\usepackage{tikz}
\AtBeginDocument{\shorthandoff{-}}
@end preamble
```

The `\AtBeginDocument` is the part that matters. babel arms its shorthands
at `\begin{document}`, which is after everything `@preamble` writes, so a
bare `\shorthandoff{-}` in the preamble is armed again behind your back.
The cost is that the language's own `-` shorthand is off for the whole deck;
a hyphen still prints, it just stops being the discretionary the shorthand
made it.

Per slide instead of per deck, `\usetikzlibrary{babel}` does work on a frame
marked `{.fragile}`, since a fragile frame is written out and read back
rather than tokenised in place.


## Using it

`jimbeamer` is a filter: it reads the file you name (or standard input) and
writes LaTeX to `-o` (or standard output). Its own diagnostics go to standard
error, so the LaTeX on standard output stays clean; the one thing that does
not is the LaTeX engine under `--verbose-latex`, which inherits standard
output.

```console
$ jimbeamer deck.md > deck.tex          # same as -o deck.tex
$ cat deck.md | jimbeamer | less        # both ends are streams
$ jimbeamer --pdf deck.md               # writes deck.tex, then builds deck.pdf
```

| Option | Meaning |
|---|---|
| `FILE` | input Markdown, `-` for stdin (the default) |
| `-o, --output FILE` | output `.tex`, `-` for stdout (the default) |
| `-t, --template FILE` | Beamer template to use |
| `-V, --variable KEY=VALUE` | set a metadata key from the command line; repeatable |
| `-l, --slide-level N` | heading level that starts a frame (default 1) |
| `--escapechar CHAR` | escape character inside ` ```lstlisting ` blocks (default `@`; empty to switch it off) |
| `--handout` | one page per frame — the same as `handout: true` |
| `-p, --pdf` | run the LaTeX engine on the result as well |
| `--verbose-latex` | show the engine's output instead of just its errors |
| `-d, --dump-ast` | dump the parsed Markdown tree to stderr |
| `--version` | print `jimbeamer 0.1` |

`-V` is applied to the metadata *before* anything is derived from it, so
`-V title=X` also reaches the short title in the footline. It takes any
metadata key, and the value may itself contain `=`; the last one wins. Use it
for the keys that have no flag of their own:

```console
$ jimbeamer deck.md -V smart=false -V highlight=alert -V theme=metropolis
$ jimbeamer deck.md -V toc=true -V toc-title=Plan
```

Booleans accept `true`/`false`, `yes`/`no`, `on`/`off`, `1`/`0` and the empty
string, case-insensitively. Anything else — including a typo — reads as true.

### Building the PDF

`--pdf` runs `latexmk -pdf` once if latexmk is on the `PATH`, and otherwise
`pdflatex` twice, because beamer needs the second pass for its counters — or
once, if the first pass already fails, since a failing run stops there. It
announces each run on stderr, runs in the directory of the
`.tex`, exits with the engine's own status, and leaves the `.tex` and every
aux file behind. Without `-o` the output name comes from the input, so
`jimbeamer --pdf slides/deck.md` writes `slides/deck.tex` and builds
`slides/deck.pdf`.

Note that **most LaTeX errors are not echoed**. The engine is run with
`-file-line-error`, which rewrites errors as `./deck.tex:150: Undefined
control sequence.`, and only lines starting with `!` are lifted out of the
log — which in practice means missing packages and little else. When a build
fails with nothing but `jimbeamer: see /path/deck.log`, open that log, or
re-run with `--verbose-latex`.


## Writing a deck

### The metadata block

A YAML block fenced by `---`, at the very top of the file. It must start on
line 1, and it must be closed (by `---` or `...`) — an unclosed block is not
recognized at all, and every key silently becomes slide text.

```yaml
---
title:    'How to Give a Talk'
subtitle: 'And Other Unsolved Problems'
author:   'Jane Doe'
institute: 'Example University'
date:     '4 November 2025'
short-institute: ''
theme:    Madrid
toc:      true
---
```

| Key | Default | What it does |
|---|---|---|
| `title`, `subtitle`, `author`, `institute`, `date` | empty | beamer's own title page; `author` and `institute` may be lists, joined with `\and` |
| `short-title`, `short-author`, `short-institute`, `short-date` | the long form | what beamer puts in the footline |
| `titlepage` | true if there is a title | emit `\frame{\titlepage}` |
| `toc` | `false` | a table of contents after the title page |
| `toc-title` | `Outline` | its frame title |
| `section-titles` | `true` | a separator slide at each part, section and subsection |
| `theme`, `colortheme`, `fonttheme` | `default` | `\usetheme` and friends |
| `fontfamily` | `lmodern` | emitted as `\usepackage{...}`, so it must name a package |
| `lang` | — | the language, as a tag (`cs`, `en-GB`) or babel's own name (`czech`): loads babel for its hyphenation and its words |
| `fontsize`, `aspectratio`, `classoption` | — | `\documentclass` options, after the unconditional `dvipsnames`; e.g. `fontsize: 10pt`, `aspectratio: 16:9` |
| `handout` | `false` | empty `\xpause`, and with it `\pausex`, so every frame is one page |
| `header-includes` | empty | LaTeX injected last in the preamble, so it overrides everything above; a `@preamble` block in the deck is usually the easier place to write it |
| `colorlinks` | `true` | colour the link text |
| `linkstyle` | `underline` | how a link is marked besides its colour: `underline`, `bold` or `plain` |
| `highlighter` | `listings` | what a fenced block becomes: `listings` or `minted` |
| `urlcolor` | `blue` | colour for `\href` and `\url` |
| `linkcolor` | whatever `urlcolor` is | colour for internal `[text](#label)` links |
| `smart` | `true` | turn `"` into typographic quotes |
| `highlight` | `hlbl, hlbl textbf` | the macros `==this==` becomes, level by level |
| `highlight-plus` | `hlgr, hlgr textbf` | the macros `=+=this==` becomes, level by level |
| `highlight-minus` | `hlrd, hlrd textbf` | the macros `=-=this==` becomes, level by level |

A few things worth knowing about that table:

* **The values that become prose are parsed as Markdown** — `title`,
  `subtitle`, `author`, `institute`, `date`, the four short forms and
  `toc-title`. So `title: '**Lecture 7**'` is bold and `subtitle: 'Part $x_1$'`
  keeps its maths, the same as in a heading. Everything else — a theme, a
  colour, `header-includes` — reaches the template exactly as YAML read it.
  LaTeX goes on working in all of them, since passthrough is what happens to
  anything Markdown does not claim: `title: 'Lecture 7\\The Rules'`
  still breaks the line (single-quote it, or YAML eats the backslashes). A
  value that is *block*-shaped is left alone rather than mangled, so
  `title: '1. Introduction'` is a numbered title and not a list, and so is a
  value containing a **backslash**, which is taken to be LaTeX: that is what
  keeps `title: 'Lecture 7\\[2ex]The Rules'` a line break rather
  than a lost backslash. Use LaTeX for emphasis in such a value. They are not
  escaped either, so a literal `%` in a title comments out the rest of its
  line — write `\%`. An underscore inside a word is safe, since CommonMark
  has no intraword `_` emphasis; ` _spaced_ ` is emphasis, as in a heading.
* **Absent and empty are different** for the short forms. `short-institute:`
  with no value is "not given" and falls back to the long form;
  `short-institute: ''` is "leave it empty", which is the only way to get
  nothing in that corner of the footline.
* `classoption` is singular, and `handout: true` is not the same switch as
  `classoption: handout`: the first empties `\pausex`, the second is beamer's
  own blunter instrument, which also collapses overlay specifications you
  wrote out by hand.
* **Watch YAML's booleans.** `institute: NO` becomes `\institute{False}`.
  Quote anything that could be read as one.
* **`aspectratio` may be written as a ratio.** `16:9`, `'16/9'` and
  beamer's own `169` all mean the same; so do `16:10`, `14:9`, `5:4`, `4:3`,
  `3:2`, `20:13` and `1.41:1`, which are all beamer has. Unquoted, YAML reads
  `16:9` as the number 969 (base 60), and jimbeamer reads it back. Any other
  ratio is reported and left out. With neither `aspectratio` nor `fontsize`
  you get beamer's own 4:3 at 11pt.
* `slide-level` and `escapechar` are *not* metadata keys, unlike pandoc —
  they are command-line options only.
* Nothing warns about a key it does not know. `filecolor`, `citecolor`,
  `titlegraphic` and `logo` parse and are then discarded, and a
  misspelled key is simply inert.
* A `#` comment is YAML's own way to disable a line; `<!-- ... -->` lines are
  stripped from the block before it is parsed, and work too.

### Slides

A heading at `--slide-level` (1 by default) starts a frame. A heading *above*
it becomes a `\section` — always `\section`, however far above, so with
`--slide-level 3` both `#` and `##` open a section rather than a section and a
subsection; `{.part}` and `{.subsection}` are how you ask for another level. A
heading *below* it stays inside the frame, currently as `\textbf{...}\par`. A
thematic break (`---`, `***`, `___`) at the top level starts an untitled
frame, as does any content before the first heading.

```markdown
# A frame

text

---

another frame, with no title
```

Frame titles are parsed as Markdown, so `# Why $x_1$ matters` and
`# **This** one` both work.

Leave a blank line before a `---`. Directly under a paragraph it is a setext
heading, not a break — and a setext `---` is level 2, so at the default slide
level it is a heading *below* it: no break, no title, just the paragraph set
as `\textbf{...}\par` inside the frame you were already on. (`===` under a
paragraph is level 1, and that one does start a frame.)

### A slide's own metadata

A heading is the short way to start a slide. The long way is a metadata block
of its own, opened by `===` and closed by `---`:

```markdown
===
title: Why the schedule only ever slips
label: growth
itemsep: 1.2em
options: [t]
---

* every branch **conjoins** a constraint
* nothing ever removes one
```

The two markers say different things, which is the point of having two.
`===` is *this slide says what it is*; `---` is *and here it starts*, the
same `---` that starts any other slide. A `---` is never an opener, so two
ordinary breaks with a slide between them cannot be read as a block.

These two are the same slide:

```markdown
# Why it grows {#growth}     ==     ===
                                    title: Why it grows
                                    label: growth
                                    ---
```

so most slides should go on being written as a heading and some bullets. The
block is for when the sugar runs out: several settings at once, a title too
long to want braces trailing off the end of it, or — the case a heading cannot
reach at all — **a slide with no title that still needs configuring**.

| Key | What it does |
|---|---|
| `title` | the frame title, parsed as Markdown |
| `label` | becomes `label=`, which `[text](#label)` links to |
| `options` | frame options, a list or one string |
| `itemsep` | the space between list items; one length, or one per nesting level |
| `part`, `section`, `subsection` | open that sectioning level, as `{.section}` does |
| `if`, `ifnot` | keep the slide only when a variable is set, or only when it is not; `!` in front turns it round |

**A block is only a block when it says something.** The lines between `===`
and `---` must be unbroken by a blank line, must parse as a YAML mapping, and
must name at least one key from the table above. Prose that happens to read
as `key: value` is therefore still prose. It is also matched only at the top
level, so a `===` inside a list, a quote or a directive is untouched, and a
`===` on its own — with no block under it — is the literal text it always
was.

Three more things to know.

* **A block directly below a paragraph** is CommonMark's setext underline —
  `===` makes the line above it a heading — so leave a blank line above it.
* **`itemsep` takes a length**, and a bare number means `em`, so `itemsep: 0`
  closes a list up rather than reaching LaTeX as an illegal unit. It reaches
  every list on the slide, including one nested in a directive or a column,
  and does not leak into the next slide. Give a **list** to set the nesting
  levels apart:

  ```yaml
  itemsep: [1.2em, 0.6em, 0.2em]     # first, second, third level
  ```

  The last one given covers everything deeper, so a two-item list never
  leaves the third level unset. A lone value applies to every level, as it
  always has. Depth counts every list, not every `itemize`, so an `enumerate`
  inside an `itemize` is the second level — which is what it looks like on
  the slide, and which level beamer's own templates set.
* **A key it does not know is reported** on stderr and ignored — but only when
  the block is a block. A block whose *only* key is a typo names nothing we
  know, so it stays a pair of breaks, silently.

### Frame attributes

A trailing `{...}` on a heading sets frame options: a recognized class becomes
an option, `#id` becomes `label=id` (which `[text](#id)` can link to), and
`key=value` passes through.

```markdown
# Algorithm {.fragile #algo}      ->  \begin{frame}[fragile,label=algo]{Algorithm}
```

The recognized classes are `fragile`, `plain`, `allowframebreaks`, `shrink`,
`squeeze`, `noframenumbering`, `t`, `b` and `c`. `[fragile]` is added
automatically to any frame holding verbatim material, so you rarely need it by
hand. An unrecognized class is dropped in silence, and one token that is
neither `.class`, `#id` nor `key=value` makes the whole list fail and print as
part of the title.

A heading may be nothing but an attribute list. `# {.plain}` is an untitled
frame *with* options, which a `---` break cannot give you — `--- {.plain}` is
not a break at all, and comes out as literal text.

### A title slide of your own

For anything beamer's own title page cannot express, set `titlepage: false`
and write the frame yourself, as the first thing in the body:

````markdown
# {.plain}

\begin{center}
  \includegraphics[width=0.3\textwidth]{logo.png}\par
  \vspace{1em}
  {\Large How to Give a Talk}\par
  {\small Jane Doe}
\end{center}
````

Write the frame *contents*, never `\begin{frame}` itself: everything at the
top level is wrapped into a frame, so a hand-written one ends up nested inside
another, and the build dies somewhere far from the cause.

### Section separator slides

`{.section}` on a heading opens that sectioning level, and `{.subsection}` and
`{.part}` do the same one level down or up:

```markdown
# Part II: Delivery {.section}             ->  \section{Part II: ...}
```

The separator slide itself is not emitted next to it — the template hooks one
onto every sectioning level with `\AtBeginSection`, which is what lets
`section-titles: false` switch all of them off at once, and what gives one to
a section made by a heading above the slide level too. The divider carries the
section name alone, in the theme's own colours and fonts. To change it,
redefine `\setbeamertemplate{section page}` in a `@preamble` block.

Give a `{.section}` heading content and that content becomes the slide right
after the divider, so nothing written under it is lost.

Do **not** write `\section{...}` as a line of raw LaTeX instead: everything at
the top level is wrapped into a frame, so it would become a frame of its own
or be swallowed by the one above it.

### A preamble of your own

`header-includes` in the metadata is YAML, which is a poor place to write
LaTeX: a block scalar, its indentation, and backslashes to watch. `@preamble`
is the same thing written in the deck instead:

```markdown
@preamble
\usepackage{tikz}
\usetikzlibrary{automata}
\newcommand{\eg}{e.g.\xspace}
@end preamble
```

The contents are LaTeX and nothing else — not Markdown, and not touched on
the way through. It is taken out of the source before anything else reads it,
so a `%` line in there is a LaTeX comment and stays one, where a `%` line
anywhere else in a deck is a note to yourself that never reaches the output.

It may appear anywhere and as often as you like; the pieces land in the
preamble in the order they were written, after whatever `header-includes`
gave. The preamble reads top to bottom, so what the deck says last wins.

`@preamble` inside a fenced code block or a hand-written verbatim
environment is not one of these, for the same reason a `%` there is not a
comment. A missing `@end` is reported on stderr and the block ends at the
next heading, so it costs a slide rather than the rest of the deck.

### Environments: the `@` directives

Two syntaxes, and which one you pick is what says how the contents are
treated:

```markdown
@theorem[Pumping lemma]        \begin{align}
For every **regular** ...        x_1 &= y_2 \\
@end                           \end{align}
^ contents are Markdown        ^ contents are LaTeX, untouched
```

An environment of your own needs no registration — `@onlyenv<2>` becomes
`\begin{onlyenv}<2>`, whatever the tool knows about `onlyenv`. A star is
part of the name, so `@align*` is `\begin{align*}`, and `@end align*`
names it.

**Display maths is the exception** to the rule above: `@equation`, `@align`,
`@gather`, `@multline`, `@flalign`, `@alignat`, `@eqnarray` and
`@displaymath`, starred or not, hold LaTeX as `\begin{align}` does, since
Markdown is never what is meant in there — `*`, `_` and `\\` all mean
something else in maths. The body is passed through as written, and a
blank line at either end of it is dropped, since a `\par` is an error in
display maths. Text straight below the `@end` goes on with the paragraph,
as it does below `\end{equation}`; after a blank line it starts a new one.
The same holds above: text on the line straight before an `@equation`, a
`\begin{equation}` or any other directive or environment stays in its
paragraph, and only a blank line between them ends it.

```markdown
@align*
a_1 &= b_2 \\
e   &= f
@end
```

The argument is read from its first character. `<`, `[` or `{` means the rest
is LaTeX and is handed over exactly as written, which is how you reach
overlays, optional arguments and multi-argument signatures. Anything else is
*friendly*: a bare number is a fraction of `\textwidth` (`@column 0.3`), as
is a percentage (`@column 30%`), and a bare title is parsed as Markdown
(`@block Results **so far**`). The tool knows, for the common environments,
that `block`-likes take `{title}` and `theorem`-likes take `[title]`; an
unlisted environment still works, you just write the brackets
yourself. The theorem-likes it knows — `theorem`, `lemma`, `corollary`,
`proposition`, `claim`, `fact`, `conjecture`, `observation`, `definition`,
`example`, `remark` and `proof` — are all defined in a deck and in a
document, numbered on one counter. beamer predefines only some of them;
the template adds the rest, in English whatever `lang:` says, and only where
your `header-includes` has not defined one already.

Four things close a directive: `@end` (optionally naming what it closes), the
same name again for `@column`, so a row of columns needs no `@end` between
them, any heading, and a `---` break that starts a slide. The second of those
unwinds like the first: a `@column` closes the previous column *and* whatever
is still open inside it, so a `@center` in the first column does not have to
be ended by hand. A heading or a break closes everything open, since a slide
is as far as an environment reaches. A `---` inside a list item is a rule in
the item, as it always was, and closes nothing; and a `---` straight under a
line of text is that line's underline, which makes it a heading rather than a
break. Write the `@end` first, and name what it closes. `@end name` closes
everything still open inside it, as `</ul>` does in HTML — in the example
below one `@end columns` closes the open column as well.

Naming it is also what gets it checked: a name that is not open anywhere is
reported on stderr, together with what *is* open, and dropped. It costs only
itself, so the directives around it still nest as written. A bare `@end`
closes whatever is innermost and is never reported, since it claims nothing
to be wrong about. A stray `@end` with nothing open at all is reported
either way.

````markdown
# Two columns

@columns
@column 0.45
```C
int main(void) { return 0; }
```
@column 0.55
* the right-hand side
@end columns
````

gives `\begin{columns}[T]`, a `\begin{column}{0.45\textwidth}` and a
`\begin{column}{0.55\textwidth}`, and `[fragile]` on the frame because of the
listing. `[T]` is the default because without it beamer centres the columns
against each other, and a short column of code floats beside a tall one.

### Content that depends on a variable

`@if` keeps what it holds when a metadata variable is set, and `@ifnot`
when it is not, so one source builds both versions of a deck:

```markdown
@if handout
The derivation in full, since nobody is reading this off a screen.
@end if

@ifnot handout
* the short version
\pausex
* built up live
@end ifnot
```

`@else` divides the two branches, so the variable need not be named twice:

```markdown
@if handout
The derivation in full.
@else
* the short version
\pausex
* built up live
@end if
```

It belongs to the conditional it is written in, so an `@else` inside a
nested `@if` is that one's. One outside any conditional is reported on
stderr and dropped. A conditional without an `@else` has an empty second
branch, which is what `@if` alone has always meant.

Any variable will do, not just `handout`, and the value is read the way
every other flag is: `false`, `no`, `off`, `0` and empty are not set, and a
variable that was never given is not set either. `-V handout=true` therefore
switches the deck from the command line without touching the source:

```console
$ jimbeamer deck.md -o screen.tex
$ jimbeamer deck.md -V handout=true -o handout.tex
```

A `!` in front of the variable turns the question round, so `@if !handout`
is `@ifnot handout`, and `@ifnot !handout` is `@if handout`.

The branch not taken is not rendered at all, so nothing in it is reported
and nothing in it reaches the output. Like every other directive, these are
closed by `@end` (`@end if`, `@end ifnot`), by any heading and by a `---`
break — which means
a conditional lives inside a slide rather than spanning several. `@if` with
no variable named is reported on stderr.

To leave out a **whole slide**, say so in the slide's own metadata block,
with a key of the same name:

```markdown
===
title: The proof, built up live
ifnot: handout
---

@center
![](fig/proof.jpg){ height=0.95 }
@end center
```

The slide is in the screen build and not in the handout: no frame, and no
empty one in its place. `if:` is the other way round, and `if: !handout`
means the same as `ifnot: handout` — no quotes needed, though YAML would
otherwise read the `!` as a tag. Given both keys, a slide is kept only when
both hold. Everything the block declares goes with the slide, a `section:`
included, and nothing on it is rendered, so nothing on it is reported
either.

The block *replaces* the slide's heading rather than sitting above one — a
heading starts a slide of its own — so a dropped slide's title goes in
`title:`. Two mistakes here are reported on stderr, since each leaves the
slide in the handout:

* **A block directly above a heading** declares an empty slide of its own,
  and drops only that.
* **Wrapping a slide in `@ifnot handout` ... `@end ifnot`** does not work
  either: the heading closes the conditional before the slide begins. The
  `@end ifnot` then has nothing to close, and its warning names the
  conditional the heading closed.

`@note`, `@alert`, `@only`, `@uncover`, `@visible` and `@invisible` emit
`\note{...}` and friends rather than an environment. A macro has no title,
so text on the directive line is where its argument begins, Markdown and
all, and the lines below continue it; options go in brackets, as LaTeX:

```markdown
@note remember to thank the **organisers**
and the student volunteers
@end note

@note[item]
a note set as an item of the notes page
@end note
```

Nothing of a `\note` reaches the PDF unless the deck asks for it: put
`\setbeameroption{show notes}` (or `show notes on second screen`) in a
`@preamble` block.

### Code

A fenced block becomes an `lstlisting`:

````markdown
```C
int main(void) { return 0; }
```
````

The language word is looked up in a table of 35 aliases (`c`, `c++`, `py`,
`sh`, `haskell`, `matlab`, `llvm`, `verilog`, ...); a language listings does
not know becomes a plain listing rather than a LaTeX error. Three entries
carry a dialect: `lua` is `[5.3]Lua`, because listings has no default dialect
for Lua, while `latex` is `[LaTeX]TeX` and `ocaml` is `[Objective]Caml`, which
name dialects of the `tex` and `caml` entries beside them.

Tagging a fence as `lstlisting` (or `listings`) means "this is listings
input": no language is set, and `escapechar=@` is added instead, so `@$x_1$@`
inside the listing typesets as maths. A language fence never gets an
escapechar, since a C snippet is free to contain an `@`.

**`highlighter: minted`** sets the code through Pygments instead, which is
where the colour comes from — listings is monochrome with bold keywords. The
fence word goes to Pygments as written, so its aliases (`cpp`, `c++`, `py`)
are the ones you already use, and a fence with no word becomes `text`.

It costs a dependency and a permission. minted 2 shells out to `pygmentize`,
which the engine will not do unless it is given `-shell-escape`; minted 3
runs `latexminted` instead, which needs no permission where the installation
lists it among the commands restricted shell escape may run — TeX Live added
it in 2025. `--pdf` works out which case it is and passes the flag only when
it is needed, reading the document rather than the metadata, so a deck that
pulls minted in through `@preamble` is covered too.

A fence tagged ` ```lstlisting ` stays listings whatever the deck chose: it
is written for that package's escapes, which minted has no reading of.

Every listing is governed by the `\lstset` in the template, which is emitted
before your own preamble so that an `\lstset` of yours wins. Line numbering
is off; `\lstset{numbers=left}` in a `@preamble` block turns it on — the
options need that `\lstset` around them, or they land in the preamble as
loose text and the build stops with `Missing \begin{document}`.

### Ordered lists

The marker you write is how the list counts. `1.` is an ordinary numbered
list, and the lettered and roman forms work as they read:

```markdown
(a) first
(b) second

(i) roman one
(ii) roman two

(A) upper case
b) one parenthesis is enough
```

The labels come out the way the numbers do: the letter or numeral alone, in
the small square the theme sets a numbered list in. The brackets say how to
count and are not printed, so `(a)` and `a)` look alike on the slide.

The items stay Markdown — `**bold**`, maths, nested lists and all — because
only the marker changed.

**A list starts where it says it does.** `2.` begins at two, `(c)` at the
third letter, `(iv)` at the fourth numeral; the style comes from the marker
and the number from its value, so `(c)` is the alphabetic list from `c`, not
a literal `c` in front of every item.

Two details worth knowing:

* **A letter needs a parenthesis.** `(a)` and `a)` are lists; `a.` is not,
  because a line beginning `A. Turing wrote` would otherwise become one.
  Digits keep CommonMark's `1.` as well as `1)`.
* **A lone `i` is roman**, since that is what anyone writing `(i)` means.
  Every other single letter opening a list is alphabetic, so a list that
  *begins* `(v)` begins at the twenty-second letter rather than five.
  Ambiguity has to fall somewhere, and a list opening at `(i)` is commoner
  than one opening at `(v)`. Only the first marker is read this way: the rest
  are read in the style it settled, so `(iv)`, `(v)`, `(vi)` is one roman
  list and `(t)`, `(u)`, `(v)` is one alphabetic one.

Written differently, written separately: `(a)` and `a)` are two lists, not
one, the same way `*` and `-` are. They are set alike, so what shows it is
the second one starting over at `a` rather than carrying on.

They nest, each level counting the way it was written and taking the square
of its own level:

```markdown
(a) outer
    (i) middle
        (1) inner
```

Beamer allows three levels of list nesting and no more — a fourth is
`LaTeX Error: Too deeply nested`, which is beamer's limit rather than this
tool's, and a deck of four plain `1.` levels hits it just the same. (Plain
LaTeX allows four; beamer has templates for three.)

### Images

```markdown
![The **pipeline**, end to end](pipeline.png){width=0.8 clip}
```

`width` and `height` are measured against the slide when they are bare
numbers, so `width=0.8` is `0.8\textwidth`, and when they are percentages, as
pandoc writes them: `width=80%` is the same `0.8\textwidth`. Anything else
(`50mm`) is used as written. Unknown keys and bare flags pass through into
`\includegraphics`. An attribute value containing spaces must be quoted:
`trim="0 0 0 10"`.

An image alone in a paragraph **with** alt text becomes a centred `figure`
with the alt text as its caption, parsed as Markdown; with empty alt text it
stays a bare `\includegraphics`. The title — `![](f.png "x")` — is dropped, as
pandoc drops it.

The path is passed through untouched, so LaTeX resolves it relative to the
generated `.tex`, not to the Markdown — and `--pdf` runs the engine in the
`.tex`'s own directory. Keep the two together, or, when `-o` writes elsewhere
(`jimbeamer deck/s.md -o build/s.tex`), point LaTeX back with
`\graphicspath{{../deck/}}` in a `@preamble` block. A missing image is one of
the errors `--pdf` does not echo: you get only the name of the log.

### Text

**Maths.** `$...$` and `$$...$$` are claimed ahead of emphasis, which is what
keeps `$pc_1 \land pc_2$` and `$a *b* c$` intact. Display maths becomes
`\[...\]`, and a display and an inline formula may share a paragraph.

LaTeX's own spellings work too — `\(x_1\)` and `\[y_2\]` — and come back as
written, so the converter's output is valid input to it.

**`\[...\]` is display maths when it has the line to itself**, which is where
display maths goes anyway. Any indentation may precede it — it is measured
from the block the line sits in, so a formula lined up under a bullet counts
— and only blanks may follow it. Anywhere else `\[` is what it
looks like, Markdown's escape for a literal bracket, so `a citation
\[Clarke 81\] mid-sentence` prints the brackets — and so does a bullet or a
paragraph that *opens* with one, since starting the line is not having it.
`\(...\)` is inline maths wherever it appears, having no such ambiguity to
settle.

A literal bracket needs no escape in the first place: a `[` only means
something to Markdown when a `(url)` or a `{.class}` follows it. The escape
is there for when it does, and for the deck that reaches for it by habit.

Where a bracket *starts* a bullet or a line after a hard break, it is emitted
as `{[}`. LaTeX reads `\item [x]` as "the label is x" — the brackets go, the
bullet goes with them, and the text is set off the left edge of the slide —
and `\\[x]` as the vertical space after a break, which fails with `Missing
number, treated as zero`. The braces take that reading away; nothing else
changes.

Two inline spans written with nothing at all between them (`$x$$y$`) are
ambiguous, since that could be a display opener: the first is claimed and the
second passes through, which LaTeX still typesets.

**Highlighting.** `==like this==` becomes `\hlbl{like this}`; the macro is the
`highlight` metadata key. It nests with emphasis either way round —
`==**x**==` and `**==x==**` both work. As with `**`, the delimiters may not
sit against whitespace, so `a == b` stays arithmetic, and a line of nothing
but `=` is never one, so a setext underline is safe. It may run across a
line break, as a bracketed span may.

A sign between the opening `=`s picks another colour: `=+=good==` becomes
`\hlgr{good}` and `=-=bad==` becomes `\hlrd{bad}`, named by the
`highlight-plus` and `highlight-minus` keys. The closer is `==` either way,
and the rules are the same.

Repeating the sign raises the level: `=++=better==` is bold as well,
`\hlgr{\textbf{better}}`, and each level above that is a size larger,
through LaTeX's own steps: `=+++=` is `\hlgr{\textbf{\hllarge{…}}}`, then
`\hlLarge`, `\hlLARGE`, `\hlhuge` and `\hlHuge` at `=+++++++=`, where it
saturates. Red is the same with `=--=`. The signs may not be mixed.
The plain highlight's sign is `=` itself, so `===this==` is its bold level,
`\hlbl{\textbf{this}}` — the same as `==**this**==`, one character
shorter — and `====this==` the first larger one. The size macros are the
templates', and take the text, since `\large{x}` would leave the rest of
the paragraph large; a wrapped paragraph keeps its line spacing, so a large
word may crowd the line above it. A line of nothing but `=` (a setext
underline, a slide block's `===`) has no text to hold, so neither is ever
read as one.

The key names the macros level by level: commas (or a YAML list) separate
the levels, spaces nest macros within one, outermost first, and the last
level serves every level above it. The defaults are written that way:

```yaml
highlight-plus: hlgr, hlgr textbf, hlgr textbf hllarge  # how the default begins
highlight-minus: [hlrd, alert, alert textit]
```

A single name serves every level, so `highlight-plus: hlgr` gives up the
bold and the sizes. On the command line it is the comma form:
`-V highlight-minus=hlrd,alert`.

**Strikethrough.** `~~like this~~` becomes `\sout{like this}`, from `ulem`,
which breaks across a line; the delimiters follow the highlight's rules. Only
the doubled form is read: a single `~` is a tie in LaTeX, and
`Fig.~1 and Table~2` must not be struck out between them. A tie inside is
fine, so `~~Fig.~1~~` is one span. The other side of that: two doubled ties
in one paragraph, as in `see~~\cite{a} and~~\cite{b}`, are read as a span —
write one `~`, which is what LaTeX sees anyway.

**Footnotes.** `text[^1]` with `[^1]: The note.` anywhere in the deck
becomes `\footnote[frame]{The note.}` where it is referenced. The label is
any word, `[^src]` as well as `[^1]`; the definition is Markdown, and may run
on over indented lines and further paragraphs:

```markdown
Symbolic execution[^king] explores every path.

[^king]: J. C. King, *Symbolic execution and program testing*, 1976.

    Its second paragraph is indented.
```

`[frame]` puts the note at the foot of the slide even from inside a column,
where a plain `\footnote` is lettered and kept to the column. A second
reference on the same slide is the first one's mark; on a later slide the
note is set again, since a mark pointing at a slide the audience has left
explains nothing. Three mistakes are reported: a reference with no
definition (it passes through, and LaTeX then reads its `^` as maths), a
definition nothing references, and a footnote in a heading — beamer cannot
set one in a frame title at all, so it is left out, and its note is set at
the next reference instead.

**Bracketed spans.** `[text]{.hlrd}` becomes `\hlrd{text}` — the class *is*
the macro name, so any macro of your own works without being registered, and
several nest with the first outermost: `[x]{.hlbl .hlgr}` is
`\hlbl{\hlgr{x}}`, which means the *last* class is the colour you see. The
contents are Markdown, and may run across a line break, since prose is
wrapped — but the `]` and the `{` stay together, so `[text](url) {braces}` is
not one of these. Brackets inside one may be written `\[` and `\]`, the
ordinary escape — `[a span with \[Clarke 81\]]{.hlvio}` keeps them — since
display maths wants the whole line and this is not it. `{[}` does *not* work
here: the inner bracket stops the span being a span at all. The braces must
hold an attribute list — classes, `#id`, `key=value`, only the classes
counting — or the whole is LaTeX and passes through, which is what keeps
`\newcommand{\pair}[2]{(#1, #2)}` a definition. Nothing checks that the macro exists; a typo surfaces
as an undefined control sequence from LaTeX, and `--pdf` will not show you
that error. The template predefines `\hlbl` (`blue`), `\hlgr`
(`olive!50!green`), `\hlrd` (`red`), `\hlorg` (`Orange`), `\hlgrey`
(`black!50`), `\hldgr` (`olive!20!green`) and `\hlvio` (`[rgb]{0.7,0,0.35}`).

**Links.** `[text](url)` becomes `\href`, `<url>` becomes `\url`, and
`[text](#label)` becomes `\hyperlink`, pairing with the `{#label}` heading
attribute. All three are underlined and coloured so they can be told from the
prose; only the link text is, never beamer's own navigation, which on a dark
theme would put blue on blue. `linkstyle: plain` drops the underline and
`linkstyle: bold` trades it for bold — colour alone is what a monochrome
handout loses, which is why it is not the default. Bare URLs are not autolinked — write `<...>`.

**Quotes.** A straight `"` becomes ``` ``like this'' ```, which LaTeX sets as
“like this”. Which way a quote leans is decided from the character before it
rather than by pairing, so an odd one cannot send the rest of the deck the
wrong way round, and `10"` reads as an inch mark. Only prose is touched —
quotes in code, in maths, in listings and inside raw LaTeX stay straight
without needing to be excluded. `\"` is the way out, and `smart: false` turns
it off. Only the double quote is smartened; `'` is left to LaTeX, which sets
it as a right single quote.

**Line breaks.** Two trailing spaces give `\\`. A literal `\\` typed in prose
does *not* — Markdown reads it as an escaped backslash and one of them is
eaten. Inside a raw LaTeX environment it survives, which is what makes
hand-written table rows work.

### Overlays

`\pausex` is the deck's pause; it is `\pause` unless `handout: true` or
`--handout` empties it, in which case every frame is one page. Overlay
specifications written out in LaTeX (`<2->`) are untouched by that — beamer's
own `classoption: handout` is the instrument for those.

Put `\pausex` on a line of its own, indented to the content of the list item
it follows. A macro line at column 0 is still fine inside a list; it is
comments that are fussy (below).

### Comments

A `%` at the start of a line is the everyday one. The line is removed from the
source before parsing, so it reaches neither the `.tex` nor the PDF, and —
because it is removed rather than blanked — it cannot end a paragraph or make
a list loose:

```markdown
* users try **input vectors**
% remember to mention the handout
* pros: no false positives
```

A `%` part-way along a line is left alone and passed through to LaTeX, where
it still comments out the rest of that line. Write `\%` for a literal percent
sign. A leading `%` is kept inside a **fenced** code block and inside a
hand-written verbatim environment, where it may be Matlab or a `printf`
format — those two are where it survives, and fencing is the only way to
say "this is code".

A `%` line works in the metadata too, in the document's block and in a
slide's own, where it is the way to switch a setting off without deleting
it. YAML has no comment this format could borrow — `%` opens a directive
there — so the line is taken out before the YAML is read, exactly as an
`<!--html comment-->` already was.

`<!-- ... -->` also works and is dropped. It is the one for a block: several
lines, or wrapped around a whole slide, which is how you park the slides you
are not giving today. One that opens a line is removed from the source the
way a `%` line is, through the line with its `-->` — the rest of that line
included — so it does not split a list or a paragraph either, and one
parking the first slide leaves no blank slide behind. Mid-sentence, it is
dropped where it stands.

### Tables

A pipe table, as GitHub writes it, becomes a `tabular` ruled the booktabs
way and centred:

```markdown
| Tool   | Kind     | Paths |
|:-------|:--------:|------:|
| KLEE   | symbolic |  1024 |
| `angr` | concolic |    17 |
```

```latex
\begin{center}
\begin{tabular}{lcr}
\toprule
Tool & Kind & Paths \\
\midrule
KLEE & symbolic & 1024 \\
\texttt{angr} & concolic & 17 \\
\bottomrule
\end{tabular}
\end{center}
```

The colons of the second line align each column — `:--` left, `:-:`
centred, `--:` right, and no colon left, as in pandoc. A cell is inline
Markdown: maths, `code`, emphasis and raw LaTeX all work in it.

* **A wide table wraps.** When a row is wider than 72 characters as you
  wrote it (pandoc's `columns`), the table is a `tabularx` across the slide
  instead, its columns `X` with the same alignment, so the text wraps
  rather than running off the edge.
* **A blank header** — every cell of the first row empty — is left out,
  with its rule.
* **`&` in a cell is the character.** Everywhere else a bare `&` is
  passed to LaTeX like any other, but in a cell it would end the cell, so
  it is escaped there. LaTeX written out, `\hlbl{a & b}`, is still
  untouched.
* **`|` ends a cell, even in maths or code**, because the row is split
  before anything else is read — that is GitHub's rule. Write `\|` for one
  that belongs to the cell: `$\|x\|$` is $|x|$. `\|` is then not LaTeX's
  double bar; write `\Vert` for that.
* A table may follow a line of text directly, with no blank line, as on
  GitHub. A row with too few cells is padded, and one with too many cut
  short.

There is no caption, and in a document the table does not float. For
anything a pipe table cannot say — spanning cells, rules of your own, a
`p{3cm}` column — write the LaTeX, which is taken verbatim:

```markdown
\begin{tabularx}{\textwidth}{lX}
  pandoc & the obvious alternative \\
\end{tabularx}
```

The template loads booktabs and tabularx. Any other package goes in the
preamble:

```markdown
@preamble
\usepackage{multirow}
@end preamble
```

As many lines as you like, and as many blocks as you like. Through
`header-includes` the same thing needs a `|` block scalar, and repeating
that key does *not* work — YAML keeps the last one and the rest vanish
without a word, which is the argument for writing it in the deck.


## Writing a document

The same Markdown makes an article, a report or a book instead of a deck.
Name the class in the metadata:

```yaml
---
documentclass: article     # or report, book, scrartcl, memoir, ...
title: Symbolic Execution
author: Lecture notes
toc: true
---

@abstract
These notes follow the lecture on **symbolic execution**.

An abstract may have paragraphs.
@end abstract

# Introduction
```

Everything in [Writing a deck](#writing-a-deck) carries over — maths,
listings, the `@` directives, `@if`, highlights, footnotes, raw LaTeX —
except what only makes sense on a slide. A document is an article and
nothing else: what only a slide means is an error, not something quietly
dropped.

| On a slide | In a document |
|---|---|
| `#`, `##` make frames, by the slide level | `#` is `\section` (`\chapter` in book, report, scrbook, scrreprt and memoir), `##` the level below, and so on down to `\subparagraph` |
| `{#label}` labels the frame | `{#label}` is a `\label`, and `[text](#label)` a `\hyperref` to it |
| `{.section}`, `{.part}` open a level and its separator slide | `{.part}`, `{.chapter}`, `{.section}`, ... name the level outright; `{.unnumbered}` makes it `\section*` |
| `{.fragile}` and the other frame options | ignored |
| a `===` slide block | an error: there are no slides to declare, and the conversion stops with no output |
| `---` starts a slide | a horizontal rule |
| a footnote is set again on a later slide | one footnote per document; a later reference is its mark |
| `@columns`, `@column 0.4` | `paracol`'s columns, which break across a page, at the widths given scaled to fill the line; inside a block, a note or another column, or with a width such as `4cm`, minipages side by side instead, which cannot break |
| `@block`, `@alertblock`, `@exampleblock` | a box, with the title in a bar when there is one |
| `@note` | a box titled "Note", in the text |
| `@theorem`, `@lemma`, `@definition`, `@proof`, ... | `amsthm`'s, numbered on one counter |
| `@align`, `\begin{align}` and the rest of display maths | `amsmath`'s, which the template loads as beamer does |
| `\pause`, `\pausex`, `\only`, `\uncover`, `\alert`, `\note`, `@only`, `@alert`, `[text]{.alert}` or a highlight level made of `alert`, an overlay on a command or environment beamer gives one to (`\item<2>`, `\textbf<2>`, `@block<2>`, `[<+->]`), `\begin{frame}` | an error, each one named, and no output |

Two keys belong to documents only:

| Key | Default | What it does |
|---|---|---|
| `documentclass` | `beamer` | anything else is a document, with the template for one |
| `top-level` | `chapter` or `section`, by class | what `#` opens: `part`, `chapter` or `section` |
| `geometry` | — | the page, as `geometry`'s options: `margin=2cm`, or a list, `[a4paper, margin=2cm]` |

**The abstract** is written in the body, as `@abstract ... @end abstract`,
and is lifted out to its place after the title wherever it stands — as
`@preamble` is to the preamble. Unlike `@preamble`'s, its contents are
Markdown, paragraphs and all. It goes in the class's `abstract`
environment, or in a quotation in a class without one, such as book.
There is one abstract: a second `@abstract` is reported and left out. There
is no `abstract:` key either: prose of
any length is no metadata value, and one in the metadata is reported
rather than read. In a deck `@abstract` is left alone: it is beamer's own
abstract environment, where it is written, like any other directive.

`title`, `author`, `date`, `titlepage` (now `\maketitle`), `toc` (now
`\tableofcontents`), `fontsize`, `classoption`, `fontfamily`, `lang`, the
highlight keys and `header-includes` mean what they mean for a deck.
`\maketitle` has no place for a subtitle or an institute, so `subtitle`
is set under the title and each `institute` on a line of its own between
the authors and the date, where a deck's title page has them. The
footline's short forms, the themes, `aspectratio` and `section-titles`
mean nothing here, and are ignored without a word, as `geometry` is in a
deck: one file may be built as both, as long as it writes its slides as
headings and keeps what only a slide means inside an `@if`. `@if slides
... @end if`, with `-V slides=true` when building the deck, is how the
two differ: a branch not taken is not looked at, so a `\pause` in it is no
error. Code — a fence, a `` `span` ``, a verbatim environment — is never
looked at either.

The template is `article.tex.tpl`. It loads nothing of beamer's: what a
document can mean as well as a deck is defined there in an article's own
terms — `amsthm` for the theorems, `tcolorbox` for the blocks and the
note, `paracol` for the columns — and what it cannot is refused before
LaTeX sees it. `-t` replaces the template for a document as for a deck;
`JIMBEAMER_TEMPLATE` only replaces the deck's. A document template of your
own needs the environments above, or a document using them will not
build.


## Everything is LaTeX, including your prose

This is the one thing to internalize, and the source of most surprises:
**running text is not escaped**. It is handed to LaTeX as you typed it, which
is exactly what makes `\ldots`, `Fig.~1`, `e.g.\ this` and `\textbf{x}` work
in the middle of a sentence without ceremony. The cost is that the characters
LaTeX reserves are yours to escape:

| You type | You get | Write instead |
|---|---|---|
| `&` | an alignment error | `\&` |
| `%` | the rest of the line commented out | `\%` |
| `_`, `#` | an error | `\_`, `\#` |
| `{`, `}` | grouping | `\{`, `\}` |
| `~`, `^` | a non-breaking space; a maths error | `\textasciitilde{}`, `\textasciicircum{}` |
| `<`, `>` | `¡` and `¿` | `\textless{}`, `\textgreater{}` |
| <code>&#124;</code> | an em dash | `$\mid$` |

Note that `\~` and `\^` do **not** work, though `\&`, `\%`, `\_`, `\#`, `\{`
and `\}` do.

Escaping happens in one place in your prose: inside `` `inline code` ``, where
the text is meant to be literal, and where all ten of the reserved characters
are handled for you. (A link's destination is escaped too — `#` and `%` get a
backslash, braces are percent-encoded — so a URL needs nothing by hand.) A
code span is literal all the way through: `` `$x$` `` and `` `\ldots` ``
come out in typewriter exactly as typed, not as maths or a macro, which makes
a span the way to show LaTeX on a slide. Maths around a span still works:

```markdown
$P($`counter == 10`$) = 0.5$
```

Two more consequences of the same rule:

* Anything tag-shaped is dropped, brackets and all. `x<y>z` becomes `xz`, and
  `a<b and c>d` loses everything between the angle brackets. That is the
  inline case, where the prose around the tag survives; a line that *begins*
  with a tag starts an HTML block, and the whole block goes with its text, up
  to the next blank line — a pasted `<div>` or HTML table disappears without a
  word. HTML entities are not decoded either: `&amp;` stays as it is.
* There is no superscript or subscript. `H~2~O` and `x^2^` pass through
  and break the build or the spacing.


## Traps

The ones that have actually cost time:

* **`jimbeamer --pdf deck.tex` is refused.** With `--pdf` and no `-o` the
  output name is the input with its extension replaced, so for a `.tex` input
  the two coincide — which used to destroy the deck. It is now an error, as is
  `-o` naming the input. The document is written to a temporary file and
  renamed into place, so a conversion that fails leaves the previous `.tex`
  alone.
* **The metadata block needs its closing fence**, and must start on line 1.
  Otherwise it is not metadata at all, silently.
* **Most LaTeX errors are not echoed by `--pdf`** — read the log it names, or
  pass `--verbose-latex`.
* **`-V` reaches template variables too**, which is mostly a feature —
  except for the ones jimbeamer computes: `-V slides=...`,
  `-V classoptions=...` and the flags such as `-V toc=...` set the metadata
  key, never the computed LaTeX. For the class options, set `classoption`,
  `aspectratio` and `fontsize`.
* **Any line starting with `@` and a letter is a directive**, even mid
  paragraph: `@home tonight` opens an environment called `home`. Reflow the
  line so the `@` is not first.
* **`@block` with no title** emits `\begin{block}` with no argument, and LaTeX
  silently eats the first character of the body as the title.
* **Task lists misfire**: `- [ ] a task` becomes `\item [ ] a task`, where
  LaTeX reads the brackets as `\item`'s optional label.
* **A list that does not start at 1 cannot interrupt a paragraph.** That is
  CommonMark's rule, and it holds for every spelling: `2.` or `(c)` directly
  under an item's text is part of that text, not a nested list. Leave a blank
  line above it.
* **An unterminated `\begin{env}`** reaches as far as the next heading, which
  is where the frame ends, and is reported on stderr as `'\begin{align}' was
  never closed`. What it did swallow is still emitted, so LaTeX gets an
  unbalanced environment and says so — but only that one slide is affected.
  A verbatim environment (`lstlisting`, `verbatim`, ...) is the exception: a
  `# ` line inside one is a shell or Python comment, so only the matching
  `\end` closes it, and an unterminated one does still run on.
* **A closing fence belongs to the block its opener is in.** Written further
  out — at the margin under a fence opened inside a list item, say — it is not
  the item's line at all, so the item ends, the fence is closed by running out
  of room rather than by its closer, and that row of backticks is then read
  again at the top level as a *new* opener running to the end of the deck. The
  heading after it and its prose come out inside a listing, two frames become
  one, and an `@end column` in the way is typeset as code while the column it
  would have closed stays open. Indent the closer like the opener. Either
  shape, and a fence left open at the end of the file, is reported on stderr
  as ``the '```C' fence was never closed`` — named by its info string, since
  comment lines are removed before the parser counts any, so there is no line
  number to give.
* **Indentation means nothing here.** A code block is a fence and nothing
  else, so an indented `@block` or `\begin{...}` is still what it says it
  is — line it up with the list item or the column it belongs to.

  Which is the thing to check when upgrading a deck written for an older
  version, where four spaces made a listing. Indented text is prose now,
  and prose goes to LaTeX untouched, so an `&` or a `_` in it stops the
  build — the converter says so on stderr. An indented line beginning `@`
  is a **directive**: a crontab snippet of `@daily …` becomes
  `\begin{daily}`, and an indented `@preamble` is hoisted into the preamble
  and leaves the slide. Nothing warns about those two, because at any other
  indentation they are what you asked for. Fence anything that is code.


## What it does not do

Known gaps, kept in full in [`TODO.md`](https://github.com/ondrik/jimbeamer/blob/master/TODO.md):

* **A table's caption.** Pandoc's `: Caption` line is not read.
* **`##` as a beamer block.** A heading below the slide level is
  `\textbf{...}\par` today.
* **Syntax highlighting.** Listings' monochrome bold keywords, where pandoc
  colours them through pygments.
* `filecolor`, `citecolor`, `titlegraphic` and `logo` parse and
  are discarded.

### Coming from pandoc

Most of a pandoc beamer deck converts unchanged. What does not:

* **Fenced divs.** `::: {.column}` is not supported and comes out as literal
  text — with the `%` in `width=50%` commenting out the rest of the line for
  good measure. Use the `@` directives.
* `slide-level` is a command-line option here, not a metadata key.
* There is no `-s/--standalone` and no `-t/--to`: the output is always a
  complete Beamer document.
* Metadata values *are* parsed as Markdown here, for the keys that become
  prose. Pandoc parses more of them, and parses them everywhere.


## Custom templates

The preamble lives in `beamer.tex.tpl`, an ordinary
[`string.Template`](https://docs.python.org/3/library/string.html#template-strings).
Point at your own with `-t`, or with `JIMBEAMER_TEMPLATE`; `-t` wins.

The only variable a template must have is `$slides` — but the LaTeX that goes
into it is not self-contained. A template of your own must also load
`listings` (every code block is an `lstlisting`) and define `\tightlist`
(emitted at the top of every tight list), the three highlight macros
(`\hlbl`, `\hlgr` and `\hlrd` unless `highlight`, `highlight-plus` and
`highlight-minus` say otherwise), any macro your bracketed spans name, and
`\xpause`/`\pausex` if the deck pauses. `graphicx`, `xcolor` and hyperref come
from beamer itself. Copying `beamer.tex.tpl` and editing it is the safe start.
A document's template, `article.tex.tpl`, takes the body as `$body`, which is
the same text as `$slides`.
Every metadata key is available under its own name, and every key the shipped
template mentions is guaranteed to have a value, so nothing needs a
conditional — which is just as well, because `string.Template` has none.
Optional blocks (`$titlepage`, `$sectionpages`, `$toc`, `$handout`) are
therefore computed in Python and injected whole.

A hyphenated key is reachable only with the hyphens removed:
`$headerincludes`, `$toctitle`. Substitution is a single pass and unknown
variables are left alone, so a typo reaches LaTeX as a stray `$` — which LaTeX
reads as the start of maths, far from where you made the mistake.


## Editor support

A vim syntax file is in [`vim/`](https://github.com/ondrik/jimbeamer/tree/master/vim),
with a filetype plugin beside it that sets `commentstring` to `% %s` — so
`gcc`, or whatever your comment plugin binds, comments a line the way this
format does rather than the way Markdown does. A `%` line is removed before
anything parses the document, and so is an HTML comment that opens a
line. It loads on top of the stock Markdown
syntax, so lists, emphasis and code fences keep working, and adds what this
format puts on top: the two kinds of metadata block, the `@` directives, the
`{...}` attribute list, all four maths spellings, `==highlight==` and its `=+=` and `=-=`,
`[text]{.class}`, `\pausex`, and the raw LaTeX that passthrough makes ordinary
rather than exceptional — a `\begin{...}` environment is taken verbatim here,
and is coloured as the content it is.

```console
$ mkdir -p ~/.vim/pack/jimbeamer/start
$ ln -s ~/src/jimbeamer/vim ~/.vim/pack/jimbeamer/start/jimbeamer
```

A deck is an ordinary `.md` file, so there is no extension to go by and
switching every Markdown file to this syntax would be presumptuous. Instead
the file is read: a deck is one whose first eighty lines hold a construct
that means nothing in Markdown and something here — a `@directive` opening a
line, a `===` block, or a `\pausex`. Fenced code is skipped while looking, so
a document *about* the format is not mistaken for one written in it.

To settle it by hand, name the file `.jimd`, or end the deck with

```markdown
<!-- vim: set filetype=jimbeamer: -->
```

## Developing

```console
$ pip install pytest
$ pytest
```

A few seconds. Some tests run `pdflatex` and some run `vim`, over the syntax
file in `vim/`; both groups skip themselves when the program is not
installed, so the suite is green with nothing but pytest, marko and PyYAML. `pytest.ini` promotes deprecation warnings to errors, which is
deliberate: marko is the dependency most likely to break something quietly,
since the converter registers custom elements against its parser internals.
Run the suite after upgrading it.

There is no presentation in this repository — the lecture this was written for
is content, not part of the converter. What stands in for it is `EXAMPLE` in
`tests/conftest.py`, one short document exercising every construct, which
several tests assert invariants over rather than checking fixed strings. Add
to it when you add a construct, and those tests come along.

Two other documents, each with a job the other does not do:

* [`CLAUDE.md`](https://github.com/ondrik/jimbeamer/blob/master/CLAUDE.md) — what the tool does, how it is built, and why, with
  what was decided against and what lives outside the repository.
* [`TODO.md`](https://github.com/ondrik/jimbeamer/blob/master/TODO.md) — what is missing, wrong, or undecided.

Defects with a reproduction of their own are
[issues](https://github.com/ondrik/jimbeamer/issues) rather than list
entries, so that the discussion lives beside the case that shows it.

`git log` is the fine-grained record: the commit messages explain why each
thing is the way it is, and several say what was deliberately left undone.


## Licence

MIT — see [`LICENSE`](https://github.com/ondrik/jimbeamer/blob/master/LICENSE).
