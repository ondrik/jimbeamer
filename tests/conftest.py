"""Shared fixtures.

jimbeamer is spelled without a '.py' suffix so that it can be run as a
command, which means the ordinary import machinery cannot find it.  Point a
loader straight at the file instead; that is the only bit of awkwardness the
tests need, and it lives here rather than in every test module.
"""

import argparse
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, 'jimbeamer')
SCRIPT = os.path.join(PACKAGE, 'jimbeamer.py')
TEMPLATE = os.path.join(PACKAGE, 'beamer.tex.tpl')
ARTICLE_TEMPLATE = os.path.join(PACKAGE, 'article.tex.tpl')

# Read rather than imported: the packaging tests want it before marko is
# necessarily installed, and a release tag is checked against it.
with open(os.path.join(PACKAGE, '_version.py'), encoding='utf-8') as _handle:
    VERSION_IN_TREE = re.search(r"VERSION = '([^']+)'", _handle.read()).group(1)

# A whole presentation in miniature, exercising every construct the renderer
# knows: metadata (including a commented-out line, which is legal Markdown
# but not legal YAML), frames, a frame attribute, nested lists, a pause,
# maths whose underscores emphasis must not touch, both kinds of code fence,
# columns and other directives, a verbatim environment, a figure, an
# inline preamble, and a
# slide declared by a metadata block of its own.
#
# Several tests assert invariants over this document rather than fixed
# strings, so it stands in for a real deck.  It is self-contained: nothing
# here reads a file that is not written by the test.
EXAMPLE = r'''---
title: "An Example Deck"
short-title: "Example"
author: "Jane Doe"
institute: "Example University"
date: "3 November 2025"
theme: "Madrid"
colortheme: "dolphin"
fonttheme: "professionalfonts"
fontsize: 10pt
aspectratio: 169
<!--lang: en-->
titlegraphic:
toc: false
section-titles: false

header-includes: |
  \usepackage{listings}
  \usepackage{tabularx}

  \providecommand{\hlbl}[1]{\textcolor{blue}{#1}}
---

@preamble
% LaTeX for the preamble, written in the deck rather than in YAML
\newcommand{\jbdemo}[1]{\textit{#1}}
@end preamble

# Lists and text
* users try ==**input vectors**==, trying to break a program
* =+=what works== and =-=what does not==, side by side, and
  =++=what works better== and =--=what does not at all==, and ===what
  to remember==, and =+++=larger== still
* ~~trying every input~~ is hopeless[^hopeless], ~~Fig.~1~~ notwithstanding
* accented prose reaches the PDF: *naïve*, *café*, *Köln*
* [not true]{.hlrd}, and \hlbl{the macro spelled out} still works
* a link whose URL has a fragment and an escape:
  [try it](https://live.example.org/#codez=a%2Bb)
* \hlbl{pros}:
  * **complete**: a failing input vector can be "easily" executed
    * not always easy: concurrency, nondeterministic memory layout, etc.
  * can be directed to some *corner cases*
\pausex
* \hlbl{cons}: problematic coverage of `corner_cases`

@ifnot handout
* a bullet the handout build leaves out
@end ifnot

# Maths
* a talk is a pair $\mathit{t} = (\mathit{slides}, \mathit{minutes})$
* no two slots overlap: $s_1 \land s_2$ is never true
* $\mathit{notes} : \mathit{Slide} \rightharpoonup \mathit{Text}$ is partial
* every subset of ten slides: $2^{10}$, or \(2^{10}\) written LaTeX's way
* $P($`overrun == true`$) = 0.5$ for a uniform distribution

# A listing
```C
char input[10];
for (size_t i = 0; i < 10; ++i) {
  if (input[i] == 'B') { ++counter; }
}
```

# Listings input {.fragile}
```lstlisting
@$symState$@ := @$(line\colon 0,~pc\colon \mathit{true})$@  // initial state
while @$workSet \neq \emptyset$@:
  @$st$@ := @$workSet.getAndRemove$@()      // many ways to implement
```

# Part II: Layout {.section}

# Columns
@columns
@column 0.4
```C
int power(x, y)
{
1:  int z = 1;
}
```

@column 0.6
\newlength{\rowfill}
\setlength{\rowfill}{1mm}
\begin{tabularx}{\textwidth}{|c|c|X|}
  \hline
  $\mathit{line}$ & \texttt{x} & $\mathit{pc}$ \\
  \hline
  &&\\[\rowfill]
  \hline
\end{tabularx}
@end columns

# Environments
@theorem[Pumping lemma]
For every **regular** language $L$ there is a $p \geq 1$ such that \ldots
@end theorem

@block Results **so far**
Nothing broken yet.
@end block

# A figure
![A **captioned** figure](f.png){width=0.4}

===
title: A slide that says what it is
label: block-form
itemsep: 1.2em
options: [t]
---

* the block form of a heading, which an untitled frame had no way to use
* `itemsep` reaches this list

(a) a lettered list, from the marker alone
(b) with **Markdown** still in the items

===
title: On the screen only
ifnot: handout
---

* a slide the handout leaves out, by the block that declares it[^screen]

# A pipe table
| Tool   | Kind          | Paths  |
|:-------|:-------------:|-------:|
| KLEE   | symbolic & co | $2^{8}$ |
| `angr` | concolic      | 17     |

# Used materials from
* Jan Strejček, Masaryk University
* Michael Hicks, University of Maryland

[^hopeless]: Even for a program reading *ten* bytes: $2^{80}$ inputs.
[^screen]: Referenced only from a slide the handout drops, which is not
    a reason to call the definition unused.
'''


