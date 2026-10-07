#!/usr/bin/env python3
"""Build the МКР explanatory note from Markdown into the department template.

    python3 docs/academic/thesis/build/build.py [--out PATH]

Reads the chapter files listed in CHAPTERS from docs/academic/thesis/, the
bibliography from REFERENCES_SOURCE.md, and writes the note into a fresh copy of
the template (templates/Шаблон_магістерської_роботи_2026.dotm, saved as .docx).
Everything from the template's sample ВСТУП to the end of its sample appendices
is replaced; the cover, the task sheet, АНОТАЦІЯ, ABSTRACT and the ЗМІСТ field
are kept as they are in the template until those pages are written.

Markup: see ../README.md. Only the template's own named styles are used, so the
formatting is the department's, not this script's. Needs only lxml.
"""
import argparse, ast, re, struct, subprocess, sys, unicodedata, zipfile
from pathlib import Path
from lxml import etree

HERE = Path(__file__).resolve().parent
THESIS = HERE.parent
TEMPLATE = THESIS.parent / 'templates' / 'Шаблон_магістерської_роботи_2026.dotm'
REFS = THESIS / 'REFERENCES_SOURCE.md'
DEFAULT_OUT = THESIS / 'МКР_записка.docx'
CHAPTERS = ['00_вступ.md', '01_розділ_1.md', '02_розділ_2.md', '03_розділ_3.md',
            '04_висновки.md']
APPENDICES = ['05_додатки.md']

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
WP = 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
PIC = 'http://schemas.openxmlformats.org/drawingml/2006/picture'
PKG_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
NS = {'w': W, 'm': M, 'r': R}
DOCX_MAIN = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
DOTM_MAIN = 'application/vnd.ms-word.template.macroEnabledTemplate.main+xml'
TEXT_WIDTH_EMU = int(16.5 * 360000)   # A4 minus 2,5 + 1,5 cm margins, a little air
TABLE_WIDTH = 9634                    # dxa, as the template's own tables

warnings = []


def warn(msg):
    warnings.append(msg)


def w(tag):
    return f'{{{W}}}{tag}'


def m(tag):
    return f'{{{M}}}{tag}'


def el(tag, attrs=None, *children):
    ns, name = tag.split(':')
    uri = {'w': W, 'm': M, 'r': R, 'wp': WP, 'a': A, 'pic': PIC}[ns]
    e = etree.Element(f'{{{uri}}}{name}')
    for k, v in (attrs or {}).items():
        kns, kname = k.split(':') if ':' in k else (None, k)
        kuri = {'w': W, 'm': M, 'r': R}.get(kns)
        e.set(f'{{{kuri}}}{kname}' if kuri else kname, str(v))
    for c in children:
        if c is not None:
            e.append(c)
    return e


# ---------------------------------------------------------------- references

def norm(s):
    s = unicodedata.normalize('NFKD', s)
    return ''.join(c for c in s if c.isalnum() and not unicodedata.combining(c)).lower()


def load_references():
    """Alphabetical entries from the ready-to-paste list, each with its key."""
    text = REFS.read_text(encoding='utf-8')
    tail = text[text.index('## Ready-to-paste'):]
    entries = [re.sub(r'^\d+\.\s*', '', ln).strip()
               for ln in tail.splitlines() if re.match(r'^\d+\.\s', ln)]
    return entries


def surname(entry):
    toks = entry.split(' ')
    return norm(toks[0] + toks[1] if toks[0] == 'de' else toks[0].rstrip(','))


def resolve_key(key, entries):
    mm = re.fullmatch(r'([a-z]+)(\d{4})', key)
    if not mm:
        return None
    name, year = mm.groups()
    hits = [i for i, e in enumerate(entries) if surname(e) == name and year in e]
    return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- LaTeX -> OMML

GREEK = {'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε',
         'varepsilon': 'ε', 'zeta': 'ζ', 'eta': 'η', 'theta': 'θ', 'iota': 'ι',
         'kappa': 'κ', 'lambda': 'λ', 'mu': 'μ', 'nu': 'ν', 'xi': 'ξ', 'pi': 'π',
         'rho': 'ρ', 'sigma': 'σ', 'tau': 'τ', 'phi': 'φ', 'varphi': 'φ',
         'chi': 'χ', 'psi': 'ψ', 'omega': 'ω', 'Gamma': 'Γ', 'Delta': 'Δ',
         'Theta': 'Θ', 'Lambda': 'Λ', 'Pi': 'Π', 'Sigma': 'Σ', 'Phi': 'Φ',
         'Psi': 'Ψ', 'Omega': 'Ω'}
SYMBOLS = {'cdot': '·', 'times': '×', 'le': '≤', 'leq': '≤', 'ge': '≥',
           'geq': '≥', 'neq': '≠', 'ne': '≠', 'approx': '≈', 'in': '∈',
           'notin': '∉', 'to': '→', 'rightarrow': '→', 'leftarrow': '←',
           'Rightarrow': '⇒', 'infty': '∞', 'partial': '∂', 'pm': '±',
           'ldots': '…', 'dots': '…', 'cdots': '⋯', 'sim': '∼', 'propto': '∝',
           'forall': '∀', 'exists': '∃', 'cup': '∪', 'cap': '∩', 'subset': '⊂',
           'mid': '∣', 'lVert': '‖', 'rVert': '‖', 'lvert': '|', 'rvert': '|',
           'Vert': '‖', 'langle': '⟨', 'rangle': '⟩', 'lfloor': '⌊',
           'rfloor': '⌋', 'lceil': '⌈', 'rceil': '⌉', 'circ': '°', 'odot': '⊙',
           'oplus': '⊕', 'nabla': '∇', 'ell': 'ℓ', 'prime': '′', '{': '{',
           '}': '}', '|': '‖', '%': '%', '_': '_', '#': '#', '&': '&',
           'quad': '\u2003', 'qquad': '\u2003\u2003', ',': '\u2009',
           ';': '\u2005', ':': '\u2005', '!': '', ' ': ' '}
