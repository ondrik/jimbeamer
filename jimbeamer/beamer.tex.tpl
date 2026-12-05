%% Beamer template for jimbeamer.
%%
%% The variables below are filled in from the YAML metadata block at the top
%% of the Markdown source, or from -V.  string.Template has no
%% conditionals, so build_variables() guarantees every variable below has a
%% value, falling back to a sane default when the metadata is silent.

\documentclass[$classoptions]{beamer}

\mode<presentation>
{
    % metadata: theme, colortheme, fonttheme
    % themes worth a try: Boadilla, CambridgeUS, Madrid
    % colour themes: dolphin, seahorse
    \usetheme{$theme}
    \usecolortheme{$colortheme}
    \usefonttheme{$fonttheme}
    %\setbeamercovered{transparent}
}

\setbeamertemplate{itemize item}[square]
\setbeamertemplate{itemize subitem}[triangle]
\setbeamertemplate{itemize subsubitem}[circle]
\setbeamertemplate{section in toc}[square]
\setbeamertemplate{navigation symbols}{}

%% An enumerate's label, in the square the themes call "projected": the
%% name is the beamer font and colour to set it in, which is what tells the
%% levels apart.
%%
%% This is beamer's own [square] template with the width measured from the
%% label rather than fixed at 2.25ex.  Fixed, it has room for one character:
%% a list ten items long printed "10" across the edges of its square, and a
%% lettered one set "(iv)" the same way.  A single character still gets the
%% same square it always did.
%% The square is beamer's, and so is this: [square] carries an [action]
%% setting 'item projected' to \scriptsize, which fired as a side effect of
%% asking for the option.  Setting the templates below by hand loses the
%% action with it, and the labels fall back to the \tiny the font theme
%% gives them -- and since the box is measured in ex of that same font, the
%% square shrinks with the digit.  This is that action, said out loud.
%% 'subitem projected' and 'subsubitem projected' inherit from it.
\setbeamerfont{item projected}{size=\scriptsize}

