"""Tests for jimbeamer.

    pytest                              # everything
    pytest -k frontmatter               # one area
    pytest -v                           # per-test names
"""

import itertools
import os
import re
import shutil
import stat
import string
import struct
import subprocess
import sys
import textwrap
import zlib

import pytest

import conftest


def doc(text):
    """doc(str) -> str: a readable inline document fixture."""
    return textwrap.dedent(text).lstrip('\n')


def without_comments(latex):
    """without_comments(str) -> str

Strips LaTeX comments.  Asserting that something is *absent* from the
template is otherwise defeated by the comments explaining why it is absent.
"""
    return re.sub(r'(?m)(?<!\\)%.*$', '', latex)


###########################################
# split_frontmatter() -- recognizing and parsing the metadata block
###########################################

###########################################
# @preamble -- LaTeX for the preamble, written in the deck
###########################################

def test_preamble_reaches_the_preamble(jimbeamer, opts):
    out = jimbeamer.convert(doc("""
        @preamble
        \\usepackage{tikz}
        @end

        # S

        text
    """), '$headerincludes', opts())
    assert out == '\\usepackage{tikz}'


def test_preamble_leaves_nothing_in_the_body(jimbeamer, opts):
    body = jimbeamer.convert(doc("""
        @preamble
        \\usepackage{tikz}
        @end

        # S

        text
    """), '$slides', opts())
    assert 'tikz' not in body
    assert 'preamble' not in body


def test_several_preambles_are_joined_in_order(jimbeamer, opts):
    out = jimbeamer.convert(doc("""
        @preamble
        \\usepackage{one}
        @end

        # S

        @preamble
        \\usepackage{two}
        @end
    """), '$headerincludes', opts())
    assert out == '\\usepackage{one}\n\\usepackage{two}'


def test_preamble_comes_after_header_includes(jimbeamer, opts):
    """The preamble reads top to bottom, so what the deck wrote last wins."""
    out = jimbeamer.convert(doc("""
        ---
        header-includes: \\usepackage{first}
        ---

        @preamble
        \\usepackage{second}
        @end

        # S
    """), '$headerincludes', opts())
    assert out == '\\usepackage{first}\n\\usepackage{second}'


def test_a_percent_line_in_a_preamble_is_latex(jimbeamer, opts):
    """It is taken out before the comment stripper runs, so a '%' in there
is a LaTeX comment and stays one."""
    out = jimbeamer.convert(doc("""
        @preamble
        % a note for LaTeX
        \\usepackage{tikz}
        @end

        # S
    """), '$headerincludes', opts())
    assert out.startswith('% a note for LaTeX')


def test_preamble_may_name_what_it_closes(jimbeamer, opts):
    out = jimbeamer.convert('@preamble\n\\usepackage{tikz}\n@end preamble\n'
                            '\n# S\n', '$headerincludes', opts())
    assert out == '\\usepackage{tikz}'


def test_a_preamble_inside_a_fence_is_not_one(jimbeamer, opts):
    """As with a '%' there: inside a fence it is somebody else's text."""
    body = jimbeamer.convert(doc("""
        # S

        ```markdown
        @preamble
        \\usepackage{tikz}
        @end
        ```
    """), '$slides', opts())
    assert '@preamble' in body
    assert '\\usepackage{tikz}' in body


def test_a_preamble_inside_a_verbatim_environment_is_not_one(jimbeamer, opts):
    body = jimbeamer.convert('# S\n\n\\begin{verbatim}\n@preamble\n'
                             '\\end{verbatim}\n', '$slides', opts())
    assert '@preamble' in body


def test_an_unclosed_preamble_ends_at_a_heading(jimbeamer, opts, capsys):
    """So a missing '@end' costs a slide rather than the rest of the deck."""
    out = jimbeamer.convert(doc("""
        @preamble
        \\usepackage{tikz}

        # S

        text
    """), '$headerincludes|$slides', opts())
    preamble, slides = out.split('|')
    assert '\\usepackage{tikz}' in preamble
    assert '\\begin{frame}{S}' in slides
    assert 'text' in slides
    assert 'never closed' in capsys.readouterr().err


def test_an_unclosed_preamble_at_the_end_is_reported(jimbeamer, opts, capsys):
    out = jimbeamer.convert('# S\n\n@preamble\n\\usepackage{tikz}\n',
                            '$headerincludes', opts())
    assert out == '\\usepackage{tikz}'
    assert 'never closed' in capsys.readouterr().err


def test_frontmatter_is_parsed(jimbeamer):
    meta, body = jimbeamer.split_frontmatter(doc("""
        ---
        title: "How to Give a Talk"
        aspectratio: 169
        colorlinks: true
        ---

        # Manual Testing
    """))
    assert meta == {'title': 'How to Give a Talk',
                    'aspectratio': 169,
                    'colorlinks': True}
    assert '# Manual Testing' in body


def test_frontmatter_keeps_yaml_types(jimbeamer):
    meta, _ = jimbeamer.split_frontmatter(doc("""
        ---
        aspectratio: 169
        fontsize: 10pt
        toc: false
        titlegraphic:
        ---
    """))
    assert isinstance(meta['aspectratio'], int)
    assert isinstance(meta['fontsize'], str)
    assert meta['toc'] is False
    assert meta['titlegraphic'] is None


def test_frontmatter_block_scalar_survives(jimbeamer):
    meta, _ = jimbeamer.split_frontmatter(doc("""
        ---
        header-includes: |
          \\usepackage{listings}

          \\input{macros.tex}
        ---
    """))
    assert meta['header-includes'] == \
        '\\usepackage{listings}\n\n\\input{macros.tex}\n'


def test_frontmatter_html_comments_are_stripped(jimbeamer):
    """HTML comments are valid Markdown but not valid YAML."""
    meta, _ = jimbeamer.split_frontmatter(doc("""
        ---
        title: T
        <!--lang: en-->
        date: today
        ---
    """))
    assert meta == {'title': 'T', 'date': 'today'}


@pytest.mark.parametrize('text, expected', [
    pytest.param('---\ntitle: T\n---\n', {'title': 'T'}, id='minimal'),
    pytest.param('---\ntitle: T\n...\n', {'title': 'T'}, id='closed-with-dots'),
    pytest.param('---   \ntitle: T\n---\t\n', {'title': 'T'}, id='fence-whitespace'),
    pytest.param('---\ntitle: "a --- b"\n---\n', {'title': 'a --- b'},
                 id='dashes-in-value'),
    pytest.param('---\n---\n', {}, id='empty-block'),
    pytest.param('---\r\ntitle: T\r\n---\r\n', {'title': 'T'}, id='crlf'),
])
def test_frontmatter_recognized_forms(jimbeamer, text, expected):
    meta, _ = jimbeamer.split_frontmatter(text)
    assert meta == expected


@pytest.mark.parametrize('text', [
    pytest.param('# Just a slide\n* bullet\n', id='no-metadata'),
    pytest.param('intro\n\n---\n\n# Slide\n', id='thematic-break'),
    pytest.param('\n---\ntitle: T\n---\n', id='not-on-the-first-line'),
    pytest.param('---\ntitle: T\n\n# Slide\n', id='no-closing-fence'),
])
def test_frontmatter_absent_leaves_the_document_alone(jimbeamer, text):
    """Anything that is not a metadata block has to survive untouched."""
    assert jimbeamer.split_frontmatter(text) == ({}, text)


def test_frontmatter_only_the_first_block_counts(jimbeamer):
    """Fences further down belong to the body."""
    meta, body = jimbeamer.split_frontmatter(
        '---\ntitle: T\n---\n\n# A\n\n---\n\n# B\n')
    assert meta == {'title': 'T'}
    assert '---' in body
    assert '# B' in body


def test_frontmatter_preserves_line_numbers(jimbeamer):
    """The block becomes blank lines so the body keeps its numbering."""
    text = doc("""
        ---
        title: T
        date: today
        ---

        # Slide
    """)
    _, body = jimbeamer.split_frontmatter(text)
    assert len(body.splitlines()) == len(text.splitlines())
    assert body.splitlines()[:4] == [''] * 4
    assert body.splitlines()[5] == '# Slide'


@pytest.mark.parametrize('block, message', [
    pytest.param('title: [unclosed', 'cannot parse the metadata block',
                 id='malformed-yaml'),
    pytest.param('just a string', 'must be a mapping', id='scalar'),
    pytest.param('- a\n- b', 'must be a mapping', id='sequence'),
])
def test_frontmatter_bad_block_exits_cleanly(jimbeamer, block, message):
    with pytest.raises(SystemExit) as caught:
        jimbeamer.split_frontmatter('---\n%s\n---\n' % block)
    assert message in str(caught.value)


###########################################
# strip_byte_order_mark() -- a mark in front of the first character
###########################################

def test_a_byte_order_mark_leaves_the_first_line_a_fence(jimbeamer, opts):
    """The mark is not whitespace, so Fence.OPEN_RE stopped matching and a
deck opening with '~~~' had no fence in it anywhere: every line of markup
in it reached LaTeX as prose.  Breaking this brings that back."""
    out = jimbeamer.convert('\ufeff~~~\na\n~~~\n', '$slides', opts())
    assert '\\begin{lstlisting}\na\n' in out
    assert '~~~' not in without_comments(out)


def test_a_byte_order_mark_leaves_a_metadata_block_a_metadata_block(
        jimbeamer, opts):
    """FRONTMATTER_RE is anchored with \\A, so the mark pushed the block out
of reach: the deck lost its title and the YAML was typeset on the first
slide.  This is the half of it that a fence test cannot see."""
    out = jimbeamer.convert('\ufeff---\ntitle: T\n---\n\n# S\n\ntext\n',
                            '$title|$slides', opts())
    assert out.startswith('T|')
    assert 'title: T' not in without_comments(out)


def test_a_byte_order_mark_is_taken_off_only_at_the_very_start(jimbeamer,
                                                               opts):
    """Anywhere but in front of the first character U+FEFF is a zero-width
no-break space that somebody meant to type, and passthrough says it reaches
LaTeX untouched.  Breaking this edits the author's text."""
    out = jimbeamer.convert('# S\n\nna\ufeffive\n', '$slides', opts())
    assert 'na\ufeffive' in out


###########################################
# find_template() -- where the default template comes from
###########################################

def test_template_defaults_to_beside_the_script(jimbeamer, monkeypatch,
                                                template_path):
    monkeypatch.delenv(jimbeamer.TEMPLATE_ENV_VAR, raising=False)
    assert jimbeamer.find_template() == template_path


def test_template_environment_variable_wins(jimbeamer, monkeypatch):
    monkeypatch.setenv(jimbeamer.TEMPLATE_ENV_VAR, '/somewhere/else.tpl')
    assert jimbeamer.find_template() == '/somewhere/else.tpl'


def test_template_empty_environment_variable_is_ignored(jimbeamer, monkeypatch,
                                                        template_path):
    monkeypatch.setenv(jimbeamer.TEMPLATE_ENV_VAR, '')
    assert jimbeamer.find_template() == template_path


###########################################
# parse_args() -- the command line
###########################################

def test_args_defaults(parse_args, template_path):
    args = parse_args([])
    assert args.file is sys.stdin
    assert args.output is sys.stdout
    assert args.slide_level == 1
    assert args.dump_ast is False
    assert args.variable == {}
    assert args.template.name == template_path


@pytest.mark.parametrize('argv, expected', [
    pytest.param(['-V', 'title=T'], {'title': 'T'}, id='one'),
    pytest.param(['-V', 'title=T', '-V', 'aspectratio=169'],
                 {'title': 'T', 'aspectratio': '169'}, id='several'),
    pytest.param(['-V', 'linkstyle=a=b'], {'linkstyle': 'a=b'},
                 id='value-with-equals'),
    pytest.param(['-V', '  title  =T'], {'title': 'T'}, id='key-is-stripped'),
    pytest.param(['-V', 'title='], {'title': ''}, id='empty-value'),
])
def test_args_variables_become_a_dict(parse_args, argv, expected):
    assert parse_args(argv).variable == expected


def test_args_dash_means_the_standard_streams(parse_args):
    args = parse_args(['-', '-o', '-'])
    assert args.file is sys.stdin
    assert args.output is sys.stdout


def test_args_missing_input_file_is_an_error(jimbeamer, capsys):
    with pytest.raises(SystemExit):
        jimbeamer.parse_args(['/no/such/deck.md'])
    assert "cannot open the input file '/no/such/deck.md'" \
        in capsys.readouterr().err


def test_args_variable_without_a_value_is_an_error(jimbeamer, capsys):
    with pytest.raises(SystemExit):
        jimbeamer.parse_args(['-V', 'oops'])
    assert 'KEY=VALUE' in capsys.readouterr().err


def test_args_missing_default_template_is_an_error(jimbeamer, monkeypatch, capsys):
    monkeypatch.setenv(jimbeamer.TEMPLATE_ENV_VAR, '/no/such/template.tpl')
    with pytest.raises(SystemExit):
        jimbeamer.parse_args([])
    assert 'default template' in capsys.readouterr().err


@pytest.mark.parametrize('argv', [['-l', '2'], ['--slide-level', '2']])
def test_args_slide_level(parse_args, argv):
    assert parse_args(argv).slide_level == 2


###########################################
# The renderer: helpers
###########################################

@pytest.mark.parametrize('text, expected', [
    pytest.param('a_b', 'a\\_b', id='underscore'),
    pytest.param('100%', '100\\%', id='percent'),
    pytest.param('a & b', 'a \\& b', id='ampersand'),
    pytest.param('#1', '\\#1', id='hash'),
    pytest.param('a{b}', 'a\\{b\\}', id='braces'),
    pytest.param('\\n', '\\textbackslash{}n', id='backslash'),
    pytest.param('a~b', 'a\\~{}b', id='tilde'),
    pytest.param('plain', 'plain', id='nothing-to-do'),
])
def test_escape_latex(jimbeamer, text, expected):
    assert jimbeamer.escape_latex(text) == expected


@pytest.mark.parametrize('title, expected', [
    pytest.param('Plain', ('Plain', [], None), id='no-attributes'),
    pytest.param('Algorithm {.fragile}', ('Algorithm', ['fragile'], None),
                 id='fragile'),
    pytest.param('T {.plain .allowframebreaks}',
                 ('T', ['plain', 'allowframebreaks'], None), id='two-classes'),
    pytest.param('T {label=intro}', ('T', ['label=intro'], None),
                 id='key-value'),
    pytest.param('T {#intro}', ('T', ['label=intro'], None), id='identifier'),
    pytest.param('T {.nosuchoption}', ('T', [], None),
                 id='unknown-class-dropped'),
    pytest.param('Part II {.section}', ('Part II', [], 'section'),
                 id='section'),
    pytest.param('T {.subsection}', ('T', [], 'subsection'), id='subsection'),
    pytest.param('T {.part}', ('T', [], 'part'), id='part'),
    pytest.param('T {.section .plain}', ('T', ['plain'], 'section'),
                 id='section-with-a-frame-option'),
    # a title may legitimately end in a braced LaTeX group
    pytest.param('A \\hlbl{Foo}', ('A \\hlbl{Foo}', [], None),
                 id='latex-group'),
    pytest.param('\\texttt{x}', ('\\texttt{x}', [], None),
                 id='only-a-latex-group'),
])
def test_split_heading_attributes(jimbeamer, title, expected):
    assert jimbeamer.split_heading_attributes(title) == expected


###########################################
# The renderer: document structure
###########################################

def test_render_one_frame_per_heading(render):
    result = render('# One\n\ntext\n\n# Two\n\ntext\n')
    assert result.count('\\begin{frame}') == 2
    assert result.count('\\end{frame}') == 2
    assert '\\begin{frame}{One}' in result
    assert '\\begin{frame}{Two}' in result


def test_render_heading_above_the_slide_level_is_a_section(render):
    result = render('# Part\n\n## Slide\n\ntext\n', slide_level=2)
    assert '\\section{Part}' in result
    assert '\\begin{frame}{Slide}' in result


def test_render_heading_below_the_slide_level_stays_in_the_frame(render):
    result = render('# Slide\n\n## Sub\n\ntext\n')
    assert result.count('\\begin{frame}') == 1
    assert 'Sub' in result


###########################################
# Section separator slides
###########################################

@pytest.mark.parametrize('level', ['section', 'subsection', 'part'])
def test_section_opens_the_level_and_takes_no_frame(render, level):
    """A bare '{.section}' heading opens the sectioning level and nothing
else; the separator slide is hooked onto it in the preamble."""
    body = render('# Part II {.%s}\n\n# Basics\ncontent\n' % level)
    assert '\\%s{Part II}' % level in body
    assert body.count('\\begin{frame}') == 1        # only "Basics"


def test_section_content_becomes_the_slide_after_it(render):
    """Content under the heading is not dropped."""
    body = render('# Part II {.section}\ncustom text\n\n# Basics\nx\n')
    assert body.index('\\section{Part II}') < body.index('custom text')
    assert body.count('\\begin{frame}') == 2


def test_section_keeps_other_frame_options_for_its_content(render):
    body = render('# Part II {.section .plain}\ncustom\n')
    assert '\\section{Part II}' in body
    assert '\\begin{frame}[plain]' in body


def test_section_title_may_hold_markdown(render):
    assert '\\section{\\textbf{Part} II}' in render('# **Part** II {.section}\n')


def test_section_class_chooses_the_level_above_the_slide_level(render):
    body = render('# Part {.part}\n\n## Slide\nx\n', slide_level=2)
    assert '\\part{Part}' in body


def test_section_above_the_slide_level_without_a_class(render):
    """Unchanged behaviour: a heading above the slide level is a section."""
    body = render('# Part\n\n## Slide\nx\n', slide_level=2)
    assert '\\section{Part}' in body


###########################################
# Separator slides and the table of contents, from the metadata
###########################################

def test_section_pages_are_hooked_on_by_default(convert):
    """As in pandoc. A deck with no sections registers hooks that never
fire, so the default costs nothing."""
    result = convert('# S\nx\n')
    for level in ('Part', 'Section', 'Subsection'):
        assert '\\AtBegin%s' % level in result


def test_section_pages_are_plain_and_unnumbered(convert):
    """A divider should carry no footline and consume no slide number."""
    result = convert('# S\nx\n')
    assert '\\frame[plain,noframenumbering]{\\sectionpage}' in result


@pytest.mark.parametrize('source, overrides', [
    pytest.param('---\nsection-titles: false\n---\n\n# S\nx\n', {},
                 id='from-the-metadata'),
    # -V gives a string, which must not read as a non-empty truth
    pytest.param('# S\nx\n', {'variable': {'section-titles': 'false'}},
                 id='from-the-command-line'),
])
def test_section_pages_can_be_switched_off(convert, source, overrides):
    """Assert on the hook, not on the word: the template's own comment
mentions \\AtBeginSection, which a substring check would match."""
    result = convert(source, **overrides)
    assert '\\AtBeginSection[]{' not in result
    assert '\\AtBeginPart{' not in result


def test_section_pages_come_before_header_includes(convert):
    """So that a deck defining its own \\AtBeginSection wins."""
    result = convert('---\nheader-includes: |\n'
                     '  \\AtBeginSection[]{\\frame{mine}}\n---\n\n# S\nx\n')
    assert result.index('\\AtBeginSection[]{\\frame[plain') \
        < result.index('\\AtBeginSection[]{\\frame{mine}}')


###########################################
# handout
###########################################

HANDOUT = '\\renewcommand{\\xpause}{}'


def test_handout_is_off_by_default(convert):
    assert HANDOUT not in convert('# S\n\ntext\n')


def test_handout_from_the_metadata(convert):
    assert HANDOUT in convert('---\nhandout: true\n---\n\n# S\n\ntext\n')


def test_handout_from_the_command_line(convert):
    assert HANDOUT in convert('# S\n\ntext\n', variable={'handout': 'true'})


def test_handout_comes_after_the_definition_it_replaces(convert):
    """It is a \\renewcommand, so \\xpause has to exist by then."""
    result = convert('---\nhandout: true\n---\n\n# S\n\ntext\n')
    assert result.index('\\newcommand{\\xpause}') < result.index(HANDOUT)


@pytest.mark.parametrize('key', ['slides', 'body', 'classoptions'])
def test_a_computed_variable_is_not_replaced_from_the_command_line(
        convert, key):
    """'-V slides=x' used to replace the whole deck, and '-V
classoptions=x' the options worked out from three keys."""
    result = convert('# S\n\ntext\n', variable={key: 'REPLACED'})
    assert 'REPLACED' not in result
    assert '\\begin{frame}{S}' in result
    assert '\\documentclass[dvipsnames]{beamer}' in result


@pytest.mark.parametrize('key', ['titlepage', 'toc', 'section-titles',
                                 'handout'])
def test_a_flag_variable_never_leaks_its_value_into_the_document(convert, key):
    """-V sets the flag, not the block of LaTeX computed from it: '-V
toc=false' means no table of contents, not the word 'false' on a slide."""
    result = convert('---\ntitle: T\n---\n\n# S\n\ntext\n',
                     variable={key: 'false'})
    assert '\nfalse\n' not in result
    assert '\ntrue\n' not in result


def test_toc_is_off_by_default(convert):
    assert '\\tableofcontents' not in convert('# S\nx\n')


def test_toc_when_asked_for(convert):
    result = convert('---\ntitle: T\ntoc: true\n---\n\n# S\nx\n')
    assert '\\tableofcontents' in result
    assert '\\frametitle{Outline}' in result
    # after the title page, before the slides
    assert result.index('\\titlepage') < result.index('\\tableofcontents')
    assert result.index('\\tableofcontents') < result.index('\\begin{frame}{S}')


def test_toc_title_can_be_set(convert):
    result = convert('---\ntoc: true\ntoc-title: "Contents"\n---\n\n# S\nx\n')
    assert '\\frametitle{Contents}' in result


def test_render_thematic_break_starts_an_untitled_frame(render):
    result = render('# One\n\ntext\n\n---\n\nmore\n')
    assert result.count('\\begin{frame}') == 2
    assert '\\begin{frame}\n' in result


def test_render_material_before_the_first_heading(render):
    result = render('orphan text\n\n# Slide\n')
    assert result.count('\\begin{frame}') == 2
    assert 'orphan text' in result


def test_render_metadata_blank_lines_make_no_empty_frame(jimbeamer, convert):
    """split_frontmatter() pads with blank lines; they must not become a frame."""
    result = convert('---\ntitle: T\n---\n\n# Slide\n')
    assert result.count('\\begin{frame}') == 1


###########################################
# The renderer: blocks
###########################################

def test_render_nested_lists(render):
    result = render('# S\n\n* one\n  * inner\n* two\n')
    assert result.count('\\begin{itemize}') == 2
    assert result.count('\\end{itemize}') == 2
    assert '\\item one' in result
    assert '\\item inner' in result


def test_render_ordered_list(render):
    result = render('# S\n\n1. one\n2. two\n')
    assert '\\begin{enumerate}' in result
    assert '\\end{enumerate}' in result


def test_render_tight_list_is_marked_tight(render):
    """Otherwise beamer leaves a gap between every item."""
    result = render('# S\n\n* one\n* two\n')
    assert '\\begin{itemize}\n\\tightlist' in result


def test_render_loose_list_is_not_marked_tight(render):
    """Items separated by blank lines are meant to breathe."""
    result = render('# S\n\n* one\n\n* two\n')
    assert '\\tightlist' not in result


def test_template_defines_tightlist(template):
    """The renderer emits it, so it cannot be left undefined."""
    assert 'providecommand{\\tightlist}' in template


def test_template_sets_every_enumerate_label_in_a_square(template):
    """A list that says how to count -- '(a)', '(iv)' -- reaches beamer as
the optional argument of enumerate, and beamer sets those labels with the
'mini template', which the themes make a ball.  Setting 'enumerate item'
alone left a lettered list in balls beside a numbered one in squares, and
nothing short of looking at the PDF said so."""
    code = without_comments(template)
    for name in ('item', 'subitem', 'subsubitem', 'mini template'):
        assert '\\setbeamertemplate{enumerate %s}' % name in code
    # every one of them through the one macro, so they cannot drift apart
    assert '[square]' not in code.split('enumerate item')[1]


@pytest.mark.parametrize('level', ['item', 'subitem', 'subsubitem'])
def test_the_mini_template_reaches_every_level(template, level):
    """It is the one template beamer uses for all three, so it has to pick.
\\beameritemnestingprefix, the obvious way, counts every list rather than
the enumerates among themselves: a lettered list inside a bullet would take
the second level's colours while the same list written '1.' took the first.
It picks by \\@enumdepth instead, which is what names the three above."""
    mini = without_comments(template).split('enumerate mini template')[1]
    assert '\\jbprojected{%s projected}' % level in mini
    assert '\\@enumdepth' in mini
    assert '\\beameritemnestingprefix' not in mini


def test_template_keeps_the_font_the_square_option_used_to_set(template):
    """beamer's [square] carries an [action] setting 'item projected' to
\\scriptsize, and it fired as a side effect of asking for the option.
Setting the templates by hand loses the action, the labels fall back to the
font theme's \\tiny, and -- the box being measured in ex of that same font
-- every label in every deck comes out a quarter smaller.  Nothing says so
but the PDF."""
    code = without_comments(template)
    assert '\\setbeamerfont{item projected}{size=\\scriptsize}' in code


def test_template_measures_the_label_it_boxes(template):
    """beamer's own square is 2.25ex wide whatever is in it, which fits one
character: '10' and 'iv' were printed across its edges."""
    code = without_comments(template)
    assert '\\settowidth{\\jbenumwidth}{#2}' in code
    assert '\\hbox to\\jbenumwidth' in code


@pytest.mark.parametrize('level', ['part', 'section', 'subsection'])
def test_template_separator_pages_carry_the_name_alone(template, level):
    """Beamer's own templates print "Section 1" above the name; ours are
those with that line dropped."""
    code = without_comments(template)
    assert '\\setbeamertemplate{%s page}' % level in code
    assert '\\insert%s\\par' % level in code
    assert '\\insert%snumber' % level not in code
    assert '\\%sname' % level not in code


@pytest.mark.parametrize('macro', [
    'hlbl', 'hlgr', 'hlrd', 'hlorg', 'hlgrey', 'hldgr', 'hlvio',
])
def test_template_defines_the_highlight_macros(template, macro):
    """Decks write these in their prose and nothing else defines them, so
dropping one silently breaks every deck that used it."""
    assert '\\newcommand{\\%s}' % macro in template


###########################################
# indentation, which is not syntax here
###########################################

@pytest.mark.parametrize('indent, id_', [
    pytest.param('', 'top-level'),
    pytest.param('    ', 'four-spaces'),
    pytest.param('        ', 'eight-spaces'),
    pytest.param('\t', 'tab'),
    pytest.param('\t\t', 'two-tabs'),
])
def test_a_fence_is_a_fence_at_any_indent(render, indent, id_):
    """marko caps the opener at three spaces, and the closer again inside
parse(), which is CommonMark's rule and the other half of the one this
format dropped.  With the indented code block gone and the cap left,
a fence lined up under a second-level bullet was neither: the lines fell
through to a paragraph and the backticks became an inline code span, so
the listing came out as '\\texttt{C int x; }' with the newlines gone and
nothing said."""
    body = render('# S\n\n%s```C\n%sint x;\n%s```\n' % (indent, indent, indent))
    assert '\\begin{lstlisting}[language={C}]\nint x;\n\\end{lstlisting}' in body
    assert 'texttt' not in body


@pytest.mark.parametrize('indent', ['    ', '\t'])
def test_a_listing_may_quote_an_indented_fence(render, indent):
    """Dropping marko's cap on the closing fence outright let any fence
line close the block, so a deck explaining this format -- a listing with
an indented ```` ``` ```` inside it -- was torn in two at the quoted
line.  The cap is kept, measured from the opener rather than the margin."""
    body = render('# S\n\n```markdown\nlike this:\n%s```C\n%sint x;\n%s```\n'
                  'and that is all\n```\n' % (indent, indent, indent))
    assert 'and that is all' in body
    assert body.count('\\begin{lstlisting}') == 1


def test_an_indented_fence_closes_where_it_says(render):
    """The closing fence is capped separately, in parse() rather than in a
pattern, so the opener alone was not enough: the listing ran past its own
closer and swallowed what followed."""
    body = render('# S\n\n@column 0.5\n\n\t```C\n\tint x;\n\t```\n\n'
                  '@end column\n')
    assert '\\begin{lstlisting}[language={C}]\nint x;\n\\end{lstlisting}' in body
    assert '@end column' not in body


@pytest.mark.parametrize('indent', ['    ', '\t'], ids=['spaces', 'tab'])
def test_a_fence_keeps_the_shape_of_its_body(render, indent):
    """The body is dedented by the opener's indent and no further, so what
is indented inside the listing stays indented and a blank line stays
blank.

A tab opener lost both.  marko dedents with Source.match_prefix, which
measures the line in expanded columns but the prefix in characters, so a
prefix holding a tab matched nothing and the fallback was line.lstrip():
every line flush left, and the blank ones gone altogether, since lstrip()
takes the newline too.  The two tab tests above passed throughout -- a
one-line body with nothing to lose."""
    body = render('# S\n\n%s```C\n%sif (x) {\n%s    y();\n\n%s    z();\n'
                  '%s}\n%s```\n' % ((indent,) * 6))
    assert ('\\begin{lstlisting}[language={C}]\n'
            'if (x) {\n    y();\n\n    z();\n}\n'
            '\\end{lstlisting}') in body


def test_a_listing_quoting_one_fence_keeps_the_rest_of_itself(render):
    """The parser and the two passes before it have to agree on where this
listing ends, and did not: the passes had no cap on the closing fence, so
the quoted ```` ```c ```` -- eight columns in, past the three a closer may
be -- ended the listing for them and not for the parser.

Everything after it was then outside a listing as far as they could see:
the '%' line went as a comment and the '@preamble' was lifted into the
real preamble, which fails the build looking for the package.  The parser
went on to emit the listing without them.  A deck explaining this format
lost four lines and was told nothing.

An even number of quoted fence lines put the passes back in step and hid
it, which is why the test above -- quoting a matched pair -- stayed
green."""
    body = render('# S\n\n```markdown\nopen one with\n\n        ```c\n\n'
                  'and close it with another.\n'
                  '% a comment line that belongs to the listing\n'
                  '@preamble\n\\usepackage{yourpackage}\n@end preamble\n'
                  '```\n')
    assert body.count('\\begin{lstlisting}') == 1
    assert '% a comment line that belongs to the listing' in body
    assert '@preamble' in body


def test_a_quoted_preamble_is_not_hoisted_out_of_its_listing(convert):
    """The other half of the one above, through convert() rather than
render(), since the damage lands in the preamble: '@preamble' inside a
listing is an example of one, and hoisting it wrote a \\usepackage into
the document that nothing had installed."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n```markdown\nopen one with\n\n'
                     '        ```c\n\nand close it with another.\n'
                     '@preamble\n\\usepackage{yourpackage}\n@end preamble\n```\n')
    preamble = result.split('\\begin{document}')[0]
    assert 'yourpackage' not in preamble


#: The body of the sweep below, written at its fence's own indent.  It
#: holds every line a fence has ever lost: one quoted fence line -- one, so
#: that a pass tracking fences on its own ends up inverted rather than back
#: in step -- a '%' that is content, an '@preamble' that is an example of
#: one, a line indented inside the listing, and a blank line.
SWEEP_BODY = [
    'keep me',
    '        ```c',            # quoted, deeper than a closer may be
    '',
    '    indented inside',
    '% a comment that is content',
    '@preamble',
    '\\usepackage{yourpackage}',
    '@end preamble',
]


def test_every_shape_of_fence_keeps_its_body(convert):
    """The invariant the three parts have to agree on, swept over the
shapes a fence comes in: a listing is its body and nothing else, dedented
by the opener's indent and no further.

