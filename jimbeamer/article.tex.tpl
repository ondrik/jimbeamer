%% The template for a document rather than a deck: what jimbeamer uses when
%% the metadata says 'documentclass: article' (or report, or book, or any
%% class other than beamer).  The beamer one is beamer.tex.tpl beside this.
%%
%% The body is the same LaTeX a deck's would be, apart from the headings,
%% which are \section and its kin rather than frames.  So the macros the
%% renderer emits are defined here exactly as they are there -- a test
%% holds the two templates to that -- and beamerarticle supplies the rest:
%% @columns, @block, @theorem, \alert and \pause written in a deck keep
%% working in a document, which is what that package is for.

\documentclass[$classoptions]{$documentclass}

%% Before beamerarticle, which loads xcolor without dvipsnames: \hlorg
%% wants 'Orange', and asking afterwards is an option clash.
\usepackage[dvipsnames]{xcolor}
\usepackage{beamerarticle}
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

%% A deck's \pausex means nothing on paper; beamerarticle already makes
%% \pause do nothing, and this follows it.
\newcommand{\xpause}[0]{\pause}
\newcommand{\pausex}[0]{\xpause}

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