FUNCS = {'exp', 'log', 'ln', 'max', 'min', 'sin', 'cos', 'tan', 'arg', 'sgn',
         'lim', 'sup', 'inf', 'det', 'mod', 'argmax', 'argmin'}
NARY = {'sum': '∑', 'prod': '∏', 'int': '∫'}
ACCENTS = {'hat': '\u0302', 'bar': '\u0305', 'tilde': '\u0303', 'dot': '\u0307',
           'vec': '\u20d7', 'overline': '\u0305'}
SCRIPT = {('mathcal', 'L'): 'ℒ', ('mathcal', 'A'): '𝒜', ('mathcal', 'F'): 'ℱ',
          ('mathcal', 'H'): 'ℋ', ('mathcal', 'D'): '𝒟', ('mathcal', 'N'): '𝒩',
          ('mathcal', 'S'): '𝒮', ('mathcal', 'T'): '𝒯', ('mathcal', 'P'): '𝒫',
          ('mathcal', 'C'): '𝒞', ('mathcal', 'E'): 'ℰ', ('mathcal', 'O'): '𝒪',
          ('mathbb', 'R'): 'ℝ', ('mathbb', '1'): '𝟙', ('mathbb', 'E'): '𝔼',
          ('mathbb', 'N'): 'ℕ', ('mathbb', 'Z'): 'ℤ', ('mathbb', 'P'): 'ℙ'}
RELATIONS = set('=<>') | {'≤', '≥', '≠', '≈', '→', '∈', '∼', '∝'}


def tokenize(s):
    return re.findall(r'\\[A-Za-z]+\*?|\\.|[{}^_]|\s+|.', s)


