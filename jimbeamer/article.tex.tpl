%% The template for a document rather than a deck: what jimbeamer uses when
%% the metadata says 'documentclass: article' (or report, or book, or any
%% class other than beamer).  The beamer one is beamer.tex.tpl beside this.
%%
%% The body is the same LaTeX a deck's would be, apart from the headings,
%% which are \section and its kin rather than frames.  So the macros the
%% renderer emits are defined here exactly as they are there -- a test
%% holds the two templates to that.  Beamer itself is not loaded, not even
%% as beamerarticle: a document is an article and nothing else, and what
%% only a slide means -- \pause, \only, an overlay, \alert -- is an error
%% the converter reports before LaTeX sees it.  What a deck has that an
%% article can use as well is defined below in an article's terms:
%% @theorem and kin by amsthm, @block and @note as boxes, @columns by
%% paracol, or as minipages side by side where paracol cannot go.

\documentclass[$classoptions]{$documentclass}

%% dvipsnames for \hlorg, which wants 'Orange'.  Before tcolorbox, which
%% loads xcolor without it, and asking afterwards is an option clash.
\usepackage[dvipsnames]{xcolor}
%% amsmath for align and kin, '@align*' as much as \begin{align*}; beamer
%% loads it itself.  Before amsthm, as amsthm asks.
\usepackage{amsmath}
\usepackage{amsthm}
\usepackage{hyperref}
%% A link is coloured and marked by the renderer, as on a slide; hyperref's
%% own boxes around it would be a second marking, and a red one.
\hypersetup{hidelinks}

\usepackage{$fontfamily}          % metadata: fontfamily
\usepackage[T1]{fontenc}
%% metadata: lang, as babel's language; geometry, as the page's margins
$babel
$geometry
\usepackage{graphicx}
%% A pipe table is a tabular ruled the booktabs way, or a tabularx when its
%% text has to wrap.
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage{xspace}

%% \uline marks a link and \sout is what ~~this~~ becomes; ulem breaks
%% both across a line.  Guarded as in beamer.tex.tpl, and the fallbacks
%% sit outside the \IfFileExists for the reason given there.
\IfFileExists{ulem.sty}{\usepackage[normalem]{ulem}}{}
\providecommand{\uline}[1]{\underline{#1}}
\providecommand{\sout}[1]{%
  \leavevmode\setbox0\hbox{#1}\rlap{\rule[0.5ex]{\wd0}{0.4pt}}\box0}

%% How a link is marked, besides its colour.  metadata: linkstyle
$linkstyle

\usepackage{listings}
\IfFileExists{upquote.sty}{\usepackage{upquote}}{}
$minted
\lstset{
  basicstyle=\ttfamily\small,
  columns=fullflexible,
  keepspaces=true,
  showstringspaces=false,
  upquote=true,
  breaklines=true,
  breakatwhitespace=false,
}

\newcommand{\ol}[1]{\textcolor{blue}{\ifmmode \text{[OL: #1]}\else [OL: #1] \fi}}

\providecommand{\tightlist}{%
  \setlength{\itemsep}{0pt}\setlength{\parskip}{0pt}}

\newcommand{\hlbl}[1]{\textcolor{blue}{#1}}
\newcommand{\hlgr}[1]{\textcolor{olive!50!green}{#1}}
\newcommand{\hlrd}[1]{\textcolor{red}{#1}}
\newcommand{\hlorg}[1]{\textcolor{Orange}{#1}}
\newcommand{\hlgrey}[1]{\textcolor{black!50}{#1}}
\newcommand{\hldgr}[1]{\textcolor{olive!20!green}{#1}}
\newcommand{\hlvio}[1]{\textcolor[rgb]{0.7,0,0.35}{#1}}
%% The sizes a highlight grows by from its third level, '=+++=x==' on.
%% Macros taking the text, so the size ends with it.
\newcommand{\hllarge}[1]{{\large #1}}
\newcommand{\hlLarge}[1]{{\Large #1}}
\newcommand{\hlLARGE}[1]{{\LARGE #1}}
\newcommand{\hlhuge}[1]{{\huge #1}}
\newcommand{\hlHuge}[1]{{\Huge #1}}

%% The theorem-likes a deck may open with '@theorem [title]', which beamer
%% predefines and an article does not.  One counter for all of them.
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}[theorem]{Lemma}
\newtheorem{corollary}[theorem]{Corollary}
\newtheorem{proposition}[theorem]{Proposition}
\newtheorem{claim}[theorem]{Claim}
\newtheorem{fact}[theorem]{Fact}
\newtheorem{conjecture}[theorem]{Conjecture}
\newtheorem{observation}[theorem]{Observation}
\theoremstyle{definition}
\newtheorem{definition}[theorem]{Definition}
\newtheorem{example}[theorem]{Example}
\theoremstyle{remark}
\newtheorem{remark}[theorem]{Remark}

%% @block, @alertblock and @exampleblock, as boxes in the colours beamer's
%% default theme gives them; the title bar only when there is a title.
%% '@note' is a box as well -- on paper there is no second screen for it.
\usepackage{tcolorbox}
\tcbset{jbbox/.style={colback=white, fonttitle=\bfseries,
                      before skip=1ex, after skip=1ex}}
\newtcolorbox{block}[1]{jbbox, colframe=blue!50!black,
                        IfBlankF={#1}{title={#1}}}
\newtcolorbox{alertblock}[1]{jbbox, colframe=red!60!black,
                             IfBlankF={#1}{title={#1}}}
\newtcolorbox{exampleblock}[1]{jbbox, colframe=green!40!black,
                               IfBlankF={#1}{title={#1}}}
\newtcolorbox{note}{jbbox, colframe=black!40, coltitle=black,
                    colbacktitle=black!10, title={Note}}

%% @columns is paracol's, whose columns break across a page: the converter
%% writes \columnratio and \begin{paracol} itself.  Where paracol cannot
%% go -- inside a box, a block or another column, or for a width such as
%% '4cm' that is no fraction of the line -- it writes beamer's environments
%% instead, and these define them: minipages side by side, each half an em
%% narrower than it says so that the widths a slide sums to \textwidth
%% leave a gap between them, the room beamer finds in the slide's margins.
%% The option -- '[T]' and kin -- is accepted and ignored: every column is
%% top-aligned.  Such a column cannot break across a page.
\usepackage{paracol}
\newenvironment{columns}[1][]
  {\par\medskip\noindent\hbox to\textwidth\bgroup\ignorespaces}
  {\unskip\egroup\par\medskip}
\newenvironment{column}[1]
  {\begin{minipage}[t]{\dimexpr#1-0.5em\relax}}
  {\end{minipage}\hfill\ignorespacesafterend}

%% metadata: header-includes, and anything written under '@preamble'
$headerincludes

%% \maketitle has room for a title, the authors and a date; the subtitle
%% joins the title and the institutes the date, worked out in Python, since
%% string.Template cannot leave out a line that has nothing on it.
\title{$maketitletitle}
\author{$author}
\date{$maketitledate}

\begin{document}

%% \maketitle when there is a title; metadata: titlepage, toc.  The
%% abstract is what '@abstract' in the body held.
$titlepage
$abstract
$toc

$body

\end{document}