def _read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


@pytest.fixture(scope='session')
def jimbeamer():
    """The converter, imported as a module.

The checkout rather than whatever is installed, so that the tests are always
about the tree they sit in.
"""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import jimbeamer.jimbeamer

    return jimbeamer.jimbeamer


@pytest.fixture(scope='session')
def script():
    """The command, as a list to run with subprocess.

'python -m jimbeamer' from the checkout, which is what pip's console script
does once installed, without needing it installed to test.
"""
    return [sys.executable, '-m', 'jimbeamer']


@pytest.fixture(scope='session')
def template_path():
    return TEMPLATE


@pytest.fixture(scope='session')
def template():
    """The default Beamer template."""
    return _read(TEMPLATE)


@pytest.fixture(scope='session')
def article_template():
    """The template a document gets, 'documentclass: article'."""
    return _read(ARTICLE_TEMPLATE)


@pytest.fixture(scope='session')
def deck():
    """The example presentation, as text."""
    return EXAMPLE


@pytest.fixture(scope='session')
def deck_path(tmp_path_factory):
    """The example presentation, as a file, for running the command on."""
    directory = tmp_path_factory.mktemp('deck')
    path = directory / 'example.md'
    path.write_text(EXAMPLE, encoding='utf-8')
    return str(path)


@pytest.fixture
def opts(jimbeamer):
    """Factory for a stand-in of the parsed command line options."""
    def make(**overrides):
        values = {'dump_ast': False, 'slide_level': 1, 'variable': {},
                  'escapechar': jimbeamer.LISTINGS_ESCAPECHAR}
        values.update(overrides)
        return argparse.Namespace(**values)
    return make


@pytest.fixture
def convert(jimbeamer, template, opts):
    """Run the whole pipeline with the default template."""
    def run(text, **overrides):
        return jimbeamer.convert(text, template, opts(**overrides))
    return run


@pytest.fixture
def render(jimbeamer, opts):
    """Render a Markdown body to Beamer, without the template around it."""
    def run(text, **overrides):
        return jimbeamer.make_markdown(opts(**overrides)).convert(text)
    return run


@pytest.fixture
def parse_args(jimbeamer):
    """parse_args(), closing any file it opened on the way out."""
    opened = []

    def run(argv):
        args = jimbeamer.parse_args(argv)
        opened.append(args.template)
        return args

    yield run
    for handle in opened:
        handle.close()