Each of the last three releases fixed one of those parts against the one
deck that had been reported, and each fix left the parts further apart.
A single shape proves nothing here -- the tab tests passed through a
release in which every tab-opened listing came out flush left, because
their bodies were one unindented line with nothing to lose, and the test
quoting a fence passed through this one because it quoted a matched pair
and the drift cancelled.  Hence the cross product.

52 of these 84 shapes were wrong in 0.3.0."""
    bad = []
    for indent, marker, rel in itertools.product(
            ['', '  ', '    ', '\t', '\t\t', '   \t', '      '],
            ['```', '~~~', '````'],
            [0, 2, 4, 8]):
        inner = indent + ' ' * rel
        result = convert(
            '---\ntitle: T\n---\n\n# S\n\n'
            + '%s%smarkdown\n' % (indent, marker)
            + ''.join((inner + line).rstrip() + '\n' for line in SWEEP_BODY)
            + '%s%s\n' % (indent, marker)
            + '\nafter the listing\n')
        shape = 'indent=%r marker=%r rel=%d' % (indent, marker, rel)
        preamble, _, doc = result.partition('\\begin{document}')

        if 'yourpackage' in preamble:
            bad.append(shape + ': hoisted into the preamble')
            continue
        if doc.count('\\begin{lstlisting}') != 1:
            bad.append(shape + ': %d listings'
                       % doc.count('\\begin{lstlisting}'))
            continue
        if 'after the listing' not in doc:
            bad.append(shape + ': swallowed what followed it')
            continue

        got = doc.split('\\begin{lstlisting}')[1].split('\n', 1)[1]
        got = got.split('\\end{lstlisting}')[0]
        want = ''.join((' ' * rel + line).rstrip() + '\n'
                       for line in SWEEP_BODY)
        if got != want:
            bad.append('%s:\n   want %r\n   got  %r' % (shape, want, got))

    assert not bad, '%d of 84 shapes:\n%s' % (len(bad), '\n'.join(bad))


@pytest.mark.parametrize('line', ['```C', '``` done'], ids=['lang', 'words'])
def test_a_fence_with_an_info_string_does_not_close_one(render, line):
    """A closing fence has nothing on it but whitespace.  The passes
before the parser matched the backticks and stopped looking, so a listing
quoting ```` ```C ```` ended there for them and not for the parser -- the
same disagreement as above, reached by a different line."""
    body = render('# S\n\n```markdown\n%s\n'
                  '%% a comment line that belongs to the listing\n```\n' % line)
    assert '% a comment line that belongs to the listing' in body


#: A listing with something after its closing backticks -- whatever goes
#: in the '%s' -- and then the three lines that say which parts of the
#: module believed the listing had ended there.  The parser answers with
#: where it puts '\end{lstlisting}', the comment stripper with whether the
#: '%' line survived, and the preamble splitter with whether the
#: '@preamble' was hoisted into the document's own.  Nothing closes the
#: listing afterwards: if the backticks did not, it runs to the end of the
#: document, which is what CommonMark says it does.
FENCE_WITH_A_TRAILER = ('---\ntitle: T\n---\n\n# S\n\n'
                        '```markdown\ninside the listing\n```%s\n'
                        '%% a comment line\n@preamble\n'
                        '\\usepackage{yourpackage}\n@end preamble\n'
                        'after the backticks\n')


def parts_of(result):
    """parts_of(str) -> (str, str, str)

The preamble, the body of the listing and the rest of the document, which
is what the three parts of the fence rules each have to be asked about.
"""
    preamble, _, body = result.partition('\\begin{document}')
    listing = body.split('\\begin{lstlisting}')[1].split('\n', 1)[1]
    return preamble, listing.split('\\end{lstlisting}')[0], body


@pytest.mark.parametrize('trailer', ['', ' ', '\t', '  \t '],
                         ids=['nothing', 'space', 'tab', 'both'])
def test_a_space_or_a_tab_after_the_backticks_still_closes_a_fence(convert,
                                                                   trailer):
    """The half of the rule that must survive narrowing it: CommonMark
allows spaces and tabs after a closer, so these are closers and what
follows them is the document again -- the '%' line a comment, the
'@preamble' the preamble."""
    result = convert(FENCE_WITH_A_TRAILER % trailer)
    preamble, listing, body = parts_of(result)
    assert '\\usepackage{yourpackage}' in preamble
    assert listing == 'inside the listing\n'
    assert '% a comment line' not in body


@pytest.mark.parametrize('space', ['\u00a0', '\u2000', '\u3000', '\v'],
                         ids=['nbsp', 'en-quad', 'ideographic',
                              'vertical-tab'])
def test_a_space_that_is_not_one_here_closes_no_fence(convert, space):
    """CommonMark allows spaces and tabs after a closing fence and nothing
else, and vim's '\\s' is the same two characters.  This pattern said
'[^\\n\\S]', where '\\S' on a str pattern is Unicode aware, so every space
Unicode knows of closed the listing for the converter while the syntax
file went on colouring it as code -- the converter being the permissive
one for once.  A listing that quotes a fence, with a no-break space picked
up from a web page or a slide, lost everything after it: issue #26."""
    preamble, listing, _ = parts_of(convert(FENCE_WITH_A_TRAILER % space))
    assert 'yourpackage' not in preamble
    assert listing.endswith('after the backticks\n')
    assert '% a comment line' in listing


def test_a_form_feed_after_the_backticks_closes_the_fence_regardless(convert):
    """Not by this module's rules -- it has none for a form feed, which is
no more a closer than a no-break space is -- but by marko's, which end a
line on one before any of this is asked.  The parser therefore sees a bare
'```' and closes there whatever Fence thinks.

normalize_newlines() is what makes the two passes in front of it end the
line in the same place.  Without it, narrowing the closer left the listing
closed for the parser and open for them, so the '%' line reached the slide
as a LaTeX comment and the '@preamble' came out as '\\begin{preamble}', an
environment nothing defines."""
    preamble, listing, body = parts_of(convert(FENCE_WITH_A_TRAILER % '\f'))
    assert '\\usepackage{yourpackage}' in preamble
    assert listing == 'inside the listing\n'
    assert '% a comment line' not in body


def test_a_deck_written_with_crlf_is_the_deck_it_was_written_as(convert):
    """A carriage return reaches here: a named file loses it to text mode
on the way in, but stdin -- this command's default input -- is
reconfigured rather than opened, and the standard streams are created with
newline='\\n' rather than universal newlines, so nothing translates
anything.  FRONTMATTER_RE has always said '\\r?\\n' and was right to.

'@preamble\\r' and '@end preamble\\r' both end in '[ \\t]*$' and so matched
neither: a CRLF deck's preamble stayed where it was written and reached
LaTeX as '\\begin{preamble}'.  Narrowing the closing fence to spaces and
tabs would have put the listing in the same position, since the
'[^\\n\\S]' it used to say had been quietly taking the '\\r'."""
    deck = (FENCE_WITH_A_TRAILER % '').replace('\n', '\r\n')
    preamble, listing, body = parts_of(convert(deck))
    assert '\\usepackage{yourpackage}' in preamble
    assert listing == 'inside the listing\n'
    assert '% a comment line' not in body


def test_indented_prose_is_reported_once_it_stops_being_a_listing(render,
                                                                  capsys):
    """Refusing silently is a trap on a deck written before this: what was
a listing becomes prose, and prose reaches LaTeX untouched, so '&' and
'_' stop the build while '--' and a pair of quotes change on the slide
without a word."""
    render('# S\n\nThe numbers:\n\n    name    time & memory\n')
    assert 'indented text is prose' in capsys.readouterr().err


def test_an_ordinary_list_continuation_is_not_reported(render, capsys):
    """The warning has to fire where the meaning changed and nowhere
else, or a deck full of indented bullets drowns in it."""
    render('# S\n\n* an item\n  continued on the next line\n')
    assert capsys.readouterr().err == ''


@pytest.mark.parametrize('indent', ['', '  ', '    ', '\t'])
def test_end_preamble_and_else_take_any_indent_too(convert, indent):
    """Three of the four patterns loosened with DIRECTIVE_RE had no test
of their own, so restoring the cap on any of them left the suite green."""
    result = convert('---\ntitle: T\nhandout: true\n---\n\n# S\n\n'
                     '%s@preamble\n%s\\usepackage{tikz}\n%s@end preamble\n\n'
                     '%s@if handout\n%sbranch-alpha\n%s@else\n%sbranch-beta\n'
                     '%s@end if\n' % ((indent,) * 8))
    assert '\\usepackage{tikz}' in result
    assert 'branch-alpha' in result
    assert 'branch-beta' not in result


def test_a_percent_comment_in_the_metadata_is_anchored(convert):
    """Blind to indentation it reached inside values: a quoted title
continued onto a line beginning '%' lost that line, and what was left was
an unterminated string and a hard exit."""
    result = convert('---\ntitle: "Coverage went from 30\n  %-ish to 95%"\n'
                     '% a real comment\n---\n\n# S\n\nx\n')
    assert '%-ish to 95%' in result
    assert 'a real comment' not in result


def test_a_percent_line_survives_an_indented_fence(render):
    """The comment stripper has to see a fence wherever the converter
does.  Its pattern was capped at three spaces -- right while four made an
indented code block, where a line of backticks is literal text -- so a
fence lined up under a bullet, four columns in, was invisible to it and
the '%' lines of the listing were deleted as comments.  marko measured
the indent relative to the item and emitted the listing anyway, one line
short, silently."""
    body = render('# S\n\n* an item\n    ```C\n    int x;\n'
                  '    % still code\n    ```\n')
    assert '% still code' in body


def test_a_percent_line_is_still_a_comment_outside_a_fence(render):
    """The other half: loosening the fence must not make '%' content
everywhere."""
    body = render('# S\n\n* an item\n    % a comment, not code\n')
    assert 'a comment, not code' not in body


@pytest.mark.parametrize('marker', ['-', '*', '+', '1.', '1)'])
@pytest.mark.parametrize('mark', ['```', '~~~'], ids=['backtick', 'tilde'])
def test_a_percent_line_survives_a_fence_opened_on_a_marker(render, marker,
                                                            mark):
    """A fence may open on the list marker's own line -- '- ```C' makes the
item's content a listing -- and Fence.OPEN_RE is anchored at the margin,
so Fence.opens() said no, LiteralScanner never entered literal mode, and
the comment stripper deleted the line before marko saw it.  marko itself
got it right, because by then the item's prefix had been taken off: the
parser and the two passes in front of it disagreeing again, in the one
shape where the opener is not at the start of its line."""
    body = render('# S\n\n%s %sC\n  %% still code\n  int x;\n  %s\n'
                  % (marker, mark, mark))
    assert '% still code' in body


def test_a_quoted_preamble_survives_a_fence_opened_on_a_marker(convert):
    """The other half, and the expensive one: the preamble splitter asks
the same scanner, so an '@preamble' quoted in such a listing was lifted
into the real preamble.  The listing came out empty and the document
gained a \\usepackage nobody had installed."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n- ```text\n  @preamble\n'
                     '  \\usepackage{yourpackage}\n  @end preamble\n  ```\n')
    preamble, _, body = result.partition('\\begin{document}')
    assert 'yourpackage' not in preamble
    assert '@preamble' in body


@pytest.mark.parametrize('marker', ['2.', '7)'])
def test_an_ordered_marker_that_is_not_one_opens_nothing(render, marker):
    """CommonMark lets a list interrupt a paragraph only when it is a
bullet, or is ordered and starts at 1.  So this is the paragraph carrying
on and the backticks are a code span, not a fence -- the converter emits
no listing at all, and a '%' below it is an ordinary comment.

Deciding that needs the line before, which is why the test matters: it is
the rule a pattern cannot carry and a scanner can, and it is what makes
this fix possible where the same one in the syntax file was not."""
    body = render('# S\n\nprose\n%s ```C\n%% a real comment\n' % marker)
    assert 'a real comment' not in body


def test_a_bullet_may_still_interrupt_a_paragraph(render):
    """The other side of that rule, and the reason it cannot simply be
'a marker needs a blank line before it': a bullet interrupts a paragraph
quite legally, so this one really does open a listing."""
    body = render('# S\n\nprose\n- ```C\n  %% still code\n  ```\n')
    assert '% still code' in body


def test_a_marker_four_columns_in_opens_nothing(render):
    """A list starts at three columns of indent at most.  Beyond that it
is prose -- this format has no indented code block to make it anything
else -- so the backticks are a code span and the '%' below is a comment.
Without the cap the scanner would take every indented marker for a list
and stop stripping comments from there on."""
    body = render('# S\n\nprose\n    - ```C\n%% a real comment\n')
    assert 'a real comment' not in body


def test_a_body_outside_the_items_indent_is_the_gap_that_is_left(render,
                                                                 capsys):
    """Where the approximation is wrong, pinned so that it is known rather
than discovered.  The scanner measures the fence from the item's content
column and reads to the matching closer; marko ends the item at the first
line that is not indented into it, so the two disagree about which lines
are the listing.

The error changes direction rather than going away: a line is kept where
it used to be deleted, and it reaches LaTeX as an ordinary comment.  The
deck is the shape issue #25 warns about, so it is not silent either."""
    body = render('# S\n\n- ```C\n%% looks like a comment\n  ```\n\ntail\n')
    assert '% looks like a comment' in body
    assert 'fence was never closed' in capsys.readouterr().err


def test_a_percent_line_survives_an_indented_verbatim(render):
    """VERBATIM_BEGIN_RE never had the cap, so this already worked --
pinned because the two belong together and a future tidy-up might give
them one pattern."""
    body = render('# S\n\n* an item\n    \\begin{verbatim}\n'
                  '    % still content\n    \\end{verbatim}\n')
    assert '% still content' in body


def test_the_fence_rules_are_written_down_once(jimbeamer):
    """Three parts of the module have to agree on where a fence starts and
stops -- the parser, the preamble splitter and the comment stripper --
and for three releases running they each decided for themselves.  Every
fix went into whichever one the bug was filed against and moved it out of
step with the other two, so the next report was the same bug wearing a
different hat: issue #12, then a listing torn at a quoted fence, then a
'%' line deleted and an '@preamble' hoisted out of the listing explaining
them.

Fence is the one place now.  A second spelling of either pattern is that
drift starting over, which is what this counts."""
    import inspect
    source = inspect.getsource(jimbeamer)
    assert source.count('`{3,}') == 1       # the opener, in Fence.OPEN_RE
    assert source.count('(`+|~+)') == 1     # the closer, in Fence.CLOSE_RE


def test_an_indented_block_is_not_a_listing(render):
    """CommonMark makes four spaces a code block.  A deck indents to line
something up with the list item it belongs to, so that rule turned a
directive or a run of raw LaTeX into a listing, silently."""
    body = render('# S\n\nprose\n\n    indented, not code\n')
    assert 'lstlisting' not in body
    assert 'indented, not code' in body


def test_a_fence_is_still_a_listing(render):
    """Which is now the only way to say it."""
    body = render('# S\n\n```C\nint x;\n```\n')
    assert '\\begin{lstlisting}[language={C}]\nint x;' in body


@pytest.mark.parametrize('indent', ['', '  ', '    ', '\t'])
def test_a_directive_may_be_indented(render, indent):
    """It lines up with the list item or the column it belongs to.  Four
spaces used to make it a listing; nothing caps it now."""
    body = render('# S\n\n%s@block B\n%sx\n%s@end block\n'
                  % (indent, indent, indent))
    assert '\\begin{block}{B}' in body
    assert '\\end{block}' in body


def test_an_indented_directive_inside_a_nested_item(render):
    """The case that found this: a figure lined up under a second-level
bullet came out as a listing."""
    body = render(doc("""
        # S

        * outer
          * inner

            @minipage 6cm
            \\input{figs/x}
            @end minipage
    """))
    assert '\\begin{minipage}{6cm}' in body
    assert 'lstlisting' not in body


###########################################
# a fence that is never closed
###########################################

def test_a_closer_outside_the_list_item_is_reported(render, capsys):
    """A closing fence written at the margin under an item it was opened
in does not belong to the item, so the item ends and the fence is closed
by running out of container instead of by its closer.  The ``` line is
then read again at top level as a *new* opener running to the end of the
deck, so the heading after it and its prose come out inside a listing:
two frames become one, and until this warning nothing was printed at
all."""
    body = render('# One\n\n- an item\n  ```C\n  int x;\n```\n\n'
                  '# Two\n\nprose\n')
    assert body.count('\\begin{frame}') == 1, 'the deck really is damaged'
    assert "the '```C' fence was never closed" in capsys.readouterr().err


def test_a_closer_outside_the_item_swallowing_a_directive_is_reported(
        render, capsys):
    """The same shape costing a directive rather than a frame: '@end
column' is typeset as code and the column it would have closed stays
open, which LaTeX then complains about somewhere else entirely."""
    body = render('# S\n\n@columns\n@column 0.5\n\n- an item\n  ```C\n'
                  '  int x;\n```\n\n@end column\n\n@column 0.5\n\nright\n\n'
                  '@end columns\n')
    assert '@end column' in body, 'the directive really is typeset as code'
    assert 'fence was never closed' in capsys.readouterr().err


def test_a_fence_emptied_by_a_lazy_body_line_is_reported(render, capsys):
    """A body line at the margin ends the item before the fence has a
single line, so the listing comes out empty and the line it should have
held is typeset as prose -- where LaTeX reads it, and a '&' or a '_' in
it stops the build with nothing pointing back here."""
    body = render('# S\n\n- an item\n  ```C\nint x;\n  ```\n\nafter\n')
    assert '\\begin{lstlisting}[language={C}]\n\n\\end{lstlisting}' in body, \
        'the listing really does come out empty'
    assert 'fence was never closed' in capsys.readouterr().err


def test_an_unclosed_fence_at_the_end_of_the_file_is_reported(render, capsys):
    """The same loss with the deck ending inside the listing rather than a
frame being swallowed, and the same code path.  CommonMark closes a fence
at the end of the document, which makes this legal and almost never what
was meant -- and an unclosed '@preamble' at the end of the file has been
reported for the same reason all along."""
    render('# S\n\n```C\nint x;\n')
    assert 'fence was never closed' in capsys.readouterr().err


@pytest.mark.parametrize('text', [
    '# S\n\n```C\nint x;\n```\n',
    '# S\n\n- an item\n  ```C\n  int x;\n  ```\n',
    '# S\n\n* an item\n    ```C\n    int x;\n  ```\n',
    '# S\n\n```markdown\nquoting\n    ```c\n```\n',
], ids=['top-level', 'in-an-item', 'slack', 'quoting'])
def test_a_closed_fence_says_nothing(render, capsys, text):
    """The warning has to fire where the fence was lost and nowhere else,
or a deck full of listings drowns in it.  The quoted fence is here
because the two passes before the parser track fences of their own: an
odd number of quoted fence lines is what used to leave them inverted, and
a warning is one more thing that can go wrong at a line like that."""
    render(text)
    assert capsys.readouterr().err == ''


def test_the_warning_names_the_fence_it_means(render, capsys):
    """No line number is given because there is none to give --
strip_comments() deletes lines before marko ever counts them -- so the
opener's info string is all the author has to grep for, and a deck with
several listings needs it to be the right one."""
    render('# S\n\n```C\nint x;\n```\n\n- an item\n  ```python\n'
           '  x = 1\n```\n')
    error = capsys.readouterr().err
    assert "'```python'" in error
    assert "'```C'" not in error


def test_the_example_deck_closes_every_fence(convert, deck, capsys):
    """The warning is only worth having if a sound deck is silent, and
EXAMPLE is the deck that stands in for a real one."""
    convert(deck)
    assert capsys.readouterr().err == ''


###########################################
# '%' in the metadata, where YAML has no comment to borrow
###########################################

def test_a_percent_line_is_a_comment_in_the_metadata(convert):
    """'%' opens a directive in YAML, so it cannot be left to the parser.
It is the format's comment everywhere else, and a deck should not have to
remember where it stops working."""
    result = convert('---\ntitle: T\n% theme: metropolis\n'
                     '% a note to self\n---\n\n# S\n\nx\n')
    assert 'usetheme{default}' in result
    assert 'metropolis' not in result
    assert 'a note to self' not in result


def test_a_percent_line_is_a_comment_in_a_slide_block(render):
    body = render('===\ntitle: A slide\n% itemsep: 1.2em\nlabel: here\n'
                  '---\n\n* x\n')
    assert '[label=here]{A slide}' in body
    assert 'setlength{\\itemsep}' not in body


def test_render_block_quote(render):
    assert '\\begin{quote}' in render('# S\n\n> quoted\n')


def test_render_html_comments_are_dropped(render):
    """This is how a deck's commented-out slides disappear."""
    result = render('# S\n\n<!-- a comment -->\n\ntext\n')
    assert 'comment' not in result
    assert 'text' in result


@pytest.mark.parametrize('source', [
    pytest.param('# S\n\n<!--\nline one\nline two\n-->\n\ntext\n',
                 id='several-lines'),
    pytest.param('# S\n\ntext <!-- aside -->\n', id='inline'),
    pytest.param('# S\n\ntext\n\n<!-- # Hidden\n\n* not shown\n-->\n',
                 id='a-whole-slide'),
])
def test_render_comment_forms_are_all_dropped(render, source):
    result = render(source)
    assert 'text' in result
    for word in ('line one', 'aside', 'Hidden', 'not shown'):
        assert word not in result


@pytest.mark.parametrize('comment', [
    pytest.param('<!-- note -->\n', id='one-line'),
    pytest.param('<!--\nnote\n-->\n', id='several-lines'),
    pytest.param('<!-- note\n\n* not an item\n-->\n', id='a-blank-inside'),
    pytest.param('<!-- note\n```\n-->\n', id='a-fence-inside'),
])
def test_render_a_comment_between_list_items_keeps_the_list_whole(render,
                                                                   comment):
    """A note, as a '%' line is: it used to be an HTML block, and a block
ends a list, so '* one', a comment, '* two' made two lists."""
    result = render('# S\n\n* one\n%s* two\n' % comment)
    assert result.count('\\begin{itemize}') == 1
    assert '\\tightlist' in result
    assert 'note' not in result and 'not an item' not in result


def test_render_a_comment_line_goes_whole(render):
    """CommonMark takes the rest of the closing line into the HTML block,
so it was dropped before, and is dropped now."""
    result = render('# S\n\n<!-- a -->dropped\n\nkept\n')
    assert 'dropped' not in result
    assert 'kept' in result


def test_render_a_comment_before_the_first_heading_makes_no_slide(render):
    """It was content before the first heading, so an untitled frame and
a blank slide; parking the opening slide is what a comment there is for."""
    result = render('<!--\n# Parked\n\n* p\n-->\n\n# A\n\nx\n')
    assert result == '\\begin{frame}{A}\nx\n\n\\end{frame}\n'


def test_render_a_comment_does_not_split_a_paragraph(render):
    assert 'before\nafter' in render('# S\n\nbefore\n<!-- x -->\nafter\n')


def test_render_an_unclosed_comment_runs_to_the_end(render):
    """As an unclosed HTML block did."""
    result = render('# S\n\nkept\n\n<!-- open\n\n# T\n\ngone\n')
    assert 'kept' in result
    assert 'gone' not in result and '{T}' not in result


@pytest.mark.parametrize('source', [
    pytest.param('```html\n<!-- kept -->\n```\n', id='in-a-fence'),
    pytest.param('\\begin{verbatim}\n<!-- kept -->\n\\end{verbatim}\n',
                 id='in-verbatim'),
    pytest.param('text `<!-- kept -->`\n', id='not-opening-the-line'),
])
def test_render_a_comment_that_is_content_is_left_alone(render, source):
    assert 'kept' in render('# S\n\n' + source)


def test_render_an_indented_comment_keeps_the_list_whole(render):
    result = render('# S\n\n* one\n  <!-- note -->\n* two\n')
    assert result.count('\\begin{itemize}') == 1
    assert 'note' not in result


def test_render_comments_inside_a_listing_are_content(render):
    result = render('# S\n\n```C\n/* kept */\n// kept\n```\n')
    assert '/* kept */' in result
    assert '// kept' in result


def test_render_an_escaped_percent_survives(render):
    """A bare '%' would comment out the rest of the line in LaTeX."""
    assert '100\\% sure' in render('# S\n\n100\\% sure\n')


###########################################
# '%' line comments, stripped before marko runs
###########################################

@pytest.mark.parametrize('source', [
    pytest.param('# S\n\n% a note\n\ntext\n', id='on-its-own'),
    pytest.param('# S\n\ntext\n% a note\n', id='under-a-paragraph-line'),
    pytest.param('# S\n\n  % a note\n\ntext\n', id='indented'),
    pytest.param('# S\n\n%a note\n\ntext\n', id='no-space-after-it'),
])
def test_comment_lines_never_reach_the_output(convert, source):
    result = convert(source)
    assert 'a note' not in result


def test_comment_line_does_not_split_a_paragraph(render):
    """It is removed, not blanked: a blank line would end the paragraph."""
    body = render('# S\n\nbefore\n% a note\nafter\n')
    assert 'before\nafter' in body


def test_comment_line_does_not_split_a_list(render):
    """The reason to prefer '%' over '<!-- -->' for a note."""
    body = render('# S\n\n* one\n% a note\n* two\n')
    assert body.count('\\begin{itemize}') == 1
    assert 'a note' not in body


def test_comment_line_does_not_make_a_list_loose(render):
    body = render('# S\n\n* one\n% a note\n* two\n')
    assert '\\tightlist' in body


@pytest.mark.parametrize('source, kept', [
    pytest.param('# S\n\n```C\n% not a comment\n```\n', '% not a comment',
                 id='in-a-fenced-block'),
    pytest.param('# S\n\n```C\nint r = a % b;\n```\n', 'a % b',
                 id='modulo-in-code'),
    pytest.param('# S\n\n```C\nprintf("%d", r);\n```\n', '"%d"',
                 id='a-printf-format'),
    pytest.param('# S\n\n\\begin{verbatim}\n% kept\n\\end{verbatim}\n',
                 '% kept', id='in-a-verbatim-environment'),
    pytest.param('# S\n\ntext with a % trailing note\n',
                 'text with a % trailing note', id='partway-along-a-line'),
    pytest.param('# S\n\n100\\% sure\n', '100\\% sure', id='escaped'),
])
def test_a_percent_that_is_not_a_comment_line_is_kept(render, source, kept):
    assert kept in render(source)


def test_comment_lines_are_stripped_before_parsing(jimbeamer):
    """strip_comments() runs on the source, so marko never sees them."""
    assert jimbeamer.strip_comments('a\n% note\nb\n') == 'a\nb\n'
    assert jimbeamer.strip_comments('```\n% kept\n```\n') == '```\n% kept\n```\n'


@pytest.mark.parametrize('fence, expected', [
    pytest.param('C', 'language={C}', id='c'),
    pytest.param('haskell', 'language={Haskell}', id='case-insensitive'),
    pytest.param('lua', 'language={[5.3]Lua}', id='dialect-in-braces'),
    pytest.param('', None, id='no-language'),
    pytest.param('nosuchlanguage', None, id='unknown-language'),
])
def test_render_fenced_code(render, fence, expected):
    result = render('# S\n\n```%s\ncode()\n```\n' % fence)
    assert '\\begin{lstlisting}' in result
    assert 'code()' in result
    if expected:
        assert expected in result
    else:
        # a language listings cannot load would be a hard error
        assert 'language=' not in result


@pytest.mark.parametrize('fence', ['lstlisting', 'listings', 'LstListing'])
def test_render_raw_listing_gets_an_escapechar(render, fence):
    """The deck writes '@$symState$@' to put maths inside a listing; without
escapechar those characters print as themselves."""
    body = render('# S\n\n```%s\n@$x_1$@ := 0\n```\n' % fence)
    assert '\\begin{lstlisting}[escapechar=@]' in body
    assert '@$x_1$@ := 0' in body
    assert 'language=' not in body


def test_render_escapechar_can_be_changed(render):
    body = render('# S\n\n```lstlisting\n!$x$!\n```\n', escapechar='!')
    assert '[escapechar=!]' in body


def test_render_escapechar_can_be_switched_off(render):
    body = render('# S\n\n```lstlisting\n@$x$@\n```\n', escapechar='')
    assert '\\begin{lstlisting}\n' in body
    assert 'escapechar' not in body


def test_render_a_language_fence_gets_no_escapechar(render):
    """A C snippet is free to contain an '@'."""
    body = render('# S\n\n```C\nx = a@b;\n```\n')
    assert 'escapechar' not in body
    assert 'language={C}' in body


def test_render_code_is_not_escaped(render):
    """A listing is verbatim; escaping it would show the backslashes."""
    result = render('# S\n\n```C\nif (a_b & c) { }\n```\n')
    assert 'a_b & c' in result


###########################################
# The renderer: [fragile]
###########################################

def test_render_fragile_is_added_for_a_listing(render):
    assert '\\begin{frame}[fragile]{S}' in render('# S\n\n```C\nx\n```\n')


def test_render_fragile_is_not_added_without_one(render):
    result = render('# S\n\ntext\n')
    assert '\\begin{frame}{S}' in result
    assert 'fragile' not in result


def test_render_fragile_is_found_inside_a_list(render):
    """The listing is nested two levels down, not a direct child."""
    result = render('# S\n\n* item\n\n    ```C\n    x\n    ```\n')
    assert '[fragile]' in result


def test_render_fragile_attribute_is_honoured(render):
    result = render('# S {.fragile}\n\ntext\n')
    assert '\\begin{frame}[fragile]{S}' in result
    assert '{.fragile}' not in result


def test_render_fragile_is_not_duplicated(render):
    result = render('# S {.fragile}\n\n```C\nx\n```\n')
    assert result.count('fragile') == 1


###########################################
# The renderer: inline, and the passthrough rule
###########################################

def test_render_emphasis(render):
    result = render('# S\n\n*one* and **two**\n')
    assert '\\emph{one}' in result
    assert '\\textbf{two}' in result


def test_render_nested_emphasis(render):
    result = render('# S\n\n*a lot of **stuff***\n')
    assert '\\emph{a lot of \\textbf{stuff}}' in result


def test_render_inline_code_is_escaped(render):
    assert '\\texttt{a\\_b}' in render('# S\n\n`a_b`\n')


@pytest.mark.parametrize('inside, id_', [
    pytest.param('\\result', 'bare-macro'),
    pytest.param('ar[\\result]', 'macro-in-brackets'),
    pytest.param('\\frac{a}{b}', 'macro-with-arguments'),
    pytest.param('$x$', 'inline-maths'),
    pytest.param('$$x$$', 'display-maths'),
    pytest.param('\\(x\\)', 'latex-inline-maths'),
    pytest.param('\\[x\\]', 'latex-display-maths'),
    pytest.param('![alt](f.png)', 'an-image'),
    pytest.param('==hi==', 'a-highlight'),
    pytest.param('=+=hi==', 'a-green-highlight'),
    pytest.param('~~gone~~', 'a-strikethrough'),
    pytest.param('[t]{.hlrd}', 'a-span'),
])
def test_a_code_span_outranks_what_is_written_inside_it(render, inside, id_):
    """Issue #32.  marko gives a code span priority 7, under this module's
maths, images and raw LaTeX macros, so the contents were claimed first,
the backticks matched nothing, and the reader got them on the slide:

    a `\\result` b        ->  a `\\result` b

A deck about a language whose syntax uses a backslash is written almost
entirely in spans like that -- the one that found it was about \\result
and \\forall -- and '`![alt](f.png)`' came out as a real \\includegraphics,
which is a picture appearing where a filename was meant to be shown."""
    body = render('# S\n\nx `%s` y\n' % inside)
    assert '\\texttt{' in body
    assert '`' not in body


def test_display_maths_holding_a_code_span_is_still_display_maths(render):
    """The other side of the same priority, and the reason it is 9 and not
10.  Level with display maths, the two settle it between themselves and
the one written outermost wins; above it, '$$a `b` c$$' stopped being
maths at all and came out as dollars around a \\texttt."""
    body = render('# S\n\nx $$a `b` c$$ y\n')
    assert '\\[a `b` c\\]' in body