class TexParser:
    def __init__(self, src):
        self.t = [x for x in tokenize(src)]
        self.i = 0

    def peek(self):
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def raw_group(self):
        """Text of a {…} argument, unparsed (for \\text, \\mathrm)."""
        if self.peek() != '{':
            return self.take() or ''
        self.take()
        depth, out = 1, []
        while self.i < len(self.t):
            tok = self.t[self.i]
            self.i += 1
            if tok == '{':
                depth += 1
            elif tok == '}':
                depth -= 1
                if depth == 0:
                    break
            out.append(tok)
        return ''.join(out).replace('\\', '')

    def group(self):
        """One argument: {…} parsed as a sequence, or a single atom."""
        if self.peek() == '{':
            self.take()
            items = self.sequence(stop='}')
            self.take()
            return items
        a = self.atom()
        return a if a else []

    def sequence(self, stop=None):
        stops = stop if isinstance(stop, (set, frozenset)) else {stop}
        out = []
        while True:
            tok = self.peek()
            if tok is None or tok in stops:
                return out
            if tok in NARY_TOKENS:
                out.extend(self.nary(stop))
                continue
            out.extend(self.scripted(self.atom()))

    def nary(self, stop):
        chr_ = NARY[self.take()[1:]]
        sub = sup = None
        for _ in range(2):
            if self.peek() == '_':
                self.take(); sub = self.group()
            elif self.peek() == '^':
                self.take(); sup = self.group()
        body = []
        while True:
            tok = self.peek()
            if tok is None or tok in (stop if isinstance(stop, (set, frozenset)) else {stop}) \
                    or tok in ('&', '\\\\', r'\end') or tok == r'\right' or tok in RELATIONS or \
                    (tok.startswith('\\') and SYMBOLS.get(tok[1:]) in RELATIONS):
                break
            if tok in NARY_TOKENS:
                body.extend(self.nary(stop)); continue
            body.extend(self.scripted(self.atom()))
        pr = el('m:naryPr', None, el('m:chr', {'m:val': chr_}), el('m:limLoc', {'m:val': 'undOvr'}),
                el('m:subHide', {'m:val': 1}) if sub is None else None,
                el('m:supHide', {'m:val': 1}) if sup is None else None)
        return [el('m:nary', None, pr, wrap('m:sub', sub or []), wrap('m:sup', sup or []),
                   wrap('m:e', body))]

    def scripted(self, base):
        sub = sup = None
        while self.peek() in ('_', '^'):
            if self.take() == '_':
                sub = self.group()
            else:
                sup = self.group()
        if sub is None and sup is None:
            return base
        if sub is not None and sup is not None:
            return [el('m:sSubSup', None, wrap('m:e', base), wrap('m:sub', sub), wrap('m:sup', sup))]
        if sub is not None:
            return [el('m:sSub', None, wrap('m:e', base), wrap('m:sub', sub))]
        return [el('m:sSup', None, wrap('m:e', base), wrap('m:sup', sup))]

    def atom(self):
        tok = self.take()
        if tok is None:
            return []
        if tok == '{':
            items = self.sequence(stop='}')
            self.take()
            return items
        if tok.startswith('\\'):
            name = tok[1:].rstrip('*')
            if name == 'frac' or name == 'dfrac' or name == 'tfrac':
                num, den = self.group(), self.group()
                return [el('m:f', None, wrap('m:num', num), wrap('m:den', den))]
            if name == 'sqrt':
                return [el('m:rad', None, el('m:radPr', None, el('m:degHide', {'m:val': 1})),
                           el('m:deg'), wrap('m:e', self.group()))]
            if name in ('text', 'mathrm', 'operatorname', 'textrm', 'mathit', 'textit'):
                txt = self.raw_group()
                return [mrun(txt, upright=name != 'mathit' and name != 'textit')]
            if name in ('mathbf', 'boldsymbol', 'bm'):
                return [mrun(self.raw_group(), bold=True)]
            if name in ('mathcal', 'mathbb', 'mathscr'):
                txt = self.raw_group()
                return [mrun(''.join(SCRIPT.get((name, ch), ch) for ch in txt))]
            if name in ('big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr',
                        'biggl', 'biggr', 'displaystyle', 'textstyle', 'limits'):
                return []
            if name == 'bmod':
                return [mrun(' mod ', upright=True)]
            if name == 'begin':
                env = self.raw_group()
                if env in ('array', 'aligned'):
                    self.raw_group() if env == 'array' else None
                rows, row = [], []
                while True:
                    items = self.sequence(stop={'&', '\\\\', r'\end'})
                    row.extend(items)
                    tok = self.take()
                    if tok == '&':
                        row.append(mrun('\u2003', upright=True))
                        continue
                    rows.append(row)
                    row = []
                    if tok is None or tok == r'\end':
                        self.raw_group()
                        break
                arr = el('m:eqArr', None, *[wrap('m:e', r) for r in rows if r])
                if env == 'cases':
                    return [el('m:d', None, el('m:dPr', None, el('m:begChr', {'m:val': '{'}),
                                               el('m:endChr', {'m:val': ''})), wrap('m:e', [arr]))]
                return [arr]
            if name in ACCENTS:
                return [el('m:acc', None, el('m:accPr', None, el('m:chr', {'m:val': ACCENTS[name]})),
                           wrap('m:e', self.group()))]
            if name == 'left':
                open_ = self.take()
                open_ = SYMBOLS.get(open_[1:], open_[1:]) if open_.startswith('\\') else open_
                inner = self.sequence(stop=r'\right')
                self.take()
                close = self.take() or ''
                close = SYMBOLS.get(close[1:], close[1:]) if close.startswith('\\') else close
                return [el('m:d', None, el('m:dPr', None, el('m:begChr', {'m:val': '' if open_ == '.' else open_}),
                                           el('m:endChr', {'m:val': '' if close == '.' else close})),
                           wrap('m:e', inner))]
            if name in GREEK:
                return [mrun(GREEK[name])]
            if name in FUNCS:
                return [mrun(name, upright=True)]
            if name in SYMBOLS:
                return [mrun(SYMBOLS[name], upright=True)] if SYMBOLS[name] else []
            warn(f'formula: unknown command \\{name}')
            return [mrun(name, upright=True)]
        if tok.isdigit() or tok == '.':
            s = tok
            while self.i < len(self.t) and (self.t[self.i].isdigit() or
                                            (self.t[self.i] in '.,' and self.i + 1 < len(self.t)
                                             and self.t[self.i + 1].isdigit())):
                s += self.t[self.i]
                self.i += 1
            return [mrun(s)]
        if tok == '~':
            return [mrun('\u00a0', upright=True)]
        return [mrun(tok)]


NARY_TOKENS = {'\\' + k for k in NARY}


def mrun(text, upright=False, bold=False):
    r = el('m:r')
    if upright or bold:
        r.append(el('m:rPr', None, el('m:sty', {'m:val': 'b' if bold and not upright else
                                                 ('bi' if bold else 'p')})))
    rpr = el('w:rPr', None, el('w:rFonts', {'w:ascii': 'Cambria Math', 'w:hAnsi': 'Cambria Math'}),
             el('w:sz', {'w:val': 28}), el('w:szCs', {'w:val': 28}))
    r.append(rpr)
    t = el('m:t', None)
    t.text = text
    if text != text.strip():
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    r.append(t)
    return r


def wrap(tag, items):
    e = el(tag)
    for x in items:
        e.append(x)
    return e


def latex_to_omml(src):
    p = TexParser(src)
    items = p.sequence()
    return wrap('m:oMath', items)


# ---------------------------------------------------------------- inline text

INLINE = re.compile(r'(\*\*.+?\*\*|`[^`]+`|\[@[^\]]+\]|\[\[.+?\]\]|\[\?\]|(?<![\w*])\*(?!\s)[^*]+?\*(?![\w*])|\$[^$]+\$)')


REPO = THESIS.parent.parent.parent
COUNT_KEYS = {'коміт': 'commit', 'сторінок': 'pages', 'pages': 'pages', 'рисунків': 'figures', 'figures': 'figures',
              'таблиць': 'tables', 'tables': 'tables', 'посилань': 'refs', 'references': 'refs'}


class Ctx:
    def __init__(self, entries, counts=None):
        self.entries = entries
        self.cited = set()
        self.counts = counts or {}


