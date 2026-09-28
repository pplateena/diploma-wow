#!/usr/bin/env python3
"""Markdown -> .docx for the practice report, with Ukrainian coursework defaults.

A4, margins 3/1.5/2/2 cm, Times New Roman 14, one-and-a-half spacing,
justified, 1.25 cm first-line indent, grid tables at 11 pt. Lives here rather
than in a scratchpad so the .docx can be regenerated from the markdown at any
time instead of being hand-edited and drifting from it.

    .venv/bin/python docs/academic/practice/deck_assets/md2docx.py IN.md OUT.docx
"""
import io, re, sys
import docx
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING

FONT = 'Times New Roman'
INLINE = re.compile(r'(\*\*.+?\*\*|`.+?`|\*.+?\*)')


def build(src, dst):
    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin, sec.right_margin = Cm(3.0), Cm(1.5)
    sec.top_margin, sec.bottom_margin = Cm(2.0), Cm(2.0)
    n = d.styles['Normal']
    n.font.name, n.font.size = FONT, Pt(14)
    n.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    n.paragraph_format.space_after = Pt(0)
    n.paragraph_format.first_line_indent = Cm(1.25)
    n.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    def emit(p, text):
        for part in INLINE.split(text):
            if not part:
                continue
            if part.startswith('**') and part.endswith('**'):
                p.add_run(part[2:-2]).bold = True
            elif part.startswith('`') and part.endswith('`'):
                r = p.add_run(part[1:-1]); r.font.name = 'Courier New'; r.font.size = Pt(12)
            elif part.startswith('*') and part.endswith('*') and len(part) > 2:
                p.add_run(part[1:-1]).italic = True
            else:
                p.add_run(part)

    def heading(text, level):
        p = d.add_paragraph(); pf = p.paragraph_format
        pf.first_line_indent = Cm(0)
        pf.space_before = Pt(12 if level > 1 else 18)
        pf.space_after = Pt(6)
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.keep_with_next = True
        r = p.add_run(text); r.bold = True
        r.font.name = FONT
        r.font.size = Pt({1: 16, 2: 15, 3: 14}.get(level, 14))

    def table(rows):
        t = d.add_table(rows=len(rows), cols=len(rows[0]))
        t.style = 'Table Grid'
        for i, row in enumerate(rows):
            for c in range(len(rows[0])):
                cell = t.cell(i, c); cell.text = ''
                p = cell.paragraphs[0]
                p.paragraph_format.first_line_indent = Cm(0)
                p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
                r = p.add_run(re.sub(r'[*`]', '', row[c] if c < len(row) else ''))
                r.bold = (i == 0); r.font.name = FONT; r.font.size = Pt(11)
        d.add_paragraph()

    row_of = lambda l: [c.strip() for c in l.strip().strip('|').split('|')]
    lines = io.open(src, encoding='utf8').read().split('\n')
    i, buf = 0, []

    def flush():
        nonlocal buf
        if buf:
            text = ' '.join(x.strip() for x in buf).strip()
            if text:
                emit(d.add_paragraph(), text)
            buf = []

    while i < len(lines):
        s = lines[i].strip()
        if s.startswith('|') and i + 1 < len(lines) and re.match(r'^\|[\s:|-]+\|$', lines[i+1].strip()):
            flush(); rows = [row_of(s)]; i += 2
            while i < len(lines) and lines[i].strip().startswith('|'):
                rows.append(row_of(lines[i])); i += 1
            table(rows); continue
        if s.startswith('#'):
            flush(); lvl = len(s) - len(s.lstrip('#'))
            heading(re.sub(r'[*`]', '', s.lstrip('#').strip()), lvl)
        elif s in ('---', '***'):
            flush()
        elif re.match(r'^(\d+\.|[-*])\s+', s):
            flush(); item = [s]; j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip() or not nxt.startswith((' ', '\t')):
                    break
                if re.match(r'^\s*(\d+\.|[-*])\s+', nxt) or nxt.strip().startswith(('#', '|', '>')):
                    break
                item.append(nxt.strip()); j += 1
            i = j - 1
            p = d.add_paragraph()
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.left_indent = Cm(1.25)
            emit(p, ' '.join(item))
        elif s.startswith('>'):
            flush(); q = [s.lstrip('> ').strip()]; j = i + 1
            while j < len(lines) and lines[j].strip().startswith('>'):
                q.append(lines[j].strip().lstrip('> ').strip()); j += 1
            i = j - 1
            p = d.add_paragraph()
            p.paragraph_format.left_indent = Cm(1.25)
            p.paragraph_format.first_line_indent = Cm(0)
            emit(p, ' '.join(q))
            for r in p.runs:
                r.italic = True
        elif not s:
            flush()
        else:
            buf.append(s)
        i += 1
    flush()
    d.save(dst)
    print('wrote', dst)


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