def test_inline_maths_holding_a_code_span_is_the_cost(render):
    """What the fix costs, pinned so that it is known rather than found.
Inline maths is at priority 8 and a code span now outranks it, so a
matched pair of backticks inside '$...$' reads as a span where it used to
reach LaTeX as an open quote.

Moving maths to 9 does not help -- measured -- and would reopen its own
quarrel with images and macros.  A backtick inside inline maths is rare;
a code span holding a '$' is a deck about a shell."""
    body = render('# S\n\nx $a `b` c$ y\n')
    assert '$a \\texttt{b} c$' in body


@pytest.mark.parametrize('text', [
    pytest.param('\\hlbl{highlighted}', id='macro-with-argument'),
    pytest.param('\\ldots', id='bare-macro'),
    pytest.param('a~program', id='non-breaking-space'),
    pytest.param('\\textbf{x} \\emph{y}', id='several-macros'),
])
def test_render_latex_passes_through(render, text):
    """Anything not recognized as Markdown is assumed to be LaTeX."""
    assert text in render('# S\n\n%s\n' % text)


def test_render_latex_inside_markdown_emphasis(render):
    assert '\\textbf{\\hlbl{input vectors}}' in \
        render('# S\n\n**\\hlbl{input vectors}**\n')


@pytest.mark.parametrize('source, expected', [
    pytest.param('\\_', '\\_', id='underscore-keeps-its-backslash'),
    pytest.param('\\#', '\\#', id='hash-keeps-its-backslash'),
    pytest.param('\\*', '*', id='asterisk-loses-it'),
])
def test_render_escaped_characters(render, source, expected):
    """LaTeX spells '\\_' the same way Markdown does, but not '\\*'."""
    body = render('# S\n\nx%sy\n' % source)
    assert 'x%sy' % expected in body


###########################################
# Typographic quotes
###########################################

def test_quotes_become_typographic(render):
    body = render('# S\n\ncan be "easily" executed\n')
    assert "can be ``easily'' executed" in body


@pytest.mark.parametrize('source, expected', [
    pytest.param('"at the start"', "``at the start''", id='opening-a-line'),
    pytest.param('("in brackets")', "(``in brackets'')", id='after-a-bracket'),
    pytest.param('"a" and "b"', "``a'' and ``b''", id='two-pairs'),
    pytest.param('"spanning **bold** text"',
                 "``spanning \\textbf{bold} text''", id='around-emphasis'),
    pytest.param('==a "quote" inside==', "\\hlbl{a ``quote'' inside}",
                 id='inside-a-highlight'),
])
def test_quotes_lean_the_right_way(render, source, expected):
    """Which way a quote leans is decided from the character before it."""
    assert expected in render('# S\n\n%s\n' % source)


def test_quotes_start_of_a_paragraph_opens(render):
    """Without resetting at a paragraph, the word above would decide."""
    body = render('# S\n\nended here\n\n"a new paragraph"\n')
    assert "``a new paragraph''" in body


def test_quotes_start_of_a_list_item_opens(render):
    body = render('# S\n\n* one\n* "second item"\n')
    assert "``second item''" in body


@pytest.mark.parametrize('source, kept', [
    pytest.param('`"code"`', '\\texttt{"code"}', id='inline-code'),
    pytest.param('$"maths"$', '$"maths"$', id='maths'),
    pytest.param('\\texttt{"macro"}', '\\texttt{"macro"}', id='a-macro'),
    pytest.param('```C\nchar *s = "kept";\n```', '"kept"', id='a-listing'),
    pytest.param('\\begin{verbatim}\n"kept"\n\\end{verbatim}', '"kept"',
                 id='verbatim'),
    pytest.param('an escaped \\" stays', 'an escaped " stays', id='escaped'),
])
def test_quotes_left_straight_where_they_are_not_prose(render, source, kept):
    assert kept in render('# S\n\n%s\n' % source)


def test_quotes_can_be_switched_off(convert):
    result = convert('---\nsmart: false\n---\n\n# S\n\nsaid "hello" twice\n')
    assert 'said "hello" twice' in result


def test_quotes_off_from_the_command_line(convert):
    result = convert('# S\n\nsaid "hello"\n', variable={'smart': 'false'})
    assert 'said "hello"' in result


###########################################
# Highlighted text and bracketed spans
###########################################

def test_highlight(render):
    assert '\\hlbl{like this}' in render('# S\n\n==like this==\n')


@pytest.mark.parametrize('source, expected', [
    pytest.param('==**bold**==', '\\hlbl{\\textbf{bold}}', id='bold-inside'),
    pytest.param('**==bold==**', '\\textbf{\\hlbl{bold}}', id='bold-outside'),
    pytest.param('==*em*==', '\\hlbl{\\emph{em}}', id='emphasis-inside'),
    pytest.param('==$x_1$==', '\\hlbl{$x_1$}', id='maths-inside'),
    pytest.param('==\\ldots==', '\\hlbl{\\ldots}', id='a-macro-inside'),
])
def test_highlight_composes(render, expected, source):
    assert expected in render('# S\n\n%s\n' % source)


@pytest.mark.parametrize('source', [
    pytest.param('a == b', id='spaced-equals'),
    pytest.param('$a == b$', id='inside-maths'),
    pytest.param('`x == y`', id='inside-code'),
    pytest.param('a ==b', id='unclosed'),
    pytest.param('|====|', id='a-run-of-equals'),
])
def test_highlight_leaves_other_equals_alone(render, source):
    assert '\\hlbl' not in render('# S\n\n%s\n' % source)


@pytest.mark.parametrize('source, expected', [
    pytest.param('=+=good==', '\\hlgr{good}', id='plus'),
    pytest.param('=-=bad==', '\\hlrd{bad}', id='minus'),
    pytest.param('=+=**x**==', '\\hlgr{\\textbf{x}}', id='bold-inside'),
    pytest.param('**=-=x==**', '\\textbf{\\hlrd{x}}', id='bold-outside'),
    pytest.param('=+=a== ==b== =-=c==', '\\hlgr{a} \\hlbl{b} \\hlrd{c}',
                 id='all-three'),
    pytest.param('=-=a\nb==', '\\hlrd{a\nb}', id='across-a-line'),
    # the sign is read only between the opening '='s, so a plain highlight
    # whose text begins with one is what it always was
    pytest.param('==+=x==', '\\hlbl{+=x}', id='plain-holding-a-sign'),
])
def test_a_sign_picks_the_highlight(render, source, expected):
    assert expected in render('# S\n\n%s\n' % source)


@pytest.mark.parametrize('source', [
    pytest.param('a =+= b ==', id='spaced'),
    pytest.param('$a =-= b==c$', id='inside-maths'),
    pytest.param('`=+=x==`', id='inside-code'),
    pytest.param('=+=unclosed', id='unclosed'),
    pytest.param('=*=x==', id='another-sign'),
    pytest.param('=+-=x==', id='mixed-signs'),
    pytest.param('=-+=x==', id='mixed-the-other-way'),
    pytest.param('a =++= b ==', id='spaced-level'),
    pytest.param('a === b ==', id='spaced-plain-level'),
    pytest.param('===x===', id='plain-level-closed-by-three'),
])
def test_a_signed_highlight_leaves_other_equals_alone(render, source):
    body = render('# S\n\n%s\n' % source)
    assert not re.search(r'\\hl(bl|gr|rd)', body), body


@pytest.mark.parametrize('key, source, expected', [
    pytest.param('highlight-plus', '=+=x==', '\\alert{x}', id='plus'),
    pytest.param('highlight-minus', '=-=x==', '\\alert{x}', id='minus'),
])
def test_a_signed_highlight_macro_can_be_chosen(convert, key, source,
                                                expected):
    result = convert('---\n%s: alert\n---\n\n# S\n\n%s ==y==\n'
                     % (key, source))
    assert expected in result
    assert '\\hlbl{y}' in result        # the others keep their own


@pytest.mark.parametrize('source, expected', [
    pytest.param('=++=x==', '\\hlgr{\\textbf{x}}', id='plus-two'),
    pytest.param('=--=x==', '\\hlrd{\\textbf{x}}', id='minus-two'),
    pytest.param('===x==', '\\hlbl{\\textbf{x}}', id='plain-two'),
    pytest.param('===a\nb==', '\\hlbl{\\textbf{a\nb}}', id='plain-wraps'),
])
def test_the_second_level_adds_bold(render, source, expected):
    assert expected in render('# S\n\n%s\n' % source)


@pytest.mark.parametrize('sign, colour', [
    pytest.param('+', 'hlgr', id='plus'),
    pytest.param('-', 'hlrd', id='minus'),
    pytest.param('=', 'hlbl', id='plain'),
])
@pytest.mark.parametrize('level, size', [
    (3, 'hllarge'), (4, 'hlLarge'), (5, 'hlLARGE'), (6, 'hlhuge'),
    (7, 'hlHuge'), (9, 'hlHuge'),
])
def test_each_level_above_the_second_is_a_size_larger(render, sign, colour,
                                                      level, size):
    """From \\large to \\Huge, where it saturates.  The plain highlight's
sign is '=', so its level n has n + 1 of them in the opener."""
    opener = '=' + sign * level + '=' if sign != '=' else '=' * (level + 1)
    assert '\\%s{\\textbf{\\%s{x}}}' % (colour, size) \
        in render('# S\n\n%sx==\n' % opener)


def test_a_level_above_the_second_holds_markdown(render):
    assert '\\hlrd{\\textbf{\\hllarge{\\emph{x}}}}' \
        in render('# S\n\n=---=*x*==\n')


def test_the_sizes_are_macros_ending_with_their_text(template):
    """'\\large{x}' would leave the rest of the paragraph large."""
    for size in ('large', 'Large', 'LARGE', 'huge', 'Huge'):
        assert '\\newcommand{\\hl%s}[1]{{\\%s #1}}' % (size, size) \
            in template


@pytest.mark.parametrize('setting', [
    pytest.param('highlight-plus: [hlgr, hldgr, alert textit]\n',
                 id='yaml-list'),
    pytest.param('highlight-plus: [hlgr, hldgr, [alert, textit]]\n',
                 id='yaml-list-nested'),
    pytest.param('highlight-plus: hlgr, hldgr, alert textit\n',
                 id='commas'),
])
def test_a_list_names_the_macros_per_level(convert, setting):
    result = convert('---\n%s---\n\n# S\n\n=+=a== =++=b== =+++=c== '
                     '=++++=d== =-=e==\n' % setting)
    assert ('\\hlgr{a} \\hldgr{b} \\alert{\\textit{c}} '
            '\\alert{\\textit{d}} \\hlrd{e}') in result


def test_one_name_serves_every_level(convert):
    """Naming a key replaces its levels, the bold one included."""
    result = convert('---\nhighlight-minus: alert\n---\n\n# S\n\n'
                     '=-=a== =--=b==\n')
    assert '\\alert{a} \\alert{b}' in result


def test_a_level_can_be_named_on_the_command_line(script, tmp_path):
    source = tmp_path / 'deck.md'
    source.write_text('# S\n\n=-=a== =--=b==\n', encoding='utf-8')
    done = run(script, str(source), '-V', 'highlight-minus=hlrd,alert textit',
               '-o', '-')
    assert done.returncode == 0, done.stderr
    assert '\\hlrd{a} \\alert{\\textit{b}}' in done.stdout


@pytest.mark.parametrize('value, expected', [
    pytest.param(None, (('d',),), id='absent'),
    pytest.param('', (('d',),), id='empty'),
    pytest.param([], (('d',),), id='empty-list'),
    pytest.param(' , ', (('d',),), id='only-commas'),
    pytest.param('x', (('x',),), id='one'),
    pytest.param('x y', (('x', 'y'),), id='nested'),
    pytest.param(' x , y z ', (('x',), ('y', 'z')), id='padded'),
    pytest.param(['x', 'y z'], (('x',), ('y', 'z')), id='list'),
    pytest.param(['x', ['y', 'z']], (('x',), ('y', 'z')), id='list-in-list'),
    pytest.param(['x, y'], (('x',), ('y',)), id='commas-in-a-list'),
])
def test_highlight_levels(jimbeamer, value, expected):
    assert jimbeamer.highlight_levels(value, 'd') == expected


def test_the_default_levels_are_read_as_a_key_would_be(jimbeamer):
    levels = {sign: jimbeamer.highlight_levels(None, default)
              for sign, (_, default) in jimbeamer.HIGHLIGHTS.items()}
    sizes = ('hllarge', 'hlLarge', 'hlLARGE', 'hlhuge', 'hlHuge')
    assert levels == {
        sign: ((colour,), (colour, 'textbf'))
        + tuple((colour, 'textbf', size) for size in sizes)
        for sign, colour in (('', 'hlbl'), ('+', 'hlgr'), ('-', 'hlrd'))}


def test_a_plain_level_leaves_the_lines_of_equals_alone(render):
    """'===' is a slide block's opener and '=====' a setext underline;
neither has text after it, so neither can open a highlight."""
    body = render('# S\n\nText\n=====\n\n===\ntitle: Block\n---\n\n'
                  '===x==\n')
    assert '\\begin{frame}{Text}' in body
    assert '\\begin{frame}{Block}\n\\hlbl{\\textbf{x}}' in body


def test_highlight_does_not_eat_a_setext_heading(render):
    """A line of '=' under text is an h1, not a highlight."""
    body = render('# S\n\nA setext heading\n================\n\ntext\n')
    assert '\\hlbl' not in body


def test_highlight_macro_can_be_chosen(convert):
    result = convert('---\nhighlight: hlgr\n---\n\n# S\n\n==green==\n')
    assert '\\hlgr{green}' in result
    assert '\\hlbl' not in result.split('\\begin{document}')[1]


def test_span_wraps_the_text_in_the_class(render):
    assert '\\hlrd{not true}' in render('# S\n\n[not true]{.hlrd}\n')


def test_span_takes_any_macro_name(render):
    """The class is the macro, so one of your own needs no registration."""
    assert '\\myownmacro{x}' in render('# S\n\n[x]{.myownmacro}\n')


def test_span_with_several_classes_nests_first_outermost(render):
    assert '\\hlbl{\\hlgr{two}}' in render('# S\n\n[two]{.hlbl .hlgr}\n')


def test_span_contents_are_markdown(render):
    assert '\\hlrd{\\textbf{bold}}' in render('# S\n\n[**bold**]{.hlrd}\n')


def test_span_does_not_disturb_links(render):
    body = render('# S\n\n[text](http://x.org) and [red]{.hlrd}\n')
    assert '\\href{http://x.org}' in body
    assert '\\hlrd{red}' in body


def test_span_without_a_class_is_just_the_text(render):
    assert 'plain' in render('# S\n\n[plain]{#anchor}\n')


def test_span_with_a_key_and_a_value_is_still_a_span(render):
    body = render('# S\n\n[x]{.hlrd lang=en}\n')
    assert '\\hlrd{x}' in body
    assert 'lang' not in body


@pytest.mark.parametrize('latex', [
    pytest.param('\\newcommand{\\pair}[2]{(#1, #2)}', id='issue-56'),
    pytest.param('\\newcommand{\\id}[1]{#1}', id='an-id-of-a-digit'),
    pytest.param('\\newcommand{\\nothing}[0]{}', id='empty-braces'),
    pytest.param('\\renewcommand{\\x}[1]{x #1 .5}', id='prose-in-braces'),
])
def test_braces_holding_no_attribute_list_are_not_a_span(render, latex):
    """'[2]{(#1, #2)}' was read as a span, and the definition reached LaTeX
as '\\newcommand{\\pair}2' -- which compiles, and typesets '2ab' (#56)."""
    assert latex in render('# S\n\n%s\n\n$x$\n' % latex)


###########################################
# Links
###########################################

def test_render_link(render):
    """Coloured by default, so a link can be told from the prose."""
    body = render('# S\n\n[text](http://x.org)\n')
    assert '\\href{http://x.org}{\\textcolor{blue}{\\jblink{text}}}' in body


###########################################
# Documents: 'documentclass: article', and headings as sections
###########################################

@pytest.fixture
def render_document(jimbeamer, opts):
    """Render a body as a document of the given class, no template."""
    def run(text, documentclass='article', slide_level=1, **meta):
        meta['documentclass'] = documentclass
        return jimbeamer.make_markdown(opts(slide_level=slide_level),
                                       meta).convert(text)
    return run


@pytest.mark.parametrize('documentclass, expected', [
    pytest.param('article', ['section', 'subsection', 'subsubsection',
                             'paragraph', 'subparagraph', 'subparagraph'],
                 id='article'),
    pytest.param('book', ['chapter', 'section', 'subsection',
                          'subsubsection', 'paragraph', 'subparagraph'],
                 id='book'),
    pytest.param('report', ['chapter', 'section', 'subsection',
                            'subsubsection', 'paragraph', 'subparagraph'],
                 id='report'),
    pytest.param('scrartcl', ['section', 'subsection', 'subsubsection',
                              'paragraph', 'subparagraph', 'subparagraph'],
                 id='any-other-class'),
])
def test_a_heading_is_a_section_by_its_level(render_document,
                                             documentclass, expected):
    """The sixth level has nowhere further down to go, so it stays."""
    body = render_document(''.join('%s H%d\n\n' % ('#' * level, level)
                                   for level in range(1, 7)),
                           documentclass)
    assert re.findall(r'\\(\w+)\{H\d\}', body) == expected


@pytest.mark.parametrize('top, expected', [
    pytest.param('chapter', 'chapter', id='chapter'),
    pytest.param('part', 'part', id='part'),
    pytest.param('\\section', 'section', id='with-a-backslash'),
])
def test_top_level_says_where_the_headings_start(render_document, top,
                                                 expected):
    body = render_document('# H\n', 'memoir', **{'top-level': top})
    assert body.startswith('\\%s{H}' % expected)


def test_an_unknown_top_level_is_reported(render_document, capsys):
    body = render_document('# H\n', 'book', **{'top-level': 'volume'})
    assert "unknown top-level 'volume'" in capsys.readouterr().err
    assert body.startswith('\\chapter{H}')


@pytest.mark.parametrize('source, expected', [
    pytest.param('# Intro {#intro}', '\\section{Intro}\\label{intro}',
                 id='label'),
    pytest.param('# Thanks {.unnumbered}', '\\section*{Thanks}',
                 id='unnumbered'),
    pytest.param('# Appendix {.part}', '\\part{Appendix}', id='a-class'),
    pytest.param('## Proofs {.chapter #proofs .unnumbered}',
                 '\\chapter*{Proofs}\\label{proofs}', id='all-three'),
    pytest.param('# Code {.fragile}', '\\section{Code}',
                 id='a-frame-option-is-ignored'),
    pytest.param('# Intro {label=intro}', '\\section{Intro}\\label{intro}',
                 id='label-the-way-a-deck-may-spell-it'),
    pytest.param('# Ends in \\hlbl{Foo}', '\\section{Ends in \\hlbl{Foo}}',
                 id='not-an-attribute-list'),
])
def test_a_heading_takes_its_attributes(render_document, source, expected):
    assert render_document(source + '\n').startswith(expected)


def test_a_document_has_no_frames(render_document):
    body = render_document('# A\n\ntext\n\n# B\n\nmore\n\n---\n\nafter\n',
                           slide_level=2)
    assert 'frame' not in body
    assert '\\section{A}\ntext\n\n\\section{B}' in body
    assert '\\hrule' in body            # a break is a rule, not a slide


def test_a_link_to_a_label_is_a_hyperref(render_document):
    body = render_document('# A {#a}\n\nSee [above](#a).\n')
    assert '\\hyperref[a]{' in body
    assert '\\hyperlink' not in body


def test_a_footnote_is_one_per_document(render_document):
    """No frames, so nothing to set it again for: later it is a mark."""
    body = render_document('# A\n\nx[^n]\n\n# B\n\ny[^n]\n\n[^n]: Note.\n')
    assert '\\footnote{\\label{jbfn:1}Note.}' in body
    assert 'y\\footnotemark[\\getrefnumber{jbfn:1}]' in body
    assert '[frame]' not in body


@pytest.mark.parametrize('block, named', [
    pytest.param('title: Why **it** grows\nlabel: g\n',
                 " titled 'Why \\textbf{it} grows'", id='title'),
    pytest.param('label: g\n', " labelled 'g'", id='label'),
    pytest.param('ifnot: notes\n', '', id='neither'),
])
def test_a_slide_block_in_a_document_is_an_error(render_document, block,
                                                  named):
    """A document has no slides, so what the block says would be lost --
its title, or an 'ifnot:' meant to leave the slide out."""
    with pytest.raises(SystemExit) as caught:
        render_document('# A\n\n===\n%s---\n\nafter\n' % block)
    assert str(caught.value) == (
        "jimbeamer: a '===' slide block%s in a document; a document has no"
        ' slides -- write a heading instead' % named)


def test_a_slide_block_in_a_document_writes_nothing(tmp_path, script):
    """The command fails, and leaves no half-written output behind."""
    source = tmp_path / 'notes.md'
    source.write_text('---\ndocumentclass: article\n---\n\n'
                      '===\ntitle: S\n---\n\nx\n', encoding='utf-8')
    target = tmp_path / 'notes.tex'
    done = run(script, str(source), '-o', str(target))
    assert done.returncode != 0
    assert "slide block titled 'S' in a document" in done.stderr
    assert not target.exists()


SLIDE_ONLY_REFUSED = "jimbeamer: error: '%s' is for slides, and a document" \
    ' has none'


@pytest.mark.parametrize('body, construct', [
    pytest.param('a \\pause b\n', '\\pause', id='pause-inline'),
    pytest.param('a\n\n\\pausex\n\nb\n', '\\pausex', id='pausex-line'),
    pytest.param('* a\n\\pausex\n* b\n', '\\pausex', id='pausex-in-a-list'),
    pytest.param('a \\only<2>{b}\n', '\\only<2>', id='only-with-overlay'),
    pytest.param('a \\uncover{b}\n', '\\uncover', id='uncover-bare'),
    pytest.param('a \\alert{b}\n', '\\alert', id='alert'),
    pytest.param('a \\note{b}\n', '\\note', id='raw-note'),
    pytest.param('* \\item<2-> a\n', '\\item<2->', id='overlay-on-a-macro'),
    pytest.param('a \\textbf<3>{b}\n', '\\textbf<3>',
                 id='overlay-on-a-text-style'),
    pytest.param('\\begin{center}\n\\includegraphics<2>{f}\n'
                 '\\end{center}\n', '\\includegraphics<2>',
                 id='overlay-on-a-graphic-in-latex'),
    pytest.param('\\begin{itemize}[<+->]\n\\item a\n\\end{itemize}\n',
                 '[<+->]', id='default-overlay-option'),
    pytest.param('\\begin{itemize}\n\\item<3> a\n\\end{itemize}\n',
                 '\\item<3>', id='overlay-in-an-environment'),
    pytest.param('\\begin{block}<2>{T}\na\n\\end{block}\n',
                 '\\begin{block}<2>', id='overlay-on-an-environment'),
    pytest.param('\\begin{frame}\na\n\\end{frame}\n', '\\begin{frame}',
                 id='frame'),
    pytest.param('\\begin{overprint}\na\n\\end{overprint}\n',
                 '\\begin{overprint}', id='overprint'),
    pytest.param('@block<2> T\na\n@end\n', '@block<2>',
                 id='overlay-on-a-directive'),
    pytest.param('@uncover<3>\na\n@end\n', '@uncover<3>',
                 id='overlay-directive-named-once'),
    pytest.param('@only\na\n@end\n', '@only', id='only-directive'),
    pytest.param('@alert\na\n@end\n', '@alert', id='alert-directive'),
    pytest.param('@onlyenv\na\n@end\n', '@onlyenv', id='slide-environment'),
    pytest.param('@itemize[<+->]\n* a\n@end\n', '[<+->]',
                 id='overlay-option-on-a-directive'),
    pytest.param('Some [important]{.alert} text.\n', '{.alert}',
                 id='alert-span'),
    pytest.param('[x]{.hlrd .structure}\n', '{.structure}',
                 id='slide-only-class-among-others'),
])
def test_what_only_a_slide_means_is_refused_in_a_document(
        render_document, capsys, body, construct):
    """An article has no slides to pause between or overlays to show, and
its template loads nothing of beamer's: refused, by name."""
    with pytest.raises(SystemExit) as caught:
        render_document('# A\n\n' + body)
    assert str(caught.value) == (
        'jimbeamer: a document cannot hold what only a slide means;'
        ' remove it, or keep it inside an @if')
    assert capsys.readouterr().err.splitlines() == [
        SLIDE_ONLY_REFUSED % construct]


@pytest.mark.parametrize('body', [
    pytest.param('a line\\\\pause on\n', id='a-break-then-the-word'),
    pytest.param('$a<2$ and $b \\le 3$\n', id='maths'),
    pytest.param('`\\pause` and `\\item<2>`\n', id='code-span'),
    pytest.param('```latex\n\\pause\n\\item<2>\n```\n', id='fence'),
    pytest.param('\\begin{lstlisting}\n\\pause\n\\end{lstlisting}\n',
                 id='verbatim-environment'),
    pytest.param('@if slides\n\\pause\n@end if\n', id='an-if-not-taken'),
    pytest.param('@ifnot slides\na\n@else\n\\pause\n@end ifnot\n',
                 id='an-else-not-taken'),
    pytest.param('% \\pause\na\n', id='a-comment-line'),
    pytest.param('\\begin{tabular}{l}\n$a < b$ \\\\\n\\end{tabular}\n',
                 id='a-less-than-in-latex'),
    pytest.param('@columns\n@column 0.5\na\n@column 0.5\nb\n@end\n',
                 id='columns'),
    pytest.param('hearts \\ldots<3> and \\LaTeX<2>\n',
                 id='a-command-beamer-gives-no-overlay'),
    pytest.param('\\begin{tabular}{l}\n\\ldots<3> \\\\\n\\end{tabular}\n',
                 id='the-same-in-latex'),
])
def test_what_a_document_can_mean_is_not_refused(render_document, body):
    assert render_document('# A\n\n' + body)


def test_everything_only_a_slide_means_is_reported_at_once(render_document,
                                                           capsys):
    with pytest.raises(SystemExit):
        render_document('# A\n\na \\pause b\n\n@block<2> T\nc\n@end\n\n'
                        'd \\only<3>{e} and again \\pause\n')
    assert capsys.readouterr().err.splitlines() == [
        SLIDE_ONLY_REFUSED % '\\pause',
        SLIDE_ONLY_REFUSED % '@block<2>',
        SLIDE_ONLY_REFUSED % '\\only<3>',
    ]


def test_what_only_a_slide_means_in_the_title_is_refused(convert, capsys):
    with pytest.raises(SystemExit):
        convert('---\ndocumentclass: article\ntitle: A \\alert{B}\n---\n\n'
                '# A\n')
    assert SLIDE_ONLY_REFUSED % '\\alert' in capsys.readouterr().err


@pytest.mark.parametrize('key, first, second', [
    ('highlight', '==b==', '===b=='),
    ('highlight-plus', '=+=b==', '=++=b=='),
    ('highlight-minus', '=-=b==', '=--=b=='),
])
def test_a_highlight_writing_what_only_a_slide_means_is_refused(
        convert, capsys, key, first, second):
    """The highlight writes the macro, so it is refused as a typed one --
here on the second level only, which the first does not reach (#57)."""
    head = '---\ndocumentclass: article\n%s: hlbl, alert\n---\n\n' % key
    assert convert(head + 'a %s c\n' % first)
    with pytest.raises(SystemExit):
        convert(head + 'a %s c\n' % second)
    assert capsys.readouterr().err.splitlines() == [
        SLIDE_ONLY_REFUSED % ('%s: alert' % key)]


def test_what_only_a_slide_means_is_kept_in_a_deck(render):
    body = render('# A\n\na \\pause b \\only<2>{c}\n\n@block<2> T\nd\n@end\n')
    assert '\\pause' in body
    assert '\\only<2>{c}' in body
    assert '\\begin{block}<2>{T}' in body


def test_what_only_a_slide_means_writes_nothing(tmp_path, script):
    source = tmp_path / 'notes.md'
    source.write_text('---\ndocumentclass: article\n---\n\n# A\n\n'
                      'a \\pause b\n', encoding='utf-8')
    target = tmp_path / 'notes.tex'
    done = run(script, str(source), '-o', str(target))
    assert done.returncode != 0
    assert SLIDE_ONLY_REFUSED % '\\pause' in done.stderr
    assert not target.exists()


@pytest.mark.parametrize('body, expected', [
    pytest.param('@note\nn\n@end\n', '\\begin{note}\nn\n\n\\end{note}\n',
                 id='a-box'),
    pytest.param('@note mind the gap\nn\n@end\n',
                 '\\begin{note}\nmind the gap\nn\n\n\\end{note}\n',
                 id='text-on-the-line-starts-it'),
    pytest.param('@note[item]\nn\n@end\n', '\\begin{note}\nn\n\n\\end{note}\n',
                 id='options-are-dropped'),
])
def test_a_note_in_a_document_is_a_box(render_document, body, expected):
    assert expected in render_document('# A\n\n' + body)


def test_columns_in_a_document_are_paracol(render_document):
    body = render_document('# A\n\n@columns\n@column 0.4\nleft\n'
                           '@column 60%\nright\n@end columns\n')
    assert ('\\columnratio{0.4,0.6}\n\\begin{paracol}{2}\nleft\n\n'
            '\\switchcolumn\nright\n\n\\end{paracol}\n') in body
    assert '\\begin{columns}' not in body


@pytest.mark.parametrize('widths, ratios', [
    pytest.param(['0.5', '0.5'], '0.5,0.5', id='halves'),
    pytest.param(['0.3', '0.3', '0.3'], '0.3333,0.3333,0.3333',
                 id='scaled-to-fill'),
    pytest.param(['0.2', '0.6'], '0.25,0.75', id='scaled-in-proportion'),
    pytest.param(['30%', '0.6'], '0.3333,0.6667', id='a-percentage'),
    pytest.param(['1', '1'], '0.5,0.5', id='whole-numbers'),
])
def test_column_widths_become_ratios(render_document, widths, ratios):
    """paracol gives the last column what the others leave, so the widths
are scaled to fill the line: three 0.3s would be 0.3, 0.3 and 0.4."""
    columns = ''.join('@column %s\nx\n' % width for width in widths)
    body = render_document('# A\n\n@columns\n%s@end columns\n' % columns)
    assert '\\columnratio{%s}\n\\begin{paracol}{%d}' % (
        ratios, len(widths)) in body


@pytest.mark.parametrize('source', [
    pytest.param('@columns\n@column 4cm\nx\n@column 0.5\ny\n@end columns\n',
                 id='a-length-is-no-fraction'),
    pytest.param('@columns\n@column{0.3\\textwidth}\nx\n@column 0.5\ny\n'
                 '@end columns\n', id='latex-arguments'),
    pytest.param('@columns\n@column\nx\n@column 0.5\ny\n@end columns\n',
                 id='a-column-without-a-width'),
    pytest.param('@columns\n@column 0.5\nx\n@end columns\n',
                 id='one-column'),
    pytest.param('@columns\ntext first\n@column 0.5\nx\n@column 0.5\ny\n'
                 '@end columns\n', id='text-outside-a-column'),
    pytest.param('@block T\n@columns\n@column 0.5\nx\n@column 0.5\ny\n'
                 '@end columns\n@end block\n', id='inside-a-box'),
    pytest.param('@note\n@columns\n@column 0.5\nx\n@column 0.5\ny\n'
                 '@end columns\n@end note\n', id='inside-a-note'),
])
def test_columns_paracol_cannot_take_are_minipages(render_document, source):
    """paracol fails inside a box and wants every width as a fraction of
the line; the template's minipages take the rest."""
    body = render_document('# A\n\n' + source)
    assert 'paracol' not in body
    assert '\\begin{columns}' in body