def run(text, bold=False, italic=False, mono=False, highlight=None):
    r = el('w:r')
    props = []
    if mono:
        props.append(el('w:rFonts', {'w:ascii': 'Courier New', 'w:hAnsi': 'Courier New',
                                     'w:cs': 'Courier New'}))
    if bold:
        props.append(el('w:b'))
    if italic:
        props.append(el('w:i'))
    if mono:
        props.append(el('w:sz', {'w:val': 26}))
    if highlight:
        props.append(el('w:highlight', {'w:val': highlight}))
    if props:
        r.append(el('w:rPr', None, *props))
    t = el('w:t')
    t.text = text
    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    r.append(t)
    return r


def field(instr, shown):
    return [el('w:r', None, el('w:fldChar', {'w:fldCharType': 'begin'})),
            _instr(instr),
            el('w:r', None, el('w:fldChar', {'w:fldCharType': 'separate'})),
            run(shown),
            el('w:r', None, el('w:fldChar', {'w:fldCharType': 'end'}))]


def _instr(text):
    r = el('w:r')
    t = el('w:instrText')
    t.text = text
    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    r.append(t)
    return r


def inline(text, ctx, bold=False, italic=False):
    """Markdown inline -> list of w:r / m:oMath elements."""
    out = []
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith('**') and part.endswith('**') and len(part) > 4:
            out.extend(inline(part[2:-2], ctx, bold=True, italic=italic))
        elif part.startswith('`') and part.endswith('`'):
            out.append(run(part[1:-1], bold=bold, italic=italic, mono=True))
        elif part.startswith('[@'):
            keys = [k.strip().lstrip('@') for k in part[1:-1].split(';')]
            out.append(run('[', bold=bold))
            for j, key in enumerate(keys):
                if j:
                    out.append(run(', ', bold=bold))
                idx = resolve_key(key, ctx.entries)
                if idx is None:
                    warn(f'citation: unknown key {key}')
                    out.append(run(f'?{key}', highlight='red'))
                    continue
                ctx.cited.add(idx)
                out.extend(field(f' REF _RefLit{idx:03d} \\r \\h ', str(idx + 1)))
            out.append(run(']', bold=bold))
        elif part.startswith('[[') and part.endswith(']]'):
            inner = part[2:-2]
            key = COUNT_KEYS.get(inner.replace('ЗБІРКА:', '').strip()) if inner.startswith('ЗБІРКА:') else None
            if key and ctx.counts.get(key) is not None:
                out.append(run(str(ctx.counts[key]), bold=bold, italic=italic))
            else:
                out.append(run('[' + inner + ']', bold=bold, highlight='yellow'))
        elif part == '[?]':
            out.append(run('[?]', bold=True, highlight='cyan'))
        elif part.startswith('$') and part.endswith('$') and len(part) > 2:
            out.append(latex_to_omml(part[1:-1]))
        elif part.startswith('*') and part.endswith('*') and len(part) > 2:
            out.extend(inline(part[1:-1], ctx, bold=bold, italic=True))
        else:
            out.append(run(part, bold=bold, italic=italic))
    return out


def para(style, runs, extra_ppr=None):
    ppr = el('w:pPr', None, el('w:pStyle', {'w:val': style}), *(extra_ppr or []))
    p = el('w:p', None, ppr)
    for r in runs:
        p.append(r)
    return p


def page_break():
    """The template's own page-break paragraph before each chapter."""
    return el('w:p', None,
              el('w:pPr', None, el('w:widowControl'),
                 el('w:spacing', {'w:after': 160, 'w:line': 259, 'w:lineRule': 'auto'}),
                 el('w:ind', {'w:firstLine': 0}), el('w:jc', {'w:val': 'left'})),
              el('w:r', None, el('w:br', {'w:type': 'page'})))


# ---------------------------------------------------------------- blocks

def table(rows, ctx):
    ncol = max(len(r) for r in rows)
    rows = [r + [''] * (ncol - len(r)) for r in rows]
    def plain(x):
        return re.sub(r'\[@[^\]]+\]', '[00]', x).replace('**', '').replace('`', '')

    def longest_word(c):
        return max((len(wd) * (1.15 if '`' in r[c] else 1.0)
                    for r in rows for wd in plain(r[c]).split()), default=1)
    # a column is never narrower than its longest word, so words are not broken
    lens = [max(longest_word(c) + 2, min(max(len(plain(r[c])) for r in rows), 45) * 0.6 + 4)
            for c in range(ncol)]
    widths = [int(TABLE_WIDTH * x / sum(lens)) for x in lens]
    widths[-1] += TABLE_WIDTH - sum(widths)
    tbl = el('w:tbl', None,
             el('w:tblPr', None, el('w:tblStyle', {'w:val': 'a5'}),
                el('w:tblW', {'w:w': TABLE_WIDTH, 'w:type': 'dxa'}),
                el('w:tblLook', {'w:val': '04A0', 'w:firstRow': 1, 'w:lastRow': 0,
                                 'w:firstColumn': 1, 'w:lastColumn': 0, 'w:noHBand': 0,
                                 'w:noVBand': 1})),
             el('w:tblGrid', None, *[el('w:gridCol', {'w:w': x}) for x in widths]))
    for ri, r in enumerate(rows):
        tr = el('w:tr')
        if ri == 0:
            tr.append(el('w:trPr', None, el('w:tblHeader')))
        for ci, cell in enumerate(r):
            numeric = bool(re.fullmatch(r'[\s\d.,%×−+\-–/:<>≤≥()*]+', cell.replace('**', ''))) and cell.strip()
            jc = 'center' if ri == 0 or numeric else 'left'
            p = para('MainText', inline(cell.strip(), ctx, bold=ri == 0),
                     [el('w:spacing', {'w:line': 240, 'w:lineRule': 'auto'}),
                      el('w:ind', {'w:firstLine': 0}), el('w:jc', {'w:val': jc})])
            tr.append(el('w:tc', None, el('w:tcPr', None, el('w:tcW', {'w:w': widths[ci], 'w:type': 'dxa'})), p))
        tbl.append(tr)
    return tbl


