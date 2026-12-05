#!/usr/bin/env python3

"""Convert Markdown into LaTeX Beamer slides.

A lightweight alternative to `pandoc -t beamer', built on marko.  The guiding
principle is LaTeX passthrough: whatever the Markdown parser does not
recognize is handed over to LaTeX untouched, so a slide can always fall back
to raw LaTeX.

The Beamer preamble lives in an external template file (see --template).
"""

import argparse
import decimal
import importlib.resources
import marko
import marko.block
import marko.ext.footnote
import marko.ext.gfm.elements
import marko.helpers
import marko.inline
import os
import re
import shutil
import stat
import string
import subprocess
import sys
import tempfile
import yaml

from jimbeamer._version import VERSION

PROG = 'jimbeamer'

DEFAULT_TEMPLATE = 'beamer.tex.tpl'
# The template for a document rather than a deck, 'documentclass: article'.
# $JIMBEAMER_TEMPLATE replaces only the deck's, since a deck's template
# under an article would fail on the first \usetheme.
DOCUMENT_TEMPLATE = 'article.tex.tpl'
TEMPLATE_ENV_VAR = 'JIMBEAMER_TEMPLATE'

# string.Template has no conditionals, so a variable the template mentions
# must always resolve to something: an unsubstituted '$theme' would reach
# LaTeX and be read as maths.  These are the values used when the metadata
# block says nothing.  'default' is a real Beamer theme name in all three
# cases, so the fallbacks produce a plain but valid presentation.
# What 'linkstyle' may say, and the definition of \jblink each one
# produces.  Links are underlined unless a deck says otherwise: colour
# alone does not survive a monochrome printout, and on a dark theme it is
# the first thing to go.
LINK_STYLES = {
    'underline': '\\newcommand{\\jblink}[1]{\\uline{#1}}',
    'bold': '\\newcommand{\\jblink}[1]{\\textbf{#1}}',
    'plain': '\\newcommand{\\jblink}[1]{#1}',
}

TEMPLATE_DEFAULTS = {
    'theme': 'default',
    'colortheme': 'default',
    'fonttheme': 'default',
    # Latin Modern, as pandoc does. The template used to hard-code palatino,
    # but that only sets \rmfamily, which beamer never uses for slide text --
    # it left the body in Nimbus Sans and the maths in Computer Modern, two
    # families that do not belong together. lmodern covers both.
    'fontfamily': 'lmodern',
    'title': '',
    'subtitle': '',
    'author': '',
    'institute': '',
    'date': '',
    'headerincludes': '',
    'titlepage': '',
    'sectionpages': '',
    'toc': '',
    'handout': '',
    'linkstyle': LINK_STYLES['underline'],
    'minted': '',
    'documentclass': 'beamer',
    'abstract': '',
    'babel': '',
    'geometry': '',
    'maketitletitle': '',
    'maketitledate': '',
}

# Template variables whose value is a block of LaTeX computed from a
# metadata flag rather than taken from it.  -V sets the flag, never the
# block: '-V toc=false' means no table of contents, not the word 'false'
# printed where one would have been.
FLAG_VARIABLES = ('titlepage', 'sectionpages', 'toc', 'handout',
                  'linkstyle', 'minted', 'abstract', 'babel', 'geometry',
                  'maketitletitle', 'maketitledate')

# 'lang:' is a BCP 47 tag, as in pandoc, and babel wants a name: the babel
# of TeX Live 2025 takes 'czech' as an option and fails on 'cs'.  A tag is
# looked up whole and then by its language alone, so 'cs-CZ' is Czech; a
# value that is not a tag here but is a word is taken to be babel's name
# already, 'lang: czech'.
BABEL_LANGUAGES = {
    'en': 'english', 'en-us': 'american', 'en-gb': 'british',
    'en-au': 'australian', 'en-ca': 'canadian', 'en-nz': 'newzealand',
    'cs': 'czech', 'sk': 'slovak', 'pl': 'polish', 'sl': 'slovene',
    'hr': 'croatian', 'sr': 'serbian', 'hu': 'magyar', 'ro': 'romanian',
    'de': 'ngerman', 'de-at': 'naustrian', 'de-ch': 'nswissgerman',
    'nl': 'dutch', 'fr': 'french', 'it': 'italian', 'es': 'spanish',
    'ca': 'catalan', 'gl': 'galician', 'eu': 'basque', 'pt': 'portuguese',
    'pt-br': 'brazilian', 'sv': 'swedish', 'da': 'danish', 'nb': 'norsk',
    'no': 'norsk', 'nn': 'nynorsk', 'fi': 'finnish', 'is': 'icelandic',
    'et': 'estonian', 'lt': 'lithuanian', 'lv': 'latvian', 'ga': 'irish',
    'tr': 'turkish', 'el': 'greek', 'ru': 'russian', 'uk': 'ukrainian',
}

# What a deck adds after babel.  Czech and Slovak make '-' active, and in a
# frame TikZ then cannot read a negative length (see README, "babel and
# TikZ"); a deck never had babel before 'lang:' loaded it, so it does not
# get that trap with it.  Asked first: for a language with no such
# shorthand, English, \shorthandoff is an error of its own.
DECK_BABEL_GUARD = ('\\AtBeginDocument{\\ifbabelshorthand{-}'
                    '{\\shorthandoff{-}}{}}')

# Template variables build_variables() computes outright, from the body or
# from several keys at once.  -V cannot replace them either: '-V slides=x'
# used to replace the whole deck, and '-V classoptions=x' the options worked
# out from fontsize, aspectratio and classoption.  Set those keys instead.
COMPUTED_VARIABLES = FLAG_VARIABLES + ('slides', 'body', 'classoptions',
                                       'documentclass')

# A line break in a title, which the footline cannot show: beamer swallows
# it and runs the words together, so a short form taken from the long one
# has a space there instead.  '\\[1ex]' and '\\*' are breaks too.
TITLE_BREAK_RE = re.compile(
    r'\s*(?:\\\\\*?(?:\[[^\]]*\])?|\\newline\b|\\linebreak\b)\s*')

# The separator slide hooked onto each sectioning level when 'section-titles'
# is on.  [plain,noframenumbering] is what a divider wants: no headline or
# footline, and it does not consume a slide number.  \...page picks up the
# theme, so a deck that wants a different look overrides
# \setbeamertemplate{section page} from its header-includes.
#
# \frame[...]{...} rather than \begin{frame}...\end{frame} so that no frame
# environment appears in the preamble, where it would be counted by anything
# looking for the document's slides.
DEFAULT_TOC_TITLE = 'Outline'

# Links are coloured so that they can be told from the prose around them.
# Only the links in the text are touched, never beamer's own navigation:
# hyperref's colorlinks would repaint the footline too, which on a dark
# theme makes it unreadable -- blue on blue.  A deck that wants hyperref's
# global behaviour can still \hypersetup from its header-includes.
DEFAULT_URL_COLOR = 'blue'

SECTION_PAGE_HOOKS = '\n'.join(
    '\\AtBegin%s%s{\\frame[plain,noframenumbering]{\\%spage}}'
    % (level.capitalize(), '' if level == 'part' else '[]', level)
    for level in ('part', 'section', 'subsection'))

# Metadata that is a list of people or places, rather than a block of text.
JOINED_WITH_AND = ('author', 'institute')

# Short forms for the footline; each falls back to its long form.
SHORT_FORMS = (('shorttitle', 'title'),
               ('shortauthor', 'author'),
               ('shortdate', 'date'),
               # beamer puts this in the footline next to the author; the
               # full affiliation does fit at 16:9, and pandoc shows it too
               ('shortinstitute', 'institute'))

# Characters that have to be escaped where LaTeX is not wanted, i.e. inside
# `inline code'.  Prose is passed through untouched; see BeamerRenderer.
# Characters that have to be escaped in a URL before it can be the argument
# of \href.  A '#' is the one that bites: LaTeX reads it as a parameter.
URL_ESCAPES = {'#': '\\#', '%': '\\%', '{': '\\%7B', '}': '\\%7D'}

LATEX_ESCAPES = {
    '\\': '\\textbackslash{}', '{': '\\{', '}': '\\}', '$': '\\$',
    '&': '\\&', '#': '\\#', '_': '\\_', '%': '\\%',
    '~': '\\~{}', '^': '\\^{}',
}

# '\_' in Markdown means a literal underscore, which LaTeX also spells '\_';
# '\*' on the other hand is just an asterisk.
LATEX_SPECIALS = set('#$%&_{}')

# The aspect ratios beamer knows, as its option spells them: '169' is 16:9
# and '141' is 1.41:1.  Any other number gets no error from it and a page
# of a size nobody asked for -- 969 made one 2902pt wide.
BEAMER_ASPECT_RATIOS = ('2013', '1610', '169', '149', '141', '54', '43',
                        '32')
ASPECT_RATIO_NAMES = {'2013': '20:13', '1610': '16:10', '169': '16:9',
                      '149': '14:9', '141': '1.41:1', '54': '5:4',
                      '43': '4:3', '32': '3:2'}

# Classes recognized in a frame's attribute list, '# Title {.fragile}'.
FRAME_OPTIONS = ('fragile', 'plain', 'allowframebreaks', 'shrink', 'squeeze',
                 'noframenumbering', 't', 'b', 'c')

# A document's abstract, in the class's own environment where it has one
# and in a quotation where it does not; the text goes in twice, and LaTeX
# typesets one of them.
ABSTRACT = '''\\ifcsname abstract\\endcsname
\\begin{abstract}
%s\\end{abstract}
\\else
\\begin{quotation}
\\noindent\\textbf{Abstract.}\\par
%s\\end{quotation}
\\fi'''

# The sectioning commands of a document, from the top.  A heading's level
# counts down from where the class starts -- '#' is a \chapter in a book and
# a \section in an article -- and a class on it, '{.part}', names one
# outright, as '{.section}' does on a slide.
DOCUMENT_SECTIONING = ('part', 'chapter', 'section', 'subsection',
                       'subsubsection', 'paragraph', 'subparagraph')

# The classes whose '#' is a \chapter.  Any other starts at \section, and
# 'top-level: chapter' says otherwise for a class not listed here.
CHAPTER_CLASSES = ('book', 'report', 'scrbook', 'scrreprt', 'memoir')

# Classes that make a heading open a sectioning level and produce a separator
# slide for it: '# Part II {.section}'.  Beamer has a page template for each,
# so \section is followed by \frame{\sectionpage} and so on.
SECTIONING_CLASSES = ('part', 'section', 'subsection')

# A trailing attribute list on a heading: '{.fragile}', '{label=intro}'.  The
# tokens have to look like attributes, so that a title ending in \hlbl{Foo}
# is not mistaken for one.
HEADING_ATTRS_RE = re.compile(
    r'\s*\{((?:\s*[.#][-\w]+|\s*[-\w]+=[^{}\s]+)+)\s*\}\s*$')

# Fence languages that mean "this is listings input, not a language": the
# body is handed to lstlisting as it stands, with escapechar switched on so
# that '@$x_1$@' typesets as maths instead of printing as itself.  Only
# these fences get it, since a C snippet is free to contain an '@'.
RAW_LISTING_LANGUAGES = ('lstlisting', 'listings')

# 'highlighter:' chooses what a fenced block becomes.  listings is the
# default because it needs nothing but LaTeX; minted colours through
# Pygments, which means pygmentize on the PATH and -shell-escape on the
# engine -- run_latex() adds that when it sees the package.
HIGHLIGHTERS = ('listings', 'minted')
MINTED_PREAMBLE = ('\\usepackage{minted}\n'
                   '\\setminted{fontsize=\\small,breaklines=true,'
                   'tabsize=2,autogobble=true}')
#: what a fence with no language becomes under minted, which wants one
MINTED_DEFAULT_LANGUAGE = 'text'
LISTINGS_ESCAPECHAR = '@'

# An error as -file-line-error writes it: './deck.tex:150: Missing $ inserted.'
# The path is anything up to the last colon-digits-colon, since it may itself
# contain a colon.
FILE_LINE_ERROR_RE = re.compile(r'^.+:\d+: .')

# '\usepackage{minted}', however it is spelled, and not behind a comment.
MINTED_USE_RE = re.compile(r'(?m)^[^%\n]*\\usepackage(?:\[[^]]*\])?\{minted\}')

# The version minted.sty announces: '[2023/12/18 v2.9 Yet another ...]'.
MINTED_VERSION_RE = re.compile(r'\[\d{4}/\d\d/\d\d\s+v(\d+)\.')

# Fence languages that the listings package knows.  It errors out on a
# language it cannot load, so anything missing here becomes a plain listing.
# A '[dialect]language' value has to reach LaTeX inside braces, and some
# languages (Lua) have dialects but no default, so naming one is mandatory.
# Every value below was checked by compiling it.
LISTINGS_LANGUAGES = {
    'c': 'C', 'c++': 'C++', 'cpp': 'C++', 'haskell': 'Haskell',
    'hs': 'Haskell', 'java': 'Java', 'python': 'Python', 'py': 'Python',
    'bash': 'bash', 'sh': 'sh', 'shell': 'sh', 'sql': 'SQL', 'tex': 'TeX',
    'latex': '[LaTeX]TeX', 'lua': '[5.3]Lua', 'perl': 'Perl', 'php': 'PHP',
    'ruby': 'Ruby', 'prolog': 'Prolog', 'lisp': 'Lisp', 'ml': 'ML',
    'caml': 'Caml', 'ocaml': '[Objective]Caml', 'r': 'R', 'matlab': 'Matlab',
    'xml': 'XML', 'html': 'HTML', 'make': 'make', 'makefile': 'make',
    'llvm': 'LLVM', 'verilog': 'Verilog', 'vhdl': 'VHDL',
    'fortran': 'Fortran', 'pascal': 'Pascal', 'ada': 'Ada',
}

# A fenced div, ':::' or more colons.  With an info string it opens one, on
# its own it closes one:  '::: { .column width=30% }' ... ':::'
DIV_FENCE_RE = re.compile(r'(:{3,})[ \t]*(.*?)[ \t]*$', re.MULTILINE)

def indent_width(text):
    """indent_width(str) -> int

The column an indent reaches, counting a tab the four columns marko counts
it as.  Every comparison of one indent with another goes through this: a
tab and four spaces are the same indent, and until they were measured the
same way, a fence opened with one and closed with the other was not
closed at all.
"""
    return len(text.expandtabs(4))


def strip_indent(line, width):
    """strip_indent(str, int) -> str

`line` with up to `width` columns of leading whitespace taken off, keeping
whatever it is indented by beyond that.  A line indented less than that --
a blank one above all -- loses only what it has, and keeps its newline.

This is what marko's Source.match_prefix does for the body of a fenced
block, except that match_prefix measures the line in expanded columns and
the prefix in characters, so a prefix holding a tab matched nothing and
the caller fell back to line.lstrip().  A listing opened with a tab came
out flush left, its inner indentation gone and its blank lines with it --
lstrip() eats the newline too.
"""
    taken = 0
    for i, char in enumerate(line):
        if char == '\t':
            taken += 4 - taken % 4      # to the next tab stop, as marko counts
        elif char == ' ':
            taken += 1
        else:
            return line[i:]             # indented less than asked: all of it
        if taken >= width:
            # A tab can straddle the width; what it covered past it stays.
            return ' ' * (taken - width) + line[i + 1:]
    return line


class Fence:
    """Where a fenced code block begins, and where it ends.

Three parts of this module have to answer that: the parser, which turns
the block into a listing, and the two passes that run before it -- the one
that lifts '@preamble' out of the document, and the one that strips '%'
comments -- both of which have to leave the contents of a listing alone.

They each used to answer it themselves, and for three releases running
they answered differently.  Every fix went into whichever one the bug was
reported against, and so moved that one further out of step with the other
two; the next report was the same bug wearing a different hat.  A '%' line
deleted from a listing, a quoted '@preamble' hoisted into the real one, a
listing torn in two at a line it was quoting -- one cause, three faces.
The rules are here now, and all three ask rather than decide.
"""

    #: An opening fence: any indent, three or more backticks or tildes, and
    #: an info string.  The groups are (indent, marker, info), which is the
    #: shape marko's FencedCode.match destructures.
    #:
    #: CommonMark caps the indent at three columns, since beyond that a row
    #: of backticks is an indented code block instead.  This format has no
    #: indented code block (see CodeBlock), and a fence lined up under a
    #: second-level bullet is four columns in, so there is no cap.
    #:
    #: The '[^\n\S]' here is deliberately left as it is, where the closer's
    #: was narrowed to spaces and tabs.  It only divides the marker from
    #: the info string, so whatever it eats cannot move where a fence
    #: begins or ends: the line opens one either way, and the passes read
    #: nothing off it but the backtick rule below.  Narrowed, a no-break
    #: space after the backticks would land *inside* the info string, where
    #: marko's own partition_by_spaces -- spaces and tabs, like the spec --
    #: would leave it, and the language handed to listings would be a
    #: no-break space followed by 'C', which it has never heard of.
    #: Trimming it is the friendlier reading of a typo, and nothing
    #: disagrees with it.
    OPEN_RE = re.compile(r'([ \t]*)(`{3,}|~{3,})[^\n\S]*(.*?)$', re.MULTILINE)

    #: A closing fence: the same character as the opener and at least as
    #: many of them, with nothing after it but spaces and tabs.  That
    #: anchor is what keeps '```C' an opener rather than a closer.
    #:
    #: Spaces and tabs, written out, where this used to say '[^\n\S]':
    #: '\S' on a str pattern is Unicode aware, so a no-break space, an en
    #: quad or an ideographic space after the backticks closed the listing
    #: here while CommonMark -- "spaces and tabs" since 0.30 -- and the vim
    #: syntax file, whose '\s' is the two of them, both left it open.  The
    #: converter was the permissive one of the three; issue #26.
    CLOSE_RE = re.compile(r'([ \t]*)(`+|~+)[ \t]*$', re.MULTILINE)

    #: How much further than its opener a closing fence may be indented:
    #: CommonMark's three columns, measured from the opener rather than
    #: from the margin.  A deck explaining this format quotes a fence that
    #: is indented inside the fence quoting it, and measured from the
    #: margin that quoted line closed the block, tearing the listing in two.
    SLACK = 3

    def __init__(self, indent, marker):
        self.indent = indent_width(indent)
        self.marker = marker

    @classmethod
    def opens(cls, line):
        """Fence.opens(str) -> Fence or None

The fence `line` opens, or None when it opens none.
"""
        match = cls.OPEN_RE.match(line)
        if not match:
            return None
        indent, marker, info = match.groups()
        # CommonMark, and marko's own FencedCode.match: a backtick fence's
        # info string may not hold a backtick, so '```a``` b' is a
        # paragraph with a code span in it.  Keeping that rule in the
        # parser alone is a disagreement like any other -- the passes
        # before it would take the rest of the deck for inside a listing.
        if marker[0] == '`' and '`' in info:
            return None
        return cls(indent, marker)

    def closes(self, line):
        """fence.closes(str) -> bool

Whether `line` is the fence that closes this one.
"""
        match = self.CLOSE_RE.match(line)
        return bool(match
                    and match.group(2)[0] == self.marker[0]
                    and len(match.group(2)) >= len(self.marker)
                    and indent_width(match.group(1))
                    <= self.indent + self.SLACK)


# The classes of a bracketed span, '[text]{.hlrd .bf}'.  Each becomes a
# macro wrapped around the text, so the class is the macro name.
SPAN_CLASS_RE = re.compile(r'\.([A-Za-z@][-\w@]*)')

# What may stand between a span's braces: classes, '#id' and 'key=value',
# at least one, separated by spaces.  Anything else is LaTeX, and stays
# LaTeX: '\newcommand{\pair}[2]{(#1, #2)}' has a '[2]' followed by braces
# and was read as a span, losing the definition (#56).  So an id begins
# with a letter, or '[1]{#1}' would still be one, and '{}' is not a span.
SPAN_ATTRIBUTE = (r'(?:\.[A-Za-z@][-\w@]*|#[A-Za-z][-\w:.]*'
                  r'|[A-Za-z][-\w]*=(?:"[^"\n]*"|\'[^\'\n]*\'|[^\s"\'{}]+))')
SPAN_ATTRIBUTES = r'[ \t]*%s(?:[ \t]+%s)*[ \t]*' % (SPAN_ATTRIBUTE,
                                                   SPAN_ATTRIBUTE)

# The highlights, by the sign between the opening '='s: '==plain==',
# '=+=good==', '=-=bad=='.  Each is the metadata key that names its macros,
# and what is used when the key is absent, written the way the key would
# be.  A table so that a third colour is one line, here and nowhere else.
#
# Each has levels, '=++=better==' and on, one per repeat of the sign; the
# plain one's sign is '=' itself, so its second level is '===this=='.
# Commas separate the levels and spaces nest macros within one, outermost
# first; the last level serves every level above it.  The second level adds
# bold, and each one above that a size, LaTeX's own steps from \large to
# \Huge, where '=+++++++=' and beyond saturate.  The sizes are macros of
# the templates, '\hllarge{x}', since a level names macros taking the text
# and '\large{x}' would leave the rest of the paragraph large.
HIGHLIGHT_SIZES = ('hllarge', 'hlLarge', 'hlLARGE', 'hlhuge', 'hlHuge')