def test_columns_inside_paracol_are_minipages(render_document):
    """paracol cannot be nested: the outer columns break across pages, the
inner ones are minipages."""
    body = render_document(
        '# A\n\n@columns\n@column 0.5\n@columns\n@column 0.5\nx\n'
        '@column 0.5\ny\n@end columns\n@column 0.5\nz\n@end columns\n')
    assert body.count('\\begin{paracol}') == 1
    assert body.count('\\begin{columns}') == 1
    assert body.index('\\begin{paracol}') < body.index('\\begin{columns}')


def test_columns_under_an_if_are_still_paracol(render_document):
    body = render_document('# A\n\n@if yes\n@columns\n@column 0.5\nx\n'
                           '@column 0.5\ny\n@end columns\n@end if\n',
                           yes=True)
    assert '\\begin{paracol}{2}' in body


def test_columns_in_a_list_are_paracol(render_document):
    body = render_document('# A\n\n* item\n\n  @columns\n  @column 0.5\n'
                           '  x\n  @column 0.5\n  y\n  @end columns\n')
    assert '\\begin{paracol}{2}' in body


def test_columns_in_a_deck_are_beamer_columns(render):
    body = render('# A\n\n@columns\n@column 0.4\nx\n@column 0.6\ny\n'
                  '@end columns\n')
    assert '\\begin{columns}[T]' in body
    assert 'paracol' not in body


def test_the_document_template_loads_paracol(article_template):
    assert '\\usepackage{paracol}' in without_comments(article_template)


def test_a_note_in_a_deck_is_still_a_note(render):
    assert '\\note{%\nn\n\n}' in render('# A\n\n@note\nn\n@end\n')


@pytest.mark.parametrize('name', ['block', 'alertblock', 'exampleblock'])
def test_an_untitled_block_has_an_empty_title(render, name):
    """Without the '{}', beamer took the first word of the body for the
title -- and the article's box would do the same."""
    body = render('# A\n\n@%s\nfirst words\n@end\n' % name)
    assert '\\begin{%s}{}\nfirst words' % name in body


THEOREM_NAMES = sorted('theorem lemma corollary definition example remark'
                       ' proposition claim fact observation conjecture'
                       .split())


@pytest.mark.parametrize('name', THEOREM_NAMES)
def test_the_document_template_defines_every_theorem(article_template, name):
    assert '\\newtheorem{%s}' % name in without_comments(article_template)


def test_the_theorem_list_is_the_directive_list(jimbeamer):
    """'proof' comes with amsthm; every other bracket-titled directive
must be defined by the template, which the test above checks."""
    assert set(THEOREM_NAMES) | {'proof'} == \
        jimbeamer.BRACKET_TITLE_DIRECTIVES


@pytest.mark.parametrize('name', ['block', 'alertblock', 'exampleblock',
                                  'note', 'columns', 'column'])
def test_the_document_template_defines_the_boxes_and_columns(
        article_template, name):
    assert re.search(r'\\new(?:tcolorbox|environment)\{%s\}' % name,
                     without_comments(article_template))


def test_a_slide_block_in_a_deck_is_still_a_slide(convert):
    assert '\\begin{frame}{S}' in convert('===\ntitle: S\n---\n\nx\n')


def test_conditionals_work_in_a_document(convert):
    source = ('---\ndocumentclass: article\n---\n\n# A\n\n@if notes\n'
              'only in the notes\n@end if\n')
    assert 'only in the notes' in convert(source,
                                          variable={'notes': 'true'})
    assert 'only in the notes' not in convert(source)


def test_a_document_gets_the_document_template(convert):
    result = convert('---\ndocumentclass: article\n---\n\n# A\n')
    assert '\\documentclass[]{article}' in result
    assert '\\usepackage{amsthm}' in result
    assert '\\section{A}' in result


def test_a_document_loads_nothing_of_beamer(article_template):
    """An article is an article: what only a slide means is refused by the
converter, so nothing of beamer's is needed to make it compile."""
    assert 'beamer' not in without_comments(article_template)


def test_a_template_given_with_t_is_kept_for_a_document(jimbeamer, opts):
    result = jimbeamer.convert('---\ndocumentclass: article\n---\n\n# A\n',
                               'MINE $body', opts(template_given=True))
    assert result.startswith('MINE \\section{A}')


def test_the_environment_variable_does_not_reach_a_document(
        parse_args, tmp_path, monkeypatch, jimbeamer):
    """$JIMBEAMER_TEMPLATE is a deck's default; a deck's template under an
article would fail at the first \\usetheme."""
    mine = tmp_path / 'mine.tpl'
    mine.write_text('DECK TEMPLATE $slides', encoding='utf-8')
    monkeypatch.setenv(jimbeamer.TEMPLATE_ENV_VAR, str(mine))
    source = tmp_path / 'doc.md'
    source.write_text('---\ndocumentclass: article\n---\n\n# A\n',
                      encoding='utf-8')
    args = parse_args([str(source)])
    result = jimbeamer.convert(args.file.read(), args.template.read(), args)
    assert 'DECK TEMPLATE' not in result
    assert '\\usepackage{amsthm}' in result


@pytest.mark.parametrize('meta, present, absent', [
    pytest.param('title: T\n', ['\\maketitle'], ['\\frame{\\titlepage}'],
                 id='title'),
    pytest.param('', [], ['\\maketitle'], id='no-title'),
    pytest.param('title: T\ntitlepage: false\n', [], ['\\maketitle'],
                 id='titlepage-off'),
    pytest.param('toc: true\n', ['\\tableofcontents'], ['frametitle'],
                 id='toc'),
    pytest.param('fontsize: 11pt\naspectratio: 169\n',
                 ['\\documentclass[11pt]{article}'], ['aspectratio'],
                 id='class-options'),
])
def test_a_documents_computed_blocks(convert, meta, present, absent):
    result = convert('---\ndocumentclass: article\n%s---\n\n# A\n' % meta)
    for text in present:
        assert text in result
    for text in absent:
        assert text not in without_comments(result)


@pytest.mark.parametrize('lang, expected', [
    pytest.param('cs', 'czech', id='tag'),
    pytest.param('cs-CZ', 'czech', id='tag-with-region'),
    pytest.param('en-GB', 'british', id='region-of-its-own'),
    pytest.param('en_US', 'american', id='underscore'),
    pytest.param('czech', 'czech', id='babels-own-name'),
    pytest.param(None, None, id='none'),
    pytest.param('', None, id='empty'),
])
def test_lang_names_babels_language(jimbeamer, lang, expected):
    assert jimbeamer.babel_language(lang) == expected


def test_an_unknown_lang_is_reported_and_left_out(jimbeamer, capsys):
    """babel stops the build over a language it does not have."""
    assert jimbeamer.babel_language('x1') is None
    assert "unknown lang 'x1'" in capsys.readouterr().err


def test_lang_loads_babel_in_a_document(convert):
    result = convert('---\ndocumentclass: article\nlang: cs\n---\n\n# A\n')
    assert '\\usepackage[czech]{babel}' in result
    assert 'shorthandoff' not in without_comments(result)


def test_lang_loads_babel_in_a_deck_with_minus_disarmed(convert):
    """In a frame, Czech's active '-' breaks a negative TikZ length; a deck
did not have babel before 'lang:', and does not get that with it."""
    result = convert('---\nlang: cs\n---\n\n# A\n')
    assert ('\\usepackage[czech]{babel}\n'
            '\\AtBeginDocument{\\ifbabelshorthand{-}{\\shorthandoff{-}}{}}'
            ) in result


def test_no_lang_no_babel(convert):
    assert 'babel' not in without_comments(convert('# A\n'))
    assert 'babel' not in without_comments(
        convert('---\ndocumentclass: article\n---\n\n# A\n'))


@pytest.mark.parametrize('value, expected', [
    pytest.param('margin=2cm', 'margin=2cm', id='string'),
    pytest.param('[a4paper, "margin=2cm"]', 'a4paper,margin=2cm', id='list'),
])
def test_geometry_sets_a_documents_page(convert, value, expected):
    result = convert('---\ndocumentclass: article\ngeometry: %s\n---\n\n'
                     '# A\n' % value)
    assert '\\usepackage[%s]{geometry}' % expected in result


def test_geometry_means_nothing_to_a_deck(convert, capsys):
    """Silently, as 'theme:' means nothing to a document: one source may
be built as both."""
    result = convert('---\ngeometry: margin=2cm\n---\n\n# A\n')
    assert 'geometry' not in without_comments(result)
    assert capsys.readouterr().err == ''


def test_a_documents_title_holds_the_subtitle(convert):
    result = convert('---\ndocumentclass: article\ntitle: T\n'
                     'subtitle: S\n---\n\n# A\n')
    assert '\\title{T\\\\[0.5ex]\n\\large S}' in result


@pytest.mark.parametrize('meta, expected', [
    pytest.param('institute: I\ndate: D\n',
                 '{\\normalsize I}\\\\[1ex]\nD', id='both'),
    pytest.param('institute: [I, J]\n',
                 '{\\normalsize I}\\\\[1ex]\n{\\normalsize J}',
                 id='two-institutes-no-date'),
    pytest.param('date: D\n', 'D', id='date-alone'),
    pytest.param('', '', id='neither'),
])
def test_a_documents_date_holds_the_institutes(convert, meta, expected):
    """A line each: \\and only means anything among the authors, and a
line break with nothing after it is an error at the end of the block."""
    result = convert('---\ndocumentclass: article\ntitle: T\n%s---\n\n'
                     '# A\n' % meta)
    assert '\\date{%s}\n' % expected in result


def test_a_deck_keeps_its_own_subtitle_and_institute(convert):
    result = convert('---\ntitle: T\nsubtitle: S\ninstitute: I\n---\n\n'
                     '# A\n')
    assert '\\subtitle{S}' in result
    assert '\\institute' in result and 'normalsize I' not in result


def abstract_of(result):
    """abstract_of(str) -> str: what the abstract environment holds."""
    match = re.search(r'\\begin\{abstract\}\n(.*?)\\end\{abstract\}',
                      result, re.S)
    return match.group(1) if match else None


def test_an_abstract_may_be_written_in_the_body(convert):
    """'@abstract' is lifted out as '@preamble' is: to its place after the
title, wherever it was written."""
    result = convert('---\ndocumentclass: article\ntitle: T\n---\n\n'
                     '# A\n\nbefore\n\n@abstract\nOne **bold**.\n'
                     '% a comment\n\nTwo.\n@end abstract\n\nafter\n')
    assert abstract_of(result) == 'One \\textbf{bold}.\n\nTwo.\n\n'
    body = result.split('\\section{A}')[1]
    assert 'One' not in body
    assert 'before\n\nafter' in body
    assert 'a comment' not in result
    assert result.index('\\maketitle') < result.index('\\begin{abstract}')


@pytest.mark.parametrize('value', [
    pytest.param('Words.', id='a-line'),
    pytest.param('|\n  One.\n\n  Two.', id='a-block'),
])
def test_an_abstract_in_the_metadata_is_reported_not_read(convert, capsys,
                                                         value):
    """There is no 'abstract:' key.  Every key also reaches the template
as a variable of its name, so without care this one would land in the
abstract's place as raw text."""
    result = convert('---\ndocumentclass: article\nabstract: %s\n---\n\n'
                     '@abstract\nFrom the body.\n@end\n\n# A\n' % value)
    assert "'abstract:' in the metadata is not read" in \
        capsys.readouterr().err
    assert abstract_of(result) == 'From the body.\n\n'
    assert 'Words' not in result and 'One.' not in result


def test_without_an_abstract_block_there_is_no_abstract(convert, capsys):
    result = convert('---\ndocumentclass: article\nabstract: Words.\n'
                     '---\n\n# A\n')
    assert 'abstract' not in without_comments(result).split(
        '\\begin{document}')[1]
    assert 'Words' not in result


@pytest.mark.parametrize('extra, said', [
    pytest.param(1, "the 1 after the first is left out", id='a-second'),
    pytest.param(2, "the 2 after the first are left out", id='two-more'),
])
def test_a_document_has_one_abstract(convert, capsys, extra, said):
    """Which of two was meant is not something to guess: the first is
kept, the rest are reported and go nowhere -- not the body either."""
    more = ''.join('@abstract\nExtra %d.\n@end abstract\n\n' % n
                   for n in range(extra))
    result = convert('---\ndocumentclass: article\n---\n\n@abstract\n'
                     'One.\n@end abstract\n\n# A\n\n' + more + 'text\n')
    assert said in capsys.readouterr().err
    assert abstract_of(result) == 'One.\n\n'
    assert 'Extra' not in result


def test_several_preambles_are_still_joined(convert):
    """The abstract's rule is its own; split_blocks() is shared."""
    result = convert('@preamble\n\\usepackage{a}\n@end preamble\n\n# S\n\n'
                     '@preamble\n\\usepackage{b}\n@end\n')
    assert '\\usepackage{a}\n\\usepackage{b}' in result


def test_a_fence_in_an_abstract_keeps_its_end(convert):
    """Its contents are Markdown, so a listing quoting '@end' is still a
listing, and does not close the block."""
    result = convert('---\ndocumentclass: article\n---\n\n@abstract\n'
                     '```\n@end abstract\n```\nAfter the listing.\n'
                     '@end abstract\n\n# A\n')
    abstract = abstract_of(result)
    assert '@end abstract' in abstract
    assert 'After the listing.' in abstract


def test_an_unclosed_abstract_ends_at_a_heading(convert, capsys):
    result = convert('---\ndocumentclass: article\n---\n\n@abstract\n'
                     'Words.\n\n# A\n\ntext\n')
    assert "'@abstract' was never closed" in capsys.readouterr().err
    assert abstract_of(result) == 'Words.\n\n'
    assert '\\section{A}\ntext' in result


def test_in_a_deck_abstract_is_the_directive_it_was(convert):
    """beamer has an abstract environment, and a deck's '@abstract' is
that, where it is written."""
    result = convert('# S\n\n@abstract\nWords.\n@end abstract\n')
    assert ('\\begin{frame}{S}\n\\begin{abstract}\nWords.\n\n'
            '\\end{abstract}') in result


def test_an_abstract_means_nothing_to_a_deck(convert):
    assert 'abstract' not in without_comments(
        convert('---\nabstract: Words.\n---\n\n# A\n'))


def test_a_deck_is_untouched_by_all_this(convert):
    result = convert('---\ntitle: T\ntoc: true\n---\n\n# A\n')
    assert '\\documentclass[dvipsnames]{beamer}' in result
    assert '\\frame{\\titlepage}' in result
    assert '\\begin{frame}{A}' in result


@pytest.mark.parametrize('meta', [
    pytest.param({}, id='no-metadata'),
    pytest.param({'documentclass': 'book', 'title': 'T', 'toc': True},
                 id='some'),
])
def test_the_document_template_is_fully_substituted(jimbeamer,
                                                    article_template, meta):
    filled = string.Template(article_template).safe_substitute(
        jimbeamer.build_variables(meta, '', True))
    assert re.findall(r'\$[A-Za-z_]\w*', filled) == []


def macros_defined(latex):
    """macros_defined(str) -> set: what \\newcommand and kin define."""
    return set(re.findall(r'\\(?:new|provide)command\{?\\(\w+)',
                          without_comments(latex)))


def test_the_two_templates_define_the_same_macros(template,
                                                  article_template):
    """The body is the same LaTeX in either, so what the renderer emits
has to be defined in both -- this is what catches a macro added to one."""
    only_on_slides = {'jbprojected', 'backupbegin', 'backupend', 'xpause',
                      'pausex'}
    assert macros_defined(template) - only_on_slides == \
        macros_defined(article_template)


@pytest.mark.parametrize('setting', [
    '\\IfFileExists{ulem.sty}', '\\usepackage{listings}', 'upquote=true',
    'breaklines=true', '$linkstyle', '$minted', '$headerincludes',
    '\\usepackage[T1]{fontenc}',
])
def test_the_document_template_sets_up_what_the_deck_one_does(
        template, article_template, setting):
    assert setting in without_comments(template)
    assert setting in without_comments(article_template)


def test_every_shipped_template_is_package_data(jimbeamer):
    """Left out of package-data, a template is missing from the wheel and
the command fails only once installed."""
    with open(os.path.join(conftest.ROOT, 'pyproject.toml'),
              encoding='utf-8') as handle:
        pyproject = handle.read()
    shipped = [name for name in os.listdir(conftest.PACKAGE)
               if name.endswith('.tpl')]
    assert sorted(shipped) == ['article.tex.tpl', 'beamer.tex.tpl']
    for name in shipped:
        assert '"%s"' % name in pyproject


###########################################
# Footnotes
###########################################

def test_a_footnote_is_set_where_it_is_referenced(render):
    body = render('# S\n\nText[^1] here.\n\n[^1]: The note.\n')
    assert 'Text\\footnote[frame]{\\label{jbfn:1}The note.} here.' in body


def test_a_definition_holds_markdown(render):
    body = render('# S\n\nA[^n]\n\n[^n]: With $x^2$, **bold** and '
                  '`a_b`.\n')
    assert ('{\\label{jbfn:1}With $x^2$, \\textbf{bold} and '
            '\\texttt{a\\_b}.}') in body


def test_definitions_on_consecutive_lines_are_each_a_definition(render,
                                                                capsys):
    """marko's own made the second a lazy continuation of the first."""
    body = render('# S\n\nA[^a] B[^b]\n\n[^a]: First.\n[^b]: Second.\n')
    assert '{\\label{jbfn:1}First.}' in body
    assert '{\\label{jbfn:2}Second.}' in body
    assert capsys.readouterr().err == ''


def test_the_paragraphs_of_a_definition_are_divided_by_endgraf(render):
    """beamer's footnote text is not \\long, so a blank line or \\par
there is "Paragraph ended before \\@makefntext was complete"."""
    body = render('# S\n\nA[^n]\n\n[^n]: One.\n\n    Two.\n')
    assert '{\\label{jbfn:1}One.\\endgraf\nTwo.}' in body


def test_a_definition_may_continue_after_a_tab(render):
    body = render('# S\n\nA[^n]\n\n[^n]: One.\n\n\tTwo.\n')
    assert '{\\label{jbfn:1}One.\\endgraf\nTwo.}' in body


def test_a_second_reference_on_the_same_slide_is_a_mark(render):
    body = render('# S\n\nA[^n] and B[^n].\n\n[^n]: Once.\n')
    assert body.count('Once.') == 1
    assert 'B\\footnotemark[\\getrefnumber{jbfn:1}].' in body


def test_a_reference_on_a_later_slide_sets_the_note_again(render):
    """A mark pointing at a slide the audience has left is no note."""
    body = render('# S\n\nA[^n]\n\n# T\n\nB[^n]\n\n[^n]: Note.\n')
    assert '{\\label{jbfn:1}Note.}' in body
    assert '{\\label{jbfn:2}Note.}' in body
    assert '\\footnotemark' not in body


@pytest.mark.parametrize('source, expected', [
    pytest.param('@columns\n@column 0.5\nA[^n]\n@end columns\n',
                 'A\\footnote[frame]', id='in-a-column'),
    pytest.param('==A[^n]==\n', '\\hlbl{A\\footnote[frame]',
                 id='in-a-highlight'),
    pytest.param('* A[^n]\n', '\\item A\\footnote[frame]', id='in-a-list'),
    pytest.param('A[^N]\n', 'A\\footnote[frame]', id='label-case'),
])
def test_a_footnote_may_sit_anywhere_in_a_slide(render, source, expected):
    assert expected in render('# S\n\n%s\n[^n]: Note.\n' % source)


@pytest.mark.parametrize('source', [
    pytest.param('`A[^n]`', id='in-code'),
    pytest.param('$a[^n]$', id='in-maths'),
])
def test_a_footnote_is_not_read_where_markdown_is_not(render, source):
    body = render('# S\n\n%s and B[^n]\n\n[^n]: Note.\n' % source)
    assert body.count('\\footnote') == 1


def test_a_definition_above_the_first_heading_opens_no_slide(render):
    body = render('[^n]: Note.\n\n# S\n\nA[^n]\n')
    assert body.count('\\begin{frame}') == 1
    assert '{\\label{jbfn:1}Note.}' in body


@pytest.mark.parametrize('source', [
    pytest.param('# S[^n]\n\nA[^n]\n', id='frame-title'),
    pytest.param('# P {.section}\n\n# S[^n]\n\nA[^n]\n', id='with-section'),
    pytest.param('# P[^n] {.section}\n\n# S\n\nA[^n]\n', id='section'),
])
def test_a_footnote_in_a_heading_is_reported_and_left_out(render, capsys,
                                                         source):
    """beamer stops with no PDF at all on a footnote in a frame title.
The definition is still set at the next reference."""
    body = render(source + '\n[^n]: Note.\n')
    assert "footnote '[^n]' in a heading is left out" in \
        capsys.readouterr().err
    assert body.count('\\footnote') == 1
    assert 'A\\footnote[frame]{\\label{jbfn:1}Note.}' in body


def test_a_reference_with_no_definition_is_reported(render, capsys):
    body = render('# S\n\nA[^nope] and [^1].\n\n[^1]: Real.\n')
    assert "footnote '[^nope]' has no definition" in capsys.readouterr().err
    assert 'A[^nope] and' in body       # passed through, as LaTeX is


def test_a_definition_nothing_references_is_reported(render, capsys):
    render('# S\n\nA[^1]\n\n[^1]: Used.\n[^2]: Not.\n')
    err = capsys.readouterr().err
    assert "footnote '[^2]' is defined but never referenced" in err
    assert '[^1]' not in err


def test_a_footnote_on_a_dropped_slide_is_still_referenced(convert, capsys):
    """The handout leaving a slide out does not make its note unused."""
    result = convert('---\nhandout: true\n---\n\n===\ntitle: S\n'
                     'ifnot: handout\n---\n\nA[^n]\n\n[^n]: Note.\n')
    assert 'Note.' not in result
    assert capsys.readouterr().err == ''


###########################################
# Strikethrough
###########################################

def test_strikethrough(render):
    assert '\\sout{like this}' in render('# S\n\n~~like this~~\n')


@pytest.mark.parametrize('source, expected', [
    pytest.param('~~**bold**~~', '\\sout{\\textbf{bold}}', id='bold-inside'),
    pytest.param('**~~bold~~**', '\\textbf{\\sout{bold}}', id='bold-outside'),
    pytest.param('==~~both~~==', '\\hlbl{\\sout{both}}', id='in-a-highlight'),
    pytest.param('~~$x_1$~~', '\\sout{$x_1$}', id='maths-inside'),
    pytest.param('~~\\ldots~~', '\\sout{\\ldots}', id='a-macro-inside'),
    pytest.param('~~Fig.~1~~', '\\sout{Fig.~1}', id='a-tie-inside'),
    pytest.param('~~a~~ and ~~b~~', '\\sout{a} and \\sout{b}', id='two'),
    pytest.param('# ~~old~~ new', '{\\sout{old} new}', id='in-a-heading'),
])
def test_strikethrough_composes(render, source, expected):
    text = source if source.startswith('#') else '# S\n\n' + source
    assert expected in render(text + '\n')


@pytest.mark.parametrize('source', [
    pytest.param('Fig.~1 and Table~2', id='single-ties'),
    pytest.param('a ~~ b ~~ c', id='spaced'),
    pytest.param('$a~~b~~c$', id='inside-maths'),
    pytest.param('`~~x~~`', id='inside-code'),
    pytest.param('a ~~b', id='unclosed'),
    pytest.param('~~~x~~~', id='a-run-of-three'),
])
def test_strikethrough_leaves_other_tildes_alone(render, source):
    """GFM reads '~x~' as well; here a single '~' is LaTeX's tie, so only
the doubled form is taken."""
    assert '\\sout' not in render('# S\n\n%s\n' % source)


def test_template_can_strike_out_without_ulem(template):
    """ulem is optional, so there has to be a fallback for '\\sout' too."""
    assert '\\providecommand{\\sout}' in without_comments(template)


###########################################
# 'highlighter': listings or minted
###########################################

def test_fences_are_listings_by_default(convert):
    """listings needs nothing but LaTeX; minted wants pygmentize on the
PATH and -shell-escape on the engine, so it is opted into."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n```C\nint x;\n```\n')
    assert '\\begin{lstlisting}' in result
    assert 'usepackage{minted}' not in result


def test_minted_is_chosen_by_the_metadata(convert):
    result = convert('---\ntitle: T\nhighlighter: minted\n---\n\n'
                     '# S\n\n```C\nint x;\n```\n')
    assert '\\begin{minted}{c}\nint x;\n\\end{minted}' in result
    assert '\\usepackage{minted}' in result
    assert '\\begin{lstlisting}' not in result


def test_minted_takes_the_fence_word_as_pygments_knows_it(convert):
    """Its aliases are the ones a deck author already writes."""
    for fence, lexer in (('cpp', 'cpp'), ('c++', 'c++'), ('py', 'py')):
        result = convert('---\ntitle: T\nhighlighter: minted\n---\n\n'
                         '# S\n\n```%s\nx\n```\n' % fence)
        assert '\\begin{minted}{%s}' % lexer in result


def test_minted_needs_a_language_even_when_the_fence_has_none(convert):
    """'\\begin{minted}' with no argument does not compile."""
    result = convert('---\ntitle: T\nhighlighter: minted\n---\n\n'
                     '# S\n\n```\nplain\n```\n')
    assert '\\begin{minted}{text}' in result


def test_a_listings_fence_stays_listings_under_minted(convert):
    """It is written for that package's escapes, which minted cannot
read: '@$x$@' is listings input, not a language."""
    result = convert('---\ntitle: T\nhighlighter: minted\n---\n\n'
                     '# S {.fragile}\n\n```lstlisting\n@$x$@ := 1\n```\n')
    assert '\\begin{lstlisting}[escapechar=@]' in result
    assert '\\begin{minted}' not in result


def test_unknown_highlighter_is_reported_and_falls_back(convert, capsys):
    result = convert('---\ntitle: T\nhighlighter: pygments\n---\n\n'
                     '# S\n\n```C\nint x;\n```\n')
    assert 'unknown highlighter' in capsys.readouterr().err
    assert '\\begin{lstlisting}' in result


@pytest.mark.parametrize('line, expected', [
    pytest.param('\\usepackage{minted}', True, id='plain'),
    pytest.param('\\usepackage[cache=false]{minted}', True, id='options'),
    pytest.param('  \\usepackage{minted}', True, id='indented'),
    pytest.param('% \\usepackage{minted}', False, id='commented-out'),
    pytest.param('\\usepackage{listings}', False, id='another-package'),
])
def test_uses_minted_decides_the_shell_escape(jimbeamer, tmp_path, line,
                                              expected):
    """-shell-escape is read off the document rather than the metadata, so
a deck pulling minted in through '@preamble' is covered too -- and nothing
is granted to a document that never asked."""
    path = tmp_path / 'deck.tex'
    path.write_text('%s\n\\begin{document}\n\\end{document}\n' % line,
                    encoding='utf-8')
    assert jimbeamer.uses_minted(str(path)) is expected


@pytest.mark.parametrize('major, allowed, needed', [
    pytest.param(2, (), True, id='minted2'),
    pytest.param(2, ('latexminted',), True, id='minted2-even-if-allowed'),
    pytest.param(None, ('latexminted',), True, id='version-unknown'),
    pytest.param(3, ('bibtex', 'kpsewhich'), True, id='minted3-not-allowed'),
    pytest.param(3, ('bibtex', 'latexminted'), False, id='minted3-allowed'),
])
def test_minted_shell_escape_follows_the_installation(jimbeamer, monkeypatch,
                                                      major, allowed, needed):
    """minted 2 shells out to pygmentize and the engine will not without
the flag.  minted 3 runs 'latexminted', which needs no permission -- but
only where the installation lists it among the commands restricted shell
escape may run; TeX Live added it in 2025, and on an older one minted 3
stops with "not permitted with restricted shell escape".

Both halves were checked against this machine before being written down:
with minted 3 installed and latexminted not listed, pdflatex refuses; with
it listed, the same document builds with no flag at all."""
    monkeypatch.setattr(jimbeamer, 'minted_major', lambda: major)
    monkeypatch.setattr(jimbeamer, 'restricted_shell_escape_commands',
                        lambda: allowed)
    assert jimbeamer.minted_needs_shell_escape() is needed


def test_uses_minted_on_a_missing_file_is_false(jimbeamer, tmp_path):
    assert jimbeamer.uses_minted(str(tmp_path / 'absent.tex')) is False


def test_template_does_not_make_every_deck_need_ulem(template):
    """ulem underlines links, and on Debian it is in texlive-plain-generic
rather than any of the latex-* collections -- so loading it outright made
a deck with no links at all fail on a lean installation with
"File `ulem.sty' not found".  CI was that installation, which is how this
was found."""
    code = without_comments(template)
    assert '\\IfFileExists{ulem.sty}' in code
    assert '\\providecommand{\\uline}' in code
    # the unguarded form is what must not come back
    assert '\n\\usepackage[normalem]{ulem}' not in code


def test_template_defines_the_link_mark(template):
    """The renderer wraps every link in it, so it cannot be left
undefined -- the same contract \\tightlist has."""
    assert '$linkstyle' in template


@pytest.mark.parametrize('meta, expected', [
    pytest.param('', '{\\uline{#1}}', id='default'),
    pytest.param('linkstyle: underline\n', '{\\uline{#1}}', id='underline'),
    pytest.param('linkstyle: bold\n', '{\\textbf{#1}}', id='bold'),
    pytest.param('linkstyle: plain\n', '{#1}', id='plain'),
    pytest.param('linkstyle: none\n', '{#1}', id='none'),
])
def test_linkstyle_defines_what_a_link_looks_like(convert, meta, expected):
    """Underlined unless the deck says otherwise: colour alone does not
survive a monochrome printout, and on a dark theme it is the first thing
to go."""
    result = convert('---\ntitle: T\n%s---\n\n# S\n\n[x](http://x.org)\n' % meta)
    assert '\\newcommand{\\jblink}[1]%s' % expected in result


def test_linkstyle_unknown_is_reported_and_falls_back(convert, capsys):
    """A typo should not silently leave links unmarked."""
    result = convert('---\ntitle: T\nlinkstyle: dotted\n---\n\n# S\n\nx\n')
    assert 'unknown linkstyle' in capsys.readouterr().err
    assert '\\newcommand{\\jblink}[1]{\\uline{#1}}' in result


def test_linkstyle_reaches_the_template_from_the_command_line(convert):
    """-V sets the flag, never the block, the way it does for toc."""
    result = convert('---\ntitle: T\n---\n\n# S\n\nx\n',
                     variable={'linkstyle': 'plain'})
    assert '\\newcommand{\\jblink}[1]{#1}' in result


def test_render_bare_url_is_coloured_too(render):
    body = render('# S\n\n<http://x.org>\n')
    assert '\\textcolor{blue}{\\jblink{\\url{http://x.org}}}' in body


@pytest.mark.parametrize('url, expected', [
    pytest.param('https://x.org/#frag', 'https://x.org/\\#frag',
                 id='fragment'),
    pytest.param('https://x.org/?a=1%2Bb', 'https://x.org/?a=1\\%2Bb',
                 id='percent-encoding'),
    pytest.param('https://x.org/{a}', 'https://x.org/\\%7Ba\\%7D',
                 id='braces-are-percent-encoded'),
    pytest.param('https://x.org/a&b_c~d', 'https://x.org/a&b_c~d',
                 id='ampersand-underscore-tilde-left-alone'),
])
def test_render_url_specials_are_escaped(render, url, expected):
    """A '#' in a URL is read as a parameter and loses the whole frame:
