# TODO

Everything known to be missing, wrong, or undecided. `CLAUDE.md` describes
what the tool *does*; this is what it does not.

Nothing here is urgent — the converter builds a real deck with no LaTeX
errors. The ordering within each group is roughly by how much it buys.

## Defects

Everything here was found by auditing the documentation against the source,
and none of it was known before. Defects found while *using* the converter
are [issues](https://github.com/ondrik/jimbeamer/issues) instead, where the
reproduction and the discussion sit together — open at the time of writing:
a sibling `@column` that does not close directives still open inside the
previous one (#2), a literal `[` after `\item` or `\\` eaten as an optional
argument (#3), and `\[` being read as display maths so a bracket cannot be
escaped (#4). Two lists is one more than there should be; the division that
keeps them apart is that these were found by reading and those by running.

**A `---` break does not close a directive.** It is swallowed into the
environment and set as `\medskip\hrule\medskip`, the untitled frame it should
have started never appears, and what follows lands inside the environment too.

**`COMMAND_DIRECTIVES` discard their argument.** `render_directive` computes
`arguments` and then does not use it on that branch, so `@note remember this`
loses "remember this" and `@alert[opt]` loses the `[opt]`; only the overlay
survives. Silent.

**`-V slides=...` replaces the entire body of the deck**, and
`-V classoptions=...` replaces the computed `\documentclass` options. The four
`FLAG_VARIABLES` are the only computed names protected from the second `-V`
pass. Guarding `slides` and `classoptions` too would cost nothing.

**`aspectratio: 16:9` is YAML for the number 969.** It produces a 2902pt-wide
slide with no error whatsoever; `'16:9'` quoted fails inside beamer with
`Missing = inserted for \ifnum`. Beamer's spelling is `169`. Nothing validates
the value.

**`short-title` inherits a multi-line title.** `title: 'A\\B'` renders
correctly on the title slide but also sets `\title[A\\B]`, and beamer
swallows the break in the footline, printing `AB`. Deriving the short form by
turning `\\` into a space would fix it. An explicit `short-title` is the
workaround. *(Small, self-contained, and the fix is obvious — a good first
thing to pick up.)*

**A comment at column 0 between list items splits the list in two.** An HTML
block interrupts a list the way any other block would, so

    * one
    <!-- note -->
    * two

produces two `itemize` blocks. Indenting the comment avoids it. Whether this
is worth fixing is a judgement call: it follows from how block elements work,
and the fix would mean treating HTML comments as not-a-block. The behaviour is
pinned by a test named after the fact that it is documented rather than
desired, so fixing it will fail that test and prompt updating the document.

## Features not built

**What a document still lacks.** Found by asking what lecture notes need
that a deck never did; `lang`, `geometry`, the subtitle and institute in
`\maketitle`, and the slide block were the first four and are done.

* *References to figures and equations.* `![caption](f.png)` emits a
  `figure` with no `\label` and no way to give it one, so it cannot be
  referenced; an equation can only be labelled in LaTeX written by hand.
* *Figure placement.* A figure floats in a document, where a frame held it
  in place, and there is no way to say `[htbp]` or `[H]`.
* *A bibliography.* `\cite` and `\bibliography` written by hand work;
  pandoc's `[@key]` and `bibliography:` are the model for more.

**The ignored metadata.** Five keys parse and are then discarded:

| Key | What it would take |
|---|---|
| `filecolor`, `citecolor` | nothing is emitted that would use them — no file or citation links |
| `titlegraphic`, `logo` | a `\titlegraphic`/`\logo` line, guarded |

`topic` was on this list and is off it: pandoc ignores it too, so there is
nothing to do. `linkstyle` is off it as well, and honoured: `underline` (the
default), `bold` or `plain`. `colorlinks`, `urlcolor` and `linkcolor` are honoured now, as
are `toc` and `section-titles`.

`$titlepage`, `$sectionpages` and `$toc` are the precedent for whatever is
left: computed in Python and injected whole, which is how `string.Template`
gets away with having no conditionals. This was the biggest hole when it was
ten keys; what remains is small and mostly not worth doing.

**`##` → `\begin{block}{...}`** — the one `TODO` left in the code
(`render_heading`). A heading below the slide level currently renders as
`\textbf{...}\par`. Needs grouping a heading with its following siblings,
since Markdown gives no nesting.

**Pipe tables.** No `render_table` at all, so a GFM table falls through to raw
text. Marko's GFM elements supply the parsing; the work is the LaTeX side —
column specifications, alignment, and deciding between `tabular` and
`tabularx`. A deck can write `\begin{tabularx}` by hand meanwhile, which is
what the example does.

**Syntax highlighting with listings.** `highlighter: minted` colours
through Pygments and closes the gap against pandoc, so what is left here is
the deck that wants colour *without* minted's dependency: a richer `\lstset`
in the template (keyword, comment and string styles), which is the cheap
version, or per-language styling, which is the faithful one.

## Open questions

**Per-slide metadata** is built, and so is **Markdown in metadata values**;
both entries have left this file. They had to be decided together, since a
slide's `title:` and the document's had to answer the same way, and they do:
the keys that become prose on a slide are parsed as Markdown, and everything
else reaches the template as YAML read it. `README.md` documents both, under
"A slide's own metadata" and "The metadata block".

Three things were learned in the building that are worth keeping here.

*The block form is not pre-parsed*, against the advice this entry used to
give. It is an ordinary marko block element at priority 9, above
`ThematicBreak`, which claims the `---` only when a closing fence follows. A
`---` is already a block boundary, so nothing new interacts with paragraphs
or lists, and the scars that argued for a pre-pass do not apply here.

*A setext heading still wins.* A block directly below a paragraph is
CommonMark's `---` underline, and marko resolves that while parsing the
paragraph, before any element of ours is asked. So a block wants a blank line
above it. That is the same trap a thematic break already has, and it errs
toward leaving old decks alone.

*The underscore risk was overstated.* This entry used to say that parsing
metadata as Markdown risks an underscore in a title becoming emphasis.
CommonMark has no intraword `_` emphasis, so `a_b_c` survives whole; only a
delimited ` _b_ ` is emphasis, exactly as in a heading. What is genuinely at
risk is a *block*-shaped value, `1. Introduction` being the realistic one, so
a value is parsed only when it parses as a single paragraph and is otherwise
passed through as it always was.

**The template engine.** *(A deck can now branch on a variable with `@if`
and `@ifnot`, which takes the content half of this away: what is left for
an engine is the preamble half, where a conditional would choose between
two `\usepackage` lines rather than two slides.)* `string.Template` has no conditionals, so every
optional preamble block has to be computed in Python and injected whole. That
has been fine three times over (`$titlepage`, `$sectionpages`, `$toc`) and the
pattern is clear. What is left that would want conditionals is small — the
keys above — so the pressure that would have forced this decision has largely
gone. Worth deciding on its merits rather than under duress: a small
`$if()$`/`$for()$` engine would make pandoc's own Beamer template usable
directly, which is why a copy of it used to sit in this repository.

**Tight versus loose lists.** Ours marks 60 of 72 lists tight where pandoc
marks 66 of 71, so a few lists are set looser than pandoc sets them. Ours
follows CommonMark (a list is loose if its items are separated by blank lines);
pandoc is more permissive. Probably correct as it stands, but it is the one
measured difference in the comparison that was never chased down.

## Documentation

**Both items here are done.** `README.md` documents the input format for
whoever wants to *use* the tool, where `CLAUDE.md` addresses whoever picks the
work up — the `@` directive syntax and the metadata keys included, and with
them the hand-made title slide (`titlepage: false` plus a frame written in the
body), which worked and was written down nowhere.

What is left is keeping the two in step, and the corrections this entry used
to list have been made: `CLAUDE.md` now says that a leading `---` is metadata
only when a closing fence follows, and what a code span does with `$...$`
and a `\macro` inside it -- once that they won, now (#32) that the span
does. The third correction it asked for has been overtaken — an `@end` that
names something *is* verified now, and the name it carries is checked
against what is actually open.

`HANDOFF.md` is gone. What it recorded that the others did not — what was
decided against, what lives outside the repository, and how to recover the
deck from history — is in `CLAUDE.md`; the rest of it was a snapshot of a
state that no longer holds, which is the failure mode of a document that
describes where things stand.