def formula(latex, number):
    cell_ppr = lambda: [el('w:spacing', {'w:before': 120, 'w:after': 120, 'w:line': 240,
                                         'w:lineRule': 'auto'}),
                        el('w:ind', {'w:firstLine': 0}), el('w:jc', {'w:val': 'center'})]
    none = lambda side: el(f'w:{side}', {'w:val': 'none', 'w:sz': 0, 'w:space': 0, 'w:color': 'auto'})
    left = para('MainText', [latex_to_omml(latex)], cell_ppr())
    right = para('MainText', [run(f'({number})')], cell_ppr())
    return el('w:tbl', None,
              el('w:tblPr', None, el('w:tblStyle', {'w:val': 'a5'}),
                 el('w:tblW', {'w:w': 9635, 'w:type': 'dxa'}),
                 el('w:tblBorders', None, *[none(s) for s in ('top', 'left', 'bottom', 'right',
                                                             'insideH', 'insideV')]),
                 el('w:tblLook', {'w:val': '04A0'})),
              el('w:tblGrid', None, el('w:gridCol', {'w:w': 8642}), el('w:gridCol', {'w:w': 993})),
              el('w:tr', None,
                 el('w:tc', None, el('w:tcPr', None, el('w:tcW', {'w:w': 8642, 'w:type': 'dxa'}),
                                     el('w:vAlign', {'w:val': 'center'})), left),
                 el('w:tc', None, el('w:tcPr', None, el('w:tcW', {'w:w': 993, 'w:type': 'dxa'}),
                                     el('w:vAlign', {'w:val': 'center'})), right)))