\newlength{\jbenumwidth}
\newcommand{\jbprojected}[2]{%
  \hbox{%
    \usebeamerfont*{#1}%
    \usebeamercolor[bg]{#1}%
    \settowidth{\jbenumwidth}{#2}%
    \addtolength{\jbenumwidth}{.9ex}%
    \ifdim\jbenumwidth<2.25ex\setlength{\jbenumwidth}{2.25ex}\fi%
    \vrule width\jbenumwidth height1.85ex depth.4ex%
    \hskip-\jbenumwidth%
    \hbox to\jbenumwidth{\hfil\color{fg}#2\hfil}%
  }%
}

\setbeamertemplate{enumerate item}{%
  \jbprojected{item projected}{\insertenumlabel}}
\setbeamertemplate{enumerate subitem}{%
  \jbprojected{subitem projected}{\insertsubenumlabel}}
\setbeamertemplate{enumerate subsubitem}{%
  \jbprojected{subsubitem projected}{\insertsubsubenumlabel}}

%% A list that says how to count -- '(a)', 'a)', '(iv)' -- reaches beamer as
%% the optional argument of enumerate, and beamer sets those labels with the
%% "mini template" instead of the three above, whatever they are.  The
%% themes make it a ball, so a lettered list came out in balls while the
%% numbered list beside it was in squares.
%%
%% One template serves all three levels, so it has to say which it is at.
%% \beameritemnestingprefix is the obvious answer and the wrong one: beamer
%% leaves it counting *every* list rather than the enumerates among
%% themselves, so a lettered list inside a bullet would take the second
%% level's colours while the same list written '1.' took the first -- two
%% lists at one level set differently by how the marker was written, which
%% is the mismatch this is all here to remove.  \@enumdepth is the number
%% the three templates above are chosen by.
\makeatletter
\setbeamertemplate{enumerate mini template}{%
  \ifnum\@enumdepth>2\relax
    \jbprojected{subsubitem projected}{\insertenumlabel}%
  \else\ifnum\@enumdepth>1\relax
    \jbprojected{subitem projected}{\insertenumlabel}%
  \else
    \jbprojected{item projected}{\insertenumlabel}%
  \fi\fi}
\makeatother

%% Separator slides carry the name alone. Beamer's own templates print
%% "Section 1" above it (\sectionname~\insertsectionnumber, then \vskip1em);
%% these are those templates with that line dropped, so the colours, fonts
%% and box of whatever theme is in use still apply.
\setbeamertemplate{part page}{%
  \begingroup
    \centering
    \begin{beamercolorbox}[sep=16pt,center]{part title}
      \usebeamerfont{part title}\insertpart\par
    \end{beamercolorbox}
  \endgroup
}
\setbeamertemplate{section page}{%
  \begingroup
    \centering
    \begin{beamercolorbox}[sep=12pt,center]{section title}
      \usebeamerfont{section title}\insertsection\par
    \end{beamercolorbox}
  \endgroup
}
\setbeamertemplate{subsection page}{%
  \begingroup
    \centering
    \begin{beamercolorbox}[sep=8pt,center]{subsection title}
      \usebeamerfont{subsection title}\insertsubsection\par
    \end{beamercolorbox}
  \endgroup
}

\usepackage{$fontfamily}          % metadata: fontfamily
%% T1, as the article has: upquote below sets a listing's '"' as
%% \textquotedbl, which OT1 lacks, so 'puts("hi");' stopped the build.
\usepackage[T1]{fontenc}
\usepackage{color}
\usepackage{graphicx}
%% A pipe table is a tabular ruled the booktabs way, or a tabularx when its
%% text has to wrap.
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage{xspace}
%% metadata: lang, as babel's language, and '-' disarmed for TikZ's sake
$babel

%% normalem, or ulem takes \emph over and sets emphasis underlined.
%% \uline is used rather than \underline because it breaks across a line,
%% which a link whose text is a phrase needs.  \sout is what ~~this~~
%% becomes, for the same reason.
%%
%% Guarded, because ulem lives in texlive-plain-generic on Debian and a
%% lean installation may not have it.  Loading it unconditionally would
%% make every deck need it, links or no links; the fallback gives up the
%% line breaking and keeps the document compiling.
%%
%% The fallbacks sit outside the \IfFileExists, and \providecommand leaves
%% ulem's own alone.  Inside its argument a '#1' is an "Illegal parameter
%% number" -- the fallback failed the build on exactly the installations
%% it was written for, and nothing compiled it there until 0.3.0 was out.
\IfFileExists{ulem.sty}{\usepackage[normalem]{ulem}}{}
\providecommand{\uline}[1]{\underline{#1}}
\providecommand{\sout}[1]{%
  \leavevmode\setbox0\hbox{#1}\rlap{\rule[0.5ex]{\wd0}{0.4pt}}\box0}

%% How a link is marked, besides its colour.  The renderer wraps every
%% \href, \hyperlink and \url in this, so it cannot be left undefined.
%% metadata: linkstyle
$linkstyle

%% Fenced code blocks become lstlisting, so the package is not optional.
%% Settings come before header-includes, so that a \lstset of your own wins.
\usepackage{listings}
%% Straight quotes in code: without this, 'B' in a listing comes out as
%% typographic quotes, which is wrong for a character literal.
\IfFileExists{upquote.sty}{\usepackage{upquote}}{}
%% Pygments instead of listings, when the deck asks for it.  Empty
%% otherwise -- minted shells out to pygmentize on every run, so a deck
%% that does not want it should not pay for it.
%% metadata: highlighter
$minted

\lstset{
  basicstyle=\ttfamily\small,
  columns=fullflexible,
  keepspaces=true,
  showstringspaces=false,
  upquote=true,
  breaklines=true,          % long lines wrap instead of running off the slide
  breakatwhitespace=false,
}

\newcommand{\ol}[1]{\textcolor{blue}{\ifmmode \text{[OL: #1]}\else [OL: #1] \fi}}

%% The theorem-likes '@name [title]' accepts that beamer does not define
%% -- it has theorem, corollary, definition, example, fact, lemma and proof
%% -- numbered with theorem as the article's are, so one source builds as
%% both.  Deferred to the start of the document, and only if still
%% undefined, so a deck that defined one in header-includes, the way round
%% this until #65, keeps its own.  English names: beamer's translations
%% cover only its own.
\AtBeginDocument{%
  \ifcsname proposition\endcsname\else
    \newtheorem{proposition}[theorem]{Proposition}\fi
  \ifcsname claim\endcsname\else\newtheorem{claim}[theorem]{Claim}\fi
  \ifcsname conjecture\endcsname\else
    \newtheorem{conjecture}[theorem]{Conjecture}\fi
  \ifcsname observation\endcsname\else
    \newtheorem{observation}[theorem]{Observation}\fi
  \ifcsname remark\endcsname\else
    \theoremstyle{remark}\newtheorem{remark}[theorem]{Remark}%
    \theoremstyle{plain}\fi}

%% Emitted at the top of every tight list, i.e. one whose items are single
%% paragraphs. \providecommand so that a header-includes of your own wins.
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




%%%%%%%%%%%%%%%%%%%%%%%%%%%%
\newcommand{\backupbegin}{
   \newcounter{finalframe}
   \setcounter{finalframe}{\value{framenumber}}
}
\newcommand{\backupend}{
   \setcounter{framenumber}{\value{finalframe}}
}

\newcommand{\xpause}[0]{\pause}
\newcommand{\pausex}[0]{\xpause}

%% metadata: handout.  Empties \xpause, and with it \pausex, so that every
%% frame is one page.  After the definitions above, since it redefines them.
$handout

%%%%%%%%%%%%%%%%%%%%%%%%%%%%
%% metadata: section-titles.  A separator slide for each sectioning level,
%% empty when switched off.  Before header-includes, so that a deck defining
%% its own \AtBeginSection wins.
$sectionpages

%%%%%%%%%%%%%%%%%%%%%%%%%%%%
%% metadata: header-includes.  Last in the preamble, so that whatever it
%% pulls in (\input{macros.tex}, \input{stylesheet.tex}, ...) can override
%% what is set above.
$headerincludes

%%%%%%%%%%%%%%%%%%%%%%%%%%%%
%% The bracketed forms are the short versions beamer puts in the footline.
%% metadata: title, short-title, author, short-author, institute,
%%           short-institute, date, short-date
\title[$shorttitle]{$title}
%% Beamer skips the subtitle when it is empty, so this needs no condition.
\subtitle{$subtitle}
\author[$shortauthor]{$author}
\institute[$shortinstitute]{$institute}
\date[$shortdate]{$date}

\begin{document}

% Translation of some slides only: [label=current] in the frame header.
% \includeonlyframes{current}

%% Empty when the deck has no title, or sets 'titlepage: false'.
$titlepage

%% metadata: toc.  Empty unless asked for.
$toc

$slides


\backupbegin
\backupend

\end{document}