'Illegal parameter number in definition of \\iterate'."""
    assert '\\href{%s}' % expected in render('# S\n\n[t](%s)\n' % url)


def test_render_bare_url_specials_are_escaped_too(render):
    body = render('# S\n\n<https://x.org/#frag>\n')
    assert '\\url{https://x.org/\\#frag}' in body


def test_render_internal_link(render):
    """'[text](#intro)' pairs with the '{#intro}' heading attribute."""
    body = render('# Intro {#intro}\n\n# S\n\n[back](#intro)\n')
    assert '\\begin{frame}[label=intro]' in body
    assert '\\hyperlink{intro}{\\textcolor{blue}{\\jblink{back}}}' in body


def test_render_link_colour_can_be_chosen(convert):
    result = convert('---\nurlcolor: "olive!50!green"\n---\n\n'
                     '# S\n\n[text](http://x.org)\n')
    assert '\\textcolor{olive!50!green}{\\jblink{text}}' in result


def test_render_internal_links_have_their_own_colour(convert):
    result = convert('---\nurlcolor: blue\nlinkcolor: red\n---\n\n'
                     '# S\n\n[out](http://x.org) [in](#a)\n')
    assert '\\textcolor{blue}{\\jblink{out}}' in result
    assert '\\textcolor{red}{\\jblink{in}}' in result


def test_render_links_are_not_coloured_when_switched_off(convert):
    """'colorlinks: false' leaves them looking like the prose."""
    result = convert('---\ncolorlinks: false\n---\n\n'
                     '# S\n\n[text](http://x.org) <http://y.org>\n')
    # the template defines \hl... in terms of \textcolor{blue}, so assert on
    # the wrapped link itself rather than on the colour anywhere
    assert '\\href{http://x.org}{\\jblink{text}}' in result
    assert '\\jblink{\\url{http://y.org}}' in result
    assert '\\textcolor{blue}{text}' not in result


def test_render_link_colouring_leaves_the_navigation_alone(convert):
    """hyperref's colorlinks would repaint beamer's footline as well --
blue on blue on a dark theme. Only the links in the text are touched."""
    result = convert('# S\n\n[text](http://x.org)\n')
    assert 'colorlinks' not in result
    assert '\\hypersetup' not in result


def test_render_image(render):
    assert '\\includegraphics{fig.png}' in render('# S\n\n![](fig.png)\n')


###########################################
# Pipe tables
###########################################

PIPE_TABLE = ('| Tool   | Kind     | Paths |\n'
         '|:-------|:--------:|------:|\n'
         '| KLEE   | symbolic |  1024 |\n'
         '| `angr` | concolic |    17 |\n')


def test_a_pipe_table_is_a_ruled_tabular(render):
    assert render('# S\n\n' + PIPE_TABLE) == (
        '\\begin{frame}{S}\n'
        '\\begin{center}\n'
        '\\begin{tabular}{lcr}\n'
        '\\toprule\n'
        'Tool & Kind & Paths \\\\\n'
        '\\midrule\n'
        'KLEE & symbolic & 1024 \\\\\n'
        '\\texttt{angr} & concolic & 17 \\\\\n'
        '\\bottomrule\n'
        '\\end{tabular}\n'
        '\\end{center}\n'
        '\\end{frame}\n')


def test_a_pipe_table_in_a_document(render_document):
    body = render_document('# A\n\n' + PIPE_TABLE)
    assert '\\begin{tabular}{lcr}' in body
    assert 'KLEE & symbolic & 1024 \\\\' in body


@pytest.mark.parametrize('delimiters, columns', [
    pytest.param('|---|---|', 'll', id='no-colon-is-left'),
    pytest.param('|:--|--:|', 'lr', id='left-and-right'),
    pytest.param('|:-:|:--|', 'cl', id='centre'),
])
def test_the_colons_align_the_columns(render, delimiters, columns):
    body = render('# S\n\n| a | b |\n%s\n| 1 | 2 |\n' % delimiters)
    assert '\\begin{tabular}{%s}' % columns in body


def test_a_wide_table_wraps(render):
    """A row wider than pandoc's 72 columns would run off the slide as a
'tabular'; as 'X' columns of a 'tabularx' its text wraps."""
    long = 'word ' * 14
    body = render('# S\n\n| a | b |\n|:--|:-:|\n| %s | x |\n' % long)
    assert ('\\begin{tabularx}{\\textwidth}'
            '{>{\\raggedright\\arraybackslash}X'
            '>{\\centering\\arraybackslash}X}') in body
    assert '\\end{tabularx}' in body
    assert '\\begin{tabular}{' not in body


def test_a_narrow_table_does_not_wrap(render):
    body = render('# S\n\n' + PIPE_TABLE)
    assert 'tabularx' not in body


def test_a_blank_header_is_left_out(render):
    body = render('# S\n\n|   |   |\n|---|---|\n| a | b |\n')
    assert '\\toprule\na & b \\\\\n\\bottomrule' in body
    assert '\\midrule' not in body


@pytest.mark.parametrize('cell, expected', [
    pytest.param('a & b', 'a \\& b', id='a-bare-ampersand'),
    pytest.param('a \\& b', 'a \\& b', id='an-escaped-one-stays'),
    pytest.param('$a \\| b$', '$a | b$', id='a-pipe-in-maths'),
    pytest.param('`a \\| b`', '\\texttt{a | b}',
                 id='a-pipe-in-code'),
    pytest.param('**bold** and $x^2$', '\\textbf{bold} and $x^2$',
                 id='inline-markdown'),
    pytest.param('\\hlbl{a}', '\\hlbl{a}', id='raw-latex'),
])
def test_a_cell_is_inline_markdown(render, cell, expected):
    body = render('# S\n\n| h | i |\n|---|---|\n| %s | z |\n' % cell)
    assert '\n%s & z \\\\\n' % expected in body


def test_an_ampersand_outside_a_table_is_left_alone(render):
    """Passthrough as ever: a table's cells are the one exception."""
    assert 'a & b' in render('# S\n\na & b\n\n' + PIPE_TABLE + '\nc & d\n')
    assert 'c & d' in render('# S\n\n' + PIPE_TABLE + '\nc & d\n')


def test_a_table_directly_under_text(render):
    """GitHub reads a table even with no blank line above it."""
    body = render('# S\n\nSome text\n' + PIPE_TABLE)
    assert 'Some text\n' in body
    assert '\\begin{tabular}{lcr}' in body
    assert '| Tool' not in body


@pytest.mark.parametrize('source', [
    pytest.param('a | b\n\nc\n', id='a-pipe-in-prose'),
    pytest.param('| a | b |\n| c | d |\n', id='no-delimiter-row'),
    pytest.param('| a | b |\n|---|\n', id='delimiter-of-another-width'),
])
def test_what_is_not_a_table(render, source):
    assert 'tabular' not in render('# S\n\n' + source)


def test_short_and_long_rows_are_made_to_fit(render):
    body = render('# S\n\n| a | b |\n|---|---|\n| 1 |\n| 2 | 3 | 4 |\n')
    assert '1 &  \\\\\n2 & 3 \\\\\n' in body


def test_both_templates_load_what_a_table_needs(template, article_template):
    for package in ('booktabs', 'tabularx'):
        assert '\\usepackage{%s}' % package in without_comments(template)
        assert '\\usepackage{%s}' % package in \
            without_comments(article_template)


###########################################
# Images and their attributes
###########################################

@pytest.mark.parametrize('attributes, expected', [
    pytest.param('{width=0.8}', '[width=0.8\\textwidth]',
                 id='bare-number-is-a-fraction'),
    pytest.param('{height=0.5}', '[height=0.5\\textheight]',
                 id='height-against-the-slide'),
    pytest.param('{width=4cm}', '[width=4cm]', id='a-length-is-kept'),
    # issue #48: as written, the '%' commented out ']{fig.png}'
    pytest.param('{width=20%}', '[width=0.2\\textwidth]',
                 id='percent-is-a-fraction'),
    pytest.param('{height=50%}', '[height=0.5\\textheight]',
                 id='percent-height'),
    pytest.param('{width=0.5 height=0.25}',
                 '[width=0.5\\textwidth,height=0.25\\textheight]',
                 id='two-keys-in-order'),
    pytest.param('{scale=0.5}', '[scale=0.5]', id='other-keys-pass-through'),
    pytest.param('{clip}', '[clip]', id='bare-flag'),
    pytest.param('{.plain #fig width=0.3}', '[width=0.3\\textwidth]',
                 id='classes-and-identifiers-are-dropped'),
    pytest.param('', '', id='no-attributes'),
])
def test_image_attributes(render, attributes, expected):
    body = render('# S\n\n![](fig.png)%s\n' % attributes)
    assert '\\includegraphics%s{fig.png}' % expected in body


def test_image_attributes_do_not_leak_as_text(render):
    """They used to arrive in LaTeX as a stray group next to the graphic."""
    body = render('# S\n\n![](fig.png){width=0.8}\n')
    assert 'width=0.8}' not in body.replace('width=0.8\\textwidth]', '')
    assert '{ width' not in body


def test_image_title_is_dropped(render):
    """LaTeX has nowhere to put it; a caption comes from the alt text."""
    body = render('# S\n\n![](fig.png "Pipeline results"){width=1.0}\n')
    assert 'Pipeline results' not in body
    assert '\\includegraphics[width=1.0\\textwidth]{fig.png}' in body


###########################################
# Images: implicit figures
###########################################

def test_image_alone_with_alt_text_is_a_captioned_figure(render):
    body = render('# S\n\n![Pipeline results](fig.png){width=0.8}\n')
    assert '\\begin{figure}' in body
    assert '\\centering' in body
    assert '\\caption{Pipeline results}' in body
    assert '\\end{figure}' in body


def test_image_caption_may_hold_markdown(render):
    """Consistent with a directive's title."""
    body = render('# S\n\n![A **bold** caption with $x_1$](fig.png)\n')
    assert '\\caption{A \\textbf{bold} caption with $x_1$}' in body


def test_image_alone_without_alt_text_is_not_a_figure(render):
    """This is the deck's case; wrapping it would change the layout."""
    body = render('# S\n\n![](fig.png){width=0.8}\n')
    assert '\\begin{figure}' not in body
    assert '\\includegraphics[width=0.8\\textwidth]{fig.png}' in body


def test_image_in_a_sentence_is_not_a_figure(render):
    body = render('# S\n\nsee ![alt](fig.png) here\n')
    assert '\\begin{figure}' not in body
    assert 'see \\includegraphics{fig.png} here' in body


def test_two_images_in_a_paragraph_are_not_a_figure(render):
    body = render('# S\n\n![one](a.png) ![two](b.png)\n')
    assert '\\begin{figure}' not in body
    assert body.count('\\includegraphics') == 2


###########################################
# Maths
###########################################

@pytest.mark.parametrize('source', [
    pytest.param('$s_1 \\land s_2$', id='underscores'),
    pytest.param('$\\mathit{st}_{i}$', id='subscript-braces'),
    pytest.param('$2^{80}$', id='superscript'),
    pytest.param('$a_1 + b_2 = c_3$', id='several-underscores'),
    pytest.param('$x * y * z$', id='asterisks'),
    pytest.param('$\\mathbb{T}$', id='macro-inside'),
])
def test_math_is_left_intact(render, source):
    """Emphasis must not get at the underscores or asterisks inside maths."""
    body = render('# S\n\n%s\n' % source)
    assert source in body
    assert '\\emph' not in body
    assert '\\textbf' not in body


def test_math_several_spans_on_one_line(render):
    body = render('# S\n\nfrom $a_1$ to $b_2$ inclusive\n')
    assert '$a_1$' in body and '$b_2$' in body


def test_math_around_inline_code(render):
    """The deck writes '$P($`overrun == true`$) = ...$'."""
    body = render('# S\n\n$P($`overrun == true`$) = 0.5$\n')
    assert '$P($' in body
    assert '\\texttt{overrun == true}' in body
    assert '$) = 0.5$' in body


def test_math_display(render):
    assert '\\[x = y\\]' in render('# S\n\n$$x = y$$\n')


@pytest.mark.parametrize('markdown, expected', [
    pytest.param('\\(x_1 \\land y_2\\)', '\\(x_1 \\land y_2\\)', id='inline'),
    pytest.param('\\[\\bigvee_i a_i\\]', '\\[\\bigvee_i a_i\\]', id='display'),
    pytest.param('a \\(x_1\\) b', 'a \\(x_1\\) b', id='mid-sentence'),
])
def test_latex_maths_delimiters_survive(render, markdown, expected):
    """marko read the '\\(' as an escaped bracket and render_literal dropped
the backslash, so the maths became prose -- and the contents were parsed as
Markdown on the way, which is what ate the underscores."""
    assert expected in render('# S\n\n%s\n' % markdown)


###########################################
# '\\[': display maths on its own line, an escaped bracket anywhere else
###########################################

@pytest.mark.parametrize('markdown', [
    pytest.param('A citation \\[Clarke 81\\] mid-sentence.', id='mid-sentence'),
    pytest.param('[a span with \\[Clarke 81\\]]{.hlvio}', id='in-a-span'),
    pytest.param('* an item with \\[Clarke 81\\] in it', id='mid-item'),
    pytest.param('\\[Clarke 81\\] opening a paragraph', id='opening-a-paragraph'),
    pytest.param('* \\[Clarke 81\\] opening an item', id='opening-an-item'),
])
def test_escaped_brackets_are_brackets(render, markdown):
    """CommonMark's escape for a bracket is '\\[', and claiming it for
display maths everywhere meant a bracket could not be escaped at all: a
citation came out as a centred equation.  What marks the maths is having
the line to itself, not merely starting it -- a bullet that opens with a
citation is the shape this has to get right."""
    body = render('# S\n\n%s\n' % markdown)
    assert 'Clarke 81' in body
    assert '\\[' not in body
    assert '\\]' not in body


@pytest.mark.parametrize('markdown', [
    pytest.param('\\[y = 1\\]', id='one-line'),
    pytest.param('   \\[y = 1\\]', id='indented-three'),
    pytest.param('\\[y = 1\\]   ', id='trailing-blanks'),
    pytest.param('\\[\ny = 1\n\\]', id='several-lines'),
])
def test_display_maths_still_has_its_own_line(render, markdown):
    """Everything the line-to-itself rule has to keep."""
    body = render('# S\n\n%s\n' % markdown)
    assert '\\[' in body and '\\]' in body
    assert 'y = 1' in body


def test_a_bracket_opening_an_item_is_braced(render):
    """'\\item [x]' is how LaTeX is told the label is 'x': the brackets go,
the bullet with them, and 'Clarke, E' is set off the left edge of the
slide.  pdflatex reports nothing at all."""
    body = render('# S\n\n* \\[RFC 5246\\] says so\n')
    assert '\\item {[}RFC 5246] says so' in body


def test_a_bracket_after_a_hard_break_is_braced(render):
    """'\\\\[...]' is the optional vertical space after a break, so the
citation was read as a length: 'Missing number, treated as zero' and
'Illegal unit of measure', neither naming the line."""
    body = render('# S\n\nfirst line\\\n\\[RFC 5246\\] second line\n')
    assert '\\\\\n{[}RFC 5246] second line' in body


def test_the_renderers_own_display_maths_is_valid_input(render):
    """It emits '\\[...\\]' for '$$...$$', so its output was not input to it."""
    once = render('# S\n\n$$a_1 + b_2$$\n')
    assert '\\[a_1 + b_2\\]' in once
    twice = render('# S\n\n\\[a_1 + b_2\\]\n')
    assert '\\[a_1 + b_2\\]' in twice


def test_latex_inline_maths_does_not_cross_a_newline(render):
    """As with '$...$', so that an unclosed one cannot run away with the rest
of the paragraph.  The delimiter is then an ordinary escaped bracket again,
which is where the backslash goes."""
    body = render('# S\n\nan \\(unclosed one\nand the next line\n')
    assert 'an (unclosed one' in body
    assert 'and the next line' in body


def test_an_escaped_backslash_before_a_paren_is_not_maths(render):
    body = render('# S\n\nnot maths: \\\\(x\\\\)\n')
    assert '\\(x\\)' in body


def test_plain_brackets_need_no_escaping(render):
    """Which is the way out, now that an escaped one is LaTeX's display
maths: prose is not escaped here, so a bracket can simply be written."""
    body = render('# S\n\nsee [1] and [2, 3] for details\n')
    assert 'see [1] and [2, 3] for details' in body


@pytest.mark.parametrize('markdown, expected', [
    pytest.param('A $$y$$ then $a _b_ c$ end.',
                 'A \\[y\\] then $a _b_ c$ end.', id='underscores'),
    pytest.param('A $$y$$ then $a *b* c$ end.',
                 'A \\[y\\] then $a *b* c$ end.', id='asterisks'),
    pytest.param('A $$y$$ then $a ==b== c$ end.',
                 'A \\[y\\] then $a ==b== c$ end.', id='highlight'),
    pytest.param('A $$y$$ and $$z$$ and $a _b_ c$.',
                 'A \\[y\\] and \\[z\\] and $a _b_ c$.', id='two-displays'),
])
def test_display_maths_leaves_the_next_inline_maths_alone(render, markdown,
                                                          expected):
    """Math.pattern could not match a '$$' opener, so finditer() matched from
its second '$' and consumed the inline maths that followed; the real span then
got no token and its Markdown-active characters were parsed as markup."""
    assert expected in render('# S\n\n%s\n' % markdown)


def test_inline_maths_still_wins_without_a_display(render):
    """The guard must not cost the ordinary case."""
    assert '$a _b_ c$' in render('# S\n\nNo display: $a _b_ c$ end.\n')
    assert '$pc_1 \\land pc_2$' in render('# S\n\n$pc_1 \\land pc_2$\n')


def test_two_inline_spans_with_nothing_between_them(render):
    """'$x$$y$' is ambiguous -- it could be a display opener. The first span is
claimed and the second passes through, which LaTeX still typesets."""
    assert '$x$$y$' in render('# S\n\n$x$$y$\n')


def test_math_escaped_dollar_is_not_maths(render):
    """'\\$5' is a dollar sign, and LaTeX spells it '\\$' too."""
    body = render('# S\n\ncosts \\$5 today\n')
    assert 'costs \\$5 today' in body


def test_math_a_lone_dollar_does_not_run_away(render):
    """A newline ends the search, so an unpaired '$' cannot eat the rest."""
    body = render('# S\n\nprice is $5 here\nand more text\n')
    assert 'and more text' in body


###########################################
# Raw LaTeX: inline
###########################################

def test_raw_inline_protects_macro_arguments(render):
    """Markdown must not look inside '\\hlbl{...}'."""
    assert '\\hlbl{a_b}' in render('# S\n\n\\hlbl{a_b}\n')


@pytest.mark.parametrize('source', [
    pytest.param('\\ldots', id='bare'),
    pytest.param('\\hlbl{x}', id='one-argument'),
    pytest.param('\\frac{a}{b}', id='two-arguments'),
    pytest.param('\\includegraphics[width=2cm]{fig.png}', id='option'),
    pytest.param('\\textbf{\\hlbl{nested}}', id='nested-braces'),
    pytest.param('\\section*{starred}', id='starred'),
])
def test_raw_inline_forms(render, source):
    assert source in render('# S\n\n%s\n' % source)


###########################################
# Raw LaTeX: environments
###########################################

TABLE = ('\\begin{tabularx}{\\textwidth}{|c|X|}\n'
         '  \\hline\n'
         '  $\\mathit{line}$ & \\texttt{x} \\\\\n'
         '  &&\\\\[\\rowfill]\n'
         '\\end{tabularx}\n')


def test_raw_environment_is_verbatim(render):
    """'&' and '\\\\' have to survive; Markdown would eat a backslash."""
    body = render('# S\n\n%s' % TABLE)
    for line in TABLE.splitlines():
        assert line in body


def test_raw_environment_breaks_a_paragraph(render):
    """The deck has a table directly below ':::' with no blank line."""
    body = render('# S\n\n::: { .column }\n%s' % TABLE)
    assert '\\hline' in body
    assert '\\\\' in body          # not collapsed to a single backslash


def test_raw_environment_nesting(render):
    source = ('\\begin{tabular}{c}\n'
              '\\begin{tabular}{c} inner \\end{tabular}\n'
              '\\end{tabular}\n')
    body = render('# S\n\n%safter\n' % source)
    assert body.count('\\begin{tabular}') == 2
    assert body.count('\\end{tabular}') == 2
    assert 'after' in body


def test_raw_environment_unterminated_is_not_fatal(render):
    body = render('# S\n\n\\begin{tabular}{c}\na & b\n')
    assert '\\begin{tabular}{c}' in body


def test_raw_environment_makes_the_frame_fragile(render):
    """A hand-written verbatim environment needs [fragile] just as much."""
    body = render('# S\n\n\\begin{verbatim}\nliteral\n\\end{verbatim}\n')
    assert '[fragile]' in body


def test_raw_environment_table_does_not_need_fragile(render):
    body = render('# S\n\n%s' % TABLE)
    assert 'fragile' not in body


###########################################
# Raw LaTeX: macro lines
###########################################

def test_macro_line_on_its_own(render):
    body = render('# S\n\ntext\n\n\\pausex\n\nmore\n')
    assert '\\pausex' in body


def test_macro_line_does_not_tear_a_list_apart(render):
    """A '\\pausex' at column 0 mid-list stays with the item above it."""
    body = render('# S\n\n* one\n* two\n\\pausex\n* three\n')
    assert body.count('\\begin{itemize}') == 1
    assert '\\pausex' in body


def test_macro_line_indented_in_a_list_item(render):
    body = render('# S\n\n* item\n\n    \\medskip\n\n* next\n')
    assert '\\medskip' in body
    assert body.count('\\begin{itemize}') == 1


def test_macro_line_is_not_a_paragraph_of_prose(render):
    """A line with a macro and prose is prose, not a macro line."""
    body = render('# S\n\n\\hlbl{pros}: and some words\n')
    assert '\\hlbl{pros}: and some words' in body


@pytest.mark.parametrize('latex', [
    pytest.param('\\noindent\\rule{2cm}{1pt}', id='macro-line'),
    pytest.param('\\begin{center}\nx\n\\end{center}', id='environment'),
])
def test_a_blank_line_after_raw_latex_is_a_paragraph_break(render, latex):
    """It rendered as nothing, so the LaTeX and the paragraph after it were
one paragraph in the PDF, 'B' on the rule's line (#60)."""
    body = render('# F\n\nA\n\n%s\n\nB\n' % latex)
    assert 'A\n\n%s\n\nB\n' % latex in body


@pytest.mark.parametrize('block, opener', [
    pytest.param('\\begin{equation}\nx\n\\end{equation}',
                 '\\begin{equation}', id='raw-environment'),
    pytest.param('@equation\nx\n@end', '\\begin{equation}',
                 id='maths-directive'),
    pytest.param('@center\nx\n@end', '\\begin{center}', id='directive'),
])
def test_text_straight_above_latex_is_not_a_paragraph_of_its_own(
        render, block, opener):
    """The blank line it was given was a \\par before the display: an empty
paragraph, extra space above it, and a page break allowed between the
sentence and its equation (#66)."""
    body = render('# F\n\nThe sum is\n%s\nwhere x is.\n' % block)
    assert 'The sum is\n%s' % opener in body


def test_a_blank_line_above_latex_is_still_a_paragraph_break(render):
    body = render('# F\n\nThe sum is\n\n\\begin{equation}\nx\n'
                  '\\end{equation}\n')
    assert 'The sum is\n\n\\begin{equation}' in body


def test_text_straight_above_latex_in_a_list_item(render):
    body = render('# F\n\n* The sum is\n  \\begin{equation}\n  x\n'
                  '  \\end{equation}\n')
    assert 'The sum is\n\\begin{equation}' in body


def test_text_straight_above_a_nested_list_keeps_its_blank_line(render):
    """A loose list's item text above its nested list: LaTeX adds
\\partopsep after a \\par, pandoc writes the blank line, and dropping it
moved ten of the regression deck's pages.  Not what #66 is about."""
    body = render('# F\n\n* one\n  * a\n  * b\n\n* two\n')
    assert '\\item one\n\n\\begin{itemize}' in body


def test_a_vspace_between_a_rule_and_text_stands_between_them(render):
    body = render('# F\n\n\\noindent\\rule{\\linewidth}{0.4pt}\n\n'
                  '\\vspace{3mm}\n\nUnder the rule\n')
    assert ('\\noindent\\rule{\\linewidth}{0.4pt}\n\n\\vspace{3mm}\n\n'
            'Under the rule') in body


@pytest.mark.parametrize('latex', [
    pytest.param('\\noindent\\rule{2cm}{1pt}', id='macro-line'),
    pytest.param('\\begin{center}\nx\n\\end{center}', id='environment'),
])
def test_raw_latex_with_text_right_below_it_stays_joined(render, latex):
    """No blank line, no break: what is written is what LaTeX reads."""
    body = render('# F\n\n%s\nB\n' % latex)
    assert '%s\nB' % latex in body


def test_raw_latex_ending_the_frame_adds_no_blank_line(render):
    assert '\\medskip\n\\end{frame}' in render('# F\n\nA\n\n\\medskip\n')


###########################################
# Maths directives: '@align*' ... '@end'
###########################################

@pytest.mark.parametrize('name', ['align*', 'equation*', 'gather*',
                                  'multline*', 'flalign*'])
def test_a_starred_directive_is_the_starred_environment(render, name):
    """The star was read as an argument: '\\begin{align}{*}', numbered,
with '{*}' in the first row (#62)."""
    body = render('# S\n\n@%s\nx\n@end\n' % name)
    assert '\\begin{%s}\nx\n\\end{%s}' % (name, name) in body
    assert '{*}' not in body


def test_any_directive_may_be_starred(render):
    body = render('# S\n\n@itemize*\n* a\n@end itemize*\n')
    assert '\\begin{itemize*}' in body
    assert '\\end{itemize*}' in body


@pytest.mark.parametrize('name', ['equation', 'align', 'gather', 'multline',
                                  'flalign', 'eqnarray', 'displaymath'])
def test_a_maths_directive_ends_without_a_blank_line(render, name):
    """A blank line is a \\par, which display maths refuses: 'Missing $
inserted' (#62)."""
    body = render('# S\n\n@%s\nx = 1\n@end\n' % name)
    assert '\\begin{%s}\nx = 1\n\\end{%s}' % (name, name) in body


def test_a_maths_directive_body_is_latex_not_markdown(render):
    """'\\\\' stayed '\\' under Markdown's escape, and the rows ran
together; '*' and '_' are maths in here too (#62)."""
    source = '@align\na_1 &= *b_2* \\\\\ne &= f\n@end align\n'
    assert '\\begin{align}\na_1 &= *b_2* \\\\\ne &= f\n\\end{align}' \
        in render('# S\n\n' + source)


def test_a_maths_directive_keeps_its_latex_arguments(render):
    assert '\\begin{alignat}{2}\na &= b & c &= d\n\\end{alignat}' \
        in render('# S\n\n@alignat{2}\na &= b & c &= d\n@end\n')


def test_a_maths_directive_in_a_list_item(render):
    body = render('# S\n\n* item\n\n  @equation*\n  y_1 = *2*\n  @end\n')
    assert '\\begin{equation*}\ny_1 = *2*\n\\end{equation*}' in body
    assert body.count('\\begin{itemize}') == 1


def test_a_maths_directive_is_closed_by_a_heading(render, capsys):
    body = render('# S\n\n@equation\nx\n\n# T\n\ny\n')
    assert '\\begin{equation}\nx\n\\end{equation}' in body
    assert '\\begin{frame}{T}' in body


def test_text_right_below_an_equation_goes_on_with_its_paragraph(render):
    """A blank line after display maths starts a new paragraph, and text
straight below it does not; LaTeX tells them apart, so the output must."""
    body = render('# S\n\n@equation\nx\n@end\nwhere x\n\n@equation\ny\n'
                  '@end\n\nNew one\n')
    assert '\\end{equation}\nwhere x' in body
    assert '\\end{equation}\n\nNew one' in body


def test_a_mismatched_end_in_a_maths_directive_is_not_typeset(render, capsys):
    body = render('# S\n\n@equation\nx\n@end nosuch\n@end\n')
    assert '\\begin{equation}\nx\n\\end{equation}' in body
    assert "'@end nosuch' closes nothing" in capsys.readouterr().err


def test_what_only_a_slide_means_in_a_maths_directive_is_refused(
        render_document, capsys):
    with pytest.raises(SystemExit):
        render_document('# A\n\n@equation\n\\only<2>{x}\n@end\n')
    assert SLIDE_ONLY_REFUSED % '\\only<2>' in capsys.readouterr().err


###########################################
# Environment directives: '@name ... @end'
###########################################

def test_directive_columns(render):
    body = render('# S\n\n@columns\n@column 0.3\nleft\n\n@column 0.7\nright\n'
                  '@end columns\n')
    assert '\\begin{columns}' in body
    assert body.count('\\begin{column}') == 2
    assert '\\begin{column}{0.3\\textwidth}' in body
    assert '\\begin{column}{0.7\\textwidth}' in body
    assert body.count('\\end{column}') == 2
    assert '\\end{columns}' in body


def test_directive_columns_are_top_aligned_by_default(render):
    """Without [T] beamer centres the columns against each other, so a short
column of code floats in the middle beside a tall table."""
    body = render('# S\n\n@columns\n@column 0.3\na\n@column 0.7\nb\n@end\n')
    assert '\\begin{columns}[T]' in body


@pytest.mark.parametrize('arguments, expected', [
    pytest.param('[c]', '\\begin{columns}[c]', id='explicit-centred'),
    pytest.param('[t]', '\\begin{columns}[t]', id='explicit-baseline'),
    pytest.param('<2->', '\\begin{columns}<2->', id='overlay-only'),
])
def test_directive_columns_default_can_be_overridden(render, arguments,
                                                     expected):
    body = render('# S\n\n@columns%s\n@column 0.5\na\n@end\n' % arguments)
    assert expected in body


def test_directive_default_arguments_apply_only_to_columns(render):
    body = render('# S\n\n@center\ntext\n@end\n')
    assert '\\begin{center}\n' in body


def test_directive_body_is_markdown(render):
    """The point of '@' over \\begin: the contents are still Markdown."""
    body = render('# S\n\n@column 0.5\n* **bold** item\n* $pc_1$\n@end\n')
    assert '\\begin{itemize}' in body
    assert '\\textbf{bold}' in body
    assert '$pc_1$' in body


def test_directive_begin_stays_verbatim(render):
    """...and the contents of \\begin{...} are still not."""
    body = render('# S\n\n\\begin{align}\n* **not** a list\n\\end{align}\n')
    assert '* **not** a list' in body
    assert '\\textbf' not in body


@pytest.mark.parametrize('source, expected', [
    pytest.param('0.3', '{0.3\\textwidth}', id='bare-number-is-a-fraction'),
    pytest.param('.5', '{.5\\textwidth}', id='leading-dot'),
    pytest.param('4cm', '{4cm}', id='a-length-is-passed-through'),
    pytest.param('{0.3\\textwidth}', '{0.3\\textwidth}', id='explicit-braces'),
    pytest.param('40%', '{0.4\\textwidth}', id='percent-is-a-fraction'),
])
def test_directive_width(render, source, expected):
    body = render('# S\n\n@column %s\ntext\n@end\n' % source)
    assert '\\begin{column}%s' % expected in body


@pytest.mark.parametrize('text, expected', [
    pytest.param('0.3', '0.3', id='bare-number-as-written'),
    pytest.param('20%', '0.2', id='percent'),
    pytest.param('100%', '1', id='whole'),
    pytest.param('150%', '1.5', id='more-than-whole'),
    pytest.param('1000%', '10', id='no-exponent'),
    pytest.param('33.3%', '0.333', id='decimal-percent'),
    pytest.param('.5%', '0.005', id='leading-dot-percent'),
    pytest.param('0%', '0', id='zero'),
    pytest.param('4cm', None, id='a-length'),
    pytest.param('%', None, id='percent-alone'),
    pytest.param('20 %', None, id='space-before-percent'),
])
def test_relative_length(jimbeamer, text, expected):
    assert jimbeamer.relative_length(text) == expected


