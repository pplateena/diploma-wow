# -*- coding: utf-8 -*-
"""Design vocabulary lifted from demo2: palette, cards, labels, stat tiles."""
from pptx.util import Pt, Emu, Inches
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

SERIF, SANS = 'Cambria', 'Arial'
INK      = RGBColor(0x13, 0x23, 0x3B)   # dark navy — headings
BODY     = RGBColor(0x36, 0x45, 0x4F)   # charcoal — body text
MUTED    = RGBColor(0x76, 0x82, 0x8F)   # grey — captions
AMBER    = RGBColor(0x9A, 0x62, 0x0F)   # section labels
GREEN    = RGBColor(0x0F, 0x6E, 0x56)
RED      = RGBColor(0xFF, 0x31, 0x31)
PURPLE   = RGBColor(0x46, 0x3E, 0xA0)
WHITE    = RGBColor(0xFF, 0xFF, 0xFF)

CARD     = RGBColor(0xF3, 0xF5, 0xF7)   # light grey card
CARD_AM  = RGBColor(0xFD, 0xF3, 0xE0)   # cream card (key content)
CARD_GR  = RGBColor(0xC8, 0xE9, 0xDC)
CARD_PU  = RGBColor(0xE8, 0xE4, 0xF8)
CARD_PK  = RGBColor(0xF5, 0xD9, 0xD9)
EDGE     = RGBColor(0xDD, 0xE2, 0xE8)
EDGE_AM  = RGBColor(0xE0, 0xA8, 0x4E)

W, H = Inches(20), Inches(11.25)
M = Inches(0.9)                          # page margin


def card(slide, x, y, w, h, fill=CARD, edge=EDGE, width=Pt(1.0)):
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    sh.adjustments[0] = 0.04
    sh.fill.solid(); sh.fill.fore_color.rgb = fill
    if edge is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = edge; sh.line.width = width
    sh.shadow.inherit = False
    sh.text_frame.text = ''
    return sh


def text(slide, x, y, w, h, runs, size=14, font=SANS, color=BODY, bold=False,
         align=PP_ALIGN.LEFT, spacing=8, anchor=MSO_ANCHOR.TOP, line=None):
    """runs: list of str, or list of (str, dict) with per-line overrides."""
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, item in enumerate(runs):
        s, over = (item, {}) if isinstance(item, str) else item
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = over.get('align', align)
        p.space_after = Pt(over.get('spacing', spacing))
        if line or over.get('line'):
            p.line_spacing = over.get('line', line)
        r = p.add_run(); r.text = s
        f = r.font
        f.name = over.get('font', font)
        f.size = Pt(over.get('size', size))
        f.bold = over.get('bold', bold)
        f.color.rgb = over.get('color', color)
    return box


def heading(slide, s, sub=None):
    text(slide, M, Inches(0.55), W - 2 * M, Inches(1.0), [s],
         size=40, font=SERIF, color=INK, bold=True, spacing=0)
    if sub:
        text(slide, M, Inches(1.5), W - 2 * M, Inches(0.5), [sub],
             size=15, color=MUTED, spacing=0)


def label(slide, x, y, w, s, color=AMBER):
    text(slide, x, y, w, Inches(0.35), [' '.join(s.upper())],
         size=14, font=SANS, color=color, bold=True, spacing=0)


def stat(slide, x, y, w, value, caption, color=INK, vsize=54):
    text(slide, x, y, w, Inches(0.9), [value],
         size=vsize, font=SERIF, color=color, bold=True,
         align=PP_ALIGN.CENTER, spacing=0)
    text(slide, x, y + Inches(0.85), w, Inches(0.6), [caption],
         size=13, color=MUTED, align=PP_ALIGN.CENTER, spacing=0)


def bullets(slide, x, y, w, h, items, size=15, gap=7, color=BODY):
    return text(slide, x, y, w, h, [(f'•  {t}', {}) for t in items],
                size=size, color=color, spacing=gap, line=1.15)


def strip_slides(prs):
    lst = prs.slides._sldIdLst
    for sid in list(lst):
        rId = sid.get('{http://schemas.openxmlformats.org/officeDocument/'
                      '2006/relationships}id')
        prs.part.drop_rel(rId)
        lst.remove(sid)