def highlight_default(colour):
    """highlight_default(str) -> str: a highlight key's default levels."""
    return ', '.join([colour, colour + ' textbf']
                     + ['%s textbf %s' % (colour, size)
                        for size in HIGHLIGHT_SIZES])


HIGHLIGHTS = {
    '': ('highlight', highlight_default('hlbl')),
    '+': ('highlight-plus', highlight_default('hlgr')),
    '-': ('highlight-minus', highlight_default('hlrd')),
}

# A '"' opens a quotation when it follows one of these, or nothing at all,
# and closes one otherwise.  Deciding from the character before it is what
# lets "easily" come out as ``easily'' without having to pair the quotes up.
QUOTE_OPENS_AFTER = set(' \t\n([{<' '‘“–—-/')

# A whole-line '%' comment, stripped before marko runs.  Anything after the
# first non-blank character being a '%' goes; an escaped '\%' does not match,
# since the line then starts with a backslash.
COMMENT_LINE_RE = re.compile(r'[ \t]*%')

# A line an HTML comment opens, '<!-- note -->', which is stripped the same
# way through the line that closes it.  It is what CommonMark would have
# made an HTML block of, and dropped anyway -- but a block interrupts a list,
# and this is a note.
HTML_COMMENT_OPEN_RE = re.compile(r'[ \t]*<!--')

# Environments whose contents are taken literally: the other place, beside
# a fenced code block, where a leading '%' is content rather than a comment.
# LiteralScanner below knows both.  A '# ' line in one is content too -- a
# shell or Python comment, not a heading -- which is why RawLatexEnvironment
# does not let a heading close one of these.
VERBATIM_ENVIRONMENTS = ('lstlisting', 'verbatim', 'Verbatim', 'alltt',
                         'minted', 'semiverbatim', 'comment')
VERBATIM_BEGIN_RE = re.compile(
    r'[ \t]*\\begin\{(' + '|'.join(VERBATIM_ENVIRONMENTS) + r')\}')


#: A list marker that a fence may open behind: '- ```C' makes the item's
#: own content a listing, and the converter has always read it that way.
#: At most three columns of indent, because beyond that it is not a list
#: start; the marker; and the whitespace after it.  The width of the whole
#: prefix is the item's content column, which is where the fence sits.
#: What a fence looks like is deliberately NOT spelled here -- Fence.opens()
#: is asked about whatever follows the marker, so there stays one definition
#: of a fence in this module and this pattern knows only about markers.
LIST_FENCE_RE = re.compile(
    r'(?P<prefix>[ \t]{0,3}(?:(?P<number>\d{1,9})[.)]|[*\-+])[ \t]+)')


class LiteralScanner:
    """Says, line by line, whether we are somewhere taken literally.

The two passes that run before marko -- the preamble splitter and the
comment stripper -- both have to know this, and both used to work it out
for themselves.  A fenced code block is such a place, and so is a verbatim
LaTeX environment written out by hand: a '%' in either is content, and an
'@preamble' in either is an example of one rather than one.
"""

    def __init__(self):
        self.fence = None       # the Fence that opened the block we are in
        self.verbatim = None    # the environment we are in, by name
        self.blank = True       # was the line before this one blank?

    def feed(self, line):
        """scanner.feed(str) -> bool

True when `line` is literal content, the line that opened it included.
"""
        blank_before, self.blank = self.blank, not line.strip()

        if self.fence is not None:
            if self.fence.closes(line):
                self.fence = None
            return True

        if self.verbatim is not None:
            if re.match(r'[ \t]*\\end\{%s\}' % re.escape(self.verbatim), line):
                self.verbatim = None
            return True

        self.fence = (Fence.opens(line)
                      or self.behind_a_marker(line, blank_before))
        if self.fence is not None:
            return True

        match = VERBATIM_BEGIN_RE.match(line)
        if match:
            self.verbatim = match.group(1)
            return True

        return False

    @staticmethod
    def behind_a_marker(line, blank_before):
        """behind_a_marker(str, bool) -> Fence or None

The fence `line` opens behind a list marker, measured from the item's
content column so that its closer lines up with it.
"""
        match = LIST_FENCE_RE.match(line)
        if not match:
            return None
        # A list interrupts a paragraph only when it is a bullet, or is
        # ordered and starts at 1; otherwise '2. ```C' under a line of
        # prose is that paragraph continuing and the backticks are a code
        # span.  Knowing which needs the line before, and the line before
        # is the one thing a scanner has that a pattern does not.
        if not blank_before and match.group('number') not in (None, '1'):
            return None
        prefix = match.group('prefix')
        fence = Fence.opens(line[len(prefix):])
        return fence and Fence(' ' * indent_width(prefix), fence.marker)


# An image, with an optional title and an optional attribute list:
#   ![alt](figure.png "title"){ width=0.8 }
# Claimed whole, so that the attributes do not reach LaTeX as stray text.
IMAGE_RE = re.compile(r"""
    !\[(?P<alt>[^\]]*)\]
    \([ \t]*<?(?P<dest>[^)\s>]*)>?
    (?:[ \t]+(?P<quote>["'])(?P<title>.*?)(?P=quote))?
    [ \t]*\)
    (?:[ \t]*\{(?P<attrs>[^{}]*)\})?
""", re.VERBOSE)

# One item of an image's attribute list: 'width=0.8' or a bare flag.
IMAGE_ATTRIBUTE_RE = re.compile(r"""[ \t]*(?:
      (?P<key>[-\w]+)[ \t]*=[ \t]*(?P<value>"[^"]*"|'[^']*'|[^\s}]+)
    | (?P<flag>[-.#\w]+)
)""", re.VERBOSE)

# Keys measured against the slide, so a bare number is a fraction of it.
IMAGE_LENGTHS = {'width': 'textwidth', 'height': 'textheight'}

# An environment directive, '@column 0.3' ... '@end column'.  The contents
# are Markdown; write \begin{...} instead when they should be left alone.
# Indented as far as it likes: four spaces used to make a code block, so
# the cap was CommonMark's rather than ours, and with that rule gone there
# is nothing left for it to protect.  A directive lines up with the list
# item or the column it belongs to, which is where an author puts it.
# A name may end in a star, '@align*', which is part of the environment's
# name and not an argument: it used to be read as one, and '@align*' came
# out as '\begin{align}{*}', numbered, with a '{*}' in its first row (#62).
DIRECTIVE_RE = re.compile(
    r'[ \t]*@(?P<name>[A-Za-z][-\w]*\*?)(?P<args>.*)$', re.MULTILINE)
DIRECTIVE_END_RE = re.compile(
    r'[ \t]*@end(?:[ \t]+(?P<name>[A-Za-z][-\w]*\*?))?[ \t]*$',
    re.MULTILINE)

# A beamer overlay specification, '<2->', allowed in front of the arguments.
OVERLAY_RE = re.compile(r'(<[^>\n]*>)[ \t]*')

# An ATX heading, which closes any directive still open: a frame boundary is
# as far as an environment can reach.
HEADING_LINE_RE = re.compile(r'[ \t]{0,3}#{1,6}(?:[ \t]|$)')

# '@preamble', which opens a block of LaTeX for the preamble rather than an
# environment on a slide.  Taken out of the source before marko runs, so
# that what is between the markers is nobody's Markdown.
PREAMBLE_OPEN_RE = re.compile(r'[ \t]*@preamble[ \t]*$')

# '@abstract' in a document, lifted out the same way into the abstract's
# place after the title.  Its contents are Markdown, so unlike a preamble's
# they are parsed -- later, on their own.  In a deck it is left alone, and
# is the ordinary directive it always was: beamer's abstract environment,
# where it is written.
ABSTRACT_OPEN_RE = re.compile(r'[ \t]*@abstract[ \t]*$')

# A bare number is a fraction of \textwidth, so '@column 0.3' is enough.
BARE_NUMBER_RE = re.compile(r'\d*\.?\d+$')

# A percentage, '20%', which pandoc users write for an image's width.
# Passed through, its '%' would open a LaTeX comment and swallow the rest of
# the line -- ']{f.png}' and all -- so it is read as the fraction it means.
PERCENT_RE = re.compile(r'(\d*\.?\d+)%$')

# Sugar, not semantics: an unlisted directive still works, you just write
# the brackets yourself.  A friendly argument becomes a width for these,
WIDTH_DIRECTIVES = frozenset(('column', 'minipage'))

# an optional [title] for these, since that is what theorem-likes take,
BRACKET_TITLE_DIRECTIVES = frozenset("""
    theorem lemma corollary definition example proof remark proposition
    claim fact observation conjecture
""".split())

# and a mandatory {title} for anything else, which is what block-likes want.

# Display maths, whose body is LaTeX rather than Markdown, like a
# \begin{...}: Markdown is never what is meant in there, where '*', '_' and
# '\\' mean something else, and reading it as Markdown turned a row's '\\'
# into '\' and ended the body in a blank line, a \par display maths refuses
# (#62).  The starred forms are these names with a '*'.
MATH_DIRECTIVES = frozenset("""
    equation align gather multline flalign alignat eqnarray displaymath
""".split())

# Directives that are a command rather than an environment: '@note' becomes
# \note{...}, so Markdown can be written inside something beamer spells as a
# macro argument.
COMMAND_DIRECTIVES = frozenset(('note', 'alert', 'only', 'uncover', 'visible',
                                'invisible'))

# What only a slide means, refused in a document rather than passed on: a
# document is an article and nothing else, and its template loads nothing
# of beamer's, so each of these would be an 'Undefined control sequence' at
# best.  The converter names them instead, every one, and writes nothing.
# Overlays are the rest of the family, '\item<2>' and '@block<2>', and are
# recognised by their shape rather than listed.  '\note' is here and '@note'
# is not: a document makes a box of the directive, and has no command for
# the raw spelling to reach.
SLIDE_ONLY_COMMANDS = frozenset('''
    pause pausex xpause only uncover visible invisible alt temporal onslide
    action alert structure note againframe frametitle framesubtitle
    framezoom beamerdefaultoverlayspecification setbeamertemplate
    setbeamercolor setbeamerfont setbeamercovered setbeamersize usetheme
    usecolortheme usefonttheme useinnertheme useoutertheme backupbegin
    backupend
'''.split())
SLIDE_ONLY_ENVIRONMENTS = frozenset('''
    frame onlyenv altenv overlayarea overprint actionenv visibleenv
    uncoverenv invisibleenv
'''.split())
SLIDE_ONLY_DIRECTIVES = (SLIDE_ONLY_ENVIRONMENTS
                         | (COMMAND_DIRECTIVES - {'note'}))

# A beamer overlay specification as it follows a command or an environment
# -- '<2->', '<+->', '<.(1)->', '<1-2|alert@2>' -- or opens an optional
# argument, '[<+->]'.  Narrower than OVERLAY_RE, which only ever looks at a
# directive's line: in running LaTeX a '<' may be a less-than, so to count
# a specification has to hold a digit, a '+' or a '.'.
OVERLAY_SPEC = r'<(?=[^<>\n]*[\d+.])[-+\d.,|()@ a-z]*>'
OVERLAY_SPEC_RE = re.compile(OVERLAY_SPEC)
OVERLAY_AFTER_RE = re.compile(
    r'(\\(?:begin\{[^{}\n]*\}|(?P<name>[A-Za-z@]+)\*?))'
    r'(?P<spec>' + OVERLAY_SPEC + r')')

# The commands beamer reads an overlay specification after, as its user
# guide lists them, so that only those are refused with one in a document:
# '\ldots<3>' is an ellipsis and a '<3>', and no business of beamer's.
# Every environment may be given one, '\begin{block}<2>', so those are not
# listed and are refused whatever their name.
OVERLAY_COMMANDS = SLIDE_ONLY_COMMANDS | frozenset('''
    item bibitem textbf textit textsl textrm textsf texttt textmd textup
    textsc textnormal emph color textcolor includegraphics hyperlink
    hypertarget label part section subsection subsubsection newcommand
    renewcommand newenvironment renewenvironment
'''.split())
# A macro element as the parser hands it over, '\item' with nothing after
# it, which is the only shape an overlay can follow in running text.
BARE_COMMAND_RE = re.compile(r'\\([A-Za-z@]+)\*?$')
OVERLAY_OPTION_RE = re.compile(r'\[' + OVERLAY_SPEC + r'\]')
# One control sequence at a time, so that '\\pause' -- a line break, then
# the word -- is read as TeX reads it and not as '\pause'.
LATEX_TOKEN_RE = re.compile(r'\\(?:([A-Za-z@]+)|.)', re.DOTALL)
LATEX_BEGIN_RE = re.compile(r'\\begin\{([^{}\n]*)\}')

# The line that divides a conditional's two branches.  Alone on its line,
# like '@end', since it is a marker rather than a directive with contents.
DIRECTIVE_ELSE_RE = re.compile(r'[ \t]*@else[ \t]*$', re.MULTILINE)

# Directives that keep or drop what they hold, according to a metadata
# variable: '@if handout' keeps it when handout is set, '@ifnot handout'
# when it is not.  The value is read the way every other flag is, so
# 'false', 'no', 'off', '0' and empty are not set, and '-V handout=true'
# works as well as the metadata block.
#
# The same two names are keys of a slide's own block, where they keep or
# drop the whole slide: a heading closes a directive, so '@ifnot' cannot
# reach past the slide it is written in, and the block is the one thing
# that speaks for a slide as a whole.
CONDITIONAL_DIRECTIVES = {'if': True, 'ifnot': False}

# Directives where repeating the name closes the previous one instead of
# nesting inside it, so a row of columns needs no @end between them.
SIBLING_DIRECTIVES = frozenset(('column',))

# Arguments supplied when a directive is given none.  Without [T] beamer
# centres the columns against each other, so a short column of code ends up
# floating in the middle beside a tall table.  Write '@columns[c]' for the
# centred behaviour.
#
# A block-like takes its title as a mandatory argument, so '@block' with no
# title has to say '{}': left out, beamer took the first word of the body
# for the title, and so would the box a document makes of it.
DIRECTIVE_DEFAULT_ARGUMENTS = {'columns': '[T]', 'block': '{}',
                               'alertblock': '{}', 'exampleblock': '{}'}

# A LaTeX macro call: \name, \name*, \name[opt]{arg}, \name{a}{b}.  Regular
# expressions cannot count, so brace nesting is spelled out to three levels,
# which covers anything written by hand.
BRACED = r'\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}'
MACRO = r'\\[A-Za-z@]+\*?(?:\[[^\]\n]*\])?(?:' + BRACED + r')*'

# A line holding nothing but macro calls, e.g. '\pausex' or '\medskip'.
MACRO_LINE_RE = re.compile(r'[ \t]*(?:' + MACRO + r'[ \t]*)+$', re.MULTILINE)

# A pipe table's columns, by the alignment the delimiter row's colons give:
# as they are in a 'tabular', and as 'X' columns of a 'tabularx' when the
# table is too wide for its text not to wrap.
TABLE_COLUMNS = {None: 'l', 'left': 'l', 'center': 'c', 'right': 'r'}
TABLE_WRAP_COLUMNS = {
    None: '>{\\raggedright\\arraybackslash}X',
    'left': '>{\\raggedright\\arraybackslash}X',
    'center': '>{\\centering\\arraybackslash}X',
    'right': '>{\\raggedleft\\arraybackslash}X',
}

# How wide a pipe table's row may be in the source before its text wraps,
# pandoc's 'columns' default.
TABLE_WRAP_WIDTH = 72

# The start of a LaTeX environment, '\begin{tabularx}'.
BEGIN_ENV_RE = re.compile(r'[ \t]*\\begin\{([A-Za-z@*]+)\}')

# An ordered list's marker, extending CommonMark's '1.' and '1)' with the
# lettered and roman forms a slide actually wants: '(a)', 'b)', '(iv)', '(1)'.
#
# A letter or a numeral is accepted only against a parenthesis, never as
# 'A.', which would turn a line beginning 'A. Turing wrote' into a list.  The
# bare '1.' keeps its CommonMark meaning, parentheses and all.
ROMAN_RE = re.compile(
    r'(?i)m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$')
ROMAN_VALUES = {'i': 1, 'v': 5, 'x': 10, 'l': 50, 'c': 100, 'd': 500,
                'm': 1000}
LETTERED = r'[A-Za-z]|[ivxlcdm]{2,}|[IVXLCDM]{2,}'
LIST_MARKER_RE = re.compile(
    r' {,3}(\((?:\d{1,9}|' + LETTERED + r')\)'
    r'|(?:' + LETTERED + r')\)'
    r'|\d{1,9}[.)]'
    r'|[*\-+])[ \t\n\r\f]')

# \setcounter needs the counter by name, and LaTeX has four.
ENUM_COUNTERS = ('enumi', 'enumii', 'enumiii', 'enumiv')

# A slide's own metadata block: '===', YAML, and a closing '---'.
#
# The opener is not '---' on purpose.  A '---' starts a slide, and two of
# them with a slide between have exactly the shape of a block, so an opener
# of '---' had to be told from a pair of breaks by guesswork -- and the first
# cut of this got it wrong and ate the slide between every pair.  '===' says
# at the opening line which of the two this is, and a pair of breaks can no
# longer be a block at all.  A bare '===' is left alone: it is the block that
# starts a slide, and a slide wanting no settings needs no block.
# The content is a run of *non-blank* lines that are not a fence of their
# own, which keeps a block from reaching past the slide it belongs to.
SLIDE_METADATA_RE = re.compile(
    r'(?m)===[ \t]*\n'
    r'((?:(?!(?:---|\.\.\.|```|~~~)[ \t]*$)[^\n\S]*\S[^\n]*\n)+?)'
    r'(?:---|\.\.\.)[ \t]*(?:\n|\Z)')

# Keys a slide's metadata block understands.  Anything else is ignored, since
# a slide has no template to pass it to.
SLIDE_METADATA_KEYS = ('title', 'label', 'options', 'itemsep',
                       'part', 'section', 'subsection') + tuple(
                           CONDITIONAL_DIRECTIVES)

# Metadata values that become prose on a slide, and are therefore parsed as
# Markdown.  Everything else -- a theme, header-includes, a colour -- reaches
# the template exactly as YAML read it.
MARKDOWN_METADATA = ('title', 'subtitle', 'author', 'institute', 'date',
                     'short-title', 'short-author', 'short-institute',
                     'short-date', 'toc-title')

# Environments and macros that typeset their contents verbatim, so that a
# frame containing raw LaTeX still gets [fragile].
VERBATIM_RE = re.compile(r'\\begin\{(?:lstlisting|verbatim|Verbatim|alltt'
                         r'|minted|semiverbatim)\}|\\verb|\\lstinline')

# What an editor that announces UTF-8 writes before the first character.
# Only ever stripped at the very start of a document: anywhere else U+FEFF
# is a zero-width no-break space and belongs to whoever typed it.
BYTE_ORDER_MARK = '\ufeff'

# A YAML metadata block, fenced by '---' and closed by '---' or '...'.  Only
# recognized at the very start of the document, where CommonMark would
# otherwise see a thematic break.
FRONTMATTER_RE = re.compile(r"""\A---[ \t]*\r?\n              # opening fence
                                (.*?)                         # the YAML itself
                                ^(?:---|\.\.\.)[ \t]*\r?$\r?\n?  # closing fence
                             """, re.DOTALL | re.MULTILINE | re.VERBOSE)

# Two ways to disable a metadata line, neither of which YAML would take.
# An HTML comment, '<!--lang: en-->', because it is legal Markdown; and a
# '%' line, because that is this format's own comment everywhere else and
# a deck should not have to remember where it stops working.  ('%' opens a
# YAML directive, so it cannot simply be left to the parser.)
# The '%' half is anchored to column 0, where a YAML directive would be,
# and the HTML half is not.  Blind to indentation it reached inside values:
# a quoted title continued onto a line beginning '%' lost that line, and
# what was left was an unterminated string and 'cannot parse the metadata
# block'.  A '%' that deep is a per cent sign in somebody's sentence.
YAML_COMMENT_RE = re.compile(
    r'(?m)^(?:[ \t]*<!--.*?-->[ \t]*|%.*)$\n?')


###########################################
def find_template():
    """find_template() -> str

Returns the path to the default template: the one named by $JIMBEAMER_TEMPLATE
if set, otherwise the one shipped next to this script.
"""
    from_env = os.environ.get(TEMPLATE_ENV_VAR)
    if from_env:
        return from_env

    # Package data: installed, this module lives in site-packages and the
    # command in bin/, so there is no script to sit beside any more.
    return str(importlib.resources.files(__package__) / DEFAULT_TEMPLATE)


###########################################
def document_class(meta):
    """document_class(dict) -> str

The LaTeX class the metadata asks for, 'beamer' unless it says otherwise.
Anything else is a document: headings become sections, not frames.
"""
    return scalar(meta.get('documentclass') or 'beamer') or 'beamer'