@pytest.mark.parametrize('name, expected', [
    pytest.param('theorem', '\\begin{theorem}[Pumping lemma]', id='bracket'),
    pytest.param('lemma', '\\begin{lemma}[Pumping lemma]', id='another-bracket'),
    pytest.param('block', '\\begin{block}{Pumping lemma}', id='brace'),
    pytest.param('tcolorbox', '\\begin{tcolorbox}{Pumping lemma}',
                 id='unknown-defaults-to-brace'),
])
def test_directive_titles(render, name, expected):
    """theorem-likes take [title]; block-likes and the rest take {title}."""
    body = render('# S\n\n@%s Pumping lemma\ntext\n@end\n' % name)
    assert expected in body


def test_directive_title_may_hold_markdown(render):
    body = render('# S\n\n@block Results **so far**\ntext\n@end\n')
    assert '\\begin{block}{Results \\textbf{so far}}' in body


def test_directive_latex_arguments_are_not_touched(render):
    body = render('# S\n\n@block{Results **so far**}\ntext\n@end\n')
    assert '\\begin{block}{Results **so far**}' in body


@pytest.mark.parametrize('arguments, expected', [
    pytest.param('[t]{0.4\\textwidth}', '\\begin{minipage}[t]{0.4\\textwidth}',
                 id='two-arguments-in-order'),
    pytest.param('', '\\begin{minipage}\n', id='no-arguments'),
])
def test_directive_argument_passthrough(render, arguments, expected):
    body = render('# S\n\n@minipage%s\ntext\n@end\n' % arguments)
    assert expected in body


def test_directive_unknown_environment_needs_no_table_entry(render):
    body = render('# S\n\n@tcolorbox[colback=red]\n* item\n@end\n')
    assert '\\begin{tcolorbox}[colback=red]' in body
    assert '\\begin{itemize}' in body


@pytest.mark.parametrize('source, expected', [
    pytest.param('@block<2-> Later', '\\begin{block}<2->{Later}',
                 id='before-a-friendly-title'),
    pytest.param('@block<2->{Later}', '\\begin{block}<2->{Later}',
                 id='before-latex-arguments'),
    pytest.param('@block<2->', '\\begin{block}<2->{}\n', id='on-its-own'),
])
def test_directive_overlay(render, source, expected):
    assert expected in render('# S\n\n%s\ntext\n@end\n' % source)


def test_directive_command_form(render):
    """beamer spells a note as a macro, not an environment."""
    body = render('# S\n\n@note\nRemember **this**.\n@end\n')
    assert '\\note{' in body
    assert '\\textbf{this}' in body
    assert '\\begin{note}' not in body


@pytest.mark.parametrize('source, expected', [
    pytest.param('@note remember **this**\nand more\n@end\n',
                 '\\note{%\nremember \\textbf{this}\nand more\n',
                 id='and-a-body'),
    pytest.param('@alert mind the gap\n@end\n',
                 '\\alert{%\nmind the gap\n}', id='alone'),
    pytest.param('@only<2> later\n@end\n', '\\only<2>{%\nlater\n}',
                 id='after-an-overlay'),
    pytest.param('@note[item]\nx\n@end\n', '\\note[item]{%\nx\n',
                 id='options'),
])
def test_a_command_directive_keeps_its_argument(render, source, expected):
    """It was computed and dropped: '@note remember this' lost the words,
and '@note[item]' the option, without a word."""
    assert expected in render('# S\n\n' + source)


###########################################
# Directives: how they close
###########################################

def test_directive_sibling_closes_the_previous_one(render):
    """A row of columns needs no @end between them."""
    body = render('# S\n\n@columns\n@column 0.5\na\n@column 0.5\nb\n@end\n')
    assert body.count('\\begin{column}') == 2
    assert body.count('\\end{column}') == 2


def test_a_break_closes_a_directive(render, capsys):
    """'---' starts a slide, so it is a frame boundary as a heading is.
It used to be a rule inside the environment, and the slide it began --
and the rest of the deck -- landed in there too."""
    body = render('# S\n\n@block T\ninside\n\n---\n\nnext slide\n')
    assert '\\begin{block}{T}\ninside\n\n\\end{block}\n\\end{frame}' in body
    assert '\\begin{frame}\nnext slide' in body
    assert 'hrule' not in body
    assert capsys.readouterr().err == ''


def test_a_break_closes_every_directive_open(render):
    body = render('# S\n\n@columns\n@column 0.5\n@center\na\n\n---\n\nb\n')
    assert body.index('\\end{center}') < body.index('\\end{column}') \
        < body.index('\\end{columns}') < body.index('\\begin{frame}\nb')


def test_a_break_in_a_list_item_is_still_a_rule(render):
    """Not a frame boundary there, so a directive in the item stays open."""
    body = render('# S\n\n* item\n  @block T\n  a\n\n  ---\n\n  b\n'
                  '  @end block\n')
    assert body.count('\\begin{frame}') == 1
    assert body.index('\\hrule') < body.index('b\n') \
        < body.index('\\end{block}')


def test_a_setext_underline_in_a_directive_is_not_a_break(render):
    """'---' straight under a line underlines it, as anywhere else."""
    body = render('# S\n\n@block T\nheading\n---\nmore\n@end block\n')
    assert body.count('\\begin{frame}') == 1
    assert body.index('more') < body.index('\\end{block}')


def test_directive_sibling_closes_what_is_open_inside_the_previous_one(render):
    """The '@end name' path unwinds what is still open inside what it
closes; the sibling path did not, so a '@center' in the first column was
left open when the second began.  The environments interleaved, which
LaTeX accepts without a word -- and beamer then stacked the two columns
down the middle of the slide instead of setting them side by side."""
    body = render(doc("""
        # S

        @columns
        @column 0.5
        @center
        left
        @column 0.5
        @center
        right
        @end center
        @end columns
    """))
    assert '\\begin{center}\nleft\n\n\\end{center}\n\\end{column}' in body
    # the giveaway was a column opening while the previous centre was open
    assert '\\end{center}\n\\begin{column}' not in body
    assert body.count('\\begin{column}') == body.count('\\end{column}') == 2
    assert body.count('\\begin{center}') == body.count('\\end{center}') == 2


def test_directive_sibling_only_closes_one_that_is_open(render):
    """The name has to be open for the next of its kind to close anything.
A '@column' with none open is an ordinary nested directive, which is what
it was before any of this and what keeps a stray one from unwinding the
slide."""
    body = render('# S\n\n@block B\n@column 0.5\nx\n@end column\n@end block\n')
    assert '\\begin{block}{B}\n\\begin{column}' in body


###########################################
# '@if' and '@ifnot': content that depends on a variable
###########################################

@pytest.mark.parametrize('meta, kept, dropped', [
    pytest.param('handout: true\n', 'for the handout', 'for the screen',
                 id='set'),
    pytest.param('handout: false\n', 'for the screen', 'for the handout',
                 id='false'),
    pytest.param('', 'for the screen', 'for the handout', id='absent'),
])
def test_conditional_directives_choose_a_branch(convert, meta, kept, dropped):
    """One source, both builds: '@if handout' keeps what it holds when the
variable is set and '@ifnot handout' when it is not."""
    result = convert('---\ntitle: T\n%s---\n\n# S\n\n'
                     '@if handout\nfor the handout\n@end if\n\n'
                     '@ifnot handout\nfor the screen\n@end ifnot\n' % meta)
    assert kept in result
    assert dropped not in result


def test_conditional_reads_the_variable_as_every_other_flag_does(convert):
    """'false', 'no', 'off', '0' and empty are not set -- the same reading
'handout' itself gets, so -V works on both the same way."""
    for value in ('no', 'off', '0', ''):
        result = convert('---\ntitle: T\nflag: "%s"\n---\n\n# S\n\n'
                         '@if flag\nvisible-branch\n@end if\n' % value)
        assert 'visible-branch' not in result, value


def test_conditional_follows_a_command_line_variable(convert):
    """Which is the point of it: one deck, two builds, no editing."""
    source = ('---\ntitle: T\n---\n\n# S\n\n'
              '@if handout\nfor the handout\n@end if\n')
    assert 'for the handout' not in convert(source)
    assert 'for the handout' in convert(source,
                                        variable={'handout': 'true'})


def test_conditional_emits_nothing_at_all_when_dropped(convert, capsys):
    """Not rendered rather than rendered and thrown away, so a stray '@end'
in the branch not taken says nothing either."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n'
                     '@if handout\n@end block\nvisible-branch\n@end if\n')
    assert 'visible-branch' not in result
    assert capsys.readouterr().err == ''


def test_conditional_holds_markdown_and_nests(convert):
    """Its contents are a deck's contents, directives included."""
    result = convert('---\ntitle: T\nhandout: true\n---\n\n# S\n\n'
                     '@if handout\n@block Note\n* a **bullet**\n'
                     '@end block\n@end if\n')
    assert '\\begin{block}{Note}' in result
    assert '\\textbf{bullet}' in result


@pytest.mark.parametrize('name, handout, expected', [
    pytest.param('if', 'true', 'branch-alpha', id='if-taken'),
    pytest.param('if', 'false', 'branch-beta', id='if-else'),
    pytest.param('ifnot', 'true', 'branch-beta', id='ifnot-else'),
    pytest.param('ifnot', 'false', 'branch-alpha', id='ifnot-taken'),
])
def test_else_divides_the_two_branches(convert, name, handout, expected):
    """So that writing both ways round does not mean naming the variable
twice, once in an '@if' and again in an '@ifnot' beneath it."""
    result = convert('---\ntitle: T\nhandout: %s\n---\n\n# S\n\n'
                     '@%s handout\nbranch-alpha\n@else\nbranch-beta\n'
                     '@end %s\n' % (handout, name, name))
    assert expected in result
    other = ('branch-beta' if expected == 'branch-alpha'
             else 'branch-alpha')
    assert other not in result


def test_a_conditional_without_an_else_still_has_an_empty_branch(convert):
    """Which is what '@if' alone has always meant, and must go on meaning."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n'
                     '@if handout\nvisible-branch\n@end if\n')
    assert 'visible-branch' not in result


def test_else_belongs_to_the_conditional_it_is_inside(convert):
    """It is claimed as a block, so it lands among that conditional's own
children -- an '@else' in a nested '@if' is the nested one's, and the
depth comes out right without anything counting it."""
    result = convert('---\ntitle: T\nhandout: true\n---\n\n# S\n\n'
                     '@if handout\nouter-taken\n'
                     '@if draft\ninner-draft\n@else\ninner-final\n@end if\n'
                     '@else\nouter-other\n@end if\n')
    assert 'outer-taken' in result
    assert 'inner-final' in result       # draft is not set
    assert 'inner-draft' not in result
    assert 'outer-other' not in result


def test_a_stray_else_is_reported(convert, capsys):
    """Only an '@else' that divided nothing reaches the renderer: a
conditional renders one branch and never the marker between them."""
    result = convert('---\ntitle: T\n---\n\n# S\n\ntext\n@else\n')
    assert "'@else' outside" in capsys.readouterr().err
    assert '@else' not in result
    assert '\\begin{else}' not in result


def test_conditional_with_no_variable_is_reported(convert, capsys):
    """Naming nothing cannot be a question, so it is a mistake."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n@if\nx\n@end if\n')
    assert 'with no variable named' in capsys.readouterr().err
    assert '\\begin{if}' not in result


###########################################
# 'if:' and 'ifnot:' in a slide's block: a whole slide that depends on a
# variable
###########################################

@pytest.mark.parametrize('key, handout, kept', [
    pytest.param('ifnot', 'true', False, id='ifnot-set'),
    pytest.param('ifnot', 'false', True, id='ifnot-unset'),
    pytest.param('ifnot', None, True, id='ifnot-absent'),
    pytest.param('if', 'true', True, id='if-set'),
    pytest.param('if', 'false', False, id='if-unset'),
    pytest.param('if', None, False, id='if-absent'),
])
def test_a_slide_block_keeps_or_drops_the_whole_slide(convert, key, handout,
                                                      kept):
    """The keys read the variable the way '@if' and '@ifnot' do, and the
slides around the conditional one are untouched either way."""
    meta = '' if handout is None else 'handout: %s\n' % handout
    result = convert('---\ntitle: T\n%s---\n\n# Before\n\nbefore-slide\n\n'
                     '===\n%s: handout\n---\n\nconditional-slide\n\n'
                     '# After\n\nafter-slide\n' % (meta, key))
    assert ('conditional-slide' in result) is kept
    assert 'before-slide' in result and 'after-slide' in result
    assert result.count('\\begin{frame}') == (3 if kept else 2)


def test_a_slide_dropped_from_the_handout_leaves_no_empty_frame(convert,
                                                                capsys):
    """The case that asked for this.  '@ifnot handout' opened above a
heading is closed by it -- a conditional lives inside one slide -- so the
slide stayed in the handout, an empty frame appeared before it, and the
only sign was a warning blaming the '@end ifnot' at the bottom.  The block
speaks for the slide as a whole, and takes all of it."""
    source = ('# Before\n\ntext\n\n'
              '===\nifnot: handout\n---\n\n@center\n'
              '![](fig.jpg){ height=0.95 }\n@end center\n\n'
              '# After\n\nmore\n')
    screen = convert(source)
    handout = convert(source, variable={'handout': 'true'})
    assert 'fig.jpg' in screen
    assert screen.count('\\begin{frame}') == 3
    assert 'fig.jpg' not in handout
    assert handout.count('\\begin{frame}') == 2
    assert '\\begin{frame}\n\\end{frame}' not in handout
    assert capsys.readouterr().err == ''


def test_a_dropped_slide_takes_its_section_with_it(convert):
    """A block declares the slide, a 'section:' on it included, so the
section goes too -- leaving it would open a section with nothing of its
own in it, and a separator slide announcing it."""
    result = convert('---\ntitle: T\nhandout: true\n---\n\n# S\n\nx\n\n'
                     '===\nsection: Screen only\nifnot: handout\n---\n\n'
                     'screen-slide\n')
    assert 'Screen only' not in result
    assert 'screen-slide' not in result


def test_if_and_ifnot_on_one_slide_must_both_hold(convert):
    """Two conditions, both of which have to hold, rather than the second
quietly overriding the first."""
    source = ('---\ntitle: T\n%s---\n\n# S\n\nx\n\n'
              '===\nif: draft\nifnot: handout\n---\n\nconditional-slide\n')
    assert 'conditional-slide' in convert(source % 'draft: true\n')
    assert 'conditional-slide' not in convert(
        source % 'draft: true\nhandout: true\n')
    assert 'conditional-slide' not in convert(source % '')


def test_a_dropped_slide_is_not_rendered_at_all(convert, capsys):
    """As in a dropped '@if' branch, so a stray '@end' on a slide that is
not in this build says nothing."""
    result = convert('---\ntitle: T\nhandout: true\n---\n\n# S\n\nx\n\n'
                     '===\nifnot: handout\n---\n\n@end block\nhidden\n')
    assert 'hidden' not in result
    assert capsys.readouterr().err == ''


def test_a_slide_conditional_naming_nothing_is_reported(convert, capsys):
    """Naming nothing cannot be a question, as with '@if' alone, and the
slide is dropped the way an '@if' with no variable drops its contents."""
    result = convert('---\ntitle: T\n---\n\n# S\n\nx\n\n'
                     '===\ntitle: Kept out\nifnot:\n---\n\nhidden\n')
    assert 'ifnot with no variable named' in capsys.readouterr().err
    assert 'hidden' not in result


###########################################
# '!' in front of a conditional's variable
###########################################

@pytest.mark.parametrize('line, handout, taken', [
    pytest.param('@if !handout', 'false', True, id='if-not-unset'),
    pytest.param('@if !handout', 'true', False, id='if-not-set'),
    pytest.param('@ifnot !handout', 'true', True, id='ifnot-not-set'),
    pytest.param('@ifnot !handout', 'false', False, id='ifnot-not-unset'),
    pytest.param('@if !!handout', 'true', True, id='twice'),
    pytest.param('@if ! handout', 'false', True, id='space-after'),
])
def test_a_bang_turns_a_conditional_round(convert, line, handout, taken):
    """'@if !handout' is '@ifnot handout'.  It used to look up a variable
named '!handout', which is never set, so the contents were dropped from
both builds and nothing was said."""
    name = line.split()[0][1:]
    result = convert('---\ntitle: T\nhandout: %s\n---\n\n# S\n\n'
                     '%s\nbranch-alpha\n@else\nbranch-beta\n@end %s\n'
                     % (handout, line, name))
    assert ('branch-alpha' in result) is taken
    assert ('branch-beta' in result) is not taken


def test_a_bang_alone_names_no_variable(convert, capsys):
    """A '!' with nothing after it is a question about nothing."""
    result = convert('---\ntitle: T\n---\n\n# S\n\n@if !\nx-branch\n'
                     '@end if\n')
    assert 'with no variable named' in capsys.readouterr().err
    assert 'x-branch' not in result


@pytest.mark.parametrize('value', ['!handout', "'!handout'"],
                         ids=['bare', 'quoted'])
def test_a_slide_block_takes_a_bang_too(convert, value):
    """Bare, YAML reads '!handout' as a tag, which the safe loader refused
-- and a block that does not load is not a block, so the settings were
typeset on the slide as prose.  SlideLoader reads the tag back as text."""
    source = ('# S\n\nx\n\n===\nif: %s\n---\n\nscreen-slide\n' % value)
    assert 'screen-slide' in convert(source)
    result = convert(source, variable={'handout': 'true'})
    assert 'screen-slide' not in result
    assert 'if:' not in result


def test_a_slide_block_keeps_any_other_bang_as_text(jimbeamer):
    """The loader is the slide block's, so a '!' starting any value is the
text it was written as -- where it used to cost the whole block."""
    meta = jimbeamer.load_slide_metadata('title: !important stuff\n')
    assert meta == {'title': '!important stuff'}


def test_a_slide_block_still_refuses_a_tagged_list(jimbeamer):
    """Only a scalar is read back as text: there is no text to read a
tagged list back as, so the block is still not a block."""
    assert jimbeamer.load_slide_metadata('title: T\nif: !x [a, b]\n') is None


###########################################
# a conditional a heading closed, named by the '@end' meant for it
###########################################

def test_an_end_after_a_heading_names_the_conditional_it_missed(convert,
                                                                capsys):
    """The case that asked for it.  The heading closes '@ifnot handout'
before the slide begins, and the '@end ifnot' below is the first line that
can tell -- it is also the one line that is right, so it names the
conditional and says what does span a slide."""
    convert('# A\n\nx\n\n@ifnot handout\n# B\n\ntext\n@end ifnot\n')
    err = capsys.readouterr().err
    assert "'@end ifnot' with nothing open" in err
    assert "closed '@ifnot handout'" in err
    assert "'===' block with 'ifnot:'" in err


def test_a_bare_end_after_a_heading_names_it_too(convert, capsys):
    convert('# A\n\nx\n\n@if handout\n# B\n\ntext\n@end\n')
    assert "closed '@if handout'" in capsys.readouterr().err


@pytest.mark.parametrize('source', [
    pytest.param('# A\n\n@ifnot handout\n# B\n\ntext\n@end center\n',
                 id='other-name'),
    pytest.param('# A\n\n@if handout\nx\n\n# B\n\ny\n\n# C\n\n@end if\n',
                 id='slides-later'),
    pytest.param('# A\n\n@if handout\nx\n@end if\n\n# B\n\n@end if\n',
                 id='closed-by-its-own-end'),
    # the line after it is a heading here too, so only what the parser
    # recorded about how it closed tells this from the case above
    pytest.param('# A\n\n@if handout\nx\n@end if\n# B\n\n@end if\n',
                 id='closed-by-its-own-end-above-the-heading'),
])
def test_an_unrelated_stray_end_is_not_given_the_hint(convert, capsys,
                                                      source):
    """The hint blames a conditional, so it must be the right one: an '@end'
naming something else, one slides away, or one after a conditional its own
'@end' closed gets the plain warning.  Getting this wrong is the bug the
named '@end' check was written to stop -- a line blamed for a mistake
somewhere else."""
    convert(source)
    err = capsys.readouterr().err
    assert 'with nothing open' in err
    assert 'closed' not in err


def test_a_conditional_left_to_end_at_a_heading_says_nothing(convert,
                                                             capsys):
    """Legal, and documented: a heading closes every directive."""
    convert('# A\n\n@if handout\nx\n\n# B\n\ny\n')
    assert capsys.readouterr().err == ''


###########################################
# a slide block directly above a heading
###########################################

@pytest.mark.parametrize('between', ['', '\n\n'], ids=['adjacent', 'blank'])
def test_a_block_directly_above_a_heading_is_reported(convert, capsys,
                                                      between):
    """The block replaces a heading, so above one it declares an empty
slide of its own -- and an 'ifnot: handout' there drops only that, leaving
the titled slide below in both builds."""
    result = convert('===\nifnot: handout\n---\n%s\n# Titled\n\nbody\n'
                     % between, variable={'handout': 'true'})
    assert 'body' in result, 'the slide below really is kept'
    err = capsys.readouterr().err
    assert "slide block above 'Titled'" in err
    assert "'title:'" in err


@pytest.mark.parametrize('source', [
    pytest.param('===\nsection: Part one\n---\n\n# Titled\n\nbody\n',
                 id='opens-a-section'),
    pytest.param('===\ntitle: T\n---\n\ncontent\n\n# Next\n\nbody\n',
                 id='has-content'),
    pytest.param('# A\n\nx\n\n# B\n\nbody\n', id='no-block'),
])
def test_a_block_with_a_reason_to_be_there_is_not_reported(convert, capsys,
                                                           source):
    """A block opening a section is meant to stand alone above the slide
that begins it, and one with content of its own is a slide."""
    convert(source)
    assert capsys.readouterr().err == ''


def test_directive_heading_closes_it(render):
    """No environment may reach past the end of its frame."""
    body = render('# One\n\n@column 0.5\ntext\n\n# Two\n\nmore\n')
    assert '\\end{column}' in body
    assert body.count('\\begin{frame}') == 2
    frames = body.split('\\begin{frame}')
    assert '\\end{column}' in frames[1]
    assert 'column' not in frames[2]


def test_directive_bare_end(render):
    body = render('# S\n\n@block T\ntext\n@end\n\nafter\n')
    assert '\\end{block}' in body
    assert 'after' in body


def test_directive_named_end(render):
    body = render('# S\n\n@block T\ntext\n@end block\n\nafter\n')
    assert '\\end{block}' in body
    assert 'after' in body


def test_directive_named_end_closes_what_is_open_inside_it(render):
    """'@end columns' closes a dangling column, the way </ul> does in HTML."""
    body = render('# S\n\n@columns\n@column 0.5\na\n@end columns\nafter\n')
    assert body.index('\\end{column}') < body.index('\\end{columns}')
    assert 'after' in body


def test_directive_same_name_nests_when_not_a_sibling(render):
    body = render('# S\n\n@block Outer\n@block Inner\ntext\n@end\n@end\n')
    assert body.count('\\begin{block}') == 2
    assert body.count('\\end{block}') == 2


def test_unterminated_environment_stops_at_the_next_heading(render, capsys):
    """It used to run to the end of the source, so every later heading became
literal text inside the environment and a whole deck came out as one frame."""
    body = render(doc("""
        # One

        \\begin{align}
        x &= y

        # Two

        second

        # Three

        third
    """))
    assert body.count('\\begin{frame}') == 3
    assert 'was never closed' in capsys.readouterr().err


def test_unterminated_environment_keeps_what_it_had(render, capsys):
    """What it did consume is still emitted verbatim -- unbalanced, which is
LaTeX's business to complain about, rather than silently invented."""
    body = render('# One\n\n\\begin{align}\nx &= y\n\n# Two\n\nsecond\n')
    assert '\\begin{align}\nx &= y' in body
    assert '\\end{align}' not in body
    capsys.readouterr()


@pytest.mark.parametrize('line', [
    pytest.param('# a shell comment', id='hash-space'),
    pytest.param('#!/bin/sh', id='shebang'),
    pytest.param('#include <stdio.h>', id='include'),
])
def test_verbatim_environment_is_not_closed_by_a_hash_line(render, capsys,
                                                           line):
    """A '# ' line inside a hand-written listing is a shell or Python comment,
not a heading, so only the matching \\end closes one of these."""
    body = render('# L\n\n\\begin{lstlisting}\n%s\n\\end{lstlisting}\n' % line)
    assert line in body
    assert '\\end{lstlisting}' in body
    assert 'never closed' not in capsys.readouterr().err


@pytest.mark.parametrize('line', [
    pytest.param('#include <stdio.h>', id='include'),
    pytest.param('#define N 10', id='define'),
])
def test_a_hash_without_a_space_is_not_a_heading(render, capsys, line):
    """So a C preprocessor line does not close even a non-verbatim one."""
    body = render('# S\n\n\\begin{align}\n%s\n\\end{align}\n' % line)
    assert line in body
    assert '\\end{align}' in body
    assert 'never closed' not in capsys.readouterr().err


def test_a_closed_environment_is_untouched_by_the_heading_rule(render, capsys):
    """The ordinary case, including a nested environment of the same name."""
    body = render(doc("""
        # S

        \\begin{center}
        \\begin{center}
        inner
        \\end{center}
        \\end{center}

        # T

        after
    """))
    assert body.count('\\begin{center}') == 2
    assert body.count('\\end{center}') == 2
    assert body.count('\\begin{frame}') == 2
    assert 'never closed' not in capsys.readouterr().err


###########################################
# a slide's own metadata block
###########################################

def test_slide_metadata_starts_a_frame_with_a_title(render):
    body = render(doc("""
        ===
        title: Why it grows
        ---

        alpha
    """))
    assert '\\begin{frame}{Why it grows}' in body
    assert body.count('\\begin{frame}') == 1


def test_slide_metadata_title_is_markdown(render):
    """The same answer a heading gives, which is the point of the key."""
    body = render('===\ntitle: Why it **grows** by $x_1$\n---\n\nalpha\n')
    assert '{Why it \\textbf{grows} by $x_1$}' in body


def test_slide_metadata_label_and_options(render):
    body = render('===\ntitle: T\nlabel: growth\noptions: [t, plain]\n---\n\na\n')
    assert '\\begin{frame}[t,plain,label=growth]{T}' in body


def test_slide_metadata_options_may_be_one_string(render):
    body = render('===\noptions: plain\n---\n\na\n')
    assert '\\begin{frame}[plain]' in body


@pytest.mark.parametrize('level', ['part', 'section', 'subsection'])
def test_slide_metadata_opens_a_sectioning_level(render, level):
    body = render('===\n%s: Part II\n---\n\n' % level)
    assert '\\%s{Part II}' % level in body
    assert '\\begin{frame}' not in body


def test_slide_metadata_closed_by_three_dots(render):
    body = render('===\ntitle: T\n...\n\nalpha\n')
    assert '\\begin{frame}{T}' in body


def test_a_break_without_a_closing_fence_is_still_a_break(render):
    """Which is the rule the document's own metadata block already follows."""
    body = render('# One\n\n---\n\nloose text\n')
    assert body.count('\\begin{frame}') == 2
    assert 'loose text' in body


def test_a_break_followed_by_unclosed_yaml_is_still_a_break(render):
    body = render('# One\n\n---\ntitle: never closed\n\nmore\n')
    assert 'title: never closed' in body
    assert '{never closed}' not in body


def test_slide_metadata_under_a_paragraph_is_a_setext_heading(render):
    """A '---' directly below a paragraph is CommonMark's setext underline and
is claimed before any of this; a blank line above the block avoids it."""
    body = render('Some title\n---\nkey: value\n---\n\nbody\n')
    assert '\\textbf{Some title}' in body
    assert '\\begin{frame}{value}' not in body


def test_slide_metadata_warns_about_a_key_it_does_not_know(render, capsys):
    """Only when the block is a block: it has to name something we know."""
    body = render('===\ntitle: T\nnosuchkey: 1\n---\n\nalpha\n')
    assert '\\begin{frame}{T}' in body
    err = capsys.readouterr().err
    assert 'nosuchkey' in err
    assert 'title' in err, 'the warning should say which block it is'


@pytest.mark.parametrize('block', [
    pytest.param('nosuchkey: 1', id='no-key-we-know'),
    pytest.param('- a\n- b', id='not-a-mapping'),
    pytest.param('title: [unclosed', id='bad-yaml'),
    pytest.param('# just a yaml comment', id='comment-only'),
])
def test_what_is_not_a_slide_block_stays_two_breaks(render, block):
    """A block is claimed only when the YAML is usable and names a setting we
know.  Anything else is a pair of thematic breaks with text between them,
which is what it was before this existed -- and eating that text is the one
mistake this feature must never make.

The frame count differs between these cases, because a '---' below a line of
text is CommonMark's setext underline; what matters is that nothing is lost
and that no frame is configured."""
    body = render('# One\n\n===\n%s\n---\n\nalpha\n' % block)
    assert 'alpha' in body
    assert '\\begin{frame}[' not in body, 'not settings, just text'
    if not block.startswith('#'):
        assert block.splitlines()[0] in body or 'a' in body


def test_two_breaks_keep_the_slide_between_them(render):
    """The shape of two thematic breaks is the shape of a block, and the
first cut of this ate the slide between them."""
    body = render(doc("""
        # One

        ---

        body two

        ---

        body three
    """))
    assert body.count('\\begin{frame}') == 3
    assert 'body two' in body
    assert 'body three' in body


def test_a_heading_between_two_breaks_survives(render):
    """'# B' is a YAML comment, so the eaten version was silent."""
    body = render('# A\n\n---\n\n# B\n\n---\n\n# C\n')
    assert body.count('\\begin{frame}') == 5
    for title in ('{A}', '{B}', '{C}'):
        assert title in body


def test_prose_between_breaks_is_not_promoted_to_settings(render):
    """Even when it parses as a mapping: it has to name a key we know."""
    body = render(doc("""
        # One

        ===
        Note: this is prose
        Also: so is this
        ---

        alpha
    """))
    assert 'Note: this is prose' in body
    assert '\\begin{frame}[' not in body


def test_a_break_inside_a_container_is_not_a_slide_block(render):
    """Source.expect_re matches the raw buffer, so without the top-level
guard the match ran straight through the end of a quote or a list item."""
    body = render(doc("""
        # One

        > quoted
        >
        > ===
        > title: not a slide
        > ---
        >
        > more quoted

        # Two

        after
    """))
    assert body.count('\\begin{frame}') == 2
    assert 'after' in body
    assert '\\begin{quote}' in body


def test_a_fenced_block_between_breaks_is_not_torn_apart(render):
    body = render(doc("""
        # One

        ---

        ```yaml
        ---
        title: My deck
        ---
        ```

        # Two

        after
    """))
    assert body.count('\\begin{frame}') == 3
    assert 'after' in body
    assert 'title: My deck' in body


def test_slide_metadata_itemsep_reaches_the_lists(render):
    body = render('===\nitemsep: 1.2em\n---\n\n* a\n* b\n')
    assert '\\tightlist\n\\setlength{\\itemsep}{1.2em}' in body


def test_slide_metadata_itemsep_reaches_a_nested_list(render):
    """Set on the renderer, so a list inside a directive is reached too."""
    body = render('===\nitemsep: 2em\n---\n\n@block T\n1. a\n2. b\n@end\n')
    assert '\\begin{enumerate}' in body
    assert '\\setlength{\\itemsep}{2em}' in body


###########################################
# ordered lists: what the marker says
###########################################