class Images:
    def __init__(self, zin):
        self.rels = etree.fromstring(zin.read('word/_rels/document.xml.rels'))
        self.new = {}
        self.n = 0

    def add(self, path):
        from PIL import Image
        with Image.open(path) as im:
            wpx, hpx = im.size
            fmt = im.format
        if fmt not in ('PNG', 'JPEG'):
            warn(f'figure: only PNG and JPEG are embedded, skipped {path}')
            return None
        ext = 'png' if fmt == 'PNG' else 'jpeg'
        data = path.read_bytes()
        self.n += 1
        name = f'media/thesis_{self.n:02d}.{ext}'
        rid = f'rIdThesis{self.n}'
        self.new['word/' + name] = data
        self.rels.append(etree.Element(f'{{{PKG_REL}}}Relationship', Id=rid, Target=name,
                                       Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'))
        cx = TEXT_WIDTH_EMU
        cy = int(cx * hpx / wpx)
        if cy > int(22 * 360000):
            cy = int(22 * 360000)
            cx = int(cy * wpx / hpx)
        return rid, cx, cy, self.n


def picture(img):
    rid, cx, cy, n = img
    inline_ = etree.fromstring(f'''<wp:inline xmlns:wp="{WP}" xmlns:a="{A}" xmlns:pic="{PIC}" xmlns:r="{R}" distT="0" distB="0" distL="0" distR="0">
<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{5000 + n}" name="Рисунок {5000 + n}"/>
<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>
<pic:nvPicPr><pic:cNvPr id="{5000 + n}" name="thesis_{n:02d}"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
</pic:pic></a:graphicData></a:graphic></wp:inline>''')
    r = el('w:r', None, el('w:drawing', None, inline_))
    return el('w:p', None, el('w:pPr', None, el('w:keepNext'), el('w:ind', {'w:firstLine': 0}),
                              el('w:jc', {'w:val': 'center'})), r)



def code_lines(spec):
    """'path::Class.method' / 'path::func' / 'path:12-40' -> (lines, first, last)."""
    if '::' in spec:
        path, sym = spec.split('::', 1)
    else:
        path, rng = spec.rsplit(':', 1)
        sym = None
    src = (REPO / path).read_text(encoding='utf-8').splitlines()
    if sym is None:
        a, b = (int(x) for x in rng.split('-'))
    else:
        node, names = ast.parse('\n'.join(src)), sym.split('.')
        for name in names:
            node = next(n for n in ast.iter_child_nodes(node)
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        and n.name == name)
        a = min([node.lineno] + [d.lineno for d in node.decorator_list])
        b = node.end_lineno
    return [ln.replace('\t', '    ') for ln in src[a - 1:b]], a, b


def code_para(text):
    r = el('w:r', None, el('w:rPr', None,
                           el('w:rFonts', {'w:ascii': 'Courier New', 'w:hAnsi': 'Courier New',
                                           'w:cs': 'Courier New'}),
                           el('w:sz', {'w:val': 20}), el('w:szCs', {'w:val': 20})))
    t = el('w:t')
    t.text = text
    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    r.append(t)
    return para('MainText', [r], [el('w:spacing', {'w:before': 0, 'w:after': 0, 'w:line': 240,
                                                   'w:lineRule': 'auto'}),
                                  el('w:ind', {'w:left': 0, 'w:firstLine': 0}), el('w:jc', {'w:val': 'left'})])


def code_block(spec):
    try:
        lines, a, b = code_lines(spec)
    except (OSError, StopIteration, ValueError) as exc:
        warn(f'code: cannot read {spec}: {exc}')
        return [para('MainText', [run(f'[КОД: {spec}]', highlight='red')])]
    path = spec.split('::')[0].split(':')[0]
    sym = spec.split('::')[1] if '::' in spec else None
    head = f'Файл {path}' + (f', {sym}' if sym else '') + f', рядки {a}–{b}.'
    out = [para('MainText', [run(head, italic=True)],
                [el('w:keepNext'), el('w:ind', {'w:firstLine': 0})])]
    out.extend(code_para(ln) for ln in lines)
    out.append(para('MainText', []))
    return out


def convert(md, ctx, images, first_h1):
    """One chapter file -> list of body elements."""
    out = []
    lines = md.splitlines()
    i = 0
    numbered_lists = ctx.__dict__.setdefault('numbered', [])
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s or s.startswith('<!--'):
            i += 1
            continue
        if s.startswith('# '):
            if out or not first_h1:
                out.append(page_break())
            first_h1 = False
            out.append(para('HeaderLevel1', inline(s[2:].strip(), ctx)))
        elif s.startswith('## '):
            out.append(para('HeaderLevel2', inline(s[3:].strip(), ctx)))
        elif s.startswith('### '):
            out.append(para('HeaderLevel3', inline(s[4:].strip(), ctx)))
        elif s.startswith('$$'):
            mm = re.match(r'\$\$(.+?)\$\$\s*\((\d+\.\d+)\)\s*$', s)
            if not mm:
                block = s
                while not re.search(r'\$\$\s*\(\d+\.\d+\)\s*$', block) and i + 1 < len(lines):
                    i += 1
                    block += ' ' + lines[i].strip()
                mm = re.match(r'\$\$(.+?)\$\$\s*\((\d+\.\d+)\)\s*$', block)
            if mm:
                out.append(formula(mm.group(1).strip(), mm.group(2)))
            else:
                warn(f'formula without a number: {s[:60]}')
                out.append(para('MainText', [run(s, highlight='red')]))
        elif s.startswith('[[КОД:') and s.endswith(']]'):
            out.extend(code_block(s[6:-2].strip()))
        elif s.startswith('```'):
            i += 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                out.append(code_para(lines[i].rstrip().replace('\t', '    ')))
                i += 1
        elif s.startswith('[[РИСУНОК'):
            block = s
            while not block.endswith(']]') and i + 1 < len(lines):
                i += 1
                block += ' ' + lines[i].strip()
            src = re.search(r'джерело:\s*`?([^`\];\s(]+\.(?:png|jpe?g))', block, flags=re.I)
            img = None
            if src and images is not None:
                cand = src.group(1).strip()
                for base in (THESIS, THESIS.parent.parent.parent, THESIS.parent):
                    path = (base / cand)
                    if path.is_file():
                        img = images.add(path)
                        break
            if img:
                out.append(picture(img))
            else:
                out.append(para('MainText', [run('[' + block[2:-2] + ']', highlight='yellow')],
                                [el('w:keepNext'), el('w:ind', {'w:firstLine': 0}),
                                 el('w:jc', {'w:val': 'center'})]))
        elif re.match(r'^Рис\.\s*\d+\.\d+\.', s):
            mm = re.match(r'^(Рис\.\s*\d+\.\d+\.)\s*(.*)$', s)
            out.append(para('FigureTitle', [run(mm.group(1) + ' ')] + inline(mm.group(2), ctx)))
        elif re.match(r'^Таблиця\s*\d+\.\d+\.', s):
            mm = re.match(r'^(Таблиця\s*\d+\.\d+\.)\s*(.*)$', s)
            out.append(para('TableTitle', [run(mm.group(1), bold=True), run(' ')] + inline(mm.group(2), ctx),
                            [el('w:keepNext')]))
        elif s.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                cells = [c for c in re.split(r'(?<!\\)\|', lines[i].strip()[1:-1])]
                if not all(re.fullmatch(r'\s*:?-{2,}:?\s*', c) for c in cells):
                    rows.append([c.replace('\\|', '|') for c in cells])
                i += 1
            out.append(table(rows, ctx))
            out.append(para('MainText', [], [el('w:spacing', {'w:line': 240, 'w:lineRule': 'auto'})]))
            continue
        elif re.match(r'^[-*]\s+', s):
            text = re.sub(r'^[-*]\s+', '', s)
            while i + 1 < len(lines) and lines[i + 1].startswith('  ') and lines[i + 1].strip() \
                    and not re.match(r'^\s*([-*]|\d+\.)\s', lines[i + 1]):
                i += 1
                text += ' ' + lines[i].strip()
            out.append(para('MarkedList', inline(text, ctx)))
        elif re.match(r'^\d+\.\s+', s):
            start_new = not (out and out[-1].find('w:pPr/w:pStyle', NS) is not None and
                             out[-1].find('w:pPr/w:pStyle', NS).get(w('val')) == 'NumberedList')
            text = re.sub(r'^\d+\.\s+', '', s)
            while i + 1 < len(lines) and lines[i + 1].startswith('   ') and lines[i + 1].strip() \
                    and not re.match(r'^\s*([-*]|\d+\.)\s', lines[i + 1]):
                i += 1
                text += ' ' + lines[i].strip()
            p = para('NumberedList', inline(text, ctx))
            if start_new:
                numbered_lists.append(p)
            p.set('_list', str(len(numbered_lists)))
            out.append(p)
        else:
            text = s
            while i + 1 < len(lines) and lines[i + 1].strip() and not re.match(
                    r'^\s*(#|\||[-*]\s|\d+\.\s|\$\$|\[\[РИСУНОК|Рис\.\s*\d|Таблиця\s*\d)', lines[i + 1]):
                i += 1
                text += ' ' + lines[i].strip()
            out.append(para('MainText', inline(text, ctx)))
        i += 1
    return out, first_h1


def references_section(ctx):
    out = [page_break(), para('HeaderLevel1', [run('СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ')])]
    for idx, entry in enumerate(ctx.entries):
        if idx not in ctx.cited:
            warn(f'reference never cited: {entry[:60]}')
        p = para('References', [])
        bid = str(8000 + idx)
        p.append(el('w:bookmarkStart', {'w:id': bid, 'w:name': f'_RefLit{idx:03d}'}))
        for r in inline(entry, ctx):
            p.append(r)
        p.append(el('w:bookmarkEnd', {'w:id': bid}))
        out.append(p)
    return out


def restart_numbering(numbering, count):
    """List 1 uses the Numbered_List style's own numbering (numId 5); every
    later list gets a new w:num over the same abstract definition, restarting
    at 1. Returns {list ordinal: numId}."""
    abstract = numbering.find("w:num[@w:numId='5']/w:abstractNumId", NS).get(w('val'))
    next_id = max(int(n.get(w('numId'))) for n in numbering.findall('w:num', NS)) + 1
    ids = {1: 5}   # explicit on every list, so all lists indent the same way
    for k in range(2, count + 1):
        numbering.append(el('w:num', {'w:numId': next_id}, el('w:abstractNumId', {'w:val': abstract}),
                            el('w:lvlOverride', {'w:ilvl': 0}, el('w:startOverride', {'w:val': 1}))))
        ids[k] = next_id
        next_id += 1
    return ids


TOPIC = 'Візуально керована навігація автономного агента в динамічному середовищі з перешкодами'
# Template fields on the cover and the task sheet: exact paragraph text (or prefix
# ending in '…') -> new runs as (text, highlight). Yellow = still to be supplied.
FRONT = [
    ('«Тема роботи»', [(f'«{TOPIC}»', None)]),
    ('КНСШ-21', [('КНСШ-21', None)]),
    ('Володимира ШИМАНСЬКОГО', [('Віктора ЖАРКІВСЬКОГО', None)]),
    ('(_Наталія МЕЛЬНИКОВА_)', [('(_Леся ГЕНТОШ_)', None)]),
    ('Шиманському Володимиру Михайловичу', [('Жарківському Віктору Сергійовичу', None)]),
    ('1. Тема роботи:…', [(f'1. Тема роботи: «{TOPIC}» затверджена наказом університету № ', None),
                          ('[номер наказу]', 'yellow'), (' від ', None), ('[дата наказу]', 'yellow')]),
    ('3. Вихідні дані…', [('3. Вихідні дані до роботи: записані сесії керування апаратом у середовищі '
                           'World of Warcraft (кадри, телеметрія з растру кадру, дії оператора); Python, PyTorch.', None)]),
    ('4. Зміст розрахунково…', [('4. Зміст розрахунково-пояснювальної записки: аналіз методів візуально '
                                 'керованої навігації; метод з урахуванням видимості контрольних точок; '
                                 'програмна реалізація та експериментальне дослідження.', None)]),
    ('5. Перелік графічного…', [('5. Перелік графічного матеріалу (з точним зазначенням обов’язкових креслень): '
                                 'діаграма класів, структурна схема системи.', None)]),
]
ANNOTATION = THESIS / '06_анотація.md'


def ptext(p):
    return ''.join(t.text or '' for t in p.iter(w('t')))


def rewrite(p, runs):
    first = p.find('.//w:r/w:rPr', NS)
    for c in list(p):
        if c.tag != w('pPr'):
            p.remove(c)
    for text, hl in runs:
        r = el('w:r')
        if first is not None:
            rpr = etree.fromstring(etree.tostring(first))
            for bad in rpr.findall('w:highlight', NS) + rpr.findall('w:shd', NS):
                rpr.remove(bad)
            if hl:
                rpr.append(el('w:highlight', {'w:val': hl}))
            r.append(rpr)
        elif hl:
            r.append(el('w:rPr', None, el('w:highlight', {'w:val': hl})))
        t = el('w:t')
        t.text = text
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
        r.append(t)
        p.append(r)


def fill_front(body, stop):
    done = set()
    for p in body.iter(w('p')):
        if p is stop:
            break
        txt = ptext(p).strip()
        for i, (key, runs) in enumerate(FRONT):
            if i in done:
                continue
            if (key.endswith('…') and txt.startswith(key[:-1])) or txt == key:
                rewrite(p, runs)
                done.add(i)
                break
    for i, (key, _) in enumerate(FRONT):
        if i not in done:
            warn(f'front matter: field not found: {key}')


def replace_annotation(body, ctx):
    if not ANNOTATION.exists():
        warn('missing: 06_анотація.md')
        return
    md = ANNOTATION.read_text(encoding='utf-8')
    parts = re.split(r'^# (АНОТАЦІЯ|ABSTRACT)\s*$', md, flags=re.M)
    sections = dict(zip(parts[1::2], parts[2::2]))
    for name, text in sections.items():
        head = next((e for e in body if e.find('w:pPr/w:pStyle', NS) is not None
                     and e.find('w:pPr/w:pStyle', NS).get(w('val')) == 'HeaderLevel1'
                     and ptext(e).strip() == name), None)
        if head is None:
            warn(f'annotation: heading {name} not found')
            continue
        nxt = head.getnext()
        while nxt is not None and nxt.find('w:pPr/w:pStyle', NS) is not None and \
                nxt.find('w:pPr/w:pStyle', NS).get(w('val')) == 'MainText':
            gone, nxt = nxt, nxt.getnext()
            body.remove(gone)
        els, _ = convert(text, ctx, None, False)
        anchor = head
        for e in els:
            anchor.addnext(e)
            anchor = e


def count(generated):
    styles = [e.find('w:pPr/w:pStyle', NS).get(w('val')) for e in generated
              if e.tag == w('p') and e.find('w:pPr/w:pStyle', NS) is not None]
    return {'figures': styles.count('FigureTitle'), 'tables': styles.count('TableTitle')}


def generate(ctx, images):
    generated = []
    first_h1 = True
    for name in CHAPTERS:
        path = THESIS / name
        if not path.exists():
            warn(f'missing: {name}')
            continue
        els, first_h1 = convert(path.read_text(encoding='utf-8'), ctx, images, first_h1)
        generated.extend(els)
    generated.extend(references_section(ctx))
    for name in APPENDICES:
        path = THESIS / name
        if path.exists():
            els, first_h1 = convert(path.read_text(encoding='utf-8'), ctx, images, False)
            generated.extend(els)
    return generated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(DEFAULT_OUT))
    ap.add_argument('--pages', type=int, default=None,
                    help='total page count to state in ВСТУП and АНОТАЦІЯ (from a rendered build)')
    args = ap.parse_args()

    entries = load_references()
    zin = zipfile.ZipFile(TEMPLATE)
    doc = etree.fromstring(zin.read('word/document.xml'))
    body = doc.find('w:body', NS)
    numbering = etree.fromstring(zin.read('word/numbering.xml'))
    images = Images(zin)

    kids = list(body)
    start = next(i for i, e in enumerate(kids)
                 if e.find('w:pPr/w:pStyle', NS) is not None
                 and e.find('w:pPr/w:pStyle', NS).get(w('val')) == 'HeaderLevel1'
                 and ''.join(e.itertext()).strip() == 'ВСТУП')
    sect = kids[-1]
    for e in kids[start:-1]:
        if e.find('.//w:pPr/w:sectPr', NS) is not None:
            warn('template: a section break inside the replaced range was dropped')
        body.remove(e)

    # pass 1 only counts figures and tables, so ВСТУП and АНОТАЦІЯ can state them
    counts = count(generate(Ctx(entries), None))
    counts['refs'] = len(entries)
    counts['pages'] = args.pages
    counts['commit'] = subprocess.run(['git', '-C', str(REPO), 'rev-parse', '--short', 'main'],
                                      capture_output=True, text=True).stdout.strip() or None
    del warnings[:]
    ctx = Ctx(entries, counts)
    generated = generate(ctx, images)
    fill_front(body, sect)
    replace_annotation(body, ctx)

    ids = restart_numbering(numbering, len(ctx.__dict__.get('numbered', [])))
    for e in generated:
        k = e.get('_list')
        if k:
            del e.attrib['_list']
            if int(k) in ids:
                e.find('w:pPr', NS).append(el('w:numPr', None, el('w:ilvl', {'w:val': 0}),
                                              el('w:numId', {'w:val': ids[int(k)]})))
        sect.addprevious(e)

    settings = etree.fromstring(zin.read('word/settings.xml'))
    if settings.find('w:updateFields', NS) is None:
        settings.insert(0, el('w:updateFields', {'w:val': 'true'}))

    out = Path(args.out)
    tmp = out.with_suffix('.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == 'word/document.xml':
                data = etree.tostring(doc, xml_declaration=True, encoding='UTF-8', standalone=True)
            elif item.filename == 'word/numbering.xml':
                data = etree.tostring(numbering, xml_declaration=True, encoding='UTF-8', standalone=True)
            elif item.filename == 'word/settings.xml':
                data = etree.tostring(settings, xml_declaration=True, encoding='UTF-8', standalone=True)
            elif item.filename == 'word/_rels/document.xml.rels':
                data = etree.tostring(images.rels, xml_declaration=True, encoding='UTF-8', standalone=True)
            elif item.filename == '[Content_Types].xml':
                data = data.replace(DOTM_MAIN.encode(), DOCX_MAIN.encode())
            z.writestr(item, data)
        for name, data in images.new.items():
            z.writestr(name, data)
    tmp.replace(out)

    print(f'wrote {out}')
    print(f'cited {len(ctx.cited)} of {len(entries)} references; counts {counts}')
    for msg in warnings:
        print('WARN', msg)


if __name__ == '__main__':
    main()