###########################################
def top_level(meta):
    """top_level(dict) -> str

The sectioning command a '#' opens in a document: what 'top-level' names,
or \\chapter for a class that has chapters and \\section for any other.
"""
    asked = scalar(meta.get('top-level') or '').strip().lstrip('\\')
    if asked in DOCUMENT_SECTIONING:
        return asked
    if asked:
        print("%s: warning: unknown top-level '%s'; known: %s"
              % (PROG, asked, ', '.join(DOCUMENT_SECTIONING[:3])),
              file=sys.stderr)
    return 'chapter' if document_class(meta) in CHAPTER_CLASSES else 'section'


###########################################
def read_shipped(name):
    """read_shipped(str) -> str: a template shipped with the package."""
    return (importlib.resources.files(__package__) / name).read_text(
        encoding='utf-8')


###########################################
def same_file(one, other):
    """same_file(str, str) -> bool

Whether two paths lead to the same file.  os.path.samefile() needs both to
exist, which the output usually does not, so the names are normalized instead
and samefile() is only consulted when it can answer -- which is what catches a
symlink or a second mount.
"""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return (os.path.normcase(os.path.abspath(one))
                == os.path.normcase(os.path.abspath(other)))


###########################################
def open_file(parser, path, mode, standard=None, what='file'):
    """open_file(ArgumentParser, str, str, file, str) -> file

Opens `path' in `mode', or returns `standard' if the path is '-'.  Files are
UTF-8 regardless of the locale, since a deck is likely to contain accented
characters.  A path that cannot be opened is a usage error, reported through
`parser', which exits with status 2.
"""
    if path == '-' and standard is not None:
        # Make sure a piped deck is decoded as UTF-8 too.  Under pytest the
        # standard streams are replaced by objects without reconfigure().
        if hasattr(standard, 'reconfigure'):
            standard.reconfigure(encoding='utf-8')
        return standard

    try:
        return open(path, mode, encoding='utf-8')
    except OSError as exc:
        parser.error("cannot open the %s '%s': %s"
                     % (what, path, exc.strerror))


###########################################
def open_output(parser, path, standard=None):
    """open_output(ArgumentParser, str, file) -> file

Opens the file the document is written to, or returns `standard' for '-'.

For a real path this is a *temporary* file beside it, which finish_output()
then renames over the target.  Opening the target itself would truncate it
here, before a byte of the input has been read, so a document that failed to
convert -- a broken metadata block is enough -- replaced the previous .tex
with an empty one.  Creating the temporary file in the same directory keeps
the early check that the path can be written at all, and makes the write
atomic into the bargain.
"""
    if path == '-' and standard is not None:
        if hasattr(standard, 'reconfigure'):
            standard.reconfigure(encoding='utf-8')
        return standard

    try:
        handle = tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', delete=False,
            dir=os.path.dirname(os.path.abspath(path)),
            prefix='.' + os.path.basename(path) + '.', suffix='.tmp')
    except OSError as exc:
        parser.error("cannot open the output file '%s': %s"
                     % (path, exc.strerror))

    # A temporary file is created 0600, which is not what writing a .tex
    # should leave behind.  Match the file being replaced where there is one,
    # and otherwise what a plain open() would have made.
    try:
        os.chmod(handle.name, stat.S_IMODE(os.stat(path).st_mode))
    except OSError:
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(handle.name, 0o666 & ~umask)

    return handle


###########################################
def finish_output(args):
    """finish_output(Namespace) -> None

Closes the output and, when it went to a temporary file, renames it over the
target.  os.replace() is atomic, so a reader never sees a half-written .tex.
"""
    if args.output_path is None:
        return

    args.output.close()
    os.replace(args.output.name, args.output_path)


###########################################
def discard_output(args):
    """discard_output(Namespace) -> None

Throws the temporary file away, leaving whatever was at the target alone.
"""
    if args.output_path is None:
        return

    args.output.close()
    try:
        os.remove(args.output.name)
    except OSError:
        pass


###########################################
def uses_minted(path):
    """uses_minted(str) -> bool: whether the document loads minted."""
    try:
        with open(path, encoding='utf-8') as handle:
            return bool(MINTED_USE_RE.search(handle.read()))
    except OSError:
        return False


###########################################
def minted_major():
    """minted_major() -> int or None

The major version of the minted.sty this TeX installation would load, or
None when it cannot be found or read.

Read for minted_needs_shell_escape(), which is the only thing that cares.
"""
    if not shutil.which('kpsewhich'):
        return None
    try:
        done = subprocess.run(['kpsewhich', 'minted.sty'],
                              stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL)
    except OSError:
        return None
    path = done.stdout.decode('utf-8', 'replace').strip().splitlines()
    if done.returncode or not path:
        return None
    try:
        with open(path[0], encoding='utf-8', errors='replace') as handle:
            # the banner is in the first few lines, and the file is large
            head = handle.read(4096)
    except OSError:
        return None
    match = MINTED_VERSION_RE.search(head)
    return int(match.group(1)) if match else None