@pytest.mark.parametrize('markdown, expected', [
    pytest.param('(a) one\n(b) two\n', '[a]', id='parens-alpha'),
    pytest.param('(A) one\n(B) two\n', '[A]', id='parens-upper'),
    pytest.param('(i) one\n(ii) two\n', '[i]', id='parens-roman'),
    pytest.param('(I) one\n(II) two\n', '[I]', id='parens-upper-roman'),
    pytest.param('a) one\nb) two\n', '[a]', id='one-paren'),
    pytest.param('(1) one\n(2) two\n', '', id='parens-arabic'),
    pytest.param('1) one\n2) two\n', '', id='arabic-paren'),
])
def test_list_marker_sets_the_template(render, markdown, expected):
    """How the author wrote the first marker is how the list counts:
beamer reads an enumerate's optional argument as that template.  The
brackets are not part of it -- the label is set in a square, which is
bracket enough -- so '(a)' and 'a)' both count in letters."""
    body = render('# S\n\n%s' % markdown)
    assert '\\begin{enumerate}%s\n' % expected in body


def test_the_brackets_are_not_printed(render):
    """They would be set inside the square, where they read as neither."""
    assert '(a)' not in render('# S\n\n(a) one\n(b) two\n')


def test_a_plain_ordered_list_is_unchanged(render):
    """Every deck written before this must render exactly as it did."""
    body = render('# S\n\n1. one\n2. two\n')
    assert '\\begin{enumerate}\n\\tightlist\n\\item one' in body
    assert '[' not in body.split('\\item')[0]
    assert 'setcounter' not in body


@pytest.mark.parametrize('markdown, counter', [
    pytest.param('2. two\n3. three\n', 1, id='arabic'),
    pytest.param('(c) three\n(d) four\n', 2, id='alpha'),
    pytest.param('(iv) four\n(v) five\n', 3, id='roman'),
])
def test_a_list_starts_where_it_says(render, markdown, counter):
    """The counter is one behind the first \\item."""
    body = render('# S\n\n%s' % markdown)
    assert '\\setcounter{enumi}{%d}' % counter in body


def test_a_list_starting_elsewhere_keeps_its_style(render):
    """'(c)' is the alphabetic template from its third letter, not a literal
'c' in front of every item."""
    body = render('# S\n\n(c) three\n(d) four\n')
    assert '\\begin{enumerate}[a]' in body


def test_an_enumerate_inside_a_bullet_list_is_still_the_first_level(render):
    """LaTeX counts its enumerate levels among themselves, so an enumerate
nested in an itemize belongs to \\enumi.  Counting every list instead gave it
\\enumii, which exists but is not the counter this list is using -- so the
start was set on the wrong one and silently did nothing."""
    body = render(doc("""
        # S

        * a bullet

            (c) starting at three
            (d) four
    """))
    assert '\\setcounter{enumi}{2}' in body
    assert 'enumii' not in body


def test_three_levels_each_keep_their_own_template(render):
    body = render(doc("""
        # S

        (a) outer
            (i) middle
                (1) inner
    """))
    for template in ('[a]', '[i]'):
        assert '\\begin{enumerate}%s\n' % template in body
    # the arabic one counts the way enumerate does anyway, and says so by
    # taking no argument at all
    assert '\\begin{enumerate}\n' in body


def test_a_nested_list_counts_from_its_own_counter(render):
    """LaTeX has a counter per level, and the nested list gets its own."""
    body = render(doc("""
        # S

        1. outer
        2. outer two

            (c) nested
    """))
    assert '\\begin{enumerate}[a]' in body
    assert '\\setcounter{enumii}{2}' in body


@pytest.mark.parametrize('nested', [
    pytest.param('2. nested plain', id='arabic'),
    pytest.param('(c) nested', id='alpha'),
])
def test_a_list_not_starting_at_one_cannot_interrupt_an_item(render, nested):
    """CommonMark's rule, and ours reads it the same way for every spelling:
without a blank line above it the marker is part of the item's own text.
A plain '2.' behaves identically, so this is not something the lettered
markers introduced."""
    body = render('# S\n\n1. outer\n2. outer two\n    %s\n' % nested)
    assert body.count('\\begin{enumerate}') == 1
    assert nested in body


def test_a_lettered_list_nests_under_an_item(render):
    """It has to interrupt the item's paragraph to do so, which CommonMark
allows only for a list starting at one -- a rule marko tests by looking for
the digit."""
    body = render('# S\n\n1. outer\n2. outer two\n    (a) nested\n')
    assert '\\begin{enumerate}[a]\n\\tightlist\n\\item nested' in body


def test_list_items_are_still_markdown(render):
    body = render('# S\n\n(a) one with **bold** and $x_1$\n')
    assert '\\item one with \\textbf{bold} and $x_1$' in body


def test_a_roman_list_survives_v_and_x(render):
    """The first marker settles the style and the rest are read in it.
Deciding per marker instead ended a roman list at (v), which is a single
letter and so looked alphabetic -- and again at (x), (l), (c), (d) and (m)."""
    body = render('# S\n\n(iii) three\n(iv) four\n(v) five\n(ix) nine\n(x) ten\n')
    assert body.count('\\begin{enumerate}') == 1
    assert body.count('\\item') == 5


def test_an_alphabetic_list_survives_v_too(render):
    """Settled the other way, the same letter keeps counting letters."""
    body = render('# S\n\n(t) twenty\n(u) one\n(v) two\n(w) three\n')
    assert body.count('\\begin{enumerate}') == 1
    assert '\\setcounter{enumi}{19}' in body


def test_a_roman_and_an_alphabetic_list_stay_apart(render):
    body = render('# S\n\n(a) alpha\n\n(ii) roman\n')
    assert body.count('\\begin{enumerate}') == 2


def test_a_span_may_cross_a_line_break(render):
    """Prose is wrapped, and a span is no more willing to be split than
emphasis is.  It used to come out with its brackets intact."""
    body = render('# S\n\nstates ([like union, intersection and set\n'
                  'complement]{.hlgr}), here\n')
    assert '\\hlgr{like union, intersection and set\ncomplement}' in body
    assert '[like union' not in body


def test_a_highlight_may_cross_a_line_break(render):
    body = render('# S\n\nsome ==text that wraps\nacross a line== here\n')
    assert '\\hlbl{text that wraps\nacross a line}' in body


def test_a_strikethrough_may_cross_a_line_break(render):
    body = render('# S\n\nsome ~~text that wraps\nacross a line~~ here\n')
    assert '\\sout{text that wraps\nacross a line}' in body


def test_a_span_does_not_cross_a_paragraph(render):
    """Only a paragraph's own text is searched, so there is nothing to run
past -- but it is worth pinning."""
    body = render('# S\n\n[one\n\ntwo]{.hlgr}\n')
    assert '\\hlgr' not in body


def test_a_brace_group_after_a_link_is_not_a_span(render):
    """The ']' and the '{' stay adjacent, which is what keeps this apart."""
    body = render('# S\n\nA link [text](http://x.org) {not a span}.\n')
    assert '\\href' in body
    assert '{not a span}' in body


def test_an_unclosed_bracket_does_not_find_a_later_brace(render):
    body = render('# S\n\nA stray bracket [here with nothing closing it\n'
                  'but a later line has {braces} in it.\n')
    assert '[here with nothing closing it' in body
    assert '\\begin{' not in body.split('A stray')[1]


def test_differently_written_markers_are_different_lists(render):
    """'(a)' and 'a)' do not continue each other.  They are set alike, so
what says so is the second one starting over rather than counting on."""
    body = render('# S\n\n(a) one\n\na) two\n')
    assert body.count('\\begin{enumerate}[a]') == 2
    assert 'setcounter' not in body


@pytest.mark.parametrize('line', [
    pytest.param('A. Turing wrote about machines', id='initial'),
    pytest.param('i.e. this is prose', id='ie'),
    pytest.param('e.g. and so is this', id='eg'),
    pytest.param('Note. a sentence', id='word'),
    pytest.param('I. am not a list', id='pronoun'),
])
def test_a_letter_and_a_full_stop_is_not_a_list(render, line):
    """Which is why a letter needs a parenthesis: 'A.' would make a list of
a bibliography."""
    body = render('# S\n\n%s\n' % line)
    assert line in body
    assert '\\begin{enumerate}' not in body


def test_slide_metadata_itemsep_per_level(render):
    """A list gives the first, second, third nesting level."""
    body = render(doc("""
        ===
        itemsep: [1.2em, 0.6em, 0.2em]
        ---

        * one
            * two
                * three
    """))
    assert '\\begin{itemize}\n\\tightlist\n\\setlength{\\itemsep}{1.2em}' in body
    assert '\\setlength{\\itemsep}{0.6em}' in body
    assert '\\setlength{\\itemsep}{0.2em}' in body


def test_slide_metadata_itemsep_last_value_covers_deeper_levels(render):
    """Otherwise a two-item list would leave the third level unset, which is
never what naming two levels means."""
    body = render(doc("""
        ===
        itemsep: [1em, 2em]
        ---

        * one
            * two
                * three
                    * four
    """))
    assert body.count('\\setlength{\\itemsep}{2em}') == 3


def test_slide_metadata_itemsep_scalar_applies_to_every_level(render):
    """What a lone value has always meant, and must go on meaning."""
    body = render('===\nitemsep: 1em\n---\n\n* one\n    * two\n')
    assert body.count('\\setlength{\\itemsep}{1em}') == 2


def test_slide_metadata_itemsep_counts_every_kind_of_list(render):
    """An enumerate inside an itemize is the second level: that is what it
looks like on the slide, and what beamer sets with its second-level
template."""
    body = render('===\nitemsep: [1em, 2em]\n---\n\n* one\n    1. two\n')
    assert '\\begin{enumerate}\n\\tightlist\n\\setlength{\\itemsep}{2em}' in body


def test_slide_metadata_itemsep_depth_is_restored_between_slides(render):
    """The depth counter is renderer state, so a slide must not start one
level in because the last one ended there."""
    body = render(doc("""
        ===
        itemsep: [1em, 2em]
        ---

        * one
            * two

        ===
        itemsep: [1em, 2em]
        ---

        * one again
    """))
    assert body.count('\\setlength{\\itemsep}{1em}') == 2
    assert body.count('\\setlength{\\itemsep}{2em}') == 1


def test_slide_metadata_itemsep_does_not_leak_to_the_next_slide(render):
    body = render(doc("""
        ===
        itemsep: 2em
        ---

        * a

        # Next

        * b
    """))
    assert body.count('\\setlength{\\itemsep}') == 1


###########################################
# metadata values as Markdown
###########################################

@pytest.mark.parametrize('value, expected', [
    pytest.param('**Lecture 7**', '\\textbf{Lecture 7}', id='strong'),
    pytest.param('*Lecture* 7', '\\emph{Lecture} 7', id='emphasis'),
    pytest.param('Part $x_1$', 'Part $x_1$', id='maths'),
    pytest.param('\\textbf{raw}', '\\textbf{raw}', id='raw-latex'),
    pytest.param('==hot==', '\\hlbl{hot}', id='highlight'),
    pytest.param('=-=hot==', '\\hlrd{hot}', id='highlight-minus'),
    pytest.param('~~old~~ new', '\\sout{old} new', id='strikethrough'),
    # CommonMark forbids intraword '_' emphasis, so a name survives whole;
    # only a delimited one is emphasis, as it already was in a heading
    pytest.param('a_b_c', 'a_b_c', id='underscore-intraword'),
    pytest.param('a _b_ c', 'a \\emph{b} c', id='underscore-delimited'),
])
def test_metadata_title_is_markdown(jimbeamer, opts, value, expected):
    # single-quoted: YAML reads a '\\t' in a double-quoted scalar as a tab
    out = jimbeamer.convert("---\ntitle: '%s'\n---\n\n# S\n" % value,
                           '$title', opts())
    assert out == expected


def test_metadata_block_shaped_values_pass_through(jimbeamer, opts):
    """'1. Introduction' is a numbered title, not a list."""
    out = jimbeamer.convert("---\ntitle: '1. Introduction'\n---\n\n# S\n",
                           '$title', opts())
    assert out == '1. Introduction'


def test_metadata_author_list_items_are_markdown(jimbeamer, opts):
    out = jimbeamer.convert('---\nauthor: ["A *One*", "B"]\n---\n\n# S\n',
                           '$author', opts())
    assert out == 'A \\emph{One} \\and B'


def test_metadata_short_form_inherits_the_rendered_long_one(jimbeamer, opts):
    out = jimbeamer.convert("---\ntitle: '**T**'\n---\n\n# S\n",
                           '$shorttitle', opts())
    assert out == '\\textbf{T}'


@pytest.mark.parametrize('key, variable', [
    pytest.param('header-includes', '$headerincludes', id='header-includes'),
    pytest.param('theme', '$theme', id='theme'),
])
def test_metadata_that_is_not_prose_is_left_alone(jimbeamer, opts, key,
                                                  variable):
    """Only the values that become prose on a slide are parsed."""
    out = jimbeamer.convert("---\n%s: 'a _b_ c'\n---\n\n# S\n" % key,
                           variable, opts())
    assert out == 'a _b_ c'


def test_directive_stray_end_is_dropped_with_a_warning(render, capsys):
    body = render('# S\n\ntext\n@end\n')
    assert '@end' not in body
    assert 'nothing open' in capsys.readouterr().err


###########################################
# Directives: '@end name' has to name something open
###########################################

def test_directive_end_may_name_what_it_closes(render, capsys):
    """The spelling the documentation uses everywhere."""
    body = render('# S\n\n@columns\n@column 0.5\nx\n@end column\n@end columns\n')
    assert '\\begin{column}{0.5\\textwidth}\nx\n\n\\end{column}' in body
    assert capsys.readouterr().err == ''


def test_directive_bare_end_never_complains(render, capsys):
    """A bare '@end' closes whatever is innermost, so it cannot be wrong
about the name -- it gives none.  The check is only for a name."""
    body = render('# S\n\n@columns\n@column 0.5\nx\n@end\n@end\n')
    assert '\\end{column}' in body and '\\end{columns}' in body
    assert capsys.readouterr().err == ''


def test_directive_end_may_close_what_is_open_inside_it(render, capsys):
    """'@end name' closes anything still open inside it, the way </ul>
does.  That is the documented behaviour and must stay silent -- it is how
a column is closed by the '@end columns' below it."""
    body = render('# S\n\n@block A\n@center\nx\n@end block\n')
    assert '\\begin{center}\nx\n\n\\end{center}\n\\end{block}' in body
    assert capsys.readouterr().err == ''


def test_directive_end_naming_nothing_open_is_reported(render, capsys):
    """And the message names what *is* open, since the mistake is almost
always a name typed from memory."""
    body = render('# S\n\n@block A\nx\n@end center\n')
    error = capsys.readouterr().err
    assert "'@end center' closes nothing" in error
    assert 'open here: block' in error
    assert '@end center' not in body


def test_directive_end_naming_nothing_open_costs_only_itself(render, capsys):
    """It used to travel outwards looking for its name, closing every
directive it passed through, and the report landed on whichever '@end'
came next -- a correct line blamed for a typo above it.  One warning, and
the nesting survives."""
    body = render(doc("""
        # S

        @columns
        @column 0.5
        x
        @end center
        @end columns
    """))
    error = capsys.readouterr().err
    assert error.count('warning') == 1
    assert "'@end center'" in error
    assert 'open here: column, columns' in error
    # and both environments still close, in the right order
    assert '\\end{column}\n\\end{columns}' in body


def test_directive_end_checks_the_name_at_every_depth(render, capsys):
    """The open list is a stack, so a name that matches an outer directive
is an unwind and a name that matches none is a mistake, however deep."""
    body = render(doc("""
        # S

        @columns
        @column 0.5
        @block B
        x
        @end columns
    """))
    assert capsys.readouterr().err == ''
    assert '\\end{block}\n\\end{column}\n\\end{columns}' in body


###########################################
# Directives: what is not a directive
###########################################

@pytest.mark.parametrize('text', [
    pytest.param('write to me @home tonight', id='mid-sentence'),
    pytest.param('@2x scaling', id='name-must-start-with-a-letter'),
])
def test_directive_not_recognized_in_prose(render, text):
    assert text in render('# S\n\n%s\n' % text)


def test_directive_inside_a_listing_is_left_alone(render):
    """The deck's algorithm slide has lines starting with '@'."""
    body = render('# S\n\n```C\n@end\n@column 0.3\n```\n')
    assert '@end' in body
    assert '@column 0.3' in body
    assert '\\begin{column}' not in body


def test_directive_listing_inside_makes_the_frame_fragile(render):
    body = render('# S\n\n@column 0.5\n\n```C\nx\n```\n@end\n')
    assert '[fragile]' in body


###########################################
# The renderer: the example presentation (conftest.EXAMPLE)
###########################################

def test_render_deck_produces_frames(jimbeamer, deck, render):
    _, body = jimbeamer.split_frontmatter(deck)
    result = render(body)
    # One frame per '#' heading, except that a heading opening a section
    # produces a separator slide instead of a frame of its own -- plus one
    # per slide declared by a metadata block, which has no heading at all.
    headings = [line for line in body.splitlines() if re.match(r'# \S', line)]
    separators = [line for line in headings
                  if jimbeamer.split_heading_attributes(line)[2]]
    blocks = len(jimbeamer.SLIDE_METADATA_RE.findall(body))
    assert separators, 'expected the example to have a section separator'
    assert blocks, 'expected the example to have a slide metadata block'
    assert (result.count('\\begin{frame}')
            == len(headings) - len(separators) + blocks)
    assert result.count('\\section{') == len(separators)
    assert result.count('\\begin{frame}') == result.count('\\end{frame}')


def test_render_deck_algorithm_listing_can_escape_to_maths(jimbeamer, deck,
                                                           render):
    """The algorithm slide is written as listings input, not as C."""
    _, body = jimbeamer.split_frontmatter(deck)
    assert '```lstlisting' in body, 'expected a raw listing in the deck'
    assert '[escapechar=@]' in render(body)


def test_template_settings_that_listings_needs(template):
    """Behaviour the real deck proved necessary, easy to delete by accident.

upquote: 'B' in a C listing came out as typographic quotes.
breaklines: long lines ran off the edge of the slide and were clipped.
T1: upquote's '"' is \\textquotedbl, which OT1 lacks, and the build stopped
at the first string literal (#64).
"""
    assert 'upquote' in template
    assert 'breaklines=true' in template
    assert '\\usepackage[T1]{fontenc}' in without_comments(template)


@pytest.mark.parametrize('name', ['proposition', 'claim', 'conjecture',
                                  'observation', 'remark'])
def test_the_deck_template_defines_what_beamer_does_not(template, name):
    """Guarded, so header-includes defining one first is not an error."""
    code = without_comments(template)
    assert '\\ifcsname %s\\endcsname\\else' % name in code
    assert '\\newtheorem{%s}[theorem]' % name in code


def test_template_loads_xspace(template):
    """A macro in header-includes that wants the space after it kept
(\\newcommand{\\eg}{e.g.\\xspace}) needs the package loaded here, since
header-includes comes last and the deck cannot get in before it."""
    assert '\\usepackage{xspace}' in without_comments(template)


def test_render_deck_math_survives_verbatim(jimbeamer, deck, render):
    """Every maths span in the deck has to come out exactly as written."""
    _, body = jimbeamer.split_frontmatter(deck)
    result = render(body)
    # anything commented out is dropped on purpose, maths included
    visible = re.sub(r'<!--.*?-->', '', body, flags=re.S)
    spans = re.findall(r'(?<!\\)\$(?:[^$\n\\]|\\.)+?(?<!\\)\$', visible)
    assert len(spans) > 10, 'expected the example to be full of maths'
    assert [span for span in spans if span not in result] == []


def test_render_deck_table_survives_verbatim(jimbeamer, deck, render):
    """The tabularx table, '&' and '\\\\' and all."""
    _, body = jimbeamer.split_frontmatter(deck)
    result = render(body)
    table = re.search(r'\\begin\{tabularx\}.*?\\end\{tabularx\}', body, re.S)
    assert table, 'expected a tabularx table in the deck'
    assert table.group(0) in result


def test_render_deck_listings_all_have_a_frame_marked_fragile(jimbeamer, deck,
                                                              render):
    """Every listing has to sit in a frame that beamer will re-read."""
    _, body = jimbeamer.split_frontmatter(deck)
    for frame in render(body).split('\\begin{frame}')[1:]:
        if '\\begin{lstlisting}' in frame:
            assert frame.startswith('[fragile]') or \
                frame.startswith('[fragile,')


###########################################
# build_variables() -- metadata into template substitutions
###########################################

def test_variables_pass_metadata_through(jimbeamer):
    variables = jimbeamer.build_variables({'theme': 'Madrid'}, 'BODY')
    assert variables['theme'] == 'Madrid'
    assert variables['slides'] == 'BODY'


def test_variables_supply_defaults(jimbeamer):
    """Every variable the template may mention has to resolve to something."""
    variables = jimbeamer.build_variables({}, '')
    assert set(jimbeamer.TEMPLATE_DEFAULTS) <= set(variables)

    # These three are computed from the metadata rather than taken from the
    # defaults, and have tests of their own.
    computed = {'titlepage', 'sectionpages', 'toc'}
    for name, value in jimbeamer.TEMPLATE_DEFAULTS.items():
        if name not in computed:
            assert variables[name] == value


def test_variables_ignore_empty_metadata_entries(jimbeamer):
    """'titlegraphic:' with no value must not override a default."""
    variables = jimbeamer.build_variables({'theme': None}, '')
    assert variables['theme'] == jimbeamer.TEMPLATE_DEFAULTS['theme']


@pytest.mark.parametrize('key', ['author', 'institute'])
def test_variables_join_people_with_and(jimbeamer, key):
    variables = jimbeamer.build_variables({key: ['Jane Doe', 'John Smith']}, '')
    assert variables[key] == 'Jane Doe \\and John Smith'


@pytest.mark.parametrize('key', ['author', 'institute'])
def test_variables_accept_a_lone_name(jimbeamer, key):
    variables = jimbeamer.build_variables({key: 'Jane Doe'}, '')
    assert variables[key] == 'Jane Doe'


def test_variables_join_other_lists_with_newlines(jimbeamer):
    variables = jimbeamer.build_variables(
        {'header-includes': ['\\usepackage{listings}', '\\input{macros.tex}']}, '')
    assert variables['headerincludes'] == \
        '\\usepackage{listings}\n\\input{macros.tex}'


def test_variables_alias_hyphenated_keys(jimbeamer):
    """string.Template cannot reach '$header-includes'."""
    variables = jimbeamer.build_variables({'header-includes': 'X'}, '')
    assert variables['headerincludes'] == 'X'
    assert variables['header-includes'] == 'X'


@pytest.mark.parametrize('meta, expected', [
    pytest.param({}, 'dvipsnames', id='bare'),
    pytest.param({'aspectratio': 169}, 'dvipsnames,aspectratio=169',
                 id='aspectratio'),
    pytest.param({'fontsize': '10pt'}, 'dvipsnames,10pt', id='fontsize'),
    pytest.param({'fontsize': '10pt', 'aspectratio': 169},
                 'dvipsnames,10pt,aspectratio=169', id='both'),
    pytest.param({'classoption': ['handout', 'draft']},
                 'dvipsnames,handout,draft', id='extra-options'),
])
def test_variables_build_the_documentclass_options(jimbeamer, meta, expected):
    """One string, so that an absent option cannot leave a stray comma."""
    assert jimbeamer.build_variables(meta, '')['classoptions'] == expected


@pytest.mark.parametrize('written, expected', [
    pytest.param('169', '169', id='beamers-own'),
    pytest.param('16:9', '169', id='colon'),
    pytest.param('16:10', '1610', id='colon-two-digits'),
    pytest.param('4:3', '43', id='colon-4-3'),
    pytest.param('20:13', '2013', id='colon-20-13'),
    pytest.param("'16:9'", '169', id='quoted'),
    pytest.param("'16/9'", '169', id='slash'),
    pytest.param('1.41', '141', id='a4'),
    pytest.param("'1.41:1'", '141', id='a4-as-beamer-writes-it'),
])
def test_aspectratio_is_read_as_it_is_written(jimbeamer, written, expected):
    """Unquoted, 16:9 is YAML 1.1 for 969 -- base 60 -- which beamer took
without a word and made a slide 2902pt wide."""
    meta, _ = jimbeamer.split_frontmatter(
        '---\naspectratio: %s\n---\n' % written)
    assert jimbeamer.build_variables(meta, '')['classoptions'] == \
        'dvipsnames,aspectratio=%s' % expected


@pytest.mark.parametrize('value', [970 + 60, '7:3', 'wide', 1])
def test_an_unknown_aspectratio_is_reported_and_left_out(jimbeamer, capsys,
                                                         value):
    """beamer's default, 4:3, rather than a page of a size nobody asked
for."""
    variables = jimbeamer.build_variables({'aspectratio': value}, '')
    assert variables['classoptions'] == 'dvipsnames'
    err = capsys.readouterr().err
    assert 'aspectratio %s is not one beamer knows' % value in err
    assert '169 (16:9)' in err


def test_aspectratio_from_the_command_line(convert):
    """-V gives the string as typed, which no YAML has read in base 60."""
    result = convert('# S\n', variable={'aspectratio': '16:9'})
    assert '\\documentclass[dvipsnames,aspectratio=169]{beamer}' in result


@pytest.mark.parametrize('title', [
    'A\\\\B', 'A \\\\ B', 'A\\\\[1ex]B', 'A\\\\*B', 'A\\newline B',
    'A\\linebreak B',
])
def test_a_short_title_has_no_line_break(jimbeamer, title):
    """The footline cannot break a line, and beamer ran the words together
there: 'AB'.  The title itself keeps its break."""
    variables = jimbeamer.build_variables({'title': title}, '')
    assert variables['shorttitle'] == 'A B'
    assert variables['title'] == title


def test_an_explicit_short_title_is_kept_as_written(jimbeamer):
    variables = jimbeamer.build_variables(
        {'title': 'A\\\\B', 'short-title': 'A\\\\B'}, '')
    assert variables['shorttitle'] == 'A\\\\B'


def test_a_short_form_of_the_institute_has_no_line_break(jimbeamer):
    variables = jimbeamer.build_variables(
        {'institute': 'Faculty\\\\University'}, '')
    assert variables['shortinstitute'] == 'Faculty University'


@pytest.mark.parametrize('short, long', [
    pytest.param('shorttitle', 'title', id='title'),
    pytest.param('shortauthor', 'author', id='author'),
    pytest.param('shortdate', 'date', id='date'),
])
def test_variables_short_forms_fall_back_to_the_long_ones(jimbeamer, short, long):
    variables = jimbeamer.build_variables({long: 'Long Form'}, '')
    assert variables[short] == 'Long Form'


def test_variables_short_institute_falls_back_to_the_institute(jimbeamer):
    """It appears in the footline beside the author, as it does in pandoc."""
    variables = jimbeamer.build_variables({'institute': 'Example University'}, '')
    assert variables['shortinstitute'] == 'Example University'


def test_variables_short_institute_can_be_given_explicitly(jimbeamer):
    variables = jimbeamer.build_variables(
        {'institute': 'Example University of Technology', 'short-institute': 'EUT'},
        '')
    assert variables['shortinstitute'] == 'EUT'


@pytest.mark.parametrize('short, long, value', [
    pytest.param('shortinstitute', 'institute', 'Example University', id='institute'),
    pytest.param('shorttitle', 'title', 'A Long Title', id='title'),
    pytest.param('shortauthor', 'author', 'Jane Doe', id='author'),
    pytest.param('shortdate', 'date', '3 November 2025', id='date'),
])
def test_variables_an_empty_short_form_is_kept(jimbeamer, short, long, value):
    """'short-institute: ""' is how a deck says "leave the affiliation out
of the footline"; falling back to the long form would do the opposite."""
    key = short.replace('short', 'short-')
    variables = jimbeamer.build_variables({long: value, key: ''}, '')
    assert variables[short] == ''


@pytest.mark.parametrize('key', ['short-institute', 'shortinstitute'])
def test_variables_short_form_spelling(jimbeamer, key):
    """Hyphenated or not, the deck's own value is what counts."""
    variables = jimbeamer.build_variables({'institute': 'Example University', key: ''}, '')
    assert variables['shortinstitute'] == ''


def test_variables_a_valueless_short_form_still_falls_back(jimbeamer):
    """'short-institute:' with nothing after it is YAML None, not an empty
string, and reads as "not given"."""
    variables = jimbeamer.build_variables(
        {'institute': 'Example University', 'short-institute': None}, '')
    assert variables['shortinstitute'] == 'Example University'


def test_convert_empty_short_institute_reaches_the_document(convert):
    result = convert('---\ntitle: T\ninstitute: "Example University"\n'
                     'short-institute: ""\n---\n\n# S\nx\n')
    assert '\\institute[]{Example University}' in result


@pytest.mark.parametrize('key', ['short-title', 'shorttitle'])
def test_variables_explicit_short_form_wins(jimbeamer, key):
    variables = jimbeamer.build_variables({'title': 'Long', key: 'Short'}, '')
    assert variables['shorttitle'] == 'Short'


###########################################
# as_bool() -- metadata flags, which -V can only give us as strings
###########################################

@pytest.mark.parametrize('value, expected', [
    pytest.param(True, True, id='yaml-true'),
    pytest.param(False, False, id='yaml-false'),
    pytest.param('true', True, id='string-true'),
    pytest.param('false', False, id='string-false'),
    pytest.param('no', False, id='no'),
    pytest.param('off', False, id='off'),
    pytest.param('0', False, id='zero'),
    pytest.param('', False, id='empty'),
    pytest.param('  FALSE  ', False, id='case-and-space'),
    pytest.param('yes', True, id='yes'),
    pytest.param('1', True, id='one'),
])
def test_as_bool(jimbeamer, value, expected):
    assert jimbeamer.as_bool(value) is expected


@pytest.mark.parametrize('default', [True, False])
def test_as_bool_default_for_absent(jimbeamer, default):
    assert jimbeamer.as_bool(None, default) is default


###########################################
# The title page
###########################################

TITLEPAGE = '\\frame{\\titlepage}'


def test_titlepage_is_added_when_there_is_a_title(jimbeamer):
    assert jimbeamer.build_variables({'title': 'T'}, '')['titlepage'] == TITLEPAGE


def test_titlepage_is_absent_without_a_title(jimbeamer):
    """Nothing to put on one, so an empty title frame is not produced."""
    assert jimbeamer.build_variables({}, '')['titlepage'] == ''


@pytest.mark.parametrize('value', [False, 'false', 'no', '0'])
def test_titlepage_can_be_switched_off(jimbeamer, value):
    variables = jimbeamer.build_variables({'title': 'T', 'titlepage': value}, '')
    assert variables['titlepage'] == ''


def test_titlepage_can_be_forced_without_a_title(jimbeamer):
    variables = jimbeamer.build_variables({'titlepage': True}, '')
    assert variables['titlepage'] == TITLEPAGE


def test_subtitle_reaches_the_document(convert):
    """A lecture deck puts the lesson in the title and the course here."""
    result = convert('---\ntitle: "How to Give a Talk"\n'
                     'subtitle: "SAV --- Static Analysis"\n---\n\n# S\nx\n')
    assert '\\subtitle{SAV --- Static Analysis}' in result


def test_subtitle_is_empty_when_not_given(convert):
    """Beamer skips an empty subtitle, so the command is emitted anyway
rather than being made conditional."""
    assert '\\subtitle{}' in convert('---\ntitle: T\n---\n\n# S\nx\n')


def test_subtitle_may_hold_latex(convert):
    result = convert('---\ntitle: T\nsubtitle: "Lecture $7$: \\\\emph{x}"\n'
                     '---\n\n# S\nx\n')
    assert '\\subtitle{Lecture $7$: \\emph{x}}' in result


def test_titlepage_reaches_the_document(convert):
    result = convert('---\ntitle: T\nauthor: A\n---\n\n# Slide\n')
    assert TITLEPAGE in result
    assert result.index(TITLEPAGE) < result.index('\\begin{frame}')


