# jimbeamer

Converts Markdown into LaTeX Beamer slides. A lightweight alternative to
`pandoc -t beamer`, built on [marko](https://github.com/frostming/marko).

The guiding principle is **LaTeX passthrough**: whatever the Markdown parser
does not recognize is assumed to be LaTeX and emitted untouched, so any slide
can fall back to raw LaTeX. Escaping happens in two places only: inside
`` `inline code` ``, where the text is meant to be literal, and in a link
destination, where LaTeX would read a `#` as a parameter and a `%` as a
comment. A code span is literal all the way through: it outranks maths and
raw LaTeX, so `` `$x$` `` and `` `\ldots` `` come out in typewriter, escaped
and as typed. That was the other way round until #32.

    jimbeamer deck.md -o deck.tex     # convert
    jimbeamer --pdf deck.md           # convert and build the PDF
    pytest                           # the suite; all of it should pass

Dependencies are declared in `pyproject.toml`: `marko` and `PyYAML`, both
hard imports, with `pytest` under the `test` extra so that installing the
package does not drag it in. A TeX installation is wanted only for `--pdf`,
and is nobody's dependency to declare.

## Files

| File | What it is |
|---|---|
| `jimbeamer/jimbeamer.py` | the whole converter, one module |
| `jimbeamer/__init__.py` | what `pip` installs the `jimbeamer` command against |
| `jimbeamer/__main__.py` | what `python -m jimbeamer` runs, so the suite can exercise the command without installing it |
| `jimbeamer/_version.py` | the version, alone so the build backend can read it without importing the converter — and what a release tag is checked against |
| `jimbeamer/beamer.tex.tpl` | the Beamer preamble, external on purpose, and shipped as package data |
| `jimbeamer/article.tex.tpl` | the preamble for a document, `documentclass: article` and kin; defines the same macros, which a test holds it to |
| `pyproject.toml` | the package: dependencies, the console script, the metadata |
| `MANIFEST.in` | what the sdist carries beyond setuptools' defaults, which took half the suite and left `conftest.py` |
| `.github/workflows/` | `test.yml` on a push to `master` and on pull requests, `release.yml` on a tag |
| `docs/` | the landing page, served by GitHub Pages from this folder |
| `tests/conftest.py` | fixtures, and `EXAMPLE` — the presentation in miniature that stands in for the lecture, which is not in this repository |
| `tests/test_jimbeamer.py` | the suite |
| `tests/test_vim.py` | the syntax file, checked by asking vim what it coloured |
| `tests/test_packaging.py` | the metadata, the landing page and the release workflow — what only matters once this leaves the directory |
| `pytest.ini` | testpaths, and deprecation warnings promoted to errors |
| `README.md` | how to install it, how to use it, and the input format in full |
| `TODO.md` | what is missing, wrong, or undecided |
| `LICENSE` | MIT |
| `vim/` | syntax file, filetype detection, and the ftplugin that gives `gcc` the `%` comment |

## Current state

The last full measurement, taken while the lecture was still committed here:
it converted to **40 pages, 0 LaTeX errors, 0 overfull frames**, and compared
page by page against pandoc's output from the same source, **21 of 23 pages
carried identical text** (see "Comparing against pandoc" below for how to
reproduce that).

## Input format

Written out for the deck author in [`README.md`](README.md), under "Writing a
deck", where every construct is documented and every example was run against
the code. This section used to hold that account and no longer does: one
description of the format, not two that drift apart.

What the README does not say is which names implement it. The tables are all
near the top of `jimbeamer`:

| Constant | What it decides |
|---|---|
| `FRAME_OPTIONS` | which `{.class}` on a heading becomes a frame option |
| `SECTIONING_CLASSES` | `{.section}`, `{.subsection}`, `{.part}` |
| `WIDTH_DIRECTIVES` | which directives read a bare number as a width |
| `BRACKET_TITLE_DIRECTIVES` | which take `[title]` rather than `{title}` |
| `SIBLING_DIRECTIVES` | which close a previous one of the same name |
| `CONDITIONAL_DIRECTIVES` | `@if` and `@ifnot`, and which way each reads the variable -- and the slide keys of the same names, which keep or drop a whole slide |
| `DIRECTIVE_ELSE_RE` | the `@else` that divides a conditional's branches |
| `COMMAND_DIRECTIVES` | which emit `\name{...}` instead of an environment |
| `SLIDE_ONLY_COMMANDS`, `SLIDE_ONLY_ENVIRONMENTS`, `SLIDE_ONLY_DIRECTIVES`, `OVERLAY_COMMANDS` | what a document refuses, and which commands an overlay is refused after |
| `DIRECTIVE_DEFAULT_ARGUMENTS` | `@columns` and the block-likes without arguments |
| `MATH_DIRECTIVES` | which directives hold LaTeX rather than Markdown -- display maths, the one exception to the rule below |
| `TABLE_COLUMNS`, `TABLE_WRAP_COLUMNS`, `TABLE_WRAP_WIDTH` | a pipe table's column letters, and when it becomes a `tabularx` |
| `LISTINGS_LANGUAGES` | fence word to `listings` language |
| `HIGHLIGHTERS` | `listings` or `minted`, and what `highlighter:` may say |
| `LATEX_ESCAPES`, `URL_ESCAPES` | the two escape tables |
| `TEMPLATE_DEFAULTS`, `FLAG_VARIABLES` | what every template variable falls back to |
| `SLIDE_METADATA_KEYS` | what a slide's own `---` block understands |
| `DOCUMENT_SECTIONING`, `CHAPTER_CLASSES` | what a heading becomes in a document, counted down from `\chapter` or `\section` |
| `ABSTRACT` | a document's abstract, with a stand-in for a class that has no environment for one |
| `BEAMER_ASPECT_RATIOS` | what `aspectratio:` may come to, however it was written -- `16:9` arrives from YAML as 969 |
| `BABEL_LANGUAGES`, `DECK_BABEL_GUARD` | `lang:` tag to babel's name, and what a deck adds so that Czech's `-` leaves TikZ alone |
| `MARKDOWN_METADATA` | which metadata values are parsed as Markdown |

The sugar tables buy convenience only — an unregistered environment still
works, you just write the brackets yourself. They carry the one detail worth
not remembering: `block`-likes take `{title}`, `theorem`-likes take `[title]`.

Two properties of the format are worth stating here because they are design,
not usage, and the rest of this file assumes them:

**The syntax is what says how the contents are treated.** `@theorem ... @end`
holds Markdown; `\begin{align} ... \end{align}` holds LaTeX and is emitted
untouched. That is why both work without the tool knowing either name, and why
no name-to-environment table is needed. Display maths is the one exception,
`MATH_DIRECTIVES`: `@align` held Markdown too until #62, which turned `\\`
into `\` and ended the body in a blank line -- a `\par` display maths
refuses -- and Markdown is never what is meant there. A star is part of a directive's name, so
`@align*` is `\begin{align*}`, not `align` with a `{*}` argument.

**A slide is declared, not only headed.** A heading is sugar for a metadata
block's `title:`, the way `@column 0.3` is sugar for `@column{0.3\textwidth}`.
`SlideMetadata` is an ordinary block element at priority 9, above
`ThematicBreak`.

**The opener is `===` and the closer `---`, and that asymmetry is the whole
point.** The first cut used `---` for both, and two thematic breaks with a
slide between them have exactly that shape — so it ate the slide between
every pair of breaks in the deck, silently, since a heading between them is a
YAML comment. Telling the two apart needed guesswork about the content. With
`===` the opening line settles it, and a pair of breaks cannot be a block at
all.

The guards that guesswork needed are kept, because prose can still sit under
a `===`: `match()` refuses anything but the top level (`Source.expect_re`
matches the raw buffer, and inside a container the lines still carry its
prefix), the content may hold no blank line and no code fence, and
`load_slide_metadata()` parses the YAML *before* the block is claimed, taking
it only when it is a mapping naming a key in `SLIDE_METADATA_KEYS`. A setext
heading still wins over all of it, because marko resolves that while parsing
the paragraph above, before any element of ours is asked.

**Closing unwinds, whichever way it happens.** `@end name` closes what is
still open inside it, and so does the next `@column`; a heading or a
top-level `---` closes everything, being a frame boundary. The first two ask
`open_directives()` what is open rather than looking only at the directive
in hand. The sibling path used to compare the *current* directive's name
with the line's, so it never fired from inside a `@center` and the
environments interleaved: LaTeX accepted it silently and beamer stacked the
columns down the middle. A name that is not open closes nothing, which is
what keeps a stray `@column` from unwinding the slide.

**A named `@end` is checked; a bare one is not.** `@end name` closes
anything still open inside it, so the name may be an outer directive and the
inner ones unwind -- that is the documented behaviour and stays silent. A
name that is open *nowhere* is the mistake, and it is reported where it is
written and dropped there, costing only itself. It used to travel outwards
looking for its name, closing every directive on the way, and the warning
landed on whichever `@end` came next: a correct line blamed for a typo
above it. The open names live on the parser's context (`open_directives()`),
beside where marko keeps its own list state. A bare `@end` names nothing, so
there is nothing to check and it is never reported.

**A document is a deck with different headings.** `documentclass:`
anything but `beamer` swaps in `DocumentRenderer`, a subclass that
overrides only what frames decide -- `render_document`, `render_heading`,
internal links, and where a footnote goes -- and `article.tex.tpl`. The
body is otherwise the same LaTeX, which is why the two templates must
define the same macros. `$JIMBEAMER_TEMPLATE` is the deck's default only;
`-t` is for both.

**A document is an article and nothing else**, the user's words. Until
#50 the template loaded `beamerarticle`, which made a deck's overlays
mean something on paper -- \pause did nothing, columns stacked -- and
the user asked for no overreach to slides instead. So the template loads
nothing of beamer's (a test reads it for the word), and defines what an
article can mean as well in its own terms: `amsthm` for every name in
`BRACKET_TITLE_DIRECTIVES`, `tcolorbox` for the blocks and for `@note`,
which `DocumentRenderer` makes an environment rather than `\note{...}`,
and `paracol` for the columns, written by `render_paracol()`. paracol
fails inside a box (`Not in outer par mode`) and cannot nest, and wants
every width as a fraction at `\begin{paracol}` -- so `column_ratios()`
gathers them, scaled to sum to one since paracol gives the last column
whatever is left, and a `@columns` inside any other directive, or with a
width like `4cm`, falls back to beamer's environment names, which the
template defines as minipages side by side. What only a slide means --
`SLIDE_ONLY_COMMANDS`, `SLIDE_ONLY_ENVIRONMENTS`, `SLIDE_ONLY_DIRECTIVES`,
an overlay after one of `OVERLAY_COMMANDS` (beamer's list, so `\ldots<3>`
is prose) or after any `\begin{...}` -- is collected while rendering
and reported all at once, then `sys.exit`. So is such a command written
by the converter rather than typed: a span's class, `[x]{.alert}`, or a
level of a highlight key (#57). Code is never looked at, nor a branch of an
`@if` not taken, which is how one source still builds as both. An overlay
in running text is the start of the `RawText` *after* the macro, not part
of it, and `a\\pause` reaches the renderer as `a\` and `\pause`; both are
why the check lives in the inline renderers rather than in one regex over
the source.
A `===` slide block in a document is an error (`sys.exit`, so no
output): the user asked for that rather than a heading made of its
`title:`, since what it declares -- a slide -- does not exist there. What
one kind ignores in metadata -- `theme:` in a document, `geometry:` in a
deck -- it ignores without a word, so one source can build as both. In a
document `@abstract` is lifted out like `@preamble`, by the same
`split_blocks()`, but its contents are Markdown, so a fence inside it is
respected and it is parsed on its own later; in a deck it stays a
directive. It is the only way to write an abstract: there is deliberately
no `abstract:` key, and `convert()` sets `$abstract` unconditionally so that
one in the metadata cannot reach the template through the pass-through of
every key.

**`@preamble` is not a directive.** It is taken out of the source in
`BeamerMarkdown.parse()`, beside `strip_comments()` and for the same reason:
anything that parses a document gets it, the tests included. Its contents are
LaTeX, so they are lifted out *before* the comment stripper runs and a `%`
line in there survives as the LaTeX comment it is. `convert()` reads what was
collected off the instance and appends it to `header-includes`, which is why
it needs no template variable of its own and works with a custom template.

**Indentation is not syntax.** CommonMark's four-space code block is
overridden away (`CodeBlock.match` refuses), because a deck indents a
directive or a run of raw LaTeX to line it up with the list item it belongs
to, and turning that into a listing was silent and wrong. A fence is the
only way to say "this is code". With the rule gone, nothing else has reason
to cap indentation either, so `DIRECTIVE_RE` and friends take any amount of
it, and the vim syntax clears `markdownCodeBlock` to match -- otherwise its
region owns the line and nothing of ours can reach inside.

**Directive arguments are read from the first character.** `<`, `[` or `{`
means the rest is LaTeX and is handed over exactly as written; anything else
is *friendly* and interpreted — a bare number as a fraction of `\textwidth`,
a bare title as Markdown.

## Design decisions worth not re-deciding

1. **`string.Template` for the template, with `build_variables()` guaranteeing
   every variable.** It has no conditionals, so an absent variable cannot be
   skipped — an unsubstituted `$theme` would reach LaTeX and be read as maths.
   `TEMPLATE_DEFAULTS` covers a document with no metadata at all. What a
   `$if()$`/`$for()$` engine would still buy is now small — `titlegraphic`
   and `logo`, the last of the ignored keys — since `$titlepage`,
   `$sectionpages`, `$toc` and `$handout` are computed in Python already, and
   hyperref's global `colorlinks` was rejected rather than deferred. The
   question is kept open in `TODO.md`, "The template engine".
2. **`-V` is applied to the metadata before anything is derived from it**, so
   `-V title=X` also reaches the short title in the footline.
3. **`fontfamily` defaults to `lmodern`.** `palatino` only sets `\rmfamily`,
   which beamer never uses for slide text — it was a no-op that left the body
   in Nimbus Sans and the maths in Computer Modern.
4. **`escapechar` only for `lstlisting`-tagged fences**, since a C snippet is
   free to contain an `@`.
5. **`@columns` defaults to `[T]`.** Without it beamer centres columns against
   each other and a short column of code floats beside a tall table. This is
   the one decision here with no comment beside it in the source —
   `DIRECTIVE_DEFAULT_ARGUMENTS` is bare.
6. **`{.section}` is a heading class, not a slide level.** So it drops into a
   deck whose frames are all `#` without demoting every heading to `##`. A
   heading above the slide level is a section already; there the class only
   says which level. The separator slide is hooked onto the sectioning level
   in the preamble rather than emitted beside the `\section`, which is what
   lets `section-titles: false` switch every one of them off at once, and
   what gives one to a section made by a heading above the slide level too.
   Commented at `jimbeamer` (`SECTION_PAGE_HOOKS`) and `beamer.tex.tpl`.
7. **`handout: true` empties `\xpause`, and with it `\pausex`.** It replaces
   the `% \newcommand{\xpause}[0]{}` that used to sit commented out in the
   template and be uncommented by hand. Overlay specifications written out in
   LaTeX (`<2->`) are untouched by it — beamer's own `classoption: handout`
   is the blunter instrument for those.

## Marko specifics

- Custom elements are registered in `markdown_extension()`; priority is what
  makes them win over the standard parsers (maths at 8-9, above emphasis).
- **The environment and the macro line are separate elements because they want
  opposite answers to `breaks_paragraph`.** A line-initial `\begin{...}` breaks
  a paragraph (the deck has a `tabularx` directly below a directive line with
  no blank line); a lone `\pausex` at column 0 must *not*, or the list it sits
  in is torn in two.
- **A blank line renders as nothing**; a paragraph supplies its own
  break. The raw LaTeX blocks do not, so each asks at parse time whether
  a blank line follows (`blank_line_follows()`, which only peeks) and
  writes the break itself -- without it a `\vspace` between a rule and
  the text below landed in the text's paragraph (#60). A paragraph, the
  other way round, drops its break when a `\begin{...}` or a directive
  opens on the very next line (`runs_into_latex()`), or the sentence
  above an equation ends in a `\par` (#66) -- but keeps it above a list,
  where the blank line is what pandoc writes and dropping it moved ten
  pages of the regression deck.
- `parse_one_block()` does one turn of marko's block loop. marko only offers
  `parse_source()`, which runs until nothing matches, and a container ending at
  a marker of its own cannot use that.
- `parse_group` accepts a **named** group, which is how `Graphic` claims a
  whole image while only the alt text becomes children.
- **Pipe tables are marko's GFM `Table`, `TableRow` and `TableCell`**,
  registered alone: the rest of GFM (strikethrough, autolinks) would fight
  ours. Two things about them are not obvious. marko empties a cell's
  `inline_body` once it has parsed it, so anything that wants the text as
  written -- the wrap test -- reads the row's `source_span` instead. And
  `Table.match` moves the source past the header when it succeeds, so
  `Paragraph.break_paragraph`, which asks it whether a table interrupts the
  paragraph, has to `source.reset()` before saying yes.
- Options reach the renderer as class attributes of a throwaway subclass
  (`make_markdown()`), because marko instantiates the renderer itself.

## Traps already paid for

- **Marko's `Literal` eats one backslash from `\\`** if raw LaTeX gets
  swallowed into a paragraph, silently turning table row ends into `\`. This
  is the reason for decision 2 above under "Marko specifics".
- **`listings`: `Lua` has dialects but no default**, so `language=Lua` fails to
  load; it must be `[5.3]Lua`. And a `[dialect]language` value must be brace
  wrapped or it breaks the option parser. Every entry in `LISTINGS_LANGUAGES`
  was checked by compiling it.
- **`upquote` and `breaklines`** are not optional: without them `'B'` in a C
  listing becomes typographic quotes and long lines are clipped at the slide
  edge. There is a test asserting both are still in the template. And
  upquote wants **T1**: it sets `"` as `\textquotedbl`, which OT1 lacks, so
  until #64 every string literal in a deck's listing stopped the build
  (the article template had T1 already).
- **babel arms its shorthands at `\begin{document}`, and beamer tokenises a
  frame's body.** Together they defeat both obvious cures for a language that
  makes `-` active (Czech, Slovak): `\shorthandoff{-}` in the preamble is
  armed again afterwards, and `\usetikzlibrary{babel}` changes what `-` means
  too late, having been written for documents whose body is read once. It
  fixes a picture in an `article` and the identical picture still fails in a
  frame. `\AtBeginDocument{\shorthandoff{-}}` works, as does
  `\usetikzlibrary{babel}` on a `{.fragile}` frame. Measured on
  `xshift=-6mm`: two `Missing number` errors, and latexmk fails the build,
  though TikZ recovers and the page is pixel-identical either way -- so the
  symptom is a failed build rather than a wrong slide.
- **A bracket opening an `\item` or following `\\` is an optional argument.**
  `\item [RFC 5246] says` loses the brackets, the bullet and the first few
  characters, right-aligned off the slide, and says nothing; `\\` then `[x]`
  fails with `Missing number, treated as zero` and `Illegal unit of measure`,
  neither naming the line. Both are braced to `{[}` on the way out, in
  `render_list_item()` and `render_paragraph()` — the latter because it is
  the only place that sees what follows a break it wrote.
- **`\[` is two things.** CommonMark's escape for a bracket and LaTeX's
  display maths opener. The rule is that maths has the line to itself: three
  spaces of indent at most, blanks only after the closer. Merely *starting*
  the line is not enough, or a bullet opening with a citation would be an
  equation. `\(...\)` has no such clash and is claimed anywhere.
- **Do not redirect pdflatex's stdout to `<job>.out`** — that is hyperref's
  bookmark file, and clobbering it produces a baffling `Missing { inserted`.
- `grep -c` counts *lines*, not occurrences (this produced a phantom `\pausex`
  discrepancy).
- **The template's own comments contain the strings you search for.** This has
  produced three false results so far — a phantom `titlepage`, an
  `AtBeginSection` that was only being explained, and a `\sectionname` in the
  note saying why `\sectionname` is not used. The reverse bites too: a
  template comment naming `\begin{document}` splits every test that cuts
  the output there in the wrong place. Any assertion that something is
  *absent* from the template must go through `without_comments()` in the
  tests; the same care is needed when grepping by hand.
- **Three parts of the module decide where a fenced code block begins and
  ends**: `FencedCode`, which makes the listing, and the two passes that run
  before marko -- `split_preamble` and `strip_comments` -- which have to
  leave a listing's contents alone. They have to agree to the line, and for
  three releases running they did not. Each release fixed whichever one the
  reported deck exercised, and each fix moved that one further from the other
  two, so the next report was the same bug wearing a different hat: issue
  #12, then a listing torn in two at a fence it was quoting, then a `%` line
  deleted and an `@preamble` hoisted out of the listing explaining them --
  which reaches LaTeX as `File 'yourpackage.sty' not found`. The rules live
  in `Fence` now, and `LiteralScanner` is the state machine both passes
  share; nothing else may spell the pattern, which
  `test_the_fence_rules_are_written_down_once` counts.
- **One fence shape proves nothing.** Each of those three rounds shipped with
  a green suite. The tab tests passed through a release in which every
  tab-opened listing came out flush left, because their bodies were a single
  unindented line with nothing to lose; the test quoting a fence passed
  through the next one because it quoted a matched *pair*, and the drift
  cancelled out. An odd number of quoted fence lines is what leaves the
  passes inverted. `test_every_shape_of_fence_keeps_its_body` sweeps the
  cross product instead -- 52 of its 84 shapes were wrong in 0.3.0.
- **marko's `Source.match_prefix` measures the line in expanded columns and
  the prefix in characters**, so a prefix holding a tab matches nothing and
  the caller falls back to `line.lstrip()` -- which also eats the newline,
  so blank lines vanish outright. `strip_indent()` is here for that reason;
  do not go back to `match_prefix` for anything that may be tab-indented.
- The recovered lecture (`git show 3c59e82:simplified.md`) is the regression
  deck, but it is a **weak** one for anything to do with fences: every fence
  in it is at relative indent 0 or 2. Byte-identical output there is
  necessary and nowhere near sufficient.
- **A vim region that cannot look ahead must end where the converter's block
  ends, which means at a fence as well as at a heading.** This family has now
  been fixed twice: issue #13 was four regions running to the end of the file
  when their terminator never came, and #26 was five of them swallowing the
  *fence* that followed instead. The remedy both times is an extra `end=` with
  `me=s-1`, so the line that ends the region is left for whatever claims it
  next. When adding a region whose terminator is optional, ask what happens to
  the rest of the file when it never arrives, and pin it with a test — the
  syntax file has no way to say "give up here" other than by listing the
  things that end it.
- The `opts` fixture must take `jimbeamer` as a parameter; without it the name
  resolves to the fixture object the decorator left behind rather than to the
  module, and most of the suite fails at once with `AttributeError:
  'FixtureFunctionDefinition' object has no attribute 'LISTINGS_ESCAPECHAR'`.

## Verification

`pytest.ini` promotes deprecation warnings to errors. Beyond unit tests there
are four kinds of check worth keeping:

- **Compile tests** run `pdflatex`, on an inline document exercising every
  construct and on `EXAMPLE`. Skipped where pdflatex is absent, so the suite
  needs no TeX at all: beyond the converter's own `marko` and `PyYAML` it
  wants nothing but the standard library and pytest. These caught a missing
  `\usepackage{listings}` that no unit test could see.
- **Invariants over `EXAMPLE`** rather than fixed strings: every maths span and
  the `tabularx` table appear verbatim in the output, every frame holding a
  listing is marked fragile, and the frame count matches the number of `#`
  headings, less the ones that only open a section, plus the slides declared
  by a metadata block of their own. Add to `EXAMPLE` when adding a construct,
  and these come along — and to the sample in `tests/test_vim.py` as well,
  which is a different document and the one the colour probes read.
- **Probing the vim syntax file**, by opening a document under it and asking
  `synID()` which group every character fell into. Reading the patterns
  proves nothing: ordering decides most of what a vim syntax file does —
  of two regions that can start in the same place, vim takes the later —
  and that one was wrong about it three times.

  **These probes do not catch drift on their own, and this file used to say
  they did.** The `EXAMPLE` probe fails only where vim flags an *error*,
  which it does for what the syntax file explicitly marks as one; a
  construct that is merely mis-coloured passes. The syntax file fell behind
  the converter three times *with these tests in place* — the `\[` rule, the
  indent caps, and `%` in a metadata block. What catches drift is asserting
  what must **not** be coloured, and asserting it for the shapes a deck
  really has: the sample in `tests/test_vim.py` had no indented construct
  anywhere until the audit that found all three. Skipped where vim is
  absent, except the one guard that reads the file instead.
- **Reading the built PDF.** `pdftotext -layout` found three faults on the code
  slides that the tests were blind to; rendering a page with `pdftoppm` and
  looking at it found a column misalignment and a footline that had gone blue
  on blue. Several bugs here were invisible until someone looked at the
  output.

**Check that a fix did not corrupt what it fixed.** Escaping a URL can make
a document compile while breaking the link; the check for that pulled the
`/URI` back out of the built PDF and compared it with the source, by hand, at
`c6b68bc`. The suite only ever sees the `.tex`, and the compile test would
pass a link corrupted into something that still typesets. "It compiles" is
weaker evidence than it looks.

## Comparing against pandoc

The reference is the pandoc build of the same lecture. Neither it nor the
deck's own source is in this repository — both sit in the author's teaching
repository, wherever that is checked out, so no path to them belongs here.
The comparison therefore cannot be rerun from a fresh clone.

The deck itself can be recovered from history when it is wanted:

    git show 2d20d16:simplified.md    # as first committed, before the @ syntax
    git show fad2063:simplified.md    # converted to @columns/@column
    git show 3c59e82:simplified.md    # self-contained, the last version here

That last one is what a parser change should be regressed against: render it
before and after and the output has to be byte-identical, which has caught
more than one change that the suite was happy with.

To compare fairly: copy `macros.tex`, `stylesheet.tex`, `filter.py3` and
`klee.png` to a scratch directory alongside both sources, strip `\pausex` from
each with `sed` so every frame is one page, build one with
`pandoc --filter ./filter.py3 --wrap=none -t beamer -s` and the other with
`jimbeamer`, then compare `pdftotext -layout` page by page.

Two differences remain, neither a defect here: pandoc numbers the lines of the
algorithm listing (that is `numbers=left` in the `stylesheet.tex` the deck no
longer reads), and pandoc **drops** the final `etc.` bullet on "Symbolic
execution for verification" because its frame overflows by 12.78pt — ours fits
it, since `lstlisting` is more compact than pandoc's highlighted blocks.

Note the original pandoc source uses `::: {.column}` fenced divs and is **no
longer valid input** here — run it through and the fences come out as literal
text, `%` and all. The two syntaxes diverged deliberately; commit `3746e12`
has the argument.

## Already decided against

Recorded so they are not proposed again. None is an oversight.

- **`%%` as a second comment syntax**, for notes that never reach the `.tex`.
  Proposed and declined — `%` on a line of its own already does exactly that.
- **A standalone document about section separator slides.** Started, then
  superseded: `{.section}` made the instructions unnecessary, and the syntax
  is documented in `README.md` with the rest of the input format.
- **Pandoc's `beamer-template.tex` kept in the repository.** It was there at
  the start, deliberately never committed, and has since been deleted.
- **Fenced divs (`::: {.column}`) for environments.** Rejected in favour of
  the `@` directives after discussion; commit `3746e12` has the argument in
  full, and the design that survives it is above — the syntax is what says
  whether the contents are Markdown or LaTeX, so no name-to-environment table
  is needed. The original pandoc source stopped being valid input as a
  result, which was the accepted cost (`README.md`, "Coming from pandoc").
- **A second deck, converted from prosper**, is what prompted the section
  separator slides. It lives outside this repository, has never been run
  through the converter, and may well use constructs it has not met.
  Converting and compiling it is the obvious next real test.

## Remaining work

`TODO.md` — what is missing, wrong, or undecided, kept there rather than
here so there is one list and not two that drift apart. A defect with a
reproduction of its own is a [GitHub issue](https://github.com/ondrik/jimbeamer/issues)
instead, so the discussion sits beside the case that shows it; `TODO.md`
holds what was found by reading the documentation against the source, and
the tracker what was found by running the converter. The one
worth knowing before touching the preamble: `string.Template` has no
conditionals, so an optional block is computed in Python and injected whole,
the way `$titlepage`, `$sectionpages` and `$toc` are.

## Conventions

- Branch is `master`, and **it is protected: a direct push is refused.**
  A ruleset requires a pull request and the seven `test.yml` checks, blocks
  force pushes and deletion, and gives the admin role a bypass in
  `pull_request` mode -- which lets a maintainer force-merge a PR whose
  checks they judge irrelevant, and still refuses a push straight to
  `master`. So: branch, push the branch, open a PR, merge it when CI is
  green. The rule exists because four commits once went up on a red CI
  without anything stopping them.

  Tags are not covered by it, which is deliberate: a release is a tag, and
  the tag is pushed to `master` after the version bump has been merged.
- Commit messages explain *why*, and record what was deliberately left
  undone.
- **The landing page is `docs/`.** GitHub Pages must be pointed at the
  `/docs` folder of `master`; left at the repository root, which is the
  default, GitHub serves a zero-config render of `README.md` instead and
  `docs/_config.yml` is never read -- so the theme, the title and the
  `baseurl` all silently do nothing.
- **A release is a tag.** Push `v0.1.0` and `release.yml` builds it,
  publishes to TestPyPI, installs it back from there and converts a deck
  with it, waits for the `pypi` environment's reviewer, and only then
  uploads to PyPI. Uploading to both in one run would prove nothing
  without those two steps in between. No token is stored anywhere
  — both uploads are Trusted Publishing, which needs a publisher configured
  on each side naming this repository, `release.yml` and the environment.
  The tag and `jimbeamer/_version.py` must agree or the build stops before
  anything is uploaded, because PyPI never lets a filename be used twice:
  `jimbeamer-0.1.0.tar.gz` is spent the moment it lands, deletion included.
- Code style follows the original script: `####` separators between functions,
  docstrings in the `name(args) -> type` form, single quotes, 79 columns.
- Tests accompany the code in the same commit. One commit here failed that and
  had to be followed by "Test the renderer" — don't repeat it.