###########################################
def restricted_shell_escape_commands():
    """restricted_shell_escape_commands() -> tuple

The commands this TeX installation lets a document run without being given
-shell-escape, as kpsewhich reports them.  Empty when it cannot be asked,
which reads as "nothing is allowed" and so errs toward passing the flag.
"""
    if not shutil.which('kpsewhich'):
        return ()
    try:
        done = subprocess.run(
            ['kpsewhich', '--var-value', 'shell_escape_commands'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return ()
    if done.returncode:
        return ()
    listed = done.stdout.decode('utf-8', 'replace').strip()
    return tuple(name.strip() for name in listed.split(',') if name.strip())


###########################################
def minted_needs_shell_escape():
    """minted_needs_shell_escape() -> bool

Whether a document loading minted has to be given -shell-escape.

minted 2 shells out to pygmentize, which the engine will not do unless
asked.  minted 3 runs 'latexminted' instead, which needs no such
permission -- but only where the installation lists it among the commands
restricted shell escape may run.  TeX Live added it in 2025; on an older
one, minted 3 stops with "not permitted with restricted shell escape",
and the flag is needed after all.

Both halves are read from the installation rather than assumed, because
granting it where it is not needed is a permission given for nothing, and
withholding it where it is needed is a build that does not run.
"""
    if (minted_major() or 2) < 3:
        return True
    return 'latexminted' not in restricted_shell_escape_commands()


###########################################
def run_latex(path, quiet=True):
    """run_latex(str, bool) -> int

Turns the generated .tex into a PDF and returns the exit status.

latexmk is preferred: it works out for itself how many passes are needed.
Failing that, pdflatex is run twice, which is what beamer needs before its
overlay and page counters settle.  On failure the errors are lifted out of
the .log, since the engine's own output buries them.
"""
    directory = os.path.dirname(os.path.abspath(path)) or '.'
    name = os.path.basename(path)
    flags = ['-interaction=nonstopmode', '-file-line-error']

    # Read from the document rather than the metadata, so that a deck
    # pulling minted in through '@preamble' is covered too -- and so that
    # nothing is granted to a document that never asked for it.
    if uses_minted(path) and minted_needs_shell_escape():
        flags.append('-shell-escape')

    if shutil.which('latexmk'):
        # -silent keeps its running commentary (and the harmless note about
        # the .nav file it is about to create) out of the way; errors still
        # reach the log, which is where we read them from anyway
        runs = [['latexmk', '-pdf'] + (['-silent'] if quiet else []) +
                flags + [name]]
    elif shutil.which('pdflatex'):
        runs = 2 * [['pdflatex'] + flags + [name]]
    else:
        print('%s: neither latexmk nor pdflatex found' % PROG, file=sys.stderr)
        return 1

    for command in runs:
        print('%s: %s %s' % (PROG, command[0], name), file=sys.stderr)
        done = subprocess.run(command, cwd=directory,
                              stdout=subprocess.DEVNULL if quiet else None)
        if done.returncode:
            report_latex_errors(os.path.join(
                directory, os.path.splitext(name)[0] + '.log'))
            return done.returncode

    return 0


###########################################
def report_latex_errors(log_path):
    """report_latex_errors(str) -> None

Prints the lines LaTeX marked as errors, and where to read the rest.

Two spellings, because run_latex() asks for -file-line-error: TeX rewrites an
error that has a line to blame as './deck.tex:150: Undefined control
sequence.' and leaves the rest -- a missing package, say -- beginning with
'!'.  Matching only the second is how an undefined macro used to produce no
message at all.
"""
    try:
        with open(log_path, encoding='utf-8', errors='replace') as handle:
            lines = handle.read().splitlines()
    except OSError:
        return

    for line in lines:
        if line.startswith('!') or FILE_LINE_ERROR_RE.match(line):
            print('  %s' % line, file=sys.stderr)

    print('%s: see %s' % (PROG, log_path), file=sys.stderr)


###########################################
def strip_byte_order_mark(text):
    r"""strip_byte_order_mark(str) -> str

`text' without a byte-order mark in front of it.

A deck written by an editor that marks its UTF-8 begins with U+FEFF, and
that character is not whitespace, so the first line of the deck stopped
being whatever it was: Fence.OPEN_RE begins '[ \t]*', which the mark does
not match, so a deck opening with '~~~' had no fence in it at all and its
markup reached LaTeX as prose.  Nothing complained, which is what made it
worth a function: pdflatex builds that document, typesets the '~~~' as
three non-breaking spaces and the mark as nothing, and the slide comes out
holding the listing's text with the listing gone.  FRONTMATTER_RE is
anchored with \A, so a metadata block went the same way -- the deck lost
its title and had the YAML typeset on the first slide instead, the '---'
having become a setext heading.  vim takes the mark off into its 'bomb'
option and colours a fence, which is how the disagreement was found.

Only at the start of the document.  A U+FEFF further in is a zero-width
no-break space that somebody meant to type.
"""
    if text.startswith(BYTE_ORDER_MARK):
        return text[len(BYTE_ORDER_MARK):]
    return text


###########################################
def split_frontmatter(text):
    """split_frontmatter(str) -> (dict, str)

Splits the leading YAML metadata block off `text' and returns the parsed
metadata together with the remaining Markdown body.  A document without a
metadata block yields an empty dict and the text unchanged.

The block is replaced by as many blank lines as it occupied, so that line
numbers in the body still match the input file.
"""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text

    try:
        meta = yaml.safe_load(YAML_COMMENT_RE.sub('', match.group(1)))
    except yaml.YAMLError as exc:
        sys.exit("%s: cannot parse the metadata block: %s" % (PROG, exc))

    if meta is None:            # an empty metadata block
        meta = {}
    if not isinstance(meta, dict):
        sys.exit("%s: the metadata block must be a mapping, got %s"
                 % (PROG, type(meta).__name__))

    return meta, '\n' * match.group(0).count('\n') + text[match.end():]


###########################################
def normalize_newlines(text):
    """normalize_newlines(str) -> str

`text' with every line ending spelled as a newline, which is what marko
makes of it anyway: its own preprocessing turns a CRLF, a lone carriage
return and a form feed into one before a block parser sees the document.

The two passes that run before marko have to see the lines marko will see,
and a deck arriving over stdin -- this command's default input -- still
has its carriage returns.  A named file does not: open() is in text mode
and translates them.  stdin is not opened but reconfigured, and the
standard streams are created with newline='\\n' rather than universal
newlines, so nothing translates anything there.

With the carriage return still on the line, '@preamble' and '@end
preamble' both end in '[ \\t]*$' and so matched neither: a CRLF deck had
its preamble block left where it was written and reaching LaTeX as
'\\begin{preamble}', an environment nothing defines.  Narrowing the
closing fence to spaces and tabs would have added the listing to that
tally -- closed for marko, still open for the passes, which is the
three-way disagreement Fence exists to end.

The form feed is on the list because marko's is.  CommonMark ends a line
on neither it nor a vertical tab, but marko does end one on a form feed,
so a '```' followed by one closes the listing for the parser whatever this
module thinks of it; translating it here is what keeps the passes of the
same opinion.  It changes nothing downstream, the text they hand on being
preprocessed by marko in any case.
"""
    return text.replace('\r\n', '\n').replace('\r', '\n').replace('\f', '\n')


###########################################
def split_preamble(text):
    """split_preamble(str) -> (str, str)

The '@preamble' blocks of `text', joined in the order they were written,
and the rest: see split_blocks().
"""
    pieces, text = split_blocks(text, 'preamble', PREAMBLE_OPEN_RE,
                                markdown=False)
    return ''.join(pieces).strip('\n'), text


###########################################
def split_abstract(text):
    """split_abstract(str) -> (str, str)

A document's '@abstract' block, and the rest: see split_blocks().

There is one abstract.  A second block is reported and left out rather
than joined to the first: two places in a document each saying "this is
the abstract" is a mistake, and which of them was meant is not something
to guess.
"""
    pieces, text = split_blocks(text, 'abstract', ABSTRACT_OPEN_RE,
                                markdown=True)
    if len(pieces) > 1:
        print("%s: warning: a document has one '@abstract'; the %d after the"
              ' first %s left out' % (PROG, len(pieces) - 1,
                                      'is' if len(pieces) == 2 else 'are'),
              file=sys.stderr)
    return (pieces[0].strip('\n') if pieces else ''), text


###########################################
def split_blocks(text, name, opener, markdown):
    """split_blocks(str, str, re.Pattern, bool) -> ([str], str)

Takes the blocks `opener' starts, '@preamble' or '@abstract', out of `text'
and hands them back, one string each, with what is left of the document.
Whether several are joined or one is an error is the caller's business.

This runs before marko, and before the comment stripper.  A preamble's
contents are LaTeX and are not read as anything else, so a '%' line in
there is a LaTeX comment and stays one.  An abstract's are Markdown and are
parsed later on their own, comments and all -- which is what `markdown'
says, and why a fence inside one is still a fence, whose quoted '@end' does
not close the block.

A block inside a fenced code block or a hand-written verbatim environment is
not one of these, for the same reason a '%' there is not a comment.  A
heading ends one, as it ends a directive, so that a missing '@end' costs a
slide rather than the rest of the deck.
"""
    pieces, kept = [], []
    block = None                # the lines of the block being collected
    scanner = LiteralScanner()

    for line in text.splitlines(keepends=True):
        if block is not None:
            if markdown and scanner.feed(line):
                block.append(line)      # a listing's line, whatever it says
                continue
            end = DIRECTIVE_END_RE.match(line)
            if end and end.group('name') in (None, name):
                pieces.append(''.join(block))
                block = None
                continue
            if HEADING_LINE_RE.match(line):
                print("%s: warning: '@%s' was never closed" % (PROG, name),
                      file=sys.stderr)
                pieces.append(''.join(block))
                block = None
                kept.append(line)
                continue
            block.append(line)
            continue

        # Not while collecting a preamble: the scanner is asked below the
        # test above, so a fence inside an '@preamble' is LaTeX like the
        # rest of it and leaves no state behind.
        if scanner.feed(line):
            kept.append(line)
            continue

        if opener.match(line):
            block = []
            continue

        kept.append(line)

    if block is not None:
        print("%s: warning: '@%s' was never closed" % (PROG, name),
              file=sys.stderr)
        pieces.append(''.join(block))

    return pieces, ''.join(kept)


###########################################
def strip_comments(text):
    """strip_comments(str) -> str

Removes whole-line '%' comments before marko sees them, so that a note to
yourself never reaches the output at all.  A line counts as a comment when
its first character other than whitespace is a '%'.

An HTML comment is removed the same way when one opens the line: every
line from there through the one holding the '-->', whole, as CommonMark
would have taken them into an HTML block and the renderer dropped them.
Left as a block, it ended the list it was written in, so '* one', a
comment, '* two' made two lists.  The lines inside are not scanned: a
fence in a commented-out slide is commented out too.

The line is removed rather than blanked: a blank line would end a paragraph
and make a list loose, so blanking would let a comment change the slide
around it.  Line numbers therefore shift, which nothing reports on yet.

Two places a leading '%' is content and is left alone: inside a fenced code
block, where it may be Matlab or a printf format, and inside a verbatim
LaTeX environment written out by hand.  An inline '%' partway along a line
is also left alone -- it would be too easy to eat the rest of an
`inline code` span -- and still reaches LaTeX, where it is still a comment.
"""
    kept = []
    scanner = LiteralScanner()
    in_html_comment = False

    for line in text.splitlines(keepends=True):
        if in_html_comment:
            in_html_comment = '-->' not in line
            continue
        if scanner.feed(line):
            kept.append(line)
        elif HTML_COMMENT_OPEN_RE.match(line):
            opened = line.index('<!--') + len('<!--')
            in_html_comment = '-->' not in line[opened:]
        elif not COMMENT_LINE_RE.match(line):
            kept.append(line)

    return ''.join(kept)


###########################################
def roman_value(text):
    """roman_value(str) -> int"""
    total = largest = 0
    for char in reversed(text.lower()):
        value = ROMAN_VALUES[char]
        total += -value if value < largest else value
        largest = max(largest, value)
    return total


###########################################
def split_marker(bullet):
    """split_marker(str) -> (str, str) or (None, None)

An ordered list marker as its delimiter and the text inside it: '(a)' is
('(%s)', 'a'), '2.' is ('%s.', '2').  (None, None) for a bullet.
"""
    if bullet.startswith('(') and bullet.endswith(')'):
        return '(%s)', bullet[1:-1]
    if bullet.endswith(')'):
        return '%s)', bullet[:-1]
    if bullet.endswith('.'):
        return '%s.', bullet[:-1]
    return None, None


###########################################
def marker_value(body, counter):
    """marker_value(str, str) -> int or None

What a marker counts to when read in a given style, or None when it cannot
be read that way at all.
"""
    if counter == '1':
        return int(body) if body.isdigit() else None

    if counter in ('i', 'I'):
        if not ROMAN_RE.match(body):
            return None
        if body.islower() != (counter == 'i'):
            return None
        return roman_value(body)

    if len(body) != 1 or not body.isalpha():
        return None
    if body.islower() != (counter == 'a'):
        return None
    return ord(body.lower()) - ord('a') + 1


###########################################
def list_marker(bullet, counter=None):
    """list_marker(str, str) -> (str, str, int) or None

The delimiter, counter and value of an ordered list's marker, or None for a
bullet: '(a)' is ('(%s)', 'a', 1), '2.' is ('%s.', '1', 2) and '(iv)' is
('(%s)', 'i', 4).

The counter is the character beamer reads as "number it this way", which is
why the author writing the first label is all it takes to set them all: it
is passed through as the list's template and nothing else is.  The
delimiter is not sent to beamer -- it is here to tell '(a)' from 'a)', two
lists rather than one, which is same_list_family()'s business.

With `counter' given the marker is read in that style, which is how a list
goes on: the first marker settles what the list is, and '(v)' after '(iv)'
is then five rather than the twenty-second letter.  Settling it per marker
instead would end a roman list at (v), and again at (x).

Deciding it the first time, a lone 'i' is roman, since that is what anyone
writing '(i)' means; every other single letter is alphabetic.  Ambiguity has
to fall somewhere, and a list that opens at (v) is rarer than one that opens
at (i).
"""
    delimiter, body = split_marker(bullet)
    if not body:
        return None

    if counter is None:
        if body.isdigit():
            counter = '1'
        elif (len(body) > 1 or body.lower() == 'i') and ROMAN_RE.match(body):
            counter = 'i' if body.islower() else 'I'
        elif len(body) == 1 and body.isalpha():
            counter = 'a' if body.islower() else 'A'
        else:
            return None

    value = marker_value(body, counter)
    return None if value is None else (delimiter, counter, value)


###########################################
def same_list_family(bullet, other):
    """same_list_family(str, str) -> bool

Whether `bullet' continues the list `other' opened.  Two bullets agree when
they are the same character, as CommonMark says.  A number agrees when it is
written the same way and can be read in the style the list is already using,
so '(a)' and 'a)' start two lists while '(iv)' and '(v)' continue one.
"""
    opened = list_marker(other)
    if opened is None:
        return list_marker(bullet) is None and bullet == other

    delimiter, counter, _ = opened
    here = list_marker(bullet, counter)
    return here is not None and here[0] == delimiter


###########################################
def as_list(value):
    """as_list(object) -> list

Wraps a lone metadata value in a list, so that 'author: X' and a YAML list of
authors can be handled the same way.
"""
    if value is None or value == '':
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def highlighter_of(meta):
    """highlighter_of(dict) -> str

Which of HIGHLIGHTERS the deck asked for, 'listings' by default.  An
unknown name is reported and falls back, rather than quietly producing a
document that will not compile.
"""
    name = str((meta or {}).get('highlighter') or 'listings').strip().lower()
    if name not in HIGHLIGHTERS:
        print("%s: warning: unknown highlighter '%s'; known: %s"
              % (PROG, name, ', '.join(HIGHLIGHTERS)), file=sys.stderr)
        return 'listings'
    return name


def as_bool(value, default=False):
    """as_bool(object, bool) -> bool

Reads a metadata flag.  YAML gives us a real boolean, but -V on the command
line can only give a string, so 'false' and friends have to be understood
rather than taken as a non-empty and therefore true string.
"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in ('', 'false', 'no', 'off', '0')
    return bool(value)


###########################################
def build_variables(meta, slides, document=False):
    """build_variables(dict, str, bool) -> dict

Turns the document metadata into the substitution mapping for the template.

Every variable the shipped template mentions is guaranteed to be present, so
that no '$name' can leak into the LaTeX output.  Metadata keys are passed
through as they are, which lets a custom template use anything from the
metadata block.

`document' says the body is a document's rather than a deck's, which
changes what the computed blocks are: \\maketitle rather than a title frame,
and so on.
"""
    variables = dict(TEMPLATE_DEFAULTS)

    for key, value in meta.items():
        if value is None:               # e.g. a bare 'logo:' with no value
            continue
        if key in JOINED_WITH_AND:
            value = ' \\and '.join(str(item) for item in as_list(value))
        elif isinstance(value, (list, tuple)):
            value = '\n'.join(str(item) for item in value)
        variables[key] = value
        if '-' in key:
            # string.Template only recognizes identifiers, so
            # 'header-includes' has to be reachable as '$headerincludes'
            variables[key.replace('-', '')] = value

    # Options for \documentclass, as one string: an empty one would leave a
    # stray comma behind, which LaTeX complains about.
    # A document's template asks xcolor for dvipsnames itself, and an
    # article has no aspect ratio to set.
    options = [] if document else ['dvipsnames']
    if meta.get('fontsize'):
        options.append(str(meta['fontsize']))
    ratio = aspect_ratio(meta.get('aspectratio'))
    if ratio and not document:
        options.append('aspectratio=%s' % ratio)
    options.extend(str(option) for option in as_list(meta.get('classoption')))
    variables['classoptions'] = ','.join(options)

    # A short form the deck gives explicitly is kept even when it is empty:
    # 'short-institute: ""' is how you say "leave the affiliation out of the
    # footline", and falling back to the long form there would do the
    # opposite of what it asks.  A key present with no value at all
    # ('short-institute:') counts as not given, since YAML reads it as None.
    supplied = set()
    for key, value in meta.items():
        if value is not None:
            supplied.add(key.replace('-', ''))

    for short, long in SHORT_FORMS:
        if short not in supplied:
            variables[short] = TITLE_BREAK_RE.sub(
                ' ', str(variables[long])).strip() if long else ''

    # A title page, unless the deck has no title to put on one or asks not
    # to have it.  The template cannot decide this itself: string.Template
    # has no conditionals, so the choice is made here and the variable is
    # either the frame or nothing at all.
    if as_bool(meta.get('titlepage'), bool(variables['title'])):
        variables['titlepage'] = ('\\maketitle' if document
                                  else '\\frame{\\titlepage}')
    else:
        variables['titlepage'] = ''

    # A separator slide for every section, on by default as in pandoc: a deck
    # with no sections registers hooks that never fire, so it costs nothing.
    if as_bool(meta.get('section-titles'), True) and not document:
        variables['sectionpages'] = SECTION_PAGE_HOOKS
    else:
        variables['sectionpages'] = ''

    # One page per frame: \pausex is defined in terms of \xpause, so
    # emptying the one silences both and the overlays collapse.  Overlay
    # specifications written out by hand ('<2->') are untouched; beamer's own
    # 'classoption: handout' is the blunter instrument for those.
    if as_bool(meta.get('handout'), False):
        variables['handout'] = '\\renewcommand{\\xpause}{}'
    else:
        variables['handout'] = ''

    # A table of contents, off by default -- it is only worth a slide once
    # the deck has sections to list.
    if as_bool(meta.get('toc'), False) and document:
        variables['toc'] = '\\tableofcontents'
    elif as_bool(meta.get('toc'), False):
        # 'toc-title' cannot be a template variable of its own: the hyphen is
        # not an identifier, so string.Template could never reach it.
        variables['toc'] = ('\\begin{frame}\n\\frametitle{%s}\n'
                            '\\tableofcontents\n\\end{frame}'
                            % (meta.get('toc-title') or DEFAULT_TOC_TITLE))
    else:
        variables['toc'] = ''

    # 'linkstyle: plain' leaves a link marked by its colour alone, which
    # is what the deck gets if it also turns colorlinks off: nothing.
    style = str(meta.get('linkstyle') or 'underline').strip().lower()
    if style in ('none', 'false', ''):
        style = 'plain'
    if style not in LINK_STYLES:
        print("%s: warning: unknown linkstyle '%s'; known: %s"
              % (PROG, style, ', '.join(sorted(LINK_STYLES))), file=sys.stderr)
        style = 'underline'
    variables['linkstyle'] = LINK_STYLES[style]

    # The package is loaded only for the deck that asked, since minted
    # shells out to pygmentize on every run of the engine.
    variables['minted'] = (MINTED_PREAMBLE
                           if highlighter_of(meta) == 'minted' else '')

    language = babel_language(meta.get('lang'))
    if language:
        variables['babel'] = '\\usepackage[%s]{babel}' % language
        if not document:
            variables['babel'] += '\n' + DECK_BABEL_GUARD

    # Margins and paper, a document's only: beamer sets its own page, and a
    # deck built from the same source as the notes says nothing about it,
    # as a document says nothing about 'theme:'.  A string is the options
    # as written, 'margin=2cm,a4paper', and a list one option an item, as
    # pandoc takes it.
    geometry = [str(option) for option in as_list(meta.get('geometry'))
                if option is not None and str(option).strip()]
    if geometry and document:
        variables['geometry'] = ('\\usepackage[%s]{geometry}'
                                 % ','.join(geometry))

    # A class's \maketitle knows a title, authors and a date, and no more;
    # the subtitle and the institute are fitted in where they would sit on
    # a deck's title page: under the title, and between the authors and the
    # date.  The institutes are a line each -- \and only means anything
    # among the authors.
    variables['maketitletitle'] = variables['title']
    if meta.get('subtitle'):
        variables['maketitletitle'] += ('\\\\[0.5ex]\n\\large %s'
                                        % meta['subtitle'])
    lines = ['{\\normalsize %s}' % item
             for item in as_list(meta.get('institute')) if item]
    if variables['date']:
        lines.append(str(variables['date']))
    variables['maketitledate'] = '\\\\[1ex]\n'.join(lines)

    variables['documentclass'] = document_class(meta)
    # 'body' is the name a document's template knows it by; a deck's says
    # 'slides', and every custom template written so far says that too
    variables['slides'] = variables['body'] = slides
    return variables


###########################################
def aspect_ratio(value):
    """aspect_ratio(object) -> str or None

beamer's spelling of an aspect ratio, None for none or one it does not know.

'aspectratio: 16:9' is what people write, and YAML 1.1 reads it as a
number in base 60 -- 16 * 60 + 9 = 969 -- so a number beamer does not know
is read back that way before it is given up on.  Quoted, '16:9' and
'16/9' are taken apart as written.  Whatever is left over is reported and
left out, so the deck gets beamer's default, 4:3, rather than a page
nobody asked for.
"""
    if value is None or isinstance(value, bool) or value == '':
        return None
    # '1.41:1' is how beamer's manual writes the one that is not a pair of
    # whole numbers
    written = re.sub(r':1$', '', str(value).strip().lower())
    candidates = [re.sub(r'[\s:/.x]', '', written)]
    if isinstance(value, int) and value >= 60:
        candidates.append('%d%d' % divmod(value, 60))
    for candidate in candidates:
        if candidate in BEAMER_ASPECT_RATIOS:
            return candidate
    print("%s: warning: aspectratio %s is not one beamer knows, and is left"
          ' out; known: %s' % (PROG, value, ', '.join(
              '%s (%s)' % (ratio, ASPECT_RATIO_NAMES[ratio])
              for ratio in BEAMER_ASPECT_RATIOS)), file=sys.stderr)
    return None


###########################################
def babel_language(value):
    """babel_language(object) -> str or None

babel's name for the language a 'lang:' tag names, None for no tag at all.
A tag it cannot place is reported and left out rather than handed to babel,
which would stop the build over it.
"""
    if value is None or not str(value).strip():
        return None
    tag = str(value).strip().lower().replace('_', '-')
    for key in (tag, tag.split('-')[0]):
        if key in BABEL_LANGUAGES:
            return BABEL_LANGUAGES[key]
    if re.match(r'^[a-z]{4,}$', tag):
        return tag                      # babel's own name, 'czech'
    print("%s: warning: unknown lang '%s'; give babel's name for it"
          " instead, e.g. 'lang: czech'" % (PROG, value), file=sys.stderr)
    return None


###########################################
def parse_image_attributes(text):
    """parse_image_attributes(str) -> (dict, [str])

Parses an image's attribute list into keyed values and bare flags:

    'width=0.8 clip'  ->  ({'width': '0.8'}, ['clip'])

Pandoc classes and identifiers ('.plain', '#fig') are accepted and
discarded: \\includegraphics has nowhere to put them.
"""
    values, flags = {}, []

    position = 0
    text = (text or '').strip()
    while position < len(text):
        match = IMAGE_ATTRIBUTE_RE.match(text, position)
        if not match or match.end() == position:
            break                           # not an attribute list after all
        position = match.end()
        if match.group('key'):
            values[match.group('key')] = match.group('value').strip('\'"')
        elif not match.group('flag').startswith(('.', '#')):
            flags.append(match.group('flag'))

    return values, flags


###########################################
def split_directive_arguments(arguments):
    """split_directive_arguments(str) -> (overlay, kind, text)

Splits a directive's arguments into a beamer overlay specification and the
rest, and says how the rest is to be read:

    ''                  ->  ('',      'none',     '')
    '<2-> Results'      ->  ('<2->',  'friendly', 'Results')
    '[Pumping lemma]'   ->  ('',      'latex',    '[Pumping lemma]')
    '0.3'               ->  ('',      'friendly', '0.3')

'latex' arguments are handed to LaTeX exactly as written, which is what
makes an environment we have never heard of usable; 'friendly' ones are a
width or a title, and get interpreted.
"""
    arguments = arguments.strip()

    overlay = ''
    match = OVERLAY_RE.match(arguments)
    if match:
        overlay = match.group(1)
        arguments = arguments[match.end():].strip()

    if not arguments:
        return overlay, 'none', ''
    if arguments[0] in '[{<':
        return overlay, 'latex', arguments
    return overlay, 'friendly', arguments


###########################################
def parse_one_block(source):
    """parse_one_block(Source) -> BlockElement or None

Parses a single block, the way marko's own parse_source() does one turn of
its loop.  A container that ends at a marker of its own cannot use
parse_source(), which keeps going until no element matches at all.
"""
    elements = sorted(
        (element for element in source.parser.block_elements.values()
         if not element.virtual),
        key=lambda element: element.priority, reverse=True)

    for element in elements:
        if element.match(source):
            result = element.parse(source)
            if not hasattr(result, 'priority'):
                # parse() may return the arguments for the constructor
                # rather than the element itself
                result = element(result)
            return result

    return None


###########################################
class MathDisplay(marko.inline.InlineElement):
    """Display maths, '$$ ... $$'."""

    # above Math, so that '$$' is not read as an empty inline '$$'
    priority = 9
    pattern = re.compile(r'(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$')
    parse_children = False


class LatexMathDisplay(marko.inline.InlineElement):
    """Display maths in LaTeX's own spelling, '\\[ ... \\]', at the start of
a line.

Claimed for the same reason '$$...$$' is: so that Markdown never looks
inside.  Left to marko the '\\[' is an escaped bracket, a Literal whose
backslash render_literal() then drops -- so the maths became prose, silently,
and the contents were parsed as Markdown on the way.  That the renderer
*emits* this spelling for display maths made it worse: its own output was not
valid input to it.

Having a line to itself is what tells it from an escape.  '\\[' is also
CommonMark's escape for a literal bracket, and claiming it everywhere meant
a bracket could not be escaped at all: 'a citation \\[Smith 04\\]' came out
as a centred equation.  Display maths occupies its own line -- LaTeX breaks
the paragraph for it either way -- so that is what is required: nothing
before the opener but indentation, which is measured from the block the
line sits in, and nothing after the closer but blanks.  A line that merely *starts* with one
is not enough, or '\\[Clarke, Emerson 81\\] proved it' at the head of a
bullet would be an equation, and that is the shape a citation takes.
"""

    priority = 9
    pattern = re.compile(
        r'(?m)^[ \t]*(?<!\\)\\\[([\s\S]+?)(?<!\\)\\\][ \t]*$')
    parse_children = False


class LatexMath(marko.inline.InlineElement):
    """Inline maths in LaTeX's own spelling, '\\( ... \\)'.

As LatexMathDisplay, and like '$...$' it does not cross a newline, so an
unclosed one cannot run away with the rest of the paragraph.
"""

    priority = 9
    pattern = re.compile(r'(?<!\\)\\\(([^\n]+?)(?<!\\)\\\)')
    parse_children = False


class Math(marko.inline.InlineElement):
    """Inline maths, '$ ... $'.

Claimed before emphasis, which is what keeps '$pc_1 \\land pc_2$' intact:
left to marko those underscores would pair up into emphasis.  A newline ends
the search, so a stray '$' cannot run away with the rest of the paragraph.

The opening '$' may be neither preceded nor followed by another, so that a
'$$' opener is left to MathDisplay.  Without that, finditer() matched from
the *second* '$' of the opener and then again from the second '$' of the
closer, and that second match -- '$' plus whatever followed the display --
ran past the real inline maths after it.  The bogus token was dropped as
overlapping MathDisplay, but the region had been consumed, so the real maths
never got a token at all and its underscores became emphasis.  Two inline
spans written with nothing between them ('$x_1$$y_2$') are the cost: the
first is claimed, the second is left to pass through as text, which LaTeX
still typesets correctly.
"""

    priority = 8
    pattern = re.compile(r'(?<![\\$])\$(?!\$)((?:[^$\n\\]|\\.)+?)(?<!\\)\$')
    parse_children = False


class Graphic(marko.inline.InlineElement):
    """An image, claimed together with its attribute list.

Left to marko the '{ width=0.8 }' would be parsed separately as text and
end up in the output as a stray group next to \\includegraphics.

The title, '![](f.png "ignored")', has nowhere to go in LaTeX and is
dropped, as pandoc drops it; a caption comes from the alt text instead.
"""

    priority = 8
    pattern = IMAGE_RE
    # The whole image is claimed, but only the alt text becomes children, so
    # a caption may hold Markdown just as a directive's title may.
    parse_children = True
    parse_group = 'alt'

    def __init__(self, match):
        self.alt = match.group('alt')       # the raw text, to test emptiness
        self.dest = match.group('dest')
        self.title = match.group('title') or ''
        self.values, self.flags = parse_image_attributes(match.group('attrs'))


class Highlight(marko.inline.InlineElement):
    """Highlighted text, '==like this==', '=+=this==' or '=-=this=='.

The sign between the opening '='s picks the entry in HIGHLIGHTS, and so the
macro: `\\hlbl`, `\\hlgr` or `\\hlrd` unless the metadata names others.
Repeating the sign raises the level, '=++=this==', which picks among the
macros the metadata names for that sign; the signs may not be mixed.  The
plain highlight's sign is '=', so '===this==' is its second level, bold,
and each level above it a size larger.  The closer is '==' whatever the
opener was.  The delimiters may not sit against whitespace, as with '**';
a setext underline or a slide block's '===' is a line of nothing but '=',
so neither can open one.
"""

    # above emphasis, so that '==**x**==' nests the right way round; below
    # code spans and maths, so that '$a == b$' is left alone
    priority = 6
    pattern = re.compile(r'(?<![=\\])=(?P<sign>\++|-+|=*)=(?![=\s])'
                         r'(?P<text>(?:[^=]|=(?!=))+?)(?<!\s)==(?!=)')
    parse_children = True
    parse_group = 'text'

    def __init__(self, match):
        signs = match.group('sign')
        if signs[:1] in ('', '='):          # '==', '===', ...: plain
            self.sign, self.level = '', len(signs) + 1
        else:
            self.sign, self.level = signs[0], len(signs)


class Strikethrough(marko.inline.InlineElement):
    """Struck-out text, '~~like this~~', as in GitHub's Markdown.

Becomes `\\sout`, from ulem.  The delimiters may not sit against
whitespace, as the highlight's may not, and a run of three is a fence.
Only the doubled form is read -- GFM also takes '~x~', but in a LaTeX deck
a single '~' is a tie, and 'Fig.~1 and Table~2' would be struck out between
them.
A tie inside is kept, so '~~Fig.~1~~' is one span.
"""

    # the highlight's rank, for the same reasons: above emphasis, below
    # code spans and maths
    priority = 6
    pattern = re.compile(
        r'(?<![~\\])~~(?![~\s])((?:[^~]|~(?!~))+?)(?<!\s)~~(?!~)')
    parse_children = True


class Span(marko.inline.InlineElement):
    """A bracketed span with attributes, '[text]{.hlrd}'.

Each class becomes a macro wrapped around the text, so the class *is* the
macro name and any macro of your own works without being registered.  With
several, the first ends up outermost.
"""

    # above the link parser, or '[text]{...}' would be read as a link label
    priority = 7
    # The text may cross a line break, since prose is wrapped and a span is
    # no more willing to be split than emphasis is.  Only a paragraph's own
    # text is ever searched, so there is no blank line to run past.  The ']'
    # and the '{' stay adjacent, which is what keeps '[text](url) {x}' from
    # being read as one of these.
    # And the braces must hold an attribute list, SPAN_ATTRIBUTES.
    pattern = re.compile(r'\[((?:[^\[\]]|\\.)+)\]\{(%s)\}'
                         % SPAN_ATTRIBUTES)
    parse_children = True
    parse_group = 1

    def __init__(self, match):
        self.attributes = match.group(2)


class RawLatexInline(marko.inline.InlineElement):
    """A LaTeX macro call in the middle of a sentence, '\\hlbl{...}'.

Claimed as a whole so that Markdown never looks inside the arguments, where
an underscore or an asterisk would otherwise be taken as markup.
"""

    priority = 8
    pattern = re.compile(MACRO)
    parse_children = False
    parse_group = 0             # the pattern has no capturing group


class CodeSpan(marko.inline.CodeSpan):
    """A code span, which outranks everything that only recognises what is
inside it.

marko gives a code span priority 7, below this module's maths (8 and 9),
its images (8) and its raw LaTeX macros (8).  So the contents were claimed
before the span around them could be, the backticks matched nothing, and
the reader got them on the slide:

    a `\\result` b        ->  a `\\result` b

A deck about any language whose syntax uses a backslash -- a verification
language, a shell, LaTeX itself -- is written almost entirely in spans
like that one.  '`$x$`', '`\\(x\\)`', '`$$x$$`' and '`\\frac{a}{b}`' went
the same way, and '`![alt](f.png)`' came out as a real \\includegraphics.

The delimiters of a code span are written down, where a macro or a pair of
dollars is only recognised, so the span is the stronger claim.
RawLatexInline outranks the rest to keep Markdown out of a macro's
arguments; inside a code span there is no Markdown to keep out, because
the contents are already literal.

9 rather than 10, which is the whole of the care here.  It puts the span
above the things that are only recognised -- maths at 8, images, macros --
and level with display maths, where marko then leaves the two alone to
settle it between themselves and the one written outermost wins.  At 10
the span won there too, and '$$a `b` c$$' stopped being display maths at
all.

What is left, and there is a test saying so: inline maths holding a
matched pair of backticks, '$a `b` c$', now reads them as a span.  Maths
is at 8 and nothing moves it without rearranging its own quarrel with
images and macros.  A backtick inside '$...$' is an open quote in LaTeX
and is rare; a code span holding a '$' is a deck about a shell.
"""

    override = True
    priority = 9


class List(marko.block.List):
    """An ordered list, which may be lettered, roman, or start where it likes.

marko's own knows '1.' and '1)' and nothing else, so '(a)' was a paragraph
beginning with a bracket.  Widening the marker here keeps the rest of marko's
list machinery -- continuations, nesting, tight versus loose -- which is the
part worth not reimplementing.
"""

    override = True
    pattern = LIST_MARKER_RE

    @classmethod
    def match(cls, source):
        match = source.expect_re(cls.pattern)
        if not match:
            return False

        bullet = match.group(1)
        marker = list_marker(bullet)
        source.context.list_info = cls.ParseInfo(
            bullet, marker is not None, marker[2] if marker else 1)
        return True


class ListItem(marko.block.ListItem):
    """An item of one.

Same widening, and the test for whether an item belongs to the list above it
becomes "written the same way" rather than marko's "both end in the same
punctuation": '(a)' and 'a)' are two lists, not one.
"""

    override = True
    pattern = LIST_MARKER_RE

    @classmethod
    def match(cls, source):
        if source.parser.block_elements['ThematicBreak'].match(source):
            return False
        if not source.expect_re(cls.pattern):
            return False

        line = source.next_line(False).expandtabs(4)
        prefix = re.match(source.prefix, line)
        indent, bullet, mid, _ = cls.parse_leading(
            line.rstrip(), prefix.end() if prefix else 0)

        if not same_list_family(bullet, source.state.bullet):
            return False

        source.context.list_item_info = cls.ParseInfo(indent, bullet, mid)
        return True


class FencedCode(marko.block.FencedCode):
    """A fence, at any indentation.

marko caps the opener at three spaces, which is CommonMark's rule and the
other half of the one this format dropped.  With the indented code block
gone and the cap left in place, a fence lined up under a second-level
bullet -- four columns in -- was neither: the lines fell through to a
paragraph and the backticks became an inline code span, so

    @column 0.5

        ```C
        int x;
        ```

came out as '\\texttt{C int x; }'.  The listing was destroyed, the
newlines with it, and nothing said so.

What is left of the class once the rules move out to Fence is the reason
they had to: marko decides where the block ends inside parse(), not in a
pattern of its own, so there is no way to say it other than by holding a
copy of the method.  The copy asks Fence rather than deciding, which is
what keeps it in step with the two passes that run before it.
"""

    override = True

    #: marko matches the opener with this and hands the three groups to
    #: ParseInfo, so the Fence pattern is the pattern here.  Checked
    #: against marko 2.2.5.
    pattern = Fence.OPEN_RE

    @classmethod
    def parse(cls, source):
        """Copied from marko 2.2.5 and changed in the three places marked.

marko caps the closing fence in parse() rather than in a pattern of its
own, which is why the body is here at all.
"""
        source.next_line()
        source.consume()
        lines = []
        info = source.context.code_info
        fence = Fence(info.prefix, info.leading)        # changed: the rules
        closed = False                                  # changed: the warning
        while not source.exhausted:
            line = source.next_line()
            if line is None:
                break
            source.consume()
            if fence.closes(line):                      # changed: the rules
                closed = True                           # changed: the warning
                break

            lines.append(strip_indent(line, fence.indent))

        # The loop ends in one of three ways: the closing fence, the end of
        # the file, or -- inside a list item, a column or any other
        # container -- the end of that container.  Only the first is a
        # closed fence, and the other two are the same mistake told twice.
        #
        # A closer written at the margin under an item it was opened in,
        #
        #     - an item
        #       ```C
        #       int x;
        #     ```
        #
        # does not belong to the item, so the item ends, the fence is
        # closed by running out of container, and the ``` line is read
        # again at top level as a *new* opener that runs to the end of the
        # deck.  The heading after it and its prose come out inside a
        # listing, two frames become one, and in this shape nothing was
        # printed at all.  A '@end column' goes the same way -- the
        # directive is typeset as code and the column stays open -- and
        # with a lazy continuation a body line is lost outright and the
        # listing comes out empty.
        #
        # The end of the file warns too: that is the same loss with the
        # deck ending inside the listing instead of a frame being
        # swallowed, and an unclosed '@preamble' at the end of the file is
        # already reported by split_preamble() for the same reason.
        #
        # No line number is given because there is none to give:
        # strip_comments() deletes lines before marko ever counts them.
        # The opener's own info string names the fence instead, which is
        # what the author can grep for.
        if not closed:                                  # changed: the warning
            opener = info.leading + ('%s %s' % (info.lang,
                                                info.extra)).strip()
            print("%s: warning: the '%s' fence was never closed; a closing"
                  ' fence lines up with its opener' % (PROG, opener),
                  file=sys.stderr)
        return info.lang, info.extra, ''.join(lines)


class CodeBlock(marko.block.CodeBlock):
    """CommonMark's indented code block, which this format does not have.

Four spaces of indent meaning "listing" is a rule written for prose with
code in it, and a deck is the other way round: what is indented here is a
directive or raw LaTeX inside a list item, and turning it into a listing
was silent and wrong.  A fence says it instead, which is the one spelling
left.

Refusing to match is all it takes -- the lines then belong to whatever
block context they are in, which is what the author meant by indenting
them.
"""

    override = True

    @classmethod
    def match(cls, source):
        # Refusing silently would be a trap on an old deck: what was a
        # listing becomes prose, and prose is passed through to LaTeX
        # untouched, so '&' and '_' in it stop the build and '--' and a
        # pair of quotes come out as an en-dash and typographic quotes
        # without a word.  Say so where the meaning changed -- which is
        # exactly where marko would have matched.
        if super().match(source):
            print('%s: warning: indented text is prose, not a listing;'
                  ' fence it to keep it code' % PROG, file=sys.stderr)
        return False


class Paragraph(marko.block.Paragraph):
    """A paragraph, which a list may interrupt.

CommonMark lets a list interrupt a paragraph only when it starts at one,
so that a sentence ending in a year does not become a list.  marko tests
that by looking at the marker: it has to be written '1'.  Ours may be
written '(a)' or '(i)', which is the same thing said another way, and
without this a nested lettered list under an item was swallowed into the
item's own text.

Only the case marko declines is added; everything else is still its
decision, which keeps the amount of its block loop living here to a
minimum.
"""

    override = True

    def __init__(self, lines):
        super().__init__(lines)
        self.ends_paragraph = getattr(lines, 'ends_paragraph', True)

    @classmethod
    def parse(cls, source):
        """parse(Source) -> list | SetextHeading

marko's, noting on the lines whether the paragraph runs straight into
LaTeX: a '\\begin{...}' or a directive on the very next line.  Writing the
usual blank line there put a \\par the source never asked for in front of
it -- before an equation, an empty paragraph, extra space above the display
and a page break allowed between a sentence and its equation (#66).

Only those two.  A paragraph straight above a list keeps its blank line
even when the source has none: in a loose list that is the item's text
above a nested list, LaTeX adds \\partopsep after a \\par, and pandoc
writes the blank line too -- dropping it moved ten of the regression
deck's forty pages.
"""
        lines = super().parse(source)
        if isinstance(lines, list):
            lines.ends_paragraph = not runs_into_latex(source)
        return lines

    @classmethod
    def break_paragraph(cls, source, lazy=False):
        if super().break_paragraph(source, lazy):
            return True

        previous = source.match
        try:
            # A pipe table directly under a line of text, as GitHub reads
            # it.  Table.match moves the source on past the header when it
            # succeeds, so it is put back for the block loop to match again.
            if source.parser.block_elements['Table'].match(source):
                source.reset()
                return True
            if not source.parser.block_elements['List'].match(source):
                return False
            _, bullet, _, tail = source.parser.block_elements[
                'ListItem'].parse_leading(source.next_line().rstrip(), 0)
            marker = list_marker(bullet)
            return bool(marker and marker[2] == 1 and tail)
        finally:
            source.match = previous


###########################################
class SlideMetadata(marko.block.BlockElement):
    """A slide's own metadata block, '---' to '---'.

Starts a frame and says what that frame is: its title, its options, its
label.  The heading form is the shorthand -- '# Why it grows {#growth}' and a
block giving title and label are the same slide -- and this is what a frame
with no heading at all had no way to say.

Priority 9 puts it above marko's ThematicBreak, which would otherwise claim
the '---'.  It only matches when a closing fence follows, so a lone '---' is
still a break.
"""

    priority = 9

    #: what match() read, for parse() to use: claiming the block is decided
    #: by whether the YAML is usable, so it has to be parsed to decide
    _meta = None

    def __init__(self, meta):
        self.meta = meta
        self.children = []

    @classmethod
    def match(cls, source):
        # Only at the top level.  Source.expect_re matches the raw buffer, so
        # inside a quote or a list item the lines still carry the container's
        # prefix and the match would run straight through its end.
        if source.state is not source.root:
            return None

        match = source.expect_re(SLIDE_METADATA_RE)
        if not match:
            return None

        # A block is claimed only when it says something this tool
        # understands.  Anything else -- prose that happens to be
        # 'Note: this', a YAML comment -- is text below a '===' line, and has
        # to stay text.
        meta = load_slide_metadata(match.group(1))
        if not meta:
            return None

        cls._meta = meta
        return match

    @classmethod
    def parse(cls, source):
        source.expect_re(SLIDE_METADATA_RE)
        source.consume()
        meta, cls._meta = cls._meta, None
        return parse_slide_metadata(meta, source)


###########################################
class SlideLoader(yaml.SafeLoader):
    """The YAML loader for a slide's block: the safe one, except that an
unknown local tag is read back as the text it was written as.

'ifnot: handout' has a negated spelling, 'if: !handout', and YAML reads that
'!' as a tag.  The safe loader knows no '!handout' and refuses the whole
block, and a block that does not load is not a block -- so the slide's
settings were typeset on the slide as prose, and nothing was said.  No
slide key has any use for a tag, so the text is what was meant.

Only scalars: a tagged list or mapping is still refused.  And only here,
not for the document's own block, where a refusal is reported rather than
taken for prose.
"""


def _local_tag_as_text(loader, suffix, node):
    if not isinstance(node, yaml.ScalarNode):
        raise yaml.constructor.ConstructorError(
            None, None, 'a tagged %s' % node.id, node.start_mark)
    return ('!%s %s' % (suffix, loader.construct_scalar(node))).strip()


SlideLoader.add_multi_constructor('!', _local_tag_as_text)


###########################################
def load_slide_metadata(text):
    """load_slide_metadata(str) -> dict or None

Reads the YAML between a slide block's fences, and says whether this is a
slide block at all.

None means it is not: the text is not a mapping, or names nothing this tool
understands.  Deciding it here, before the block is claimed, keeps prose that
happens to parse as a mapping from being read as settings -- a page about
YAML, say, whose lines really are 'key: value'.
"""
    try:
        meta = yaml.load(YAML_COMMENT_RE.sub('', text), SlideLoader)
    except yaml.YAMLError:
        return None

    if not isinstance(meta, dict) or not meta:
        return None
    if not any(key in SLIDE_METADATA_KEYS for key in meta):
        return None

    return meta


###########################################
def parse_slide_metadata(meta, source):
    """parse_slide_metadata(dict, Source) -> dict

Finishes a slide's metadata once the block has been claimed.  A title is
parsed as Markdown here rather than at render time, the way a directive's is,
so that '**bold**' and '$x$' work in it exactly as they do in a heading.
"""
    named = ', '.join(sorted(str(key) for key in meta
                             if key in SLIDE_METADATA_KEYS))

    for key in meta:
        if key not in SLIDE_METADATA_KEYS:
            print("%s: warning: a slide has no '%s' setting (in the block "
                  "setting %s)" % (PROG, key, named), file=sys.stderr)

    for key in ('title', 'part', 'section', 'subsection'):
        if key in meta:
            # a title may be a number, a date, anything YAML reads as a scalar
            meta[key] = markdown_value(scalar(meta[key]), source.parser)

    return meta


###########################################
def itemsep_lengths(value):
    """itemsep_lengths(object) -> [str] or None

The 'itemsep:' of a slide, as one length per nesting level.

A lone value applies to every level, which is what it has always meant.  A
list gives the first, second, third and so on, and the last entry stands for
everything deeper -- so a two-item list does not leave a list nested three
deep unset, it gives it the second value.
"""
    if value is None:
        return None
    lengths = [length(item) for item in as_list(value)]
    return lengths or None


###########################################
def relative_length(text):
    """relative_length(str) -> str or None

The fraction a width or height stands for, to be multiplied by \\textwidth
or \\textheight: a bare number as it is, '0.3', and a percentage divided by
a hundred, '20%' to '0.2'.  None for anything else, such as '4cm', which is
a length already and is used as written.
"""
    if BARE_NUMBER_RE.match(text):
        return text
    match = PERCENT_RE.match(text)
    if not match:
        return None
    return format((decimal.Decimal(match.group(1)) / 100).normalize(), 'f')


###########################################
def length(value):
    """length(object) -> str or None

A length from a slide's metadata.  A bare number is read as 'em', the way a
bare number is a fraction of \\textwidth for '@column' -- 'itemsep: 0' is the
natural way to close a list up, and '\\setlength{\\itemsep}{0}' is an
'Illegal unit' error rather than a tight list.
"""
    if value is None:
        return None
    text = scalar(value)
    return text + 'em' if BARE_NUMBER_RE.match(text) else text


###########################################
def highlight_levels(value, default):
    """highlight_levels(object, str) -> tuple

The levels a highlight key names, each a tuple of macros, outermost first.
Commas or the items of a YAML list separate levels, and spaces the macros
nested within one -- '-V' can only say it the first way, and a list item
may itself be a list.  `default', read the same way, when it names none.
"""
    items = value if isinstance(value, (list, tuple)) else [value]
    levels = []
    for item in items:
        if isinstance(item, (list, tuple)):
            item = ' '.join(str(name) for name in item)
        if item is None:
            continue
        levels += [tuple(level.split()) for level in str(item).split(',')]
    levels = tuple(level for level in levels if level)
    return levels or highlight_levels(default, 'hlbl')


###########################################
def scalar(value):
    """scalar(object) -> str

A metadata value as a single line of text.  YAML hands back numbers, dates
and lists as readily as strings, and a newline inside \\begin{frame}{...}
is not something LaTeX forgives.
"""
    if isinstance(value, (list, tuple)):
        value = ' '.join(str(item) for item in value)
    return ' '.join(str(value).split())


###########################################
def render_metadata(markdown, meta):
    """render_metadata(Markdown, dict) -> None

Parses the metadata values that become prose on a slide as Markdown, in
place, so that a title can be written '**Lecture 7**' rather than
'\\textbf{Lecture 7}'.  It is the same answer a slide's own 'title:' gives,
and the two have to agree: a heading moved into a metadata block must not
quietly lose its emphasis.

LaTeX in those values goes on working, since passthrough is what happens to
anything Markdown does not claim.  What changes is that an underscore in a
title is now emphasis, as it already was in a heading.
"""
    for key in MARKDOWN_METADATA:
        value = meta.get(key)
        if isinstance(value, str):
            meta[key] = render_metadata_value(markdown, value)
        elif isinstance(value, (list, tuple)):
            # 'author:' may be a list, and each of them is prose
            meta[key] = [render_metadata_value(markdown, item)
                         if isinstance(item, str) else item for item in value]


###########################################
def render_metadata_value(markdown, text):
    """render_metadata_value(Markdown, str) -> str

Renders one metadata value.  Only a value that parses as a single paragraph
is taken: '1. Introduction' is a numbered title, not a list, and rendering
the document it parses as would make one of it.  Anything block-shaped is
handed back as the string it was, which is what every value used to be.
"""
    if '\\' in text:
        # A backslash says this value is LaTeX, and LaTeX is what passthrough
        # hands over untouched.  Parsing it would cost a deck its line breaks:
        # marko reads the '\\\\' of 'Lecture 7\\\\The Rules' as one
        # escaped backslash and renders a single one, which is not a break.
        if isinstance(markdown.renderer, DocumentRenderer):
            markdown.renderer.check_latex(text)
        return text

    blocks = markdown.parse(text).children
    if len(blocks) != 1 or blocks[0].get_type() != 'Paragraph':
        return text
    if lone_graphic(blocks[0]) is not None:
        return text                     # a caption belongs on no title page

    # the paragraph alone, not the document: render_document() would wrap it
    # in a frame
    return markdown.render(blocks[0]).strip()


###########################################
def markdown_value(text, parser):
    """markdown_value(str, Parser) -> [Element] or str

Parses a metadata value as Markdown, and hands back the blocks to render.

Only a value that parses as a single paragraph is taken: '1. Introduction' is
a numbered title, not a list, and parsing it as a document would make one of
it.  Anything block-shaped is returned as the string it was, which is what
every metadata value used to be.
"""
    blocks = parser.parse(text).children
    if len(blocks) == 1 and blocks[0].get_type() == 'Paragraph':
        return blocks
    return text


###########################################
###########################################
def runs_into_latex(source):
    """runs_into_latex(Source) -> bool

Whether the next line opens a raw LaTeX environment or a directive,
without consuming it or disturbing what the source last matched.  A line
that closes one -- '@end', '@else', a sibling of one still open -- opens
nothing, and the blank line before the '\\end' it becomes is harmless.
"""
    previous = source.match
    try:
        if source.expect_re(BEGIN_ENV_RE):
            return True
        directive = source.expect_re(DIRECTIVE_RE)
        if not directive:
            return False
        name = directive.group('name')
        if name in ('end', 'else'):
            return False
        return not (name in SIBLING_DIRECTIVES
                    and name in open_directives(source))
    finally:
        source.match = previous


###########################################
def blank_line_follows(source):
    """blank_line_follows(Source) -> bool

Whether the next line is blank, without consuming it.  A raw LaTeX block
renders without a break of its own, and the blank line after it is marko's
BlankLine, which renders as nothing -- so without asking, the block was
joined to the paragraph after it, and a '\\vspace{3mm}' meant to stand
between a rule and the text landed in the text's paragraph (#60).  A
paragraph supplies its own break; these say whether they need one.
"""
    after = source.next_line()
    return bool(after) and not after.strip()


class RawLatexEnvironment(marko.block.BlockElement):
    """A LaTeX environment, '\\begin{tabularx}' to '\\end{tabularx}'.

Everything in between is taken verbatim, which is what lets a table with its
'&' and '\\\\' sit in the middle of a slide.  Left to Markdown, '\\\\' would be
read as an escaped backslash and lose one of them.

This does break a paragraph: a '\\begin{...}' at the start of a line is a
block by any reading, and the deck has one directly below a ':::' line with
no blank line in between.
"""

    priority = 9
    breaks_paragraph = True

    def __init__(self, parsed):
        self.text, self.ends_paragraph = parsed
        self.children = []

    @classmethod
    def match(cls, source):
        return source.expect_re(BEGIN_ENV_RE)

    @classmethod
    def parse(cls, source):
        first = source.next_line()
        source.consume()

        name = BEGIN_ENV_RE.match(first).group(1)
        environment = re.escape(name)
        begin = re.compile(r'\\begin\{' + environment + r'\}')
        end = re.compile(r'\\end\{' + environment + r'\}')

        # A heading is a frame boundary and no environment reaches past one.
        # Without this an unterminated '\begin{...}' swallowed the rest of the
        # file: every later heading became literal text inside it, and a deck
        # of twenty frames came out as one.  Verbatim environments are exempt,
        # since a '# ' line in one is a shell or Python comment.  ('#include'
        # is safe either way: an ATX heading needs a space after the hashes.)
        stops_at_heading = name not in VERBATIM_ENVIRONMENTS

        # count nesting, so that an inner tabular of the same kind does not
        # end the outer one early
        lines, depth = [first], 1
        while not source.exhausted and depth > 0:
            line = source.next_line()
            if line is None:
                break                       # unterminated; take what we have
            if stops_at_heading and HEADING_LINE_RE.match(line):
                break                       # not ours to eat: leave it parsed
            source.consume()
            lines.append(line)
            depth += len(begin.findall(line)) - len(end.findall(line))

        if depth > 0:
            print("%s: warning: '\\begin{%s}' was never closed"
                  % (PROG, name), file=sys.stderr)

        return ''.join(lines).rstrip('\n'), blank_line_follows(source)


class RawLatexMacroLine(marko.block.BlockElement):
    """A line holding nothing but macro calls, e.g. '\\pausex' or '\\medskip'.

breaks_paragraph is deliberately False, unlike the environment above.  A
'\\pausex' at column 0 in the middle of a list should stay with the item it
follows, as a lazy continuation line, rather than tearing the list in two.
"""

    priority = 9
    breaks_paragraph = False

    def __init__(self, parsed):
        self.text, self.ends_paragraph = parsed
        self.children = []

    @classmethod
    def match(cls, source):
        if source.expect_re(BEGIN_ENV_RE):
            return None                     # RawLatexEnvironment's business
        return source.expect_re(MACRO_LINE_RE)

    @classmethod
    def parse(cls, source):
        line = source.next_line()
        source.consume()
        return line.strip(), blank_line_follows(source)


class Directive(marko.block.BlockElement):
    """An environment written as '@name arguments', closed by '@end'.

The body is parsed as Markdown, which is the whole point of having this
alongside \\begin{...}: the two syntaxes say what should happen to the
contents, so no list of environment names has to decide it.

    @column 0.3                 @theorem[Pumping lemma]
    * **Markdown** in here      For every **regular** language ...
    @column 0.7                 @end theorem
    ...
    @end columns

Three things close a directive: an '@end', optionally naming what it
closes; the same name again, for the directives that come in rows, so a
column needs no '@end' before the next one; and a heading, since no
environment should reach past the end of its frame.  An '@end name' closes
anything still open inside it, the way </ul> does in HTML.
"""

    priority = 9
    breaks_paragraph = True

    def __init__(self, info):
        (self.name, self.overlay, self.kind, self.text, self.title,
         self.children, self.closed_by_heading, self.verbatim) = info
        # verbatim: (the body as written, whether a blank line follows) for
        # MATH_DIRECTIVES, whose body is not Markdown; None for the rest

    @classmethod
    def match(cls, source):
        if source.expect_re(DIRECTIVE_END_RE):
            return None                     # StrayDirectiveEnd's business
        if source.expect_re(DIRECTIVE_ELSE_RE):
            return None                     # DirectiveElse's
        return source.expect_re(DIRECTIVE_RE)

    @classmethod
    def parse(cls, source):
        match = source.expect_re(DIRECTIVE_RE)
        name = match.group('name')
        overlay, kind, text = split_directive_arguments(match.group('args'))
        source.next_line()
        source.consume()

        title = []
        if kind == 'friendly' and name not in WIDTH_DIRECTIVES:
            # a title may hold Markdown, '@block Results **so far**'
            title = source.parser.parse(text).children

        children, closed_by_heading, verbatim = [], False, None
        open_directives(source).append(name)
        try:
            if name.rstrip('*') in MATH_DIRECTIVES:
                children, closed_by_heading, lines = \
                    cls.parse_verbatim_body(source, name)
                # Text right below an equation goes on with its paragraph,
                # and after a blank line starts a new one; LaTeX tells the
                # two apart, so the blank line has to reach it (see #60).
                verbatim = (lines, not closed_by_heading
                            and blank_line_follows(source))
            else:
                children, closed_by_heading = cls.parse_body(source, name)
        finally:
            open_directives(source).pop()

        return (name, overlay, kind, text, title, children,
                closed_by_heading, verbatim)

    @classmethod
    def parse_verbatim_body(cls, source, name):
        """parse_verbatim_body(Source, str) -> (list, bool, str)

The lines up to whatever closes this directive, untouched, as a
\\begin{...} keeps them; MATH_DIRECTIVES are read this way.  What closes
it is what closes any directive, less a sibling and a '---', which are
never one in maths.  The list holds only a mismatched '@end', which has
to be reported and not typeset.
"""
        lines, children = [], []
        while not source.exhausted:
            line = source.next_line()
            if line is None:
                break                       # left the enclosing container
            end = DIRECTIVE_END_RE.match(line)
            if end:
                closes = end.group('name')
                if closes in (None, name):
                    source.consume()
                    break
                if closes in open_directives(source):
                    break
                source.consume()
                children.append(MismatchedDirectiveEnd(
                    line.strip(), list(open_directives(source))))
                continue
            if HEADING_LINE_RE.match(line):
                return children, True, ''.join(lines)
            source.consume()
            lines.append(line)
        return children, False, ''.join(lines)

    @classmethod
    def parse_body(cls, source, name):
        """parse_body(Source, str) -> (list, bool)

The blocks up to whatever closes this directive, and whether that was a
heading.  Split out so that the name can be popped off the open list
however this returns.

The second half is for a stray '@end' to know what it missed (see
find_conditional_closed_by_heading()), and has to be recorded here: the
line after a directive is a heading as well when its own '@end' closed it
directly above one.
"""
        children = []
        while not source.exhausted:
            line = source.next_line()
            if line is None:
                break                       # left the enclosing container

            end = DIRECTIVE_END_RE.match(line)
            if end:
                closes = end.group('name')
                if closes in (None, name):
                    source.consume()        # ours; a bare @end closes here
                    break
                if closes in open_directives(source):
                    break                   # an enclosing one's, so unwind
                # names something that is not open at all.  Dropped here
                # rather than left to travel outwards: every directive it
                # passed through would close on the way, and the report
                # would land on whichever '@end' came next -- a correct
                # line blamed for a typo several lines above it.
                source.consume()
                children.append(MismatchedDirectiveEnd(
                    line.strip(), list(open_directives(source))))
                continue

            sibling = DIRECTIVE_RE.match(line)
            if sibling and sibling.group('name') in SIBLING_DIRECTIVES \
                    and sibling.group('name') in open_directives(source):
                # The next of its kind closes it, and closes whatever is
                # still open inside it on the way -- the same unwinding an
                # '@end name' does.  Asking what is *open* rather than
                # whether this directive is itself the sibling is what
                # reaches the inner one: a '@center' inside the first
                # column has to end before the second column opens, or the
                # two environments interleave and beamer stacks the
                # columns instead of setting them side by side.
                break

            if HEADING_LINE_RE.match(line):
                return children, True       # closed by the frame boundary

            if source.state is source.root and \
                    source.parser.block_elements['ThematicBreak'].match(
                        source):
                # A '---' starts the next slide, so it is a frame boundary
                # as a heading is.  It used to be swallowed as a rule, and
                # the slide it began -- and everything after it -- landed
                # inside the environment.  Only at the top level: in a list
                # item it is a rule in the item, and always was.
                return children, False

            block = parse_one_block(source)
            if block is None:
                break
            children.append(block)

        return children, False


###########################################
def open_directives(source):
    """open_directives(Source) -> list

The names of the directives being parsed, outermost first.  Kept on the
parser's own context, which is where marko's list parsing keeps its state
too, so that it starts empty for every document and cannot leak from one
parse into the next.
"""
    if not hasattr(source.context, 'directive_names'):
        source.context.directive_names = []
    return source.context.directive_names


class DirectiveElse(marko.block.BlockElement):
    """The '@else' dividing the two branches of a conditional.

Claimed as a block of its own rather than handled while parsing the
directive, so that it lands among the children and the renderer can split
them on it.  Which also puts it at the right depth for free: an '@else'
inside a nested '@if' is that one's, since it is that one's child.

Outside a conditional it is a mistake, and render_directive_else() says
so -- it reaches the renderer only when nothing split on it.
"""

    priority = 9
    breaks_paragraph = True

    def __init__(self, text):
        self.text = text
        self.children = []

    @classmethod
    def match(cls, source):
        return source.expect_re(DIRECTIVE_ELSE_RE)

    @classmethod
    def parse(cls, source):
        line = source.next_line()
        source.consume()
        return line.strip()


class MismatchedDirectiveEnd(marko.block.BlockElement):
    """An '@end name' naming something that is not open.

Never matched: directives build these themselves, having the open names to
hand.  It renders as nothing, and says so on stderr.
"""

    priority = 9
    breaks_paragraph = True

    def __init__(self, text, open_names):
        self.text = text
        self.open_names = open_names
        self.children = []


class StrayDirectiveEnd(marko.block.BlockElement):
    """An '@end' with nothing open; reported and dropped rather than printed.

The commonest way to write one is to wrap a slide in a conditional:
'@ifnot handout' above its heading, '@end ifnot' below its body.  The
heading closes the conditional before the slide begins, so the slide is in
both builds, and this '@end' is the first line that can tell.  It is also
the one line that is right, so when that is what happened it names the
conditional too -- see split_slides(), which is where the slide before
and the slide after are both in hand.
"""

    priority = 9
    breaks_paragraph = True

    #: the '@if' or '@ifnot' this was meant to close, when a heading closed
    #: it first; set by split_slides()
    closed_by_heading = None

    def __init__(self, text):
        self.text = text
        self.children = []

    @property
    def name(self):
        return DIRECTIVE_END_RE.match(self.text).group('name')

    @classmethod
    def match(cls, source):
        return source.expect_re(DIRECTIVE_END_RE)

    @classmethod
    def parse(cls, source):
        line = source.next_line()
        source.consume()
        return line.strip()


class FootnoteDef(marko.ext.footnote.FootnoteDef):
    """A footnote's definition, '[^label]: text', set where it is referenced.

marko's own, except that it breaks a paragraph.  Without that the second
of two definitions on consecutive lines -- the way they are written -- was
a lazy continuation of the first one's text: it became part of that
footnote, and its own references found nothing.
"""

    breaks_paragraph = True


class UnknownFootnote(marko.inline.InlineElement):
    """A footnote reference, '[^label]', with no '[^label]: ...' to go with
it.

marko's FootnoteRef only claims a label that is defined, so without this
the text went through as it was written -- and LaTeX reads the '^' as
maths, failing the build on a line that names nothing it could explain.
It is reported, and still goes through as written, since an unrecognised
construct is LaTeX by default.
"""

    priority = 5                # under FootnoteRef, which takes a known one
    pattern = marko.ext.footnote.FootnoteRef.pattern
    parse_children = False
    parse_group = 0

    def __init__(self, match):
        super().__init__(match)
        self.label = match.group(1)

    @classmethod
    def find(cls, text, *, source):
        for match in super().find(text, source=source):
            label = marko.helpers.normalize_label(match.group(1))
            if label not in source.root.footnotes:
                yield match


###########################################
def markdown_extension():
    """markdown_extension() -> marko.helpers.MarkoExtension

The elements above, as an extension to register with marko.
"""
    return marko.helpers.MarkoExtension(
        elements=[MathDisplay, LatexMathDisplay, LatexMath, Math, Graphic,
                  Span, Highlight, Strikethrough, RawLatexInline, CodeSpan,
                  RawLatexEnvironment, RawLatexMacroLine, SlideMetadata,
                  List, ListItem, Paragraph, CodeBlock, FencedCode,
                  Directive, DirectiveElse, StrayDirectiveEnd,
                  # marko's own footnotes, whose Document keeps the
                  # definitions where a reference can find them
                  marko.ext.footnote.Document,
                  FootnoteDef, marko.ext.footnote.FootnoteRef,
                  UnknownFootnote,
                  # GFM's pipe tables, and nothing else of GFM: its
                  # strikethrough and autolinks are ours to decide
                  marko.ext.gfm.elements.Table,
                  marko.ext.gfm.elements.TableRow,
                  marko.ext.gfm.elements.TableCell])


###########################################
def table_row_width(row):
    """table_row_width(TableRow) -> int

How wide a pipe table's row is as written, padding and all: marko empties
a cell's text once it has parsed it, but keeps where the row was.
"""
    start, end = row.source_span
    return end - start


###########################################
def escape_latex(text):
    """escape_latex(str) -> str

Escapes the characters LaTeX treats specially.  Only used where the text is
meant to be taken literally, i.e. inside `inline code'.
"""
    return ''.join(LATEX_ESCAPES.get(char, char) for char in text)


###########################################
def escape_url(url):
    """escape_url(str) -> str

Makes a URL safe as the argument of \\href, which is read as an ordinary
macro argument: a '#' in it is taken for a parameter, and LaTeX answers
'Illegal parameter number in definition of \\iterate' and loses the frame.

Braces are percent-encoded rather than backslash-escaped, since a brace has
to be balanced to survive being read as an argument at all.  '&', '_' and
'~' are left alone, which is what pandoc does and what hyperref copes with.
"""
    return ''.join(URL_ESCAPES.get(char, char) for char in url)


###########################################
def heading_level(element):
    """heading_level(Element) -> int or None

The level of a heading element, or None if it is not a heading.
"""
    if element.get_type() in ('Heading', 'SetextHeading'):
        return element.level
    return None


###########################################
def split_heading_attributes(title):
    """split_heading_attributes(str) -> (str, [str], str or None)

Splits a trailing attribute list off a frame title, returning the title, the
frame options it asks for, and the sectioning level it opens, if any:

    'Algorithm {.fragile}'  ->  ('Algorithm', ['fragile'], None)
    'Part II {.section}'    ->  ('Part II',   [],          'section')
"""
    match = HEADING_ATTRS_RE.search(title)
    if not match:
        return title, [], None

    options, sectioning = [], None
    for token in match.group(1).split():
        if token.startswith('.') and token[1:] in SECTIONING_CLASSES:
            sectioning = token[1:]
        elif token.startswith('.') and token[1:] in FRAME_OPTIONS:
            options.append(token[1:])
        elif '=' in token:
            options.append(token)
        elif token.startswith('#'):
            options.append('label=%s' % token[1:])

    return title[:match.start()].rstrip(), options, sectioning


###########################################
def lone_graphic(paragraph):
    """lone_graphic(Paragraph) -> Graphic or None

The one image a paragraph consists of, if that is all it holds apart from
whitespace.  Such an image is a figure rather than something in a sentence.
"""
    found = None

    for child in paragraph.children:
        kind = child.get_type()
        if kind == 'Graphic':
            if found is not None:
                return None                 # more than one
            found = child
        elif kind == 'LineBreak':
            continue
        elif kind == 'RawText' and not child.children.strip():
            continue
        else:
            return None                     # prose alongside the image

    return found


###########################################
def contains_verbatim(elements):
    """contains_verbatim([Element]) -> bool

Whether anything in the subtree is typeset verbatim.  Beamer needs
[fragile] on a frame that holds a listing, because it has to read the frame
body twice.
"""
    for element in elements:
        kind = element.get_type()
        if kind in ('FencedCode', 'CodeBlock'):
            return True
        if kind in ('RawLatexEnvironment', 'RawLatexMacroLine') \
                and VERBATIM_RE.search(element.text):
            return True
        if kind == 'RawLatexInline' and VERBATIM_RE.search(element.children):
            return True
        children = getattr(element, 'children', None)
        if children and not isinstance(children, str) \
                and contains_verbatim(children):
            return True
    return False


###########################################
class BeamerRenderer(marko.Renderer):
    """Renders a parsed Markdown document as the body of a Beamer document.

Prose is passed through to LaTeX untouched: whatever marko does not
recognize as Markdown is assumed to be LaTeX and left alone.  That is what
lets \\hlbl{...} and \\ldots work in the middle of a sentence.  Escaping only
happens inside `inline code', where the text is meant to be literal.
"""

    #: heading level that starts a new frame; set by make_markdown()
    slide_level = 1

    #: escape character for ```lstlisting fences; set by make_markdown()
    escapechar = LISTINGS_ESCAPECHAR

    #: colours for links, '' for none; set by make_markdown()
    url_color = DEFAULT_URL_COLOR
    link_color = DEFAULT_URL_COLOR

    #: the macros each highlight becomes, by its sign and then its level;
    #: set by make_markdown()
    highlights = {sign: highlight_levels(levels, 'hlbl')
                  for sign, (_, levels) in HIGHLIGHTS.items()}

    #: How a footnote is set.  On a slide, '[frame]' sends it to the foot of
    #: the frame even from inside a column, where a plain one is lettered
    #: and kept to the column -- measured, as was that a second reference
    #: cannot use \footref, which beamer's \footnote does not support.
    footnote_command = '\\footnote[frame]'

    #: whether '"' becomes a typographic quote; set by make_markdown()
    smart = True

    #: the document's metadata, for '@if'; set by make_markdown()
    metadata = {}

    #: 'listings' or 'minted'; set by make_markdown()
    highlighter = 'listings'

    #: the last character rendered, so that a quote opening a span of
    #: emphasis can still tell what came before it
    _previous = ''

    #: 'itemsep:' from the slide being rendered, one length per nesting
    #: level, or None
    _itemsep = None

    #: how many lists deep the renderer is, so that itemsep can tell the
    #: levels apart
    _list_depth = 0

    #: how many *ordered* lists deep, which is a different number: LaTeX
    #: counts its enumerate levels among themselves, so an enumerate inside
    #: a bullet list is still the first of them and counts with enumi
    _enum_depth = 0

    ####################
    # document structure
    ####################

    def begin_document(self, element):
        """begin_document(Document) -> None

Resets what rendering one document leaves behind, since marko reuses the
renderer instance, and reports what the whole tree shows to be wrong.
"""
        self._previous = ''
        self._itemsep = None
        self._list_depth = 0
        self._enum_depth = 0
        self._footnotes = {}            # label -> its number, once set
        self._footnote_count = 0
        self._in_title = 0
        self._in_table_cell = False
        self.check_footnotes_are_used(element)

    def render_document(self, element):
        self.begin_document(element)
        parts = []
        for kind, heading, nodes, meta in self.split_slides(element.children):
            if kind == 'section':
                title, _, sectioning = split_heading_attributes(
                    self.render_title(heading))
                # a heading above the slide level is a section already; a
                # sectioning class on it only says which level
                parts.append('\\%s{%s}\n' % (sectioning or 'section', title))
            elif self.slide_wanted(meta):
                parts.append(self.render_frame(heading, nodes, meta))
        return '\n'.join(parts)

    def slide_wanted(self, meta):
        """slide_wanted(dict) -> bool

Whether a slide's 'if:' and 'ifnot:' let it through.  Both may be given,
and then both have to hold.  A slide that is dropped goes with everything
its block declares -- a 'section:' on it included -- and is not rendered
at all, so nothing inside it is reported either, as in a dropped '@if'.
"""
        return all(self.condition_holds(name, meta[name])
                   for name in CONDITIONAL_DIRECTIVES if name in meta)

    def condition_holds(self, name, variable):
        """condition_holds(str, object) -> bool

What '@if' and '@ifnot', or the slide keys of the same names, make of the
variable they name: whether it is set, read as every other flag is, and
the other way round for 'ifnot'.

A '!' in front of the name turns the question round, so '@if !handout' is
'@ifnot handout'.  It used to be read as part of the name, and a variable
called '!handout' is never set, so the contents were dropped from both
builds without a word -- the spelling people reach for first, failing
silently.  Each further '!' turns it round again.

A conditional naming nothing cannot be a question, so it is reported, and
does not hold -- whatever it guards is dropped, which is what an '@if'
with no variable has always done.
"""
        variable = scalar(variable if variable is not None else '')
        wanted = CONDITIONAL_DIRECTIVES[name]
        while variable.startswith('!'):
            variable = variable[1:].lstrip()
            wanted = not wanted
        if not variable:
            print('%s: warning: %s with no variable named'
                  % (PROG, name), file=sys.stderr)
            return False
        return as_bool(self.metadata.get(variable), False) is wanted

    def split_slides(self, children):
        """split_slides([Element]) -> [(str, Element or None, [Element], dict)]

Groups the top level of the document into sections and frames.  A heading
above the slide level becomes a \\section, one at the slide level starts a
frame, a slide metadata block starts a frame and says what it is, and a
thematic break starts a frame with no title.
"""
        slides = []
        frame = None

        for child in children:
            level = heading_level(child)
            if level is not None:
                self.check_block_before_heading(slides, child)
            elif child.get_type() == 'StrayDirectiveEnd' and slides:
                self.find_conditional_closed_by_heading(slides, child)
            if level is not None and level < self.slide_level:
                slides.append(('section', child, [], {}))
                frame = None
            elif level == self.slide_level:
                frame = []
                slides.append(('frame', child, frame, {}))
            elif child.get_type() == 'SlideMetadata':
                frame = []
                slides.append(('frame', None, frame, child.meta))
            elif child.get_type() == 'ThematicBreak':
                frame = []
                slides.append(('frame', None, frame, {}))
            elif frame is None:
                # material before the first heading: skip the blank lines
                # left behind by the metadata block, and a footnote's
                # definition, which is set where it is referenced; keep
                # anything else
                if child.get_type() in ('BlankLine', 'FootnoteDef'):
                    continue
                frame = [child]
                slides.append(('frame', None, frame, {}))
            else:
                frame.append(child)

        return slides

    def find_conditional_closed_by_heading(self, slides, end):
        """find_conditional_closed_by_heading(list, StrayDirectiveEnd) -> None

Gives a stray '@end' the conditional it was written for, when a heading
closed that conditional first: the '@end' is on the slide the heading
started, and the conditional is the last thing on the slide before it.
Looking no further than that is what keeps the hint from landing on an
'@end' that has nothing to do with it, slides away.
"""
        if len(slides) < 2 or slides[-1][1] is None:
            return                      # this slide was not begun by a heading
        if end.name not in (None, 'if', 'ifnot'):
            return
        before = [node for node in slides[-2][2]
                  if node.get_type() != 'BlankLine']
        if not before or before[-1].get_type() != 'Directive':
            return
        conditional = before[-1]
        if conditional.name in CONDITIONAL_DIRECTIVES \
                and conditional.closed_by_heading \
                and end.name in (None, conditional.name):
            end.closed_by_heading = conditional

    def check_block_before_heading(self, slides, heading):
        """check_block_before_heading(list, Element) -> None

Reports a slide block with nothing under it but the heading that comes
next.  The block *replaces* a heading -- both start a slide -- so written
above one it declares a slide of its own, an empty one, and everything it
says is said about that: the title, the options, and an 'ifnot: handout'
that was meant to drop the slide below and drops only the empty one.

A block that opens a sectioning level is exempt.  Standing alone above the
first slide of the section is what it is for, and a section with nothing
else in it renders no frame at all.
"""
        if not slides:
            return
        _, previous, nodes, meta = slides[-1]
        if previous is not None or not meta:
            return                  # not a block's slide
        if any(level in meta for level in ('part', 'section', 'subsection')):
            return
        if any(node.get_type() != 'BlankLine' for node in nodes):
            return
        print("%s: warning: the slide block above '%s' has nothing under it"
              ' but that heading, which starts a slide of its own; put the'
              " title in the block's 'title:' instead of a heading"
              % (PROG, self.render_title(heading).strip() or '#'),
              file=sys.stderr)

    def render_title(self, heading):
        """render_title(Element) -> str

A heading's text, rendered for a frame title or a section, where a
footnote cannot go: beamer stops with "Use of \\beamer@finalspec doesn't
match its definition" and no PDF at all.  A reference there is reported
and left out, so the definition is still set at the next one.
"""
        self._in_title += 1
        try:
            return self.render_children(heading)
        finally:
            self._in_title -= 1

    def check_footnotes_are_used(self, document):
        """check_footnotes_are_used(Document) -> None

Reports each footnote that is defined and never referenced.  The tree is
walked rather than the references counted as they render, because a slide
or a branch that is left out still references what it references; only a
definition nothing names anywhere is a mistake.
"""
        used = set()
        pending = [document]
        while pending:
            node = pending.pop()
            if node.get_type() == 'FootnoteRef':
                used.add(node.label)
            children = getattr(node, 'children', None)
            if isinstance(children, list):
                pending.extend(children)
        for label in document.footnotes:
            if label not in used:
                print("%s: warning: footnote '[^%s]' is defined but never"
                      ' referenced' % (PROG, label), file=sys.stderr)

    def render_footnote_ref(self, element):
        if self._in_title:
            print("%s: warning: footnote '[^%s]' in a heading is left out:"
                  ' beamer cannot set one in a frame title, and a'
                  " section's would be repeated in the table of contents"
                  % (PROG, element.label), file=sys.stderr)
            return ''
        number = self._footnotes.get(element.label)
        if number is not None:      # set already: point at it again
            return '\\footnotemark[\\getrefnumber{jbfn:%d}]' % number
        self._footnote_count += 1
        number = self._footnotes[element.label] = self._footnote_count
        # Each block on its own, divided by \endgraf.  marko makes a
        # definition's paragraphs tight, which ran two of them together;
        # and a blank line or \par cannot divide them either, because
        # beamer's footnote text is not \long -- "Paragraph ended before
        # \@makefntext was complete", and the first paragraph lost.
        # \endgraf is the same primitive under a name the check misses.
        blocks = (self.render(child).strip() for child
                  in self.root_node.footnotes[element.label].children)
        return '%s{\\label{jbfn:%d}%s}' % (self.footnote_command, number,
                                            '\\endgraf\n'.join(
                                                b for b in blocks if b))

    def render_footnote_def(self, element):
        return ''                   # set where it is referenced

    def render_unknown_footnote(self, element):
        print("%s: warning: footnote '[^%s]' has no definition; LaTeX will"
              " read the '^' as maths" % (PROG, element.label),
              file=sys.stderr)
        return element.children

    def render_frame(self, heading, nodes, meta=None):
        """render_frame(Element or None, [Element], dict) -> str"""
        # A footnote referenced again on a later slide is set again there:
        # a mark pointing at a note on a slide the audience has left is
        # no note at all.  Within the frame a second reference is a mark.
        self._footnotes = {}
        meta = meta or {}
        options = []
        title = ''
        separator_title = None
        sectioning = None
        if heading is not None:
            title, options, sectioning = split_heading_attributes(
                self.render_title(heading))

        # The block form of the same three things.  A heading and a block
        # never describe one frame -- a heading starts a frame of its own --
        # so these cannot disagree with what was read above.
        if 'title' in meta:
            title = self.metadata_value(meta['title'])
        for level in ('part', 'section', 'subsection'):
            if level in meta:
                if sectioning:
                    print('%s: warning: a slide opens both a %s and a %s'
                          % (PROG, sectioning, level), file=sys.stderr)
                sectioning = level
                # the level names the divider; 'title:' beside it names the
                # slide that follows, and neither is the other's business
                separator_title = self.metadata_value(meta[level])
        if 'options' in meta:
            options = [scalar(option) for option in as_list(meta['options'])]
        if 'label' in meta:
            options.append('label=%s' % scalar(meta['label']))

        separator = ''
        if sectioning:
            title, separator_title = (separator_title or title), None
            # Only open the sectioning level; the separator slide itself is
            # hooked onto it in the preamble, by $sectionpages, so that
            # 'section-titles: false' can switch every one of them off and a
            # section made by a heading above the slide level gets one too.
            separator = '\\%s{%s}\n' % (sectioning, title)
            if not any(node.get_type() != 'BlankLine' for node in nodes):
                return separator            # nothing else on this slide

        if contains_verbatim(nodes) and 'fragile' not in options:
            options.insert(0, 'fragile')

        head = '\\begin{frame}'
        if options:
            head += '[%s]' % ','.join(options)
        if title:
            head += '{%s}' % title

        # Set on the renderer rather than threaded through every block, so
        # that a list nested in a directive or a column is reached too.  Put
        # back afterwards: it is this frame's business and no other's.
        previous = self._itemsep
        self._itemsep = itemsep_lengths(meta.get('itemsep'))
        body = ''.join(self.render(node) for node in nodes)
        self._itemsep = previous

        return '%s%s\n%s\\end{frame}\n' % (separator, head, body)

    def metadata_value(self, value):
        """metadata_value([Element] or str) -> str

A slide's title, as Markdown where it parsed as Markdown.
"""
        if isinstance(value, str):
            return value
        return ''.join(self.render(block) for block in value).strip()

    ####################
    # blocks
    ####################

    def render_paragraph(self, element):
        # an image alone in a paragraph, with alt text, is a captioned
        # figure; otherwise the alt text would be dropped on the floor
        # a new paragraph starts a new line as far as quotes are concerned,
        # or the last word of the one above decides how the first one leans
        self._previous = '\n'

        graphic = lone_graphic(element)
        if graphic is not None and graphic.alt.strip():
            return ('\\begin{figure}\n\\centering\n%s\n\\caption{%s}\n'
                    '\\end{figure}\n'
                    % (self.render(graphic), self.render_children(graphic)))

        text = self.render_children(element)
        # A hard break is '\\\\', and '\\\\[...]' is the optional vertical
        # space after one, so a line beginning with a bracket is read as a
        # length: 'Missing number, treated as zero' and 'Illegal unit of
        # measure', neither of which names the line it came from.  Only a
        # break this renderer wrote is touched, which is why it is done
        # here and not on the text at large.
        text = text.replace('\\\\\n[', '\\\\\n{[}')
        tight = element._tight or not element.ends_paragraph
        return text + ('\n' if tight else '\n\n')

    def render_blank_line(self, element):
        return ''

    def render_line_break(self, element):
        # A bracket after a hard break is braced by render_paragraph(),
        # which is the one place that sees what follows the break.
        return '\n' if element.soft else '\\\\\n'

    def render_list(self, element):
        environment = 'enumerate' if element.ordered else 'itemize'
        # A list whose items are single paragraphs is set tight, the way
        # pandoc does it; otherwise beamer leaves a gap between every item.
        tight = '\\tightlist\n' if getattr(element, 'tight', False) else ''

        # Depth counts every list, not every itemize, so an enumerate inside
        # an itemize is the second level -- which is what it looks like on
        # the slide, and beamer sets it with the second-level template.
        self._list_depth += 1
        if element.ordered:
            self._enum_depth += 1
        # 'itemsep:' on the slide.  After \tightlist, which zeroes it, and
        # inside the environment, since itemize resets \itemsep on entry.
        itemsep = self.itemsep_at(self._list_depth)
        if itemsep is not None:
            tight += '\\setlength{\\itemsep}{%s}\n' % itemsep

        # How the author wrote the first marker is how the list counts:
        # beamer reads an enumerate's optional argument as the template for
        # its labels, and the counter -- 'a', 'i', 'I' -- is that template.
        #
        # The brackets around it are not passed on.  A label is set in the
        # square the numbers use (see 'enumerate mini template' in the
        # preamble), and the brackets inside one read as neither brackets
        # nor a square; the counter alone makes '(a)' and 'a)' the list the
        # numbered one beside it looks like.  Passing '(a)' through instead
        # is this one line, if a deck ever wants the brackets printed.
        #
        # An arabic list is left without an argument altogether, so that
        # every deck written before any of this renders exactly as it did.
        options = ''
        marker = list_marker(element.bullet) if element.ordered else None
        if marker is not None:
            _, counter, start = marker
            if counter != '1':
                options = '[%s]' % counter
            if start != 1 and self._enum_depth <= len(ENUM_COUNTERS):
                # \setcounter, not a package: the counter is one behind the
                # first \item, and LaTeX has one per enumerate level
                tight += '\\setcounter{%s}{%d}\n' % (
                    ENUM_COUNTERS[self._enum_depth - 1], start - 1)

        try:
            body = self.render_children(element)
        finally:
            self._list_depth -= 1
            if element.ordered:
                self._enum_depth -= 1

        return '\\begin{%s}%s\n%s%s\\end{%s}\n' % (
            environment, options, tight, body, environment)

    def itemsep_at(self, level):
        """itemsep_at(int) -> str or None

The 'itemsep:' for a list at this nesting level, the last one given
standing for every level below those named.
"""
        if not self._itemsep:
            return None
        return self._itemsep[min(level, len(self._itemsep)) - 1]

    def render_list_item(self, element):
        body = self.render_children(element).lstrip()
        if not body.strip():
            return '\\item\n'
        if not body.endswith('\n'):
            body += '\n'
        # '\item [x]' is how LaTeX is told the label is 'x': the brackets
        # go, the bullet with them, and the text inside them is set into
        # the margin.  A bullet that opens with a citation -- '[RFC 5246]
        # says' -- is ordinary prose, and nothing anywhere reports it.
        # Bracing the bracket is what the group is for.
        if body.startswith('['):
            body = '{[}' + body[1:]
        return '\\item %s' % body

    def render_table(self, element):
        """render_table(Table) -> str

A pipe table, as a 'tabular' ruled the booktabs way, centred.  The colons
of the delimiter row align the columns, and a column with none is 'l', as
in pandoc.  When a row of the source is wider than TABLE_WRAP_WIDTH the
table is a 'tabularx' across the line instead, its columns 'X' so that
the text wraps -- what pandoc does with 'p{...}' columns, without the
sums.  A header that is all blank is left out, rules and all.
"""
        wide = any(table_row_width(row) > TABLE_WRAP_WIDTH
                   for row in element.children)
        columns = ''.join(
            (TABLE_WRAP_COLUMNS if wide else TABLE_COLUMNS)[cell.align]
            for cell in element.head.children)

        rows = [self.render(row) for row in element.children]
        head = rows.pop(0)
        if any(cell.children for cell in element.head.children):
            rows = [head, '\\midrule\n'] + rows

        if wide:
            begin = '\\begin{tabularx}{\\textwidth}{%s}\n' % columns
            end = '\\end{tabularx}\n'
        else:
            begin = '\\begin{tabular}{%s}\n' % columns
            end = '\\end{tabular}\n'
        return ('\\begin{center}\n' + begin + '\\toprule\n' + ''.join(rows)
                + '\\bottomrule\n' + end + '\\end{center}\n')

    def render_table_row(self, element):
        return ' & '.join(self.render(cell)
                          for cell in element.children) + ' \\\\\n'

    def render_table_cell(self, element):
        # A bare '&' would end the cell early, so in a cell it is the
        # character; '\&' already was, and LaTeX written out is untouched.
        self._in_table_cell = True
        try:
            return self.render_children(element).strip()
        finally:
            self._in_table_cell = False

    def render_quote(self, element):
        return '\\begin{quote}\n%s\\end{quote}\n' % self.render_children(element)

    def render_fenced_code(self, element):
        return self.render_listing(element.lang, element.children[0].children)

    def render_code_block(self, element):
        return self.render_listing('', element.children[0].children)

    def render_listing(self, language, code):
        """render_listing(str, str) -> str"""
        options = []
        name = (language or '').strip().lower()

        # A fence tagged 'lstlisting' is listings input whatever the deck
        # chose: it is written for that package's escapes, and minted has
        # no reading of them.
        if self.highlighter == 'minted' and name not in RAW_LISTING_LANGUAGES:
            return self.render_minted(name, code)

        if name in RAW_LISTING_LANGUAGES:
            # the author is writing listings input, so let the escapes work
            if self.escapechar:
                options.append('escapechar=%s' % self.escapechar)
        elif LISTINGS_LANGUAGES.get(name):
            # braces: a '[dialect]language' value would otherwise break the
            # option parser of listings
            options.append('language={%s}' % LISTINGS_LANGUAGES[name])

        head = '\\begin{lstlisting}'
        if options:
            head += '[%s]' % ','.join(options)
        if not code.endswith('\n'):
            code += '\n'
        return '%s\n%s\\end{lstlisting}\n' % (head, code)

    def render_minted(self, name, code):
        """render_minted(str, str) -> str

The same block as a minted environment.  The fence word goes to Pygments
as written -- its aliases are the ones a deck author already knows, 'cpp'
and 'c++' alike -- and a fence with no word becomes plain text rather than
nothing, which minted will not take.
"""
        if not code.endswith('\n'):
            code += '\n'
        return '\\begin{minted}{%s}\n%s\\end{minted}\n' % (
            name or MINTED_DEFAULT_LANGUAGE, code)

    def render_heading(self, element):
        # A heading below the slide level.  TODO: \begin{block}{...}, which
        # needs the following siblings, not just this element.
        title, _, _ = split_heading_attributes(self.render_children(element))
        return '\\textbf{%s}\\par\n' % title

    def render_setext_heading(self, element):
        return self.render_heading(element)

    def render_thematic_break(self, element):
        # only reached inside a container; at the top level it starts a frame
        return '\\medskip\\hrule\\medskip\n'

    def render_directive(self, element):
        if element.name in CONDITIONAL_DIRECTIVES:
            return self.render_conditional(element)

        body = self.render_children(element)
        arguments = self.directive_arguments(element)
        after = '\n'
        if element.verbatim is not None:
            # as written, less the blank lines at its ends: a \par is an
            # error in display maths
            text, ends_paragraph = element.verbatim
            text = text.strip('\n')
            body += text + '\n' if text.strip() else ''
            after = '\n\n' if ends_paragraph else '\n'

        if element.name in COMMAND_DIRECTIVES:
            # A macro has no title, so text on the directive line is the
            # start of its argument -- '@alert mind the gap' -- and
            # bracketed LaTeX is its options, '@note[item]'.  Both used to
            # be computed and then dropped, silently.
            options = ''
            if element.kind == 'latex':
                options = element.text
            elif element.kind == 'friendly':
                lead = ''.join(self.render(block)
                               for block in element.title).strip()
                body = lead + '\n' + body if body else lead + '\n'
            return '\\%s%s%s{%%\n%s}\n' % (element.name, element.overlay,
                                            options, body)

        return '\\begin{%s}%s%s\n%s\\end{%s}%s' % (
            element.name, element.overlay, arguments, body, element.name,
            after)

    def render_conditional(self, element):
        """render_conditional(Directive) -> str

What '@if name' holds, when `name' is set in the metadata, and what
'@ifnot name' holds when it is not.  Nothing otherwise -- and the contents
are not rendered at all in that case, so a '@pausex' or a stray '@end'
inside a dropped branch says nothing either.
"""
        if not element.text.strip():
            # reported by condition_holds(); and with nothing named there is
            # no branch to choose, so neither is rendered
            self.condition_holds(element.name, '')
            return ''

        taken = self.condition_holds(element.name, element.text)

        # '@else' divides the children; without one the second branch is
        # empty, which is what '@if' alone has always meant.
        kept, other = element.children, []
        for index, child in enumerate(element.children):
            if isinstance(child, DirectiveElse):
                kept, other = element.children[:index], \
                    element.children[index + 1:]
                break

        blocks = kept if taken else other
        return ''.join(self.render(block) for block in blocks)

    def directive_arguments(self, element):
        """directive_arguments(Directive) -> str"""
        if element.kind == 'latex':
            return element.text             # exactly as written
        if element.kind == 'none':
            return DIRECTIVE_DEFAULT_ARGUMENTS.get(element.name, '')

        if element.name in WIDTH_DIRECTIVES:
            fraction = relative_length(element.text)
            if fraction is not None:
                return '{%s\\textwidth}' % fraction
            return '{%s}' % element.text    # a length such as 4cm

        title = ''.join(self.render(block) for block in element.title).strip()
        if element.name in BRACKET_TITLE_DIRECTIVES:
            return '[%s]' % title
        return '{%s}' % title

    def render_directive_else(self, element):
        # Only an '@else' that divided nothing gets here: a conditional
        # renders one of its branches and never the marker between them.
        print("%s: warning: '@else' outside '@if' or '@ifnot'" % PROG,
              file=sys.stderr)
        return ''

    def render_stray_directive_end(self, element):
        message = "'%s' with nothing open" % element.text
        conditional = element.closed_by_heading
        if conditional is not None:
            message += ("; a heading closed '@%s %s' before it, and a "
                        "conditional cannot span slides -- to leave out a "
                        "whole slide, give it a '===' block with '%s:'"
                        % (conditional.name, conditional.text.strip(),
                           conditional.name))
        print('%s: warning: %s' % (PROG, message), file=sys.stderr)
        return ''

    def render_mismatched_directive_end(self, element):
        # Naming what *is* open is the useful half: the mistake is almost
        # always a name typed from memory, and the answer is on the line.
        print("%s: warning: '%s' closes nothing; open here: %s"
              % (PROG, element.text,
                 ', '.join(reversed(element.open_names)) or 'nothing'),
              file=sys.stderr)
        return ''

    def render_slide_metadata(self, element):
        # consumed by split_slides(), which is where a slide is decided
        return ''

    # a blank line after either is a paragraph break, as after a paragraph
    def render_raw_latex_environment(self, element):
        return element.text + ('\n\n' if element.ends_paragraph else '\n')

    def render_raw_latex_macro_line(self, element):
        return element.text + ('\n\n' if element.ends_paragraph else '\n')

    def render_html_block(self, element):
        return ''       # commented-out slides and <!-- notes -->

    def render_link_ref_def(self, element):
        return ''

    ####################
    # inline
    ####################

    def render_raw_text(self, element):
        text = self.smarten(element.children)
        if self._in_table_cell:
            text = text.replace('&', '\\&')
        return text

    def smarten(self, text):
        """smarten(str) -> str

Turns a straight '"' into the LaTeX spelling of a typographic one, ``like
this''.  Whether a quote opens or closes is decided from the character
before it, so the two do not have to be paired up and an odd one cannot
send the rest of the deck the wrong way round.

Only prose passes through here, so quotes in `code`, in maths, in listings
and inside raw LaTeX are left alone without having to be excluded.  A '\\"'
is a Literal and never reaches this either, which is the way out.
"""
        if not self.smart or '"' not in text:
            self._previous = text[-1:] or self._previous
            return text

        out = []
        for char in text:
            if char == '"':
                opens = (self._previous == ''
                         or self._previous in QUOTE_OPENS_AFTER)
                out.append('``' if opens else "''")
            else:
                out.append(char)
            self._previous = char

        return ''.join(out)

    def render_math(self, element):
        return '$%s$' % element.children

    def render_math_display(self, element):
        return '\\[%s\\]' % element.children

    def render_latex_math_display(self, element):
        # back exactly as written: the author asked for this spelling
        return '\\[%s\\]' % element.children

    def render_latex_math(self, element):
        return '\\(%s\\)' % element.children

    def render_raw_latex_inline(self, element):
        return element.children

    def render_literal(self, element):
        char = element.children
        return '\\' + char if char in LATEX_SPECIALS else char

    def render_highlight(self, element):
        levels = self.highlights[element.sign]
        text = self.render_children(element)
        for name in reversed(levels[min(element.level, len(levels)) - 1]):
            text = '\\%s{%s}' % (name, text)    # the first ends up outermost
        return text

    def render_strikethrough(self, element):
        return '\\sout{%s}' % self.render_children(element)

    def render_span(self, element):
        text = self.render_children(element)
        for name in reversed(SPAN_CLASS_RE.findall(element.attributes)):
            text = '\\%s{%s}' % (name, text)   # the first ends up outermost
        return text

    def render_emphasis(self, element):
        return '\\emph{%s}' % self.render_children(element)

    def render_strong_emphasis(self, element):
        return '\\textbf{%s}' % self.render_children(element)

    def render_code_span(self, element):
        return '\\texttt{%s}' % escape_latex(element.children)

    def coloured(self, text, colour):
        """coloured(str, str) -> str: the text, in `colour' if there is one."""
        return '\\textcolor{%s}{%s}' % (colour, text) if colour else text

    def marked(self, text, colour):
        """marked(str, str) -> str: a link's text, as a link looks.

'\\jblink' is the template's, so what links look like is one definition
there rather than a decision taken here for each of the three kinds.
"""
        return self.coloured('\\jblink{%s}' % text, colour)

    def render_link(self, element):
        body = self.render_children(element)
        if element.dest.startswith('#'):
            # '[text](#intro)' pairs with the '{#intro}' heading attribute,
            # which beamer turns into label=intro
            return '\\hyperlink{%s}{%s}' % (
                element.dest[1:], self.marked(body, self.link_color))
        return '\\href{%s}{%s}' % (escape_url(element.dest),
                                   self.marked(body, self.url_color))

    def render_auto_link(self, element):
        return self.marked('\\url{%s}' % escape_url(element.dest),
                           self.url_color)

    def render_image(self, element):
        # a reference-style image, '![alt][ref]', which carries no attributes
        return '\\includegraphics{%s}' % element.dest

    def render_graphic(self, element):
        options = []
        for key, value in element.values.items():
            relative_to = IMAGE_LENGTHS.get(key)
            fraction = relative_length(value) if relative_to else None
            if fraction is not None:
                value = '%s\\%s' % (fraction, relative_to)
            options.append('%s=%s' % (key, value))
        options.extend(element.flags)

        graphic = '\\includegraphics'
        if options:
            graphic += '[%s]' % ','.join(options)
        return graphic + '{%s}' % element.dest

    def render_inline_html(self, element):
        return ''


###########################################
class BeamerMarkdown(marko.Markdown):
    """marko.Markdown with the '%' comment lines and the '@preamble' blocks
taken out of the source.

parse() is the hook marko documents for preprocessing the text, and doing it
here rather than in convert() means anything that parses a document gets it,
the tests included.

The line endings are normalized first, because both passes work a line at a
time and marko will cut the lines its own way regardless: see
normalize_newlines().  A leading byte-order mark goes with them, and for
the same reason it goes in convert(): a document can arrive by either
door, and a rule applied at one of them is the drift this module keeps
paying for.  convert() cannot be the only place, because the tests and any
library caller reach marko through here; here cannot be the only place,
because FRONTMATTER_RE is anchored at the first character and runs before
this does.

What the preamble blocks held is left on the instance for convert() to pick
up; a caller rendering a body and no document, as the tests do, simply does
not ask.
"""

    #: the '@preamble' blocks of the last document parsed, joined
    preamble = ''

    #: whether '@abstract' is lifted out, as it is in a document; set by
    #: make_markdown()
    lifts_abstract = False

    #: the '@abstract' block of the last document parsed, as Markdown
    abstract = ''

    def parse(self, text):
        text = normalize_newlines(strip_byte_order_mark(text))
        self.preamble, text = split_preamble(text)
        if self.lifts_abstract:
            self.abstract, text = split_abstract(text)
        return super().parse(strip_comments(text))


###########################################
class DocumentRenderer(BeamerRenderer):
    """Renders a document rather than a deck: 'documentclass: article'.

Everything but the headings is the deck's renderer unchanged, which is the
point -- the body is the same LaTeX, and the template defines in an
article's own terms what a deck may use that an article can mean; what
only a slide means is refused.  A heading is a
sectioning command, by its level counted down from the top one; there are
no frames, so no slide level, and a footnote is one per document.
"""

    footnote_command = '\\footnote'

    #: the sectioning command '#' opens; set by make_markdown()
    top_level = 'section'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.forget_slide_only()

    def forget_slide_only(self):
        """forget_slide_only() -> None: starts a document's list afresh."""
        self._directive_depth = 0
        self._slide_only = []
        self._after_macro = None
        self._open_backslash = False

    def render_document(self, element):
        self.begin_document(element)
        self.forget_slide_only()
        body = ''.join(self.render(child) for child in element.children)
        self.refuse_slide_only()
        return body

    ####################
    # what only a slide means
    ####################

    def slide_only(self, construct, replacing=None):
        """slide_only(str, str) -> None

Notes a construct, to be reported at the end; in place of `replacing',
when that was noted already, so '\\only<2>' is not also listed as '\\only'.
"""
        if construct in self._slide_only:
            return
        if replacing in self._slide_only:
            self._slide_only[self._slide_only.index(replacing)] = construct
        else:
            self._slide_only.append(construct)

    def refuse_slide_only(self):
        """refuse_slide_only() -> None

Reports every construct only a slide means and stops, if there was one.
All of them at once, since fixing a document one error per run is slow,
and nothing is written: what is left would not be what was meant.
"""
        if not self._slide_only:
            return
        for construct in self._slide_only:
            print("%s: error: '%s' is for slides, and a document has none"
                  % (PROG, construct), file=sys.stderr)
        sys.exit('%s: a document cannot hold what only a slide means;'
                 ' remove it, or keep it inside an @if' % PROG)

    def check_latex(self, text):
        """check_latex(str) -> None

Looks through LaTeX written by hand for a command, an environment or an
overlay specification that only a slide means.
"""
        for match in LATEX_TOKEN_RE.finditer(text):
            if match.group(1) in SLIDE_ONLY_COMMANDS:
                self.slide_only('\\' + match.group(1))
        for match in LATEX_BEGIN_RE.finditer(text):
            if match.group(1) in SLIDE_ONLY_ENVIRONMENTS:
                self.slide_only('\\begin{%s}' % match.group(1))
        for match in OVERLAY_AFTER_RE.finditer(text):
            if match.group('name') in OVERLAY_COMMANDS \
                    or match.group('name') is None:     # an environment
                self.slide_only(match.group(1) + match.group('spec'))
        for match in OVERLAY_OPTION_RE.finditer(text):
            self.slide_only(match.group(0))

    def render_raw_latex_environment(self, element):
        name = BEGIN_ENV_RE.match(element.text).group(1)
        if name not in VERBATIM_ENVIRONMENTS:
            self.check_latex(element.text)
        return super().render_raw_latex_environment(element)

    def render_raw_latex_macro_line(self, element):
        self.check_latex(element.text)
        return super().render_raw_latex_macro_line(element)

    def render_raw_latex_inline(self, element):
        # 'a line\\pause' reaches here as the text 'a line\' and the macro
        # '\pause', which LaTeX reads as a break and the word: the macro's
        # backslash closes the one before it.
        if self._open_backslash:
            self.check_latex(element.children[1:])
        else:
            self.check_latex(element.children)
        self._open_backslash = False
        # An overlay after a macro in a sentence, '\item<2>', is not part
        # of the macro's element but the start of the text after it.
        self._after_macro = element.children
        return super().render_raw_latex_inline(element)

    def render_raw_text(self, element):
        text = element.children
        macro, self._after_macro = self._after_macro, None
        command = BARE_COMMAND_RE.match(macro or '')
        if command and command.group(1) in OVERLAY_COMMANDS:
            match = OVERLAY_SPEC_RE.match(text)
            if match:
                self.slide_only(macro + match.group(0), replacing=macro)
        self._open_backslash = (len(text) - len(text.rstrip('\\'))) % 2 == 1
        return super().render_raw_text(element)

    # The macros a span or a highlight writes are checked as a typed one
    # would be: '[x]{.alert}' is '\alert{x}' by another name (#57).
    def render_span(self, element):
        for name in SPAN_CLASS_RE.findall(element.attributes):
            if name in SLIDE_ONLY_COMMANDS:
                self.slide_only('{.%s}' % name)
        return super().render_span(element)

    def render_highlight(self, element):
        levels = self.highlights[element.sign]
        key = HIGHLIGHTS[element.sign][0]
        for name in levels[min(element.level, len(levels)) - 1]:
            if name in SLIDE_ONLY_COMMANDS:
                self.slide_only('%s: %s' % (key, name))
        return super().render_highlight(element)

    def render_directive(self, element):
        if element.name in CONDITIONAL_DIRECTIVES:
            return self.render_conditional(element)   # the branch decides
        if element.overlay:
            self.slide_only('@%s%s' % (element.name, element.overlay))
        elif element.name in SLIDE_ONLY_DIRECTIVES:
            self.slide_only('@' + element.name)
        if element.kind == 'latex':
            self.check_latex(element.text)
        if element.verbatim is not None:
            self.check_latex(element.verbatim[0])

        ratios = None
        if element.name == 'columns' and self._directive_depth == 0:
            ratios = column_ratios(element)
        self._directive_depth += 1
        try:
            if ratios:
                return self.render_paracol(element, ratios)
            return self.render_document_directive(element)
        finally:
            self._directive_depth -= 1

    def render_paracol(self, element, ratios):
        """render_paracol(Directive, list) -> str

'@columns' as paracol's columns, which break across a page as a
minipage cannot.  The widths become \\columnratio's fractions, scaled to
fill the line: paracol gives the last column whatever the others leave,
so three columns of 0.3 would otherwise be 0.3, 0.3 and 0.4.
"""
        columns = [child for child in element.children
                   if child.get_type() == 'Directive']
        bodies = [self.render_children(column) for column in columns]
        return ('\\columnratio{%s}\n\\begin{paracol}{%d}\n%s\\end{paracol}\n'
                % (','.join(ratios), len(columns),
                   '\\switchcolumn\n'.join(bodies)))

    def render_document_directive(self, element):
        """render_document_directive(Directive) -> str"""
        if element.name != 'note':
            return super().render_directive(element)

        # '@note' is a box in the text, the template's 'note': on paper
        # there is no second screen to send it to.  Text on the directive
        # line starts the note, as it does in a deck; '[item]' and other
        # options are \note's, and there is no \note.
        body = self.render_children(element)
        if element.kind == 'friendly':
            lead = ''.join(self.render(block)
                           for block in element.title).strip()
            body = lead + '\n' + body if body else lead + '\n'
        return '\\begin{note}\n%s\\end{note}\n' % body

    def render_heading(self, element):
        title, command, label, starred = document_heading_attributes(
            self.render_title(element))
        if command is None:
            first = DOCUMENT_SECTIONING.index(self.top_level)
            depth = min(first + element.level - 1,
                        len(DOCUMENT_SECTIONING) - 1)
            command = DOCUMENT_SECTIONING[depth]
        return '\\%s%s{%s}%s\n' % (command, '*' if starred else '', title,
                                    '\\label{%s}' % label if label else '')

    def render_slide_metadata(self, element):
        # An error, not a warning: a document has no slides, so whatever
        # the block says -- a title, an 'ifnot:' that was to leave the
        # slide out -- would be lost or wrong, and the output is not to be
        # trusted.  Named by its title or its label, as there is no line
        # number to give.
        meta = element.meta
        if 'title' in meta:
            which = " titled '%s'" % self.metadata_value(meta['title'])
        elif 'label' in meta:
            which = " labelled '%s'" % scalar(meta['label'])
        else:
            which = ''
        sys.exit("%s: a '===' slide block%s in a document; a document has"
                 ' no slides -- write a heading instead' % (PROG, which))

    def render_link(self, element):
        if element.dest.startswith('#'):
            # '{#intro}' on a heading is a \label here, not a frame's label,
            # and \hyperref is what reaches one of those
            return '\\hyperref[%s]{%s}' % (
                element.dest[1:],
                self.marked(self.render_children(element), self.link_color))
        return super().render_link(element)


###########################################
def column_ratios(element):
    """column_ratios(Directive) -> list or None

The fractions of the line '@columns' gives its columns, as \\columnratio
wants them -- scaled to add up to one, and written short -- or None when
paracol cannot set them and the template's minipages have to.  That is
when the columns are not all '@column' with a width that is a fraction of
the line, '0.4' or '40%' ('4cm' says nothing of the line), or when there
are fewer than two of them.  The caller sees to the other case paracol
cannot take, which is being inside a box: a block, a note, a column.
"""
    widths = []
    for child in element.children:
        if child.get_type() == 'BlankLine':
            continue
        if child.get_type() != 'Directive' or child.name != 'column' \
                or child.kind != 'friendly':
            return None
        fraction = relative_length(child.text)
        if fraction is None or decimal.Decimal(fraction) <= 0:
            return None
        widths.append(decimal.Decimal(fraction))
    if len(widths) < 2:
        return None
    total = sum(widths)
    return [format(round(width / total, 4).normalize(), 'f')
            for width in widths]


###########################################
def document_heading_attributes(title):
    """document_heading_attributes(str) -> (str, str, str, bool)

Splits a trailing attribute list off a document's heading, returning the
title, the sectioning command a class names (or None), the label, and
whether it is unnumbered:

    'Proofs {#proofs .unnumbered}'  ->  ('Proofs', None, 'proofs', True)

What only a slide understands, '{.fragile}' and the rest, is accepted and
ignored, so a heading moved over from a deck keeps working.
"""
    match = HEADING_ATTRS_RE.search(title)
    if not match:
        return title, None, None, False

    command, label, starred = None, None, False
    for token in match.group(1).split():
        if token.startswith('.') and token[1:] in DOCUMENT_SECTIONING:
            command = token[1:]
        elif token == '.unnumbered':
            starred = True
        elif token.startswith('#'):
            label = token[1:]
        elif token.startswith('label='):
            label = token[len('label='):]      # the deck's other spelling

    return title[:match.start()].rstrip(), command, label, starred


###########################################
def make_markdown(opts, meta=None):
    """make_markdown(argparse.Namespace, dict) -> marko.Markdown

marko instantiates the renderer itself, so the options it needs are handed
over as class attributes of a throwaway subclass.  The metadata comes in
because link colours are a property of the document, not of the run.
"""
    meta = meta or {}

    # 'colorlinks: false' leaves links looking like the prose around them;
    # 'urlcolor'/'linkcolor' choose the colour, as they do in pandoc.
    if as_bool(meta.get('colorlinks'), True):
        url_color = str(meta.get('urlcolor') or DEFAULT_URL_COLOR)
        link_color = str(meta.get('linkcolor') or url_color)
    else:
        url_color = link_color = ''

    document = document_class(meta) != 'beamer'
    renderer = type('_BeamerRenderer',
                    (DocumentRenderer if document else BeamerRenderer,),
                    {'slide_level': opts.slide_level,
                     'top_level': top_level(meta) if document else 'section',
                     'escapechar': opts.escapechar,
                     'url_color': url_color,
                     'link_color': link_color,
                     'highlights': {sign: highlight_levels(meta.get(key),
                                                           levels)
                                    for sign, (key, levels)
                                    in HIGHLIGHTS.items()},
                     'smart': as_bool(meta.get('smart'), True),
                     'metadata': meta,
                     'highlighter': highlighter_of(meta)})
    markdown = BeamerMarkdown(renderer=renderer,
                              extensions=[markdown_extension()])
    markdown.lifts_abstract = document
    return markdown


###########################################
def convert(text, template, opts):
    """convert(str, str, argparse.Namespace) -> str

Converts the Markdown source `text' into a complete Beamer document.
"""
    # Every document arrives here and nothing reads one earlier: the command
    # hands over what it read from the file or from stdin, split_frontmatter()
    # and the passes behind BeamerMarkdown.parse() all run below, and --pdf
    # takes its name from the path rather than the text.  So the byte-order
    # mark comes off here, and not at the three doors into this -- open_file()
    # would miss stdin, which is reconfigured rather than opened, and both
    # would miss this function, which the tests and any other caller use.
    # It has to happen before split_frontmatter(), whose pattern is anchored
    # at the very first character.
    meta, body = split_frontmatter(strip_byte_order_mark(text))

    # -V overrides the metadata block before anything is derived from it, so
    # that '-V title=...' also reaches the short title in the footline.
    meta.update(opts.variable)

    # A document gets the shipped document template, unless -t chose one;
    # $JIMBEAMER_TEMPLATE is the deck's default and stays out of it.
    document = document_class(meta) != 'beamer'
    if document and not getattr(opts, 'template_given', False):
        template = read_shipped(DOCUMENT_TEMPLATE)

    markdown = make_markdown(opts, meta)
    ast = markdown.parse(body)
    # Read now, as the preamble is below: rendering the metadata parses
    # again, and each parse replaces what the last one lifted out.
    abstract = markdown.abstract

    # '@preamble' is the inline spelling of 'header-includes', so it lands in
    # the same place and after it: what the deck wrote last wins, as the
    # preamble reads top to bottom.  Read now, because rendering the metadata
    # below parses again and the blocks of that are nobody's preamble.
    if markdown.preamble:
        written = [str(piece)
                   for piece in as_list(meta.get('header-includes'))]
        meta['header-includes'] = '\n'.join(written + [markdown.preamble])
    if opts.dump_ast:
        for child in ast.children:
            print(child, file=sys.stderr)
    slides = markdown.render(ast)

    # After the body, so that the renderer's quote state belongs to the deck
    # and not to whatever the title happened to end with.
    render_metadata(markdown, meta)
    # A value is rendered as a paragraph, not as a document, so what only a
    # slide means in a title is noted but not yet reported.
    if document:
        markdown.renderer.refuse_slide_only()

    variables = build_variables(meta, slides, document)

    # A document's abstract is written in the body, '@abstract', and only
    # there: prose of any length, paragraphs and all, is no metadata value.
    # Set whether or not there is one, because build_variables() passes
    # every metadata key through, and an 'abstract:' would reach the
    # template as it was typed.  Not every class has the environment --
    # book has none, and failed the build on it -- so LaTeX is asked, and a
    # quotation stands in.
    if document and meta.get('abstract') is not None:
        print("%s: warning: 'abstract:' in the metadata is not read; write"
              " the abstract in the body, as '@abstract ... @end abstract'"
              % PROG, file=sys.stderr)
    variables['abstract'] = ''
    if document and abstract:
        abstract = markdown.render(markdown.parse(abstract))
        variables['abstract'] = ABSTRACT % (abstract, abstract)

    # -V can also set a template variable that is not metadata at all.  The
    # ones computed from a metadata flag are excluded: -V reached those
    # through the metadata above, and letting the raw string through as well
    # would put the word 'false' on a slide where the block should be empty.
    for key, value in opts.variable.items():
        if key not in COMPUTED_VARIABLES and key not in MARKDOWN_METADATA:
            # not the prose keys either: those reached the metadata above and
            # were rendered there, and putting the raw string back would make
            # '\title[rendered]{raw}' disagree with itself
            variables[key] = value

    return string.Template(template).safe_substitute(variables)


###########################################
def parse_args(argv=None):
    """parse_args([str]) -> argparse.Namespace"""
    parser = argparse.ArgumentParser(
                prog=PROG,
                description="Convert Markdown into LaTeX Beamer slides.")
    parser.add_argument("file", nargs="?", default='-', metavar='FILE',
                        help="input markdown file, '-' for stdin "
                             "(default: stdin)")
    parser.add_argument('-o', '--output', metavar='FILE', default='-',
                        help="output .tex file, '-' for stdout "
                             "(default: stdout)")
    parser.add_argument('-t', '--template', metavar='FILE',
                        help="Beamer template file (default: %s next to this "
                             "script, or $%s)"
                             % (DEFAULT_TEMPLATE, TEMPLATE_ENV_VAR))
    parser.add_argument('-V', '--variable', action='append', default=[],
                        metavar='KEY=VALUE',
                        help="set a template variable, overriding the "
                             "metadata block (repeatable)")
    parser.add_argument('-l', '--slide-level', type=int, default=1,
                        metavar='N',
                        help="heading level that starts a new frame "
                             "(default: %(default)s)")
    parser.add_argument('--escapechar', default=LISTINGS_ESCAPECHAR,
                        metavar='CHAR',
                        help="escape character inside ```lstlisting blocks, "
                             "empty to switch it off (default: %(default)s)")
    parser.add_argument('--handout', action='store_true',
                        help="one page per frame: silence \\pausex, as "
                             "'handout: true' in the metadata does")
    parser.add_argument('-p', '--pdf', action='store_true',
                        help="also run latexmk (or pdflatex) on the result; "
                             "without -o the name is taken from the input")
    parser.add_argument('--verbose-latex', action='store_true',
                        help="show the LaTeX engine's output instead of just "
                             "its errors")
    parser.add_argument('-d', '--dump-ast', action='store_true',
                        help="dump the parsed Markdown tree to stderr")
    parser.add_argument('--version', action='version',
                        version='%(prog)s ' + VERSION)

    args = parser.parse_args(argv)

    # -V key=value pairs are more useful as a dict
    variables = {}
    for item in args.variable:
        key, sep, value = item.partition('=')
        if not sep:
            parser.error("-V expects KEY=VALUE, got '%s'" % item)
        variables[key.strip()] = value

    # the flag is the same thing as the metadata key, and says so louder
    if args.handout:
        variables['handout'] = 'true'

    args.variable = variables

    # A PDF cannot be made out of stdout, so --pdf needs a real file to
    # write; take its name from the input when -o was not given.
    if args.pdf and args.output == '-':
        if args.file == '-':
            parser.error('--pdf needs -o FILE, or a named input file')
        args.output = os.path.splitext(args.file)[0] + '.tex'

    # Opening the output truncates it, and that happens before a byte of the
    # input is read -- so if the two are the same file the deck is destroyed
    # and the frames come out empty.  'jimbeamer --pdf deck.tex' is the way in:
    # splitext() hands back the name it was given.
    if args.file != '-' and args.output != '-' and same_file(args.file,
                                                             args.output):
        parser.error("the output file '%s' is the input file" % args.output)

    args.file = open_file(parser, args.file, 'r', sys.stdin, 'input file')
    # Kept, because the handle is a temporary file whose name is not the
    # document's; --pdf and finish_output() both need where it is going.
    args.output_path = None if args.output == '-' else args.output
    args.output = open_output(parser, args.output, sys.stdout)

    # Whether -t chose the template: a document then uses it, where it would
    # otherwise get the shipped document template instead of this default.
    args.template_given = args.template is not None
    if args.template is None:
        args.template = open_file(parser, find_template(), 'r',
                                  what='default template')
    else:
        args.template = open_file(parser, args.template, 'r', what='template')

    return args


###########################################
def main():
    """main() -> None

The command.  A console script generated by pip calls this, and so does
'python -m jimbeamer'; running the file itself still works too.
"""
    args = parse_args()

    try:
        args.output.write(convert(args.file.read(), args.template.read(),
                                  args))
    except BaseException:
        # Includes the sys.exit() a bad metadata block raises.  Nothing but
        # the temporary file has been written, so the target is untouched.
        discard_output(args)
        raise

    # This is also what flushes it to disk before LaTeX is handed the name.
    finish_output(args)

    if args.pdf:
        sys.exit(run_latex(args.output_path, quiet=not args.verbose_latex))


###########################################
if __name__ == '__main__':
    main()