def test_titlepage_switched_off_from_the_command_line(convert):
    """-V gives a string, which must not be read as a non-empty truth."""
    result = convert('---\ntitle: T\n---\n\n# Slide\n',
                     variable={'titlepage': 'false'})
    assert TITLEPAGE not in result


def test_titlepage_in_the_deck(jimbeamer, deck, template, opts):
    result = jimbeamer.convert(deck, template, opts())
    assert TITLEPAGE in result


###########################################
# convert() -- the whole pipeline, with the template applied
###########################################

def test_convert_produces_a_complete_document(convert):
    result = convert('# Slide\n')
    assert '\\documentclass' in result
    assert '\\begin{document}' in result
    assert '\\end{document}' in result


def test_convert_metadata_reaches_the_template(convert):
    result = convert('---\naspectratio: 169\ntitle: T\n---\n\n# Slide\n')
    assert 'aspectratio=169' in result


def test_convert_fills_the_slides_placeholder(convert):
    """Whatever render_slides() returns has to land in the document."""
    assert '$slides' not in convert('# Slide\n')


def test_convert_command_line_variables_override_the_metadata(convert):
    result = convert('---\ntitle: FromMetadata\n---\n\n# Slide\n',
                     variable={'title': 'FromCommandLine'})
    assert 'FromCommandLine' in result
    assert 'FromMetadata' not in result


def test_convert_leaves_unknown_placeholders_alone(jimbeamer, opts):
    """safe_substitute(): a variable we cannot fill is not fatal."""
    result = jimbeamer.convert('# Slide\n', 'a $nosuchvariable b $slides', opts())
    assert '$nosuchvariable' in result


def test_shipped_template_is_fully_substituted(jimbeamer, deck, template):
    """No '$name' may reach LaTeX, where it would be read as maths.

Rendered with an empty body on purpose: once the renderer emits real slides
they will contain $maths$, which is not what this test is about.
"""
    meta, _ = jimbeamer.split_frontmatter(deck)
    filled = string.Template(template).safe_substitute(
        jimbeamer.build_variables(meta, ''))
    assert re.findall(r'\$[A-Za-z_]\w*', filled) == []


def test_shipped_template_is_substituted_without_any_metadata(jimbeamer, template):
    """The defaults have to cover a document with no metadata block at all."""
    filled = string.Template(template).safe_substitute(
        jimbeamer.build_variables({}, ''))
    assert re.findall(r'\$[A-Za-z_]\w*', filled) == []


def test_convert_dump_ast_goes_to_stderr_only(convert, capsys):
    result = convert('# Slide\n', dump_ast=True)
    assert 'Heading' in capsys.readouterr().err
    assert 'Heading' not in result


def test_convert_is_quiet_without_dump_ast(convert, capsys):
    convert('# Slide\n')
    assert capsys.readouterr().err == ''


###########################################
# The committed deck, end to end
#
# Assertions read values out of the parsed metadata rather than hard-coding
# strings, so editing the deck does not break the tests.
###########################################

def test_deck_metadata_is_parsed(jimbeamer, deck):
    meta, _ = jimbeamer.split_frontmatter(deck)
    assert isinstance(meta['aspectratio'], int)
    assert '\\usepackage{listings}' in meta['header-includes']


def test_deck_commented_out_metadata_is_dropped(jimbeamer, deck):
    """The deck disables 'lang' with an HTML comment."""
    assert '<!--lang:' in deck
    meta, _ = jimbeamer.split_frontmatter(deck)
    assert 'lang' not in meta


def test_deck_body_lines_keep_their_numbers(jimbeamer, deck):
    _, body = jimbeamer.split_frontmatter(deck)
    original = deck.splitlines()
    assert len(body.splitlines()) == len(original)
    for number, line in enumerate(body.splitlines()):
        if line.strip():
            assert line == original[number], 'line %d moved' % (number + 1)


def test_deck_metadata_is_gone_from_the_body(jimbeamer, deck):
    _, body = jimbeamer.split_frontmatter(deck)
    assert 'header-includes' not in body


def test_deck_converts_to_a_document(jimbeamer, deck, template, opts):
    meta, _ = jimbeamer.split_frontmatter(deck)
    result = jimbeamer.convert(deck, template, opts())
    assert '\\documentclass' in result
    assert str(meta['aspectratio']) in result
    assert meta['title'] in result


###########################################
# Does the output actually compile?
#
# The unit tests above check what we emit; only LaTeX can say whether it is
# valid. Skipped where pdflatex is not installed, so the suite still needs
# nothing but the standard library.
###########################################

pdflatex_needed = pytest.mark.skipif(shutil.which('pdflatex') is None,
                                     reason='pdflatex is not installed')

def png_bytes(size=8):
    """A valid PNG, so that a figure has something real to include."""
    def chunk(kind, data):
        body = kind + data
        return (struct.pack('>I', len(data)) + body
                + struct.pack('>I', zlib.crc32(body)))

    header = struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)
    rows = b''.join(b'\x00' + bytes([200, 120, 60]) * size
                    for _ in range(size))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(rows))
            + chunk(b'IEND', b''))


def compile_latex(directory, text, script):
    """Run jimbeamer on `text' and pdflatex on the result."""
    (directory / 'f.png').write_bytes(png_bytes())
    source = directory / 'deck.md'
    source.write_text(text, encoding='utf-8')
    done = run(script, str(source), '-o', str(directory / 'deck.tex'))
    assert done.returncode == 0, done.stderr

    done = subprocess.run(
        ['pdflatex', '-interaction=nonstopmode', 'deck.tex'],
        cwd=directory, capture_output=True, encoding='utf-8', errors='replace')
    log = (directory / 'deck.log').read_text(encoding='utf-8', errors='replace')
    return done, log


@pdflatex_needed
def test_compiles_everything_we_emit(tmp_path, script):
    """One document exercising every construct the renderer knows."""
    document = doc("""
        ---
        title: "Compile test"
        author: "Jane Doe"
        theme: "Madrid"
        aspectratio: 169
        header-includes: |
          \\providecommand{\\hlbl}[1]{\\textbf{#1}}
        ---

        # Lists and text
        * **bold**, *emphasis*, `a_b` and \\hlbl{a macro}
        * maths: $pc_1 \\land pc_2$ and $\\mathbb{T}$
        \\pausex
        * a~non-breaking space
        * ~~struck out~~, ~~**bold** $x$ and Fig.~1~~
        * a footnote[^1], again[^1], and one of two paragraphs[^2]

        [^1]: With $x^2$ and **bold**.
        [^2]: The first paragraph.

            The second, which beamer would refuse after a blank line.

        # A listing {.fragile}
        ```C
        if (input[i] == 'B') { ++counter; }
        ```

        # Columns
        @columns
        @column 0.4
        * left
        @column 0.6
        \\begin{tabular}{|c|c|}
          \\hline
          $a$ & $b$ \\\\
          \\hline
        \\end{tabular}
        @end columns

        # Environments
        @theorem Pumping lemma
        For every **regular** language $L$ ...
        @end

        @block Results **so far**
        Fine.
        @end

        # A figure
        ![A **captioned** figure](f.png){width=0.4}

        # Display maths
        $$ x = y $$

        # Pipe tables
        | Tool   | Kind          | Paths |
        |:-------|:-------------:|------:|
        | KLEE   | symbolic & co |  1024 |
        | `angr` | $\\|x\\|$       |    17 |

        | Long | Text |
        |------|------|
        | A cell long enough that the row is wider than seventy-two characters | x |
    """)
    done, log = compile_latex(tmp_path, document, script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
def test_the_deck_compiles(tmp_path, script, deck, deck_path):
    """The example presentation, end to end."""
    done, log = compile_latex(tmp_path, deck, script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()
    assert re.search(r'Output written .* \((\d+) pages', log)


@pdflatex_needed
@pytest.mark.parametrize('documentclass', ['article', 'book'])
def test_a_document_compiles(tmp_path, script, documentclass):
    """Everything a deck may hold that a document can mean too, defined in
the article template's own terms: columns, theorems and a proof, blocks
with and without a title, a note, listings inside a box and a column, a
footnote, a link to a label."""
    done, log = compile_latex(tmp_path, doc("""
        ---
        documentclass: %s
        title: Notes
        subtitle: On *things*
        author: [Someone, Someone Else]
        institute: [A University, Another]
        date: 3 December 2026
        geometry: [a4paper, margin=2cm]
        lang: en-GB
        toc: true
        ---

        @abstract
        An *abstract*, in the body.
        @end abstract

        # Introduction {#intro}

        Text[^n], ==highlighted==, =+=good==, ~~struck~~, $x^2$, and
        [a link back](#intro).

        [^n]: A footnote.

        ## Details {.unnumbered}

        @theorem Soundness
        Every path is feasible.
        @end

        @proof
        By induction.
        @end

        @definition
        A *path* is a sequence.
        @end

        @lemma
        @remark
        @corollary
        @proposition
        @claim
        @fact
        @observation
        @conjecture
        @example
        Nested.
        @end lemma

        @block Results
        A titled block.
        @end

        @block
        An untitled one.
        @end

        @alertblock Careful
        @exampleblock
        ```C
        if (x > 0) { y = 1; }
        ```
        @end alertblock

        @note mind the gap
        A note.
        @end

        @block Columns in a box, which paracol cannot take
        @columns
        @column 0.5
        minipage
        @column 0.5
        minipage too
        @end columns
        @end block

        @columns
        @column 0.5
        * left[^n]
        @column 50%%
        * right

        ```C
        if (x > 0) { y = 1; }
        ```
        @end columns

        | Tool | Paths |
        |:-----|------:|
        | KLEE |  1024 |

        ![A figure](f.png){width=0.3}
    """ % documentclass), script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
@pytest.mark.parametrize('documentclass', ['beamer', 'article'])
def test_maths_directives_compile(tmp_path, script, documentclass):
    """Every one of them failed: a blank line before '\\end' in all, a lost
row break in '@align', and no amsmath in an article at all (#62)."""
    done, log = compile_latex(tmp_path, doc("""
        ---
        documentclass: %s
        ---

        # Maths

        @equation
        x = 1
        @end

        @align*
        a_1 &= b_2 \\\\
        e &= f
        @end

        @gather
        g = h
        @end gather

        @alignat{2}
        a &= b & c &= d
        @end

        \\begin{multline*}
        p \\\\ q
        \\end{multline*}
    """ % documentclass), script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
@pytest.mark.parametrize('documentclass', ['beamer', 'article'])
def test_a_double_quote_in_a_listing_compiles(tmp_path, script,
                                              documentclass):
    """upquote sets it as \\textquotedbl, which OT1 lacks: 'Command
\\textquotedbl unavailable in encoding OT1', in a deck only (#64)."""
    done, log = compile_latex(tmp_path, doc("""
        ---
        documentclass: %s
        ---

        # X {.fragile}

        ```C
        puts("hi");
        ```

        ```python
        print("a \\"quoted\\" word", 'and a single')
        ```
    """ % documentclass), script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
@pytest.mark.parametrize('documentclass', ['beamer', 'article'])
def test_every_theorem_like_directive_compiles(tmp_path, script, jimbeamer,
                                               documentclass):
    """Every name '@name [title]' accepts has to be defined in both: beamer
predefines only some, and '@proposition' stopped a deck with 'Environment
proposition undefined' (#65)."""
    body = '\n\n'.join('@%s Title\n%s text\n@end' % (name, name)
                       for name in sorted(jimbeamer.BRACKET_TITLE_DIRECTIVES))
    done, log = compile_latex(tmp_path, '---\ndocumentclass: %s\n---\n\n'
                              '# Theorems\n\n%s\n' % (documentclass, body),
                              script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
def test_a_deck_may_still_define_a_theorem_like_of_its_own(tmp_path,
                                                            script):
    """What a deck had to write until #65 must not now be 'already
defined': the template defines only what is still undefined."""
    done, log = compile_latex(tmp_path, doc("""
        ---
        header-includes: |
          \\newtheorem{remark}{Note}
          \\newtheorem{proposition}{Prop}
        ---

        # Theorems

        @remark
        r
        @end

        @proposition
        p
        @end
    """), script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)


@pdflatex_needed
def test_a_long_column_breaks_across_pages(tmp_path, script):
    """The reason for paracol: a minipage longer than what is left of the
page overflows it, where paracol's column carries on over the next."""
    paragraph = 'A sentence that fills a column of a page. ' * 6
    long = '\n\n'.join([paragraph] * 40)
    done, log = compile_latex(tmp_path, doc("""
        ---
        documentclass: article
        ---

        # Columns

        @columns
        @column 0.5
        %s
        @column 0.5
        short
        @end columns
    """) % long, script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert 'Overfull \\vbox' not in log
    pages = int(re.search(r'Output written .* \((\d+) pages', log).group(1))
    assert pages >= 3


def tex_has(*names):
    """tex_has(str...) -> bool: whether kpsewhich finds every file."""
    if shutil.which('kpsewhich') is None:
        return False
    done = subprocess.run(['kpsewhich'] + list(names), capture_output=True,
                          encoding='utf-8')
    return len(done.stdout.split()) == len(names)


@pdflatex_needed
@pytest.mark.parametrize('lang, files', [
    pytest.param('en', ['english.ldf'], id='english'),
    pytest.param('cs', ['czech.ldf', 'tikz.sty'], id='czech-and-tikz'),
])
def test_a_deck_with_a_lang_compiles(tmp_path, script, lang, files):
    """Czech makes '-' active, and a negative length in a frame's TikZ
picture fails the build unless the deck disarms it; English has no
such shorthand, and disarming it must cost nothing."""
    if not tex_has(*files):
        pytest.skip('needs %s' % ', '.join(files))
    done, log = compile_latex(tmp_path, doc("""
        ---
        lang: %s
        header-includes: \\usepackage{tikz}
        ---

        # Slide

        * a bullet -- with a dash

        \\begin{tikzpicture}
        \\node[xshift=-6mm] {x};
        \\end{tikzpicture}
    """ % lang), script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
def test_footnotes_compile_and_number(tmp_path, script):
    """Read back off the page: the second reference shows the first
one's number, not the 0 a lost label gives, and both paragraphs of a
definition survive."""
    done, log = compile_latex(tmp_path, doc("""
        # S
        One[^a], two[^b], one again[^a].

        @columns
        @column 0.5
        In a column[^c].
        @end columns

        [^a]: First note.

            Its second paragraph.
        [^b]: Second note.
        [^c]: From the column.
    """), script)
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    subprocess.run(['pdflatex', '-interaction=nonstopmode', 'deck.tex'],
                   cwd=tmp_path, capture_output=True)    # for the labels
    if shutil.which('pdftotext') is None:
        return
    text = ' '.join(subprocess.run(
        ['pdftotext', 'deck.pdf', '-'], cwd=tmp_path, capture_output=True,
        encoding='utf-8').stdout.split())
    text = re.sub(r' (?=[,.])', '', text)   # pdftotext spaces superscripts
    assert 'One1, two2, one again1.' in text
    assert 'In a column3.' in text      # numbered, not lettered
    assert 'First note. Its second paragraph.' in text


@pdflatex_needed
def test_the_deck_compiles_without_ulem(tmp_path, script, template):
    """The fallbacks, built as a lean installation would build them.  Both
used to sit inside the \\IfFileExists, where '#1' is an illegal parameter
number, so the build failed on exactly the installations they were for --
and nothing here had ever compiled that branch.  The '\\sout' one also
drew its line on a line of its own when it began a paragraph; reading the
text back is what would show that."""
    lean = template.replace('\\IfFileExists{ulem.sty}',
                            '\\IfFileExists{no-such-ulem.sty}')
    assert lean != template
    (tmp_path / 'lean.tpl').write_text(lean, encoding='utf-8')
    (tmp_path / 'deck.md').write_text(
        '---\ntitle: T\n---\n\n# S ~~old~~\n\n~~**bold** $x_1$~~ and '
        '~~Fig.~1~~, [a link](https://example.org)\n', encoding='utf-8')
    done = run(script, str(tmp_path / 'deck.md'), '-t',
               str(tmp_path / 'lean.tpl'), '-o', str(tmp_path / 'deck.tex'))
    assert done.returncode == 0, done.stderr
    subprocess.run(['pdflatex', '-interaction=nonstopmode', 'deck.tex'],
                   cwd=tmp_path, capture_output=True)
    log = (tmp_path / 'deck.log').read_text(encoding='utf-8',
                                             errors='replace')
    errors = [line for line in log.splitlines() if line.startswith('!')]
    assert errors == [], '\n'.join(errors)
    assert 'ulem.sty' not in log
    if shutil.which('pdftotext') is None:     # poppler-utils; CI lacks it
        return
    done = subprocess.run(['pdftotext', '-layout', 'deck.pdf', '-'],
                          cwd=tmp_path, capture_output=True, encoding='utf-8')
    if done.returncode == 0:
        assert 'bold x1 and Fig. 1' in ' '.join(done.stdout.split())


###########################################
# The script as a command: shebang, wiring, exit codes
###########################################

def run(script, *argv, stdin=None):
    """Run the command.  UTF-8 explicitly, so that the non-ASCII test
    exercises the converter rather than the locale of whoever runs pytest.

    PYTHONPATH is the checkout, so that it is this tree being tested and not
    whatever happens to be installed.
    """
    environment = dict(os.environ)
    environment['PYTHONPATH'] = (conftest.ROOT + os.pathsep
                                 + environment.get('PYTHONPATH', ''))
    return subprocess.run(list(script) + list(argv), input=stdin,
                          capture_output=True, encoding='utf-8',
                          env=environment)


def test_the_package_has_a_command_to_install(jimbeamer):
    """pip installs 'jimbeamer' as a console script pointing here, so the
    entry point in pyproject.toml has to keep finding it."""
    import jimbeamer as package

    assert callable(package.main)


def test_cli_version(script, jimbeamer):
    done = run(script, '--version')
    assert done.returncode == 0
    assert jimbeamer.VERSION in done.stdout


def test_cli_help_lists_the_options(script):
    done = run(script, '--help')
    assert done.returncode == 0
    for option in ('--output', '--template', '--variable', '--slide-level',
                   '--dump-ast', '--escapechar', '--pdf'):
        assert option in done.stdout


def test_cli_converts_the_deck(script, deck_path):
    done = run(script, deck_path)
    assert done.returncode == 0, done.stderr
    assert '\\begin{document}' in done.stdout
    assert done.stderr == ''


def test_cli_reads_stdin(script):
    done = run(script, stdin='---\ntitle: T\n---\n\n# Slide\n')
    assert done.returncode == 0, done.stderr
    assert '\\documentclass' in done.stdout


def test_cli_writes_to_a_file(script, deck_path, tmp_path):
    out = tmp_path / 'out.tex'
    done = run(script, deck_path, '-o', str(out))
    assert done.returncode == 0, done.stderr
    assert done.stdout == ''
    assert '\\end{document}' in out.read_text(encoding='utf-8')


def test_cli_dump_ast_keeps_stdout_clean(script, deck_path):
    done = run(script, '-d', deck_path)
    assert done.returncode == 0, done.stderr
    assert 'Heading' in done.stderr
    assert '\\documentclass' in done.stdout


def test_cli_explicit_dash_reads_stdin(script):
    done = run(script, '-', stdin='# Slide\n')
    assert done.returncode == 0, done.stderr
    assert '\\documentclass' in done.stdout


def test_cli_unwritable_output_is_an_error(script, deck_path, tmp_path):
    done = run(script, deck_path, '-o', str(tmp_path / 'no' / 'such' / 'o.tex'))
    assert done.returncode == 2
    assert 'cannot open' in done.stderr


@pytest.mark.parametrize('source', ['stdin', 'file'])
def test_cli_handles_non_ascii(script, tmp_path, source):
    """UTF-8 whatever the locale says; FileType used the locale encoding."""
    text = '---\ntitle: "Naïve café"\n---\n\n# Résumé\n'
    if source == 'stdin':
        done = run(script, stdin=text)
    else:
        deck = tmp_path / 'deck.md'
        deck.write_text(text, encoding='utf-8')
        done = run(script, str(deck))
    assert done.returncode == 0, done.stderr
    assert 'Naïve café' in done.stdout


@pytest.mark.parametrize('source', ['stdin', 'file'])
def test_cli_handles_crlf(script, tmp_path, source):
    """Where the carriage returns actually come from, and the evidence for
normalize_newlines(): a named file is opened in text mode and loses them
on the way in, while a pipe keeps every one -- stdin is reconfigured
rather than opened, and the standard streams are created with
newline='\\n' rather than universal newlines.  Both have to arrive as the
same deck, and the pipe did not: '@preamble\\r' matched nothing, so the
preamble block stayed in the slide as '\\begin{preamble}'."""
    text = ('---\ntitle: T\n---\n\n# S\n\n@preamble\n'
            '\\usepackage{yourpackage}\n@end preamble\n\n'
            '```C\nint x;\n```\n\nafter the listing\n').replace('\n', '\r\n')
    if source == 'stdin':
        done = run(script, stdin=text)
    else:
        deck = tmp_path / 'deck.md'
        deck.write_bytes(text.encode('utf-8'))
        done = run(script, str(deck))
    assert done.returncode == 0, done.stderr
    preamble, _, body = done.stdout.partition('\\begin{document}')
    assert '\\usepackage{yourpackage}' in preamble
    assert '\\begin{preamble}' not in body
    assert '\\begin{lstlisting}[language={C}]\nint x;\n\\end{lstlisting}' in body


@pytest.mark.parametrize('source', ['stdin', 'file'])
def test_cli_drops_a_leading_byte_order_mark(script, tmp_path, source):
    """The mark reaches the converter through both doors -- a file is opened
as 'utf-8', which keeps it, and stdin is reconfigured rather than opened --
so this is what says that taking it off in convert() covers the two of
them.  Without it the deck's own markup is typeset as prose."""
    text = '\ufeff~~~\na\n~~~\n'
    if source == 'stdin':
        done = run(script, stdin=text)
    else:
        deck = tmp_path / 'deck.md'
        deck.write_text(text, encoding='utf-8')
        done = run(script, str(deck))
    assert done.returncode == 0, done.stderr
    assert '\\begin{lstlisting}\na\n' in done.stdout
    # the second fence opens a listing of its own when the first one did
    # not, so the listing alone proves nothing: what says the mark is gone
    # is that no fence line survived as text.
    assert '~~~' not in without_comments(done.stdout)
    assert '\ufeff' not in without_comments(done.stdout)


###########################################
# --pdf
###########################################

class FakeRun:
    """Stands in for subprocess.run, recording the commands asked for."""

    def __init__(self, returncode=0):
        self.commands = []
        self.returncode = returncode

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        return subprocess.CompletedProcess(command, self.returncode)


def test_latex_prefers_latexmk(jimbeamer, monkeypatch, tmp_path):
    """latexmk works out for itself how many passes are needed."""
    monkeypatch.setattr(jimbeamer.shutil, 'which',
                        lambda name: '/bin/' + name if name == 'latexmk' else None)
    fake = FakeRun()
    monkeypatch.setattr(jimbeamer.subprocess, 'run', fake)
    assert jimbeamer.run_latex(str(tmp_path / 'deck.tex')) == 0
    assert len(fake.commands) == 1
    assert fake.commands[0][0] == 'latexmk'


def test_latex_falls_back_to_two_pdflatex_passes(jimbeamer, monkeypatch,
                                                 tmp_path):
    """beamer needs a second pass before its counters settle."""
    monkeypatch.setattr(jimbeamer.shutil, 'which',
                        lambda name: '/bin/' + name if name == 'pdflatex' else None)
    fake = FakeRun()
    monkeypatch.setattr(jimbeamer.subprocess, 'run', fake)
    assert jimbeamer.run_latex(str(tmp_path / 'deck.tex')) == 0
    assert [c[0] for c in fake.commands] == ['pdflatex', 'pdflatex']


def test_latex_without_an_engine_is_reported(jimbeamer, monkeypatch, capsys,
                                             tmp_path):
    monkeypatch.setattr(jimbeamer.shutil, 'which', lambda name: None)
    assert jimbeamer.run_latex(str(tmp_path / 'deck.tex')) == 1
    assert 'neither latexmk nor pdflatex' in capsys.readouterr().err


def test_latex_stops_at_the_first_failing_pass(jimbeamer, monkeypatch, tmp_path):
    monkeypatch.setattr(jimbeamer.shutil, 'which',
                        lambda name: '/bin/' + name if name == 'pdflatex' else None)
    fake = FakeRun(returncode=1)
    monkeypatch.setattr(jimbeamer.subprocess, 'run', fake)
    assert jimbeamer.run_latex(str(tmp_path / 'deck.tex')) == 1
    assert len(fake.commands) == 1, 'should not run again after a failure'


def test_pdf_needs_somewhere_to_write(script):
    """A PDF cannot be made out of stdout."""
    done = run(script, '--pdf', stdin='# S\n')
    assert done.returncode == 2
    assert '--pdf needs -o FILE' in done.stderr


def test_pdf_derives_the_output_name_from_the_input(jimbeamer, tmp_path,
                                                    monkeypatch):
    source = tmp_path / 'talk.md'
    source.write_text('# S\n', encoding='utf-8')
    args = jimbeamer.parse_args(['--pdf', str(source)])
    args.template.close()
    jimbeamer.discard_output(args)
    # not args.output.name: the handle is the temporary file it is written to
    assert args.output_path == str(tmp_path / 'talk.tex')


def test_pdf_keeps_an_explicit_output_name(jimbeamer, tmp_path):
    source = tmp_path / 'talk.md'
    source.write_text('# S\n', encoding='utf-8')
    args = jimbeamer.parse_args(['--pdf', str(source), '-o',
                                str(tmp_path / 'other.tex')])
    args.template.close()
    jimbeamer.discard_output(args)
    assert args.output_path == str(tmp_path / 'other.tex')


@pdflatex_needed
def test_pdf_builds_a_pdf_in_one_command(script, tmp_path):
    (tmp_path / 'f.png').write_bytes(png_bytes())
    source = tmp_path / 'deck.md'
    source.write_text(doc("""
        ---
        title: "One command"
        aspectratio: 169
        ---

        # A slide
        * text and $x_1$

        # A listing
        ```C
        int main(void) { return 0; }
        ```
    """), encoding='utf-8')
    done = run(script, '--pdf', str(source))
    assert done.returncode == 0, done.stderr
    assert (tmp_path / 'deck.tex').exists()
    assert (tmp_path / 'deck.pdf').exists()


@pdflatex_needed
def test_pdf_reports_latex_errors_and_fails(script, tmp_path):
    source = tmp_path / 'bad.md'
    source.write_text(doc("""
        ---
        title: T
        header-includes: |
          \\usepackage{nosuchpackageexists}
        ---

        # S
        text
    """), encoding='utf-8')
    done = run(script, '--pdf', str(source))
    assert done.returncode != 0
    assert 'nosuchpackageexists' in done.stderr
    assert 'bad.log' in done.stderr


def test_a_failed_conversion_leaves_the_previous_output_alone(script,
                                                              tmp_path):
    """The output used to be opened -- and so truncated -- in parse_args,
before a byte of the input was read, so a document that failed to convert
replaced the previous .tex with an empty one."""
    source = tmp_path / 'deck.md'
    source.write_text('---\ntitle: [unclosed\n---\n\n# S\n', encoding='utf-8')
    out = tmp_path / 'deck.tex'
    out.write_text('PREVIOUS\n', encoding='utf-8')
    done = run(script, str(source), '-o', str(out))
    assert done.returncode == 1
    assert out.read_text(encoding='utf-8') == 'PREVIOUS\n'


def test_a_failed_conversion_leaves_no_output_and_no_litter(script, tmp_path):
    """And when there was no previous file, it does not create one -- nor
leave the temporary file it wrote to behind."""
    source = tmp_path / 'deck.md'
    source.write_text('---\ntitle: [unclosed\n---\n\n# S\n', encoding='utf-8')
    done = run(script, str(source), '-o', str(tmp_path / 'deck.tex'))
    assert done.returncode == 1
    assert not (tmp_path / 'deck.tex').exists()
    assert sorted(f.name for f in tmp_path.iterdir()) == ['deck.md']


def test_the_output_keeps_the_mode_of_the_file_it_replaces(script, tmp_path):
    """A temporary file is created 0600; replacing a 0644 .tex with one would
be a quiet regression."""
    source = tmp_path / 'deck.md'
    source.write_text('# S\n', encoding='utf-8')
    out = tmp_path / 'deck.tex'
    out.write_text('old\n', encoding='utf-8')
    out.chmod(0o640)
    done = run(script, str(source), '-o', str(out))
    assert done.returncode == 0, done.stderr
    assert stat.S_IMODE(out.stat().st_mode) == 0o640


def test_a_new_output_is_readable(script, tmp_path):
    """And a file that did not exist gets what a plain open() would have
given it, not 0600."""
    source = tmp_path / 'deck.md'
    source.write_text('# S\n', encoding='utf-8')
    out = tmp_path / 'deck.tex'
    done = run(script, str(source), '-o', str(out))
    assert done.returncode == 0, done.stderr
    assert stat.S_IMODE(out.stat().st_mode) & 0o044


def test_pdf_refuses_to_write_over_its_own_input(script, tmp_path):
    """'jimbeamer --pdf deck.tex' used to destroy deck.tex: the output name is
the input with its extension replaced, and opening the output truncates it
before a byte of the input is read."""
    source = tmp_path / 'deck.tex'
    source.write_text('PRECIOUS\n', encoding='utf-8')
    done = run(script, '--pdf', str(source))
    assert done.returncode == 2
    assert 'is the input file' in done.stderr
    assert source.read_text(encoding='utf-8') == 'PRECIOUS\n'


def test_output_refuses_to_write_over_its_own_input(script, tmp_path):
    """The same guard without --pdf, where -o names the input."""
    source = tmp_path / 'deck.md'
    source.write_text('# S\n', encoding='utf-8')
    done = run(script, str(source), '-o', str(source))
    assert done.returncode == 2
    assert 'is the input file' in done.stderr
    assert source.read_text(encoding='utf-8') == '# S\n'


def test_output_may_be_a_different_file(script, tmp_path):
    """The guard must not fire on ordinary use."""
    source = tmp_path / 'deck.md'
    source.write_text('# S\n', encoding='utf-8')
    done = run(script, str(source), '-o', str(tmp_path / 'deck.tex'))
    assert done.returncode == 0, done.stderr
    assert (tmp_path / 'deck.tex').exists()


def test_file_line_errors_are_reported(jimbeamer, tmp_path, capsys):
    """run_latex() passes -file-line-error, so an error with a line to blame
is rewritten as './deck.tex:150: ...' and does not start with '!'.  Matching
only '!' is how an undefined macro used to produce no message at all."""
    log = tmp_path / 'deck.log'
    log.write_text(doc("""
        This is pdfTeX, Version 3.141592653
        (./deck.tex
        LaTeX2e <2024-11-01>
        ./deck.tex:150: Undefined control sequence.
        l.150 \\nosuchmacro
        ! LaTeX Error: File `nope.sty' not found.
        (/usr/share/texlive/texmf-dist/tex/latex/base/size11.clo)
        Package hyperref Info: Option `colorlinks' set `true' on input line 12.
    """), encoding='utf-8')
    jimbeamer.report_latex_errors(str(log))
    err = capsys.readouterr().err
    assert './deck.tex:150: Undefined control sequence.' in err
    assert "! LaTeX Error: File `nope.sty' not found." in err
    # ordinary chatter must not be mistaken for an error
    assert 'size11.clo' not in err
    assert 'hyperref Info' not in err


@pytest.mark.parametrize('argv, code', [
    pytest.param(['-V', 'oops'], 2, id='malformed-variable'),
    pytest.param(['/no/such/deck.md'], 2, id='missing-input'),
    pytest.param(['-t', '/no/such/template.tpl'], 2, id='missing-template'),
])
def test_cli_bad_usage_exits_with_2(script, argv, code):
    assert run(script, *argv).returncode == code
